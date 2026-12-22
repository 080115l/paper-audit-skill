"""识别参考文献 / 目录 / 致谢 / 附录等非正文部分，并遮罩正文中的引用标记。"""
from __future__ import annotations

import re

from normalize import normalize_display

SECTION_PATTERNS = [
    ("references", re.compile(r"^\s*(参考文献|引用文献|references?|bibliography|works\s+cited)\s*[:：]?\s*$", re.I)),
    ("toc", re.compile(r"^\s*(目\s*录|contents|table\s+of\s+contents)\s*[:：]?\s*$", re.I)),
    ("ack", re.compile(r"^\s*(致\s*谢|谢\s*辞|acknowledge?ments?)\s*[:：]?\s*$", re.I)),
    ("appendix", re.compile(r"^\s*(附\s*录|appendix|appendices)\s*[A-Z0-9一二三四五六七八九十]*\s*[:：]?\s*$", re.I)),
]
EXCLUDED_FROM_SIMILARITY = {"references", "toc", "ack", "appendix"}

CITATION_PATTERNS = [
    # [1] [1,2] [1-3] [1，2；3]
    re.compile(r"\[\s*\d{1,3}(?:\s*[-–—,，、;；]\s*\d{1,3})*\s*\]"),
    # 【1】
    re.compile(r"【\s*\d{1,3}(?:\s*[-–—,，]\s*\d{1,3})*\s*】"),
    # （张三，2020） / (张三, 2020) / （参见：李四，2019：12） —— 中英文括号都兼容
    re.compile(r"[（(][^（）()]{0,40}?(?:19|20)\d{2}[a-z]?(?:\s*[：:]\s*\d+)?[）)]"),
    # (Smith, 2020) / (Smith et al., 2020a, p. 12) / (Smith and Doe，2021)
    re.compile(r"[（(][A-Z][A-Za-z.'\-]+(?:\s+et\s+al\.?)?(?:,?\s+and\s+[A-Z][A-Za-z.'\-]+)?[,，]\s*(?:19|20)\d{2}[a-z]?(?:,\s*p{1,2}\.\s*\d+)?[）)]"),
    # 上标数字（常见于 PDF 抽取后的 [注] 形式）
    re.compile(r"\[注\s*\d+\]"),
]

MASK_CHAR = "\u25a2"  # ▢ 不参与有效字符比对


def _is_section_heading(block: dict) -> str | None:
    text = normalize_display(block.get("text", ""))
    if not text:
        return None
    # 标题块或独立短行
    if block.get("type") == "heading" or len(text) <= 24:
        for name, pat in SECTION_PATTERNS:
            if pat.match(text):
                return name
    # 形如 "参考文献" 后面紧跟列表条目
    if len(text) <= 16 and text.startswith(("参考文献", "References", "REFERENCES")):
        return "references"
    if len(text) <= 16 and text.startswith(("附录", "Appendix", "APPENDIX")):
        return "appendix"
    return None


def analyze_citations(extract_data: dict) -> dict:
    """返回引用/章节分析结果，不改动原 extract。"""
    blocks = extract_data.get("blocks", [])
    sections: dict[int, str] = {}
    current = "body"
    current_level = 99
    for b in blocks:
        sec = _is_section_heading(b)
        if sec:
            current = sec
            current_level = b.get("level", 1) or 1
            sections[b["id"]] = sec
            continue
        # 遇到同级/更高级标题时回到正文
        if current != "body" and b.get("type") == "heading":
            lvl = b.get("level", 1) or 1
            if lvl <= current_level:
                current = "body"
        sections[b["id"]] = current

    excluded_ids = [b["id"] for b in blocks if sections.get(b["id"], "body") in EXCLUDED_FROM_SIMILARITY]
    body_ids = [b["id"] for b in blocks if sections.get(b["id"], "body") not in EXCLUDED_FROM_SIMILARITY]

    citations: list[dict] = []
    masked_texts: dict[int, str] = {}
    for b in blocks:
        text = normalize_display(b["text"])
        if sections.get(b["id"], "body") != "body" or b.get("type") == "heading":
            masked_texts[b["id"]] = text
            continue
        spans: list[tuple[int, int]] = []
        for pat in CITATION_PATTERNS:
            for m in pat.finditer(text):
                s, e = m.span()
                if e > s:
                    spans.append((s, e))
        # 合并重叠区间
        spans.sort()
        merged: list[list[int]] = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        chars = list(text)
        for s, e in merged:
            citations.append({"block_id": b["id"], "start": s, "end": e, "text": text[s:e]})
            for i in range(s, e):
                chars[i] = MASK_CHAR
        masked_texts[b["id"]] = "".join(chars)

    ref_block_ids = [b["id"] for b in blocks if sections.get(b["id"]) == "references"]
    ref_entries = 0
    for bid in ref_block_ids:
        b = blocks[bid]
        if b.get("type") == "heading" and _is_section_heading(b):
            continue
        t = normalize_display(b.get("text", ""))
        if len(t) >= 8:
            ref_entries += 1

    return {
        "sections": {str(k): v for k, v in sections.items()},
        "body_block_ids": body_ids,
        "excluded_block_ids": excluded_ids,
        "citations": citations,
        "citation_count": len(citations),
        "reference_block_ids": ref_block_ids,
        "reference_entry_count": ref_entries,
        "masked_texts": {str(k): v for k, v in masked_texts.items()},
    }
