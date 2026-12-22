"""本地查重：连续字符重复（默认 13 字）、句子近似重复、覆盖率指标。

口径说明（重要）：
- 这里所有比例都是「本地自检口径」，不等于知网/维普/万方的官方复制比。
- 只在本文件内部做重复检测（自重复/段落复用/洗稿），跨文献比对见 sources.py。
"""
from __future__ import annotations

from collections import defaultdict

from normalize import char_ngram_cosine, compact_with_map, detect_lang, normalize_display, split_sentences, wc

SEP = "\x00"


def _block_compact(masked_text: str) -> tuple[str, list[int]]:
    return compact_with_map(masked_text)


def _exact_spans(compact: str, min_len: int) -> list[dict]:
    """返回 [{cstart, cend, occurrences}]，坐标为 compact 空间。"""
    n = len(compact)
    if n < min_len:
        return []
    pos: dict[str, list[int]] = defaultdict(list)
    for i in range(n - min_len + 1):
        g = compact[i : i + min_len]
        if SEP in g:
            continue
        pos[g].append(i)
    covered = bytearray(n)
    starts = bytearray(n)
    for g, ps in pos.items():
        if len(ps) > 1:
            for p in ps:
                covered[p : p + min_len] = b"\x01" * min_len
                starts[p] = 1

    spans: list[dict] = []
    i = 0
    while i < n:
        if not covered[i]:
            i += 1
            continue
        j = i
        while j < n and covered[j]:
            j += 1
        # 该段内重复片段出现次数 ≈ starts 的连续段数
        occ = 0
        prev_start = False
        for k in range(i, j):
            if starts[k] and not prev_start:
                occ += 1
            prev_start = bool(starts[k])
        spans.append({"cstart": i, "cend": j, "occurrences": max(occ, 2)})
        i = j
    return spans


def analyze(extract_data: dict, cite_info: dict) -> dict:
    blocks = extract_data["blocks"]
    masked_texts = cite_info["masked_texts"]
    body_ids: list[int] = cite_info["body_block_ids"]

    # 仅正文块、且非标题参与查重（标题短且常见，易误报）
    body_blocks = [b for b in blocks if b["id"] in set(body_ids) and b.get("type") not in ("heading", "table")]
    norm_texts: dict[int, str] = {}
    compacts: dict[int, str] = {}
    idx_maps: dict[int, list[int]] = {}
    raw_compacts: dict[int, str] = {}

    for b in body_blocks:
        bid = b["id"]
        nt = normalize_display(masked_texts.get(str(bid), b["text"]))
        norm_texts[bid] = nt
        c, m = compact_with_map(nt)
        compacts[bid] = c
        idx_maps[bid] = m
        raw_compacts[bid] = compact_with_map(normalize_display(b["text"]))[0]

    full_text = "".join(norm_texts.values())
    lang = detect_lang(full_text)
    min_len = 13 if lang != "en" else 48

    # 拼全局 compact（带分隔符，避免跨块误匹配）
    parts: list[str] = []
    pos_map: list[tuple[int, int]] = []  # 全局位置 -> (block_id, 局部 compact 位置)
    for b in body_blocks:
        bid = b["id"]
        if parts:
            parts.append(SEP)
            pos_map.append((-1, -1))
        c = compacts[bid]
        parts.append(c)
        pos_map.extend((bid, k) for k in range(len(c)))
    compact = "".join(parts)

    spans = _exact_spans(compact, min_len)

    # 映射回块内原文坐标，并按块聚合 compact 覆盖标记
    exact_flags: dict[int, bytearray] = {b["id"]: bytearray(len(compacts[b["id"]])) for b in body_blocks}
    repeats: list[dict] = []
    for sp in spans:
        cs, ce = sp["cstart"], sp["cend"]
        bid, lstart = pos_map[cs]
        _, lend = pos_map[ce - 1]
        if bid == -1:
            continue
        c_lo, c_hi = lstart, lend + 1
        for k in range(c_lo, c_hi):
            exact_flags[bid][k] = 1
        orig_idx = idx_maps[bid]
        ostart = orig_idx[c_lo]
        oend = orig_idx[c_hi - 1] + 1
        text = norm_texts[bid][ostart:oend]
        repeats.append(
            {
                "block_id": bid,
                "start": ostart,
                "end": oend,
                "text": text,
                "char_len": c_hi - c_lo,
                "occurrences": sp["occurrences"],
            }
        )

    # 句子级近似重复（Jaccard on char 3-grams）
    sentences: list[dict] = []
    for b in body_blocks:
        bid = b["id"]
        for s, e, sent in split_sentences(norm_texts[bid]):
            cs = compact_with_map(sent)[0]
            if len(cs) >= 18:
                grams = {cs[i : i + 3] for i in range(len(cs) - 2)}
                sentences.append(
                    {"block_id": bid, "start": s, "end": e, "text": sent, "compact": cs, "grams": grams}
                )
    near_pairs: list[dict] = []
    near_flags: dict[int, bytearray] = {b["id"]: bytearray(len(compacts[b["id"]])) for b in body_blocks}
    if 1 < len(sentences) <= 3000:
        inv: dict[str, list[int]] = defaultdict(list)
        for si, s in enumerate(sentences):
            for g in s["grams"]:
                inv[g].append(si)
        pair_hits: dict[tuple[int, int], int] = defaultdict(int)
        for ids in inv.values():
            if len(ids) > 40:  # 高频片段不参与
                continue
            for x in range(len(ids)):
                for y in range(x + 1, len(ids)):
                    a, b = ids[x], ids[y]
                    pair_hits[(a, b)] += 1
        for (a, b), hit in pair_hits.items():
            sa, sb = sentences[a], sentences[b]
            if sa["block_id"] == sb["block_id"] and abs(sa["start"] - sb["start"]) < 20:
                continue
            jac = hit / (len(sa["grams"]) + len(sb["grams"]) - hit)
            if jac < 0.55:
                continue
            # 只标较短的一句（被复用的那句）
            target = sa if len(sa["compact"]) <= len(sb["compact"]) else sb
            other = sb if target is sa else sa
            near_pairs.append(
                {
                    "block_id": target["block_id"],
                    "start": target["start"],
                    "end": target["end"],
                    "text": target["text"],
                    "matched_block_id": other["block_id"],
                    "matched_text": other["text"],
                    "jaccard": round(jac, 3),
                    "lexical_cosine": char_ngram_cosine(target["text"], other["text"]),
                }
            )
            # 标记 compact 覆盖：找到该句在块内的 compact 范围
            base = norm_texts[target["block_id"]]
            c_all = compact_with_map(base)[0]
            pre = len(compact_with_map(base[: target["start"]])[0])
            seg = len(compact_with_map(base[target["start"] : target["end"]])[0])
            fl = near_flags[target["block_id"]]
            for k in range(pre, min(pre + seg, len(fl))):
                fl[k] = 1

    # 指标
    body_all = sum(len(v) for v in raw_compacts.values())
    body_masked = sum(len(v) for v in compacts.values())
    exact_cov = sum(sum(fl) for fl in exact_flags.values())
    union_cov = 0
    near_only_cov = 0
    near_all_cov = 0
    for bid in compacts:
        ef, nf = exact_flags[bid], near_flags[bid]
        for k in range(len(ef)):
            if ef[k] or nf[k]:
                union_cov += 1
            if nf[k]:
                near_all_cov += 1
            if nf[k] and not ef[k]:
                near_only_cov += 1

    def pct(num: int, den: int) -> float:
        return round(num / den * 100, 2) if den else 0.0

    # 按块汇总高亮区间（原文字符坐标）
    highlights: dict[int, list[dict]] = defaultdict(list)
    for r in repeats:
        highlights[r["block_id"]].append({"start": r["start"], "end": r["end"], "kind": "exact"})
    for p in near_pairs:
        highlights[p["block_id"]].append({"start": p["start"], "end": p["end"], "kind": "near"})

    metrics = {
        "scope": "local_self_check",
        "lang": lang,
        "min_match_chars": min_len,
        "body_chars": body_all,
        "body_chars_after_citation_removal": body_masked,
        "raw_copy_ratio_pct": pct(exact_cov, body_all),  # 本地口径：总文字复制比（引用标记计入分母）
        "citation_adjusted_ratio_pct": pct(exact_cov, body_masked),  # 本地口径：去除引用后复制比
        "near_dup_ratio_pct": pct(near_all_cov, body_all),
        "estimated_copy_ratio_pct": pct(union_cov, body_all),
        "exact_repeat_count": len(repeats),
        "near_dup_pair_count": len(near_pairs),
        "repeated_chars": exact_cov,
        "near_dup_chars": near_all_cov,
        "near_dup_only_chars": near_only_cov,
    }

    return {
        "metrics": metrics,
        "repeats": sorted(repeats, key=lambda r: -r["char_len"]),
        "near_duplicates": near_pairs,
        "highlights": {str(k): sorted(v, key=lambda x: x["start"]) for k, v in highlights.items()},
        "normalized_texts": {str(k): v for k, v in norm_texts.items()},
        "notes": [
            "本地查重只检测本文件内部的重复与洗稿，不含知网/维普/万方私有比对库。",
            "跨文献比对结果见公开源比对（OpenAlex/Crossref/arXiv/Europe PMC），覆盖率有限。",
        ],
    }
