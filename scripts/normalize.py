"""文本归一化、分句、分词与轻量语义相似度（零重型依赖，jieba 可选）。"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u2060"), None)
# 只把全角字母/数字转半角，保留中文标点（NFKC 会把，。：（）都变成 ASCII，导致报告显示难看且引用正则失效）
_FW_ALNUM = {}
for _i in range(10):
    _FW_ALNUM[0xFF10 + _i] = ord("0") + _i
for _i in range(26):
    _FW_ALNUM[0xFF21 + _i] = ord("A") + _i
    _FW_ALNUM[0xFF41 + _i] = ord("a") + _i


def normalize_display(text: str) -> str:
    """统一全角字母数字、去零宽字符、压缩空白，用于展示与语言特征检测。"""
    text = text.translate(ZERO_WIDTH).translate(_FW_ALNUM)
    text = text.replace("\u3000", " ").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        0x4E00 <= o <= 0x9FFF
        or 0x3400 <= o <= 0x4DBF
        or 0x3040 <= o <= 0x30FF  # 日文假名
        or 0xAC00 <= o <= 0xD7AF  # 韩文
    )


def compact_with_map(text: str) -> tuple[str, list[int]]:
    """抽出用于比对的有效字符（CJK/字母/数字，转小写），并保留到原文的索引映射。

    中文没有空格，必须按字符处理；英文按字符处理也天然规避了分词错误。
    """
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(text):
        if is_cjk(ch):
            out.append(ch)
            idx.append(i)
        elif ch.isalnum():
            out.append(ch.lower())
            idx.append(i)
    return "".join(out), idx


def detect_lang(text: str) -> str:
    cjk = sum(1 for c in text if is_cjk(c))
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    if cjk == 0 and latin == 0:
        return "unknown"
    return "zh" if cjk >= latin * 0.3 else "en"


_SENT_END = "。！？!?；;…"
_ABBR = {"mr.", "mrs.", "ms.", "dr.", "prof.", "fig.", "et al.", "e.g.", "i.e.", "vs.", "no.", "vol.", "pp.", "eq."}


def split_sentences(text: str) -> list[tuple[int, int, str]]:
    """中英混排分句，返回 (start, end, sentence)。英文处理缩写与小数点。"""
    text = normalize_display(text)
    res: list[tuple[int, int, str]] = []
    n = len(text)
    buf_start = 0

    def push(end: int):
        nonlocal buf_start
        seg = text[buf_start:end]
        if seg.strip():
            lead = len(seg) - len(seg.lstrip())
            trailing = len(seg) - len(seg.rstrip())
            res.append((buf_start + lead, end - trailing, seg.strip()))
        buf_start = end

    i = 0
    while i < n:
        ch = text[i]
        if ch == "\n":
            # 单换行：若上一句没有句末标点且较短，视为段内行；否则断句
            push(i + 1)
            i += 1
            continue
        if ch in _SENT_END:
            # 连续标点（？！、……、"）一起吃掉
            j = i + 1
            while j < n and (text[j] in _SENT_END or text[j] in "\"'”’」』）)"):
                j += 1
            # 英文句号判断
            push(j)
            i = j
            continue
        if ch == "." and (i + 1 >= n or text[i + 1].isspace() or text[i + 1] in "\"'"):
            # 向前取单词判断缩写和数字
            k = i
            while k > 0 and not text[k - 1].isspace():
                k -= 1
            word = text[k : i + 1].lower()
            prev_ch = text[i - 1] if i > 0 else ""
            next_ch = text[i + 1] if i + 1 < n else ""
            if word in _ABBR or (prev_ch.isdigit() and next_ch.isdigit()) or (k > 0 and text[k - 1].isdigit()):
                i += 1
                continue
            push(i + 1)
            i += 1
            continue
        i += 1
    if buf_start < n:
        push(n)
    return res


def tokenize(text: str, lang: str | None = None) -> list[str]:
    """中文用 jieba（缺失时退化为单字+双字），英文按词。"""
    lang = lang or detect_lang(text)
    if lang == "en":
        return [w for w in re.findall(r"[A-Za-z][A-Za-z'-]+", text.lower()) if len(w) > 1]
    try:
        import jieba  # type: ignore

        toks = [w.strip() for w in jieba.lcut(text) if w.strip()]
    except Exception:
        toks = re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9]+", text.lower())
    return [w for w in toks if len(w) > 1 or is_cjk(w)]


def _ngrams(seq, n: int):
    if len(seq) < n:
        return [tuple(seq)] if seq else []
    return [tuple(seq[i : i + n]) for i in range(len(seq) - n + 1)]


def char_ngram_cosine(a: str, b: str, n: int = 2) -> float:
    """字符 n-gram 余弦相似度，作为零依赖的语义近似指标（用于改写校验）。"""
    ca, cb = compact_with_map(a)[0], compact_with_map(b)[0]
    if not ca or not cb:
        return 0.0
    va = Counter(_ngrams(ca, n)) if len(ca) >= n else Counter({(c,): 1 for c in ca})
    vb = Counter(_ngrams(cb, n)) if len(cb) >= n else Counter({(c,): 1 for c in cb})
    if not va or not vb:
        return 0.0
    dot = sum(v * vb.get(k, 0) for k, v in va.items())
    na = math.sqrt(sum(v * v for v in va.values()))
    nb = math.sqrt(sum(v * v for v in vb.values()))
    return round(dot / (na * nb), 4) if na and nb else 0.0


def containment(query: str, target: str, n: int = 3) -> float:
    """query 的字符 n-gram 有多大比例出现在 target 中（用于公开源片段命中）。"""
    q = compact_with_map(query)[0]
    t = compact_with_map(target)[0]
    if not q or not t:
        return 0.0
    qg = _ngrams(q, n)
    if not qg:
        return 0.0
    tg = set(_ngrams(t, n))
    if not tg:
        return 0.0
    hit = sum(1 for g in qg if g in tg)
    return round(hit / len(qg), 4)


def wc(text: str) -> int:
    """近似字数：CJK 按字，英文按词。"""
    cjk = sum(1 for c in text if is_cjk(c))
    words = len(re.findall(r"[A-Za-z0-9]+", text))
    return cjk + words


def word_containment(query: str, target: str, n: int = 4) -> float:
    """英文按词 n-gram 的 containment，避免字符 n-gram 对通用短语过度命中。"""
    qw = re.findall(r"[a-z0-9']+", query.lower())
    tw = re.findall(r"[a-z0-9']+", target.lower())
    if len(qw) < n or len(tw) < n:
        return 0.0
    qg = [tuple(qw[i : i + n]) for i in range(len(qw) - n + 1)]
    tg = {tuple(tw[i : i + n]) for i in range(len(tw) - n + 1)}
    return round(sum(1 for g in qg if g in tg) / len(qg), 4)


def word_containment(query: str, target: str, n: int = 4) -> float:
    """英文按词 n-gram 的 containment，避免字符 n-gram 对通用短语过度命中。"""
    qw = re.findall(r"[a-z0-9']+", query.lower())
    tw = re.findall(r"[a-z0-9']+", target.lower())
    if len(qw) < n or len(tw) < n:
        return 0.0
    qg = [tuple(qw[i : i + n]) for i in range(len(qw) - n + 1)]
    tg = {tuple(tw[i : i + n]) for i in range(len(tw) - n + 1)}
    return round(sum(1 for g in qg if g in tg) / len(qg), 4)
