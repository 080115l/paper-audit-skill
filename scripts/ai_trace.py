"""AI 写作痕迹检查（启发式规则，中英双语）。

重要：本模块输出的是「痕迹指数 + 证据」，不是任何商业 AIGC 检测系统的分数。
它不能预测知网 AIGC / 维普 / Turnitin 的判定结果，也不应被当作"通过检测"的保证。
"""
from __future__ import annotations

import re
import statistics

from normalize import compact_with_map, detect_lang, is_cjk, normalize_display, split_sentences, wc

ZH_LEXICON = {
    "过渡词/套话": (
        ["首先", "其次", "再次", "最后", "综上所述", "总而言之", "总之", "由此可见", "值得注意的是",
         "需要指出的是", "需要说明的是", "不可否认", "毋庸置疑", "显而易见", "一方面", "另一方面",
         "与此同时", "此外", "因此", "然而", "不仅", "众所周知", "总的来说", "由此可见一斑"],
        3.0,
    ),
    "空泛大词": (
        ["赋能", "助力", "抓手", "多维度", "全方位", "显著提升", "至关重要", "不可或缺", "核心要素",
         "关键环节", "有效路径", "重要保障", "具有重要意义", "呈现出", "展现出", "彰显", "凸显",
         "深刻变革", "持续深化", "协同发展", "良性互动", "有力支撑", "筑牢", "夯实", "日益增长",
         "不断发展", "广泛应用", "深入研究", "在一定程度上", "某种程度上", "提供了有力支撑",
         "奠定了坚实基础", "注入了新动能"],
        4.0,
    ),
    "机械短语": (
        ["不言而喻", "也就不难理解", "众所周知", "毋庸置疑", "值得注意的是", "需要说明的是",
         "需要指出的是", "由此可见一斑"],
        4.0,
    ),
    "总结复述": (
        ["综上所述", "总的来说", "总而言之", "总之", "综上", "由此可见"],
        3.0,
    ),
}

EN_LEXICON = {
    "transition/cliche": (
        ["furthermore", "moreover", "additionally", "in conclusion", "in summary", "it is worth noting",
         "it is important to note", "notably", "overall", "ultimately"],
        3.0,
    ),
    "ai_buzzword": (
        ["delve", "tapestry", "nuanced", "multifaceted", "underscore", "intricate interplay", "pivotal",
         "paramount", "meticulous", "holistic", "robust", "leverage", "seamless", "ever-evolving",
         "a testament to", "plays a crucial role", "plays a vital role", "stands as", "serves as",
         "marking a pivotal moment", "navigating the", "in today's fast-paced", "landscape of",
         "realm of", "foster", "showcase", "unlock the potential"],
        4.0,
    ),
    "mechanical_phrase": (
        ["it is worth noting", "it is important to note", "needless to say", "it goes without saying"],
        4.0,
    ),
}

COLON_RE = re.compile(r"[：:]")
DASH_RE = re.compile(r"——|—{2,}")
ENUM_ZH = re.compile(r"(一是.{0,80}?二是.{0,80}?三是)|(第一[，,、].{0,80}?第二[，,、].{0,80}?第三)|(首先.{0,120}?其次.{0,120}?(最后|再次))")
PASSIVE_RE = re.compile(r"被|受到|得以|获得")


def _count_zh(text: str, terms: list[str]) -> list[tuple[str, int]]:
    hits = []
    for t in terms:
        c = text.count(t)
        if c:
            hits.append((t, c))
    return hits


def _count_en(text_low: str, terms: list[str]) -> list[tuple[str, int]]:
    hits = []
    for t in terms:
        c = len(re.findall(r"\b" + re.escape(t) + r"\b", text_low))
        if c:
            hits.append((t, c))
    return hits


def _sentence_len(s: str, lang: str) -> int:
    if lang == "en":
        return len(re.findall(r"[A-Za-z0-9']+", s))
    return sum(1 for c in s if is_cjk(c) or c.isalnum())


def analyze_paragraph(text: str, lang: str | None = None) -> dict | None:
    text = normalize_display(text)
    if wc(text) < 40:
        return None
    lang = lang or detect_lang(text)
    sents = [s for _, _, s in split_sentences(text)]
    n_sent = len(sents)
    slens = [_sentence_len(s, lang) for s in sents if s.strip()]
    avg_len = round(statistics.mean(slens), 1) if slens else 0.0
    std_len = round(statistics.pstdev(slens), 1) if len(slens) > 1 else 0.0

    hits: list[dict] = []
    score = 0.0

    lex = EN_LEXICON if lang == "en" else ZH_LEXICON
    low = text.lower()
    for feature, (terms, weight) in lex.items():
        found = _count_en(low, terms) if lang == "en" else _count_zh(text, terms)
        total = sum(c for _, c in found)
        if total == 0:
            continue
        # 单个词只算一次权重，重复出现最多加成到 2 倍
        w = weight * min(total, 1) + weight * 0.5 * min(max(total - 1, 0), 2)
        score += w
        hits.append(
            {
                "feature": feature,
                "terms": [{"term": t, "count": c} for t, c in found][:8],
                "count": total,
                "weight": round(w, 1),
            }
        )

    # 结构特征
    if n_sent >= 3 and avg_len >= (12 if lang == "en" else 18):
        uniform_threshold = 3.0 if lang == "en" else 5.0
        if std_len <= uniform_threshold:
            w = 8.0
            score += w
            hits.append(
                {
                    "feature": "句长过于均一",
                    "detail": f"句数 {n_sent}，平均句长 {avg_len}，标准差 {std_len}",
                    "weight": w,
                }
            )
    if lang != "en":
        if ENUM_ZH.search(text):
            score += 7.0
            hits.append({"feature": "排比/三段式结构", "detail": "检测到 首先-其次-最后 / 一是-二是-三是 式列举", "weight": 7.0})
        colon = len(COLON_RE.findall(text))
        if colon >= 3:
            score += 4.0
            hits.append({"feature": "冒号列举密集", "detail": f"冒号 {colon} 个", "weight": 4.0})
        dash = len(DASH_RE.findall(text))
        if dash >= 2:
            score += 3.0
            hits.append({"feature": "破折号偏多", "detail": f"破折号 {dash} 处", "weight": 3.0})
        passive = len(PASSIVE_RE.findall(text))
        chars = max(len(text), 1)
        if passive / chars * 1000 >= 6:
            score += 4.0
            hits.append({"feature": "被动句密集", "detail": f"被动标记 {passive} 处 / 千字", "weight": 4.0})
        # 段落以短总结句开头 + 冒号：典型的"总-分"模板
        if n_sent >= 2 and slens and slens[0] <= 12 and ("：" in text or ":" in text):
            score += 4.0
            hits.append({"feature": "总-分模板开头", "detail": "段首短句 + 冒号展开", "weight": 4.0})

    score = round(min(score, 100.0), 1)
    level = "high" if score >= 30 else ("medium" if score >= 14 else "low")
    suggestions = []
    feats = {h["feature"] for h in hits}
    if "句长过于均一" in feats:
        suggestions.append("打散句长：长短句交替，避免连续同长度句子。")
    if feats & {"过渡词/套话", "transition/cliche", "机械短语", "mechanical_phrase"}:
        suggestions.append("删掉一半以上的过渡套话，用内容逻辑衔接代替“首先/其次/综上所述”。")
    if feats & {"空泛大词", "ai_buzzword"}:
        suggestions.append("把空泛大词换成原文已有的具体事实、数据或对象。")
    if feats & {"排比/三段式结构", "总-分模板开头"}:
        suggestions.append("改掉工整的三段式/总分模板，允许段落结构不对称。")
    if "总结复述" in feats:
        suggestions.append("删掉结尾复述段，最后一句直接落在事实上。")
    if not suggestions:
        suggestions.append("未发现明显模板化特征；如仍需润色，优先做句式长短变化。")

    return {
        "trace_index": score,
        "level": level,
        "lang": lang,
        "hits": hits,
        "metrics": {
            "sentence_count": n_sent,
            "avg_sentence_len": avg_len,
            "sentence_len_std": std_len,
            "wc": wc(text),
        },
        "suggestions": suggestions,
    }


def analyze(extract_data: dict, cite_info: dict) -> dict:
    blocks = extract_data["blocks"]
    body_ids = set(cite_info["body_block_ids"])
    masked = cite_info["masked_texts"]
    results: list[dict] = []
    for b in blocks:
        if b["id"] not in body_ids or b.get("type") in ("heading", "table"):
            continue
        text = masked.get(str(b["id"]), b["text"])
        r = analyze_paragraph(text)
        if r is None:
            continue
        r["block_id"] = b["id"]
        r["preview"] = normalize_display(text)[:60]
        results.append(r)
    results.sort(key=lambda r: -r["trace_index"])
    flagged = [r for r in results if r["level"] != "low"]
    long_paras = [r for r in results if r["metrics"]["wc"] >= 80]
    pool = long_paras or results
    if pool:
        mean_idx = sum(r["trace_index"] for r in pool) / len(pool)
        max_idx = max(r["trace_index"] for r in pool)
        overall = round(0.5 * mean_idx + 0.5 * max_idx, 1)  # 兼顾整体与最严重段落
    else:
        overall = 0.0
    level = "high" if overall >= 40 else ("medium" if overall >= 20 else "low")
    return {
        "scope": "heuristic_rule_based",
        "disclaimer": "启发式规则痕迹检查，不是知网 AIGC/维普/Turnitin 检测分数，不构成通过检测的保证。",
        "overall_index": overall,
        "overall_level": level,
        "paragraphs_checked": len(results),
        "flagged_count": len(flagged),
        "high_count": sum(1 for r in results if r["level"] == "high"),
        "medium_count": sum(1 for r in results if r["level"] == "medium"),
        "paragraphs": results,
    }
