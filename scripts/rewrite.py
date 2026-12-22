"""约束改写：准备改写任务、校验改写结果、回填文本。

改写动作由 Agent/大模型完成（见 SKILL.md 的改写规则），本模块只负责：
1) 把需要改的段落、保护项、约束打包成 rewrite_task.json；
2) 对改写结果做硬校验（数字/引用/术语/长度/语义近似），不合格直接拒绝并保留原文；
3) 回填通过校验的段落。
"""
from __future__ import annotations

import re
from collections import Counter

from cite_mask import CITATION_PATTERNS
from normalize import char_ngram_cosine, compact_with_map, normalize_display

NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")
LATIN_RE = re.compile(r"\b[A-Z][A-Za-z0-9\-]{1,}\b")
QUOTED_RE = re.compile(r"《[^》]{1,40}》|“[^”]{1,40}”|\"[^\"]{1,40}\"|「[^」]{1,40}」")
CJK_TERM_RE = re.compile(r"[\u4e00-\u9fff]{2,10}")


def find_protected(text: str, glossary: list[str] | None = None) -> dict:
    text = normalize_display(text)
    numbers = sorted(set(NUM_RE.findall(text)))
    citations = sorted({m.group(0) for pat in CITATION_PATTERNS for m in pat.finditer(text)})
    quoted = sorted(set(QUOTED_RE.findall(text)))
    latin = sorted(set(LATIN_RE.findall(text)))
    terms = sorted({t.strip() for t in (glossary or []) if t and t.strip() and t.strip() in text})
    return {"numbers": numbers, "citations": citations, "quoted": quoted, "latin": latin, "glossary": terms}


def prepare(audit: dict, extract_data: dict, cite_info: dict, glossary: list[str] | None = None) -> dict:
    blocks = {b["id"]: b for b in extract_data["blocks"]}
    masked = cite_info["masked_texts"]
    tasks: list[dict] = []
    seen: set[int] = set()

    # 1) AI 痕迹段落
    for p in audit.get("ai_trace", {}).get("paragraphs", []):
        if p["level"] == "low":
            continue
        bid = p["block_id"]
        if bid in seen or bid not in blocks:
            continue
        seen.add(bid)
        text = normalize_display(blocks[bid]["text"])  # 用原文：引用标记不能被遮罩，否则改写方看不到也无法保留
        prot = find_protected(text, glossary)
        tasks.append(
            {
                "block_id": bid,
                "reasons": [f"AI痕迹:{p['level']}({p['trace_index']})"] + [h["feature"] for h in p["hits"]][:4],
                "lang": p["lang"],
                "original": text,
                "char_count": len(compact_with_map(text)[0]),
                "protected": prot,
                "suggestions": p["suggestions"],
                "rewrite_rules": [
                    "只改这一段，不增删事实、不编造数据或文献。",
                    "数字、引用标记、引号内文字、书名号、英文术语/缩写必须原样保留。",
                    "句长要长短交替；删掉模板化过渡词和空泛大词，用原文已有内容衔接。",
                    "保持学术书面语，不要改成口语，不要用第一人称“我觉得”。",
                    "长度控制在原文的 80%–120%。",
                ],
            }
        )

    # 2) 本地重复/近似重复涉及的段落（降重）
    repeat_blocks: dict[int, list[str]] = {}
    for r in audit.get("local", {}).get("repeats", []):
        repeat_blocks.setdefault(r["block_id"], []).append(f"连续{r['char_len']}字重复×{r['occurrences']}")
    for p in audit.get("local", {}).get("near_duplicates", []):
        repeat_blocks.setdefault(p["block_id"], []).append(f"与第{p['matched_block_id']}块句子近似({p['jaccard']})")
    for bid, reasons in repeat_blocks.items():
        if bid in seen or bid not in blocks:
            continue
        seen.add(bid)
        text = normalize_display(blocks[bid]["text"])  # 用原文：引用标记不能被遮罩，否则改写方看不到也无法保留
        prot = find_protected(text, glossary)
        tasks.append(
            {
                "block_id": bid,
                "reasons": reasons[:4],
                "lang": "zh" if sum(1 for c in text if "\u4e00" <= c <= "\u9fff") >= 5 else "en",
                "original": text,
                "char_count": len(compact_with_map(text)[0]),
                "protected": prot,
                "suggestions": ["改写被标记的重复表达，保留原意、术语与引用，不要用机械同义词替换。"],
                "rewrite_rules": [
                    "只改这一段，不增删事实、不编造数据或文献。",
                    "数字、引用标记、引号内文字、书名号、英文术语/缩写必须原样保留。",
                    "改变句式和语序，重新组织表达，不要只做同义词替换。",
                    "保持学术书面语，长度控制在原文的 80%–120%。",
                ],
            }
        )

    tasks.sort(key=lambda t: t["block_id"])
    return {
        "task_version": 1,
        "instruction": "对 tasks 中每一段按 rewrite_rules 改写，输出 JSON：{\"rewrites\": {\"<block_id>\": \"<改写后文本>\"}}。未改的段落不要出现在 rewrites 里。",
        "task_count": len(tasks),
        "tasks": tasks,
    }


def validate(task_doc: dict, rewrites: dict) -> dict:
    """rewrites: {block_id(str|int): new_text}"""
    results: list[dict] = []
    accepted: dict[str, str] = {}
    for t in task_doc.get("tasks", []):
        bid = str(t["block_id"])
        orig = t["original"]
        new = rewrites.get(bid)
        if new is None:
            new = rewrites.get(int(bid)) if bid.isdigit() else None
        item = {"block_id": t["block_id"], "status": "rejected", "reasons": [], "warnings": []}
        if not isinstance(new, str) or not new.strip():
            item["reasons"].append("缺少改写文本")
            results.append(item)
            continue
        new = normalize_display(new)
        prot = t["protected"]

        # 1) 数字：集合必须完全一致
        orig_nums = Counter(NUM_RE.findall(orig))
        new_nums = Counter(NUM_RE.findall(new))
        if orig_nums != new_nums:
            missing = list((orig_nums - new_nums).elements())
            added = list((new_nums - orig_nums).elements())
            if missing:
                item["reasons"].append(f"数字丢失: {missing[:6]}")
            if added:
                item["reasons"].append(f"出现新数字: {added[:6]}")

        # 2) 引用标记
        for c in prot["citations"]:
            if c not in new:
                item["reasons"].append(f"引用标记丢失: {c}")

        # 3) 引号/书名号/术语表
        for q in prot["quoted"]:
            if q not in new:
                item["reasons"].append(f"引号/书名号内容被改: {q}")
        for g in prot["glossary"]:
            if g not in new:
                item["reasons"].append(f"术语丢失: {g}")
        if t.get("lang") != "en":
            missing_latin = [w for w in prot["latin"] if w not in new]
            if missing_latin:
                item["warnings"].append(f"英文术语/缩写未保留: {missing_latin[:6]}")

        # 4) 长度
        c_old = len(compact_with_map(orig)[0])
        c_new = len(compact_with_map(new)[0])
        ratio = (c_new / c_old) if c_old else 0.0
        if not (0.75 <= ratio <= 1.25):
            item["reasons"].append(f"长度变化过大: {c_old}→{c_new} ({ratio:.2f})")

        # 5) 语义近似（字符 2-gram 余弦，作为轻量代理指标）
        sim = char_ngram_cosine(orig, new, n=2)
        item["lexical_cosine"] = sim
        if sim < 0.32:
            item["reasons"].append(f"与原文差异过大，疑似改变原意(余弦 {sim})")
        elif sim < 0.45:
            item["warnings"].append(f"与原文差异较大，请人工复核语义(余弦 {sim})")

        # 6) 与原文完全相同 → 没改
        if compact_with_map(orig)[0] == compact_with_map(new)[0]:
            item["reasons"].append("改写文本与原文相同")

        if not item["reasons"]:
            item["status"] = "accepted_with_warning" if item["warnings"] else "accepted"
            item["rewritten"] = new
            accepted[bid] = new
        results.append(item)

    return {
        "results": results,
        "accepted_count": len(accepted),
        "rejected_count": sum(1 for r in results if r["status"] == "rejected"),
        "accepted": accepted,
    }


def apply(extract_data: dict, validated: dict) -> dict:
    accepted = validated.get("accepted", {})
    new_data = {
        "file": extract_data.get("file"),
        "name": extract_data.get("name"),
        "format": extract_data.get("format"),
        "warnings": list(extract_data.get("warnings", [])),
        "blocks": [],
        "meta": dict(extract_data.get("meta", {})),
    }
    changes = []
    for b in extract_data["blocks"]:
        nb = dict(b)
        key = str(b["id"])
        if key in accepted:
            changes.append({"block_id": b["id"], "before": b["text"], "after": accepted[key]})
            nb["text"] = accepted[key]
            nb["rewritten"] = True
        new_data["blocks"].append(nb)
    text_all = "\n".join(b["text"] for b in new_data["blocks"])
    new_data["meta"]["char_count"] = len(re.sub(r"\s+", "", text_all))
    new_data["changes"] = changes
    return new_data


def render_prompt(task_doc: dict) -> str:
    lines = [
        "你是学术论文改写助手。按下列规则逐段改写，只输出 JSON，不要解释。",
        "",
        "输出格式：{\"rewrites\": {\"<block_id>\": \"<改写后文本>\"}}",
        "通用规则：不改事实、不编造数据；数字/引用标记/引号书名号内容/英文术语原样保留；保持学术书面语；长度 80%-120%。",
        "去 AI 味：删模板化过渡词和空泛大词，句长长短交替，改掉工整排比和总分模板，结尾不复述。",
        "降重：改变句式和语序重新组织表达，不要机械同义词替换。",
        "",
    ]
    for t in task_doc.get("tasks", []):
        lines.append(f"### block_id={t['block_id']} | 原因: {'; '.join(t['reasons'])}")
        lines.append(f"原文：{t['original']}")
        p = t["protected"]
        if p["numbers"]:
            lines.append(f"必须保留的数字：{', '.join(p['numbers'])}")
        if p["citations"]:
            lines.append(f"必须保留的引用：{', '.join(p['citations'])}")
        if p["quoted"]:
            lines.append(f"必须保留的引号内容：{', '.join(p['quoted'])}")
        if p["glossary"]:
            lines.append(f"必须保留的术语：{', '.join(p['glossary'])}")
        lines.append("")
    return "\n".join(lines)
