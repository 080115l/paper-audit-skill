"""公开学术源比对：OpenAlex / Crossref / arXiv / Europe PMC / Semantic Scholar。

定位：只比对公开可获取的标题、摘要与开放全文线索，不能替代知网/维普/万方。
所有网络失败都被记录到 errors，不中断主流程。
"""
from __future__ import annotations

import html
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET

from normalize import compact_with_map, containment, detect_lang, normalize_display, split_sentences, word_containment

UA = {"User-Agent": "paper-audit-skill/1.0 (self-check research tool; contact: local)"}
MAILTO = "paper-audit@example.com"


def _requests():
    try:
        import requests  # type: ignore

        return requests
    except Exception:
        return None


def _get(url: str, params: dict | None = None, timeout: float = 12.0, as_json: bool = True):
    requests = _requests()
    if requests is None:
        raise RuntimeError("未安装 requests，无法联网比对。pip install requests 或使用 --offline。")
    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    if as_json:
        return r.json()
    return r.text


def _reconstruct_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    pos: list[tuple[int, str]] = []
    for word, idxs in inv.items():
        for i in idxs:
            pos.append((i, word))
    pos.sort()
    return " ".join(w for _, w in pos)


def _strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return normalize_display(html.unescape(s))


def search_openalex(query: str, n: int = 3) -> list[dict]:
    data = _get(
        "https://api.openalex.org/works",
        {"search": query, "per-page": n, "mailto": MAILTO, "select": "id,doi,title,publication_year,abstract_inverted_index"},
    )
    out = []
    for w in data.get("results", [])[:n]:
        out.append(
            {
                "source": "OpenAlex",
                "title": w.get("title") or "",
                "year": w.get("publication_year"),
                "url": w.get("doi") or w.get("id"),
                "abstract": _reconstruct_abstract(w.get("abstract_inverted_index")),
            }
        )
    return out


def search_crossref(query: str, n: int = 3) -> list[dict]:
    data = _get(
        "https://api.crossref.org/works",
        {"query.bibliographic": query, "rows": n, "select": "DOI,title,abstract,issued,URL"},
    )
    out = []
    for w in data.get("message", {}).get("items", [])[:n]:
        title = " ".join(w.get("title") or [])
        year = None
        issued = (w.get("issued") or {}).get("date-parts") or []
        if issued and issued[0]:
            year = issued[0][0]
        out.append(
            {
                "source": "Crossref",
                "title": title,
                "year": year,
                "url": w.get("URL") or (("https://doi.org/" + w["DOI"]) if w.get("DOI") else ""),
                "abstract": _strip_tags(w.get("abstract") or ""),
            }
        )
    return out


def search_arxiv(query: str, n: int = 3) -> list[dict]:
    q = re.sub(r"[^\w\s\u4e00-\u9fff-]", " ", query)
    q = " ".join(q.split()[:24])
    xml = _get(
        "http://export.arxiv.org/api/query",
        {"search_query": f'all:"{q}"', "start": 0, "max_results": n},
        as_json=False,
    )
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(xml)
    out = []
    for e in root.findall("a:entry", ns)[:n]:
        out.append(
            {
                "source": "arXiv",
                "title": " ".join((e.findtext("a:title", default="", namespaces=ns) or "").split()),
                "year": (e.findtext("a:published", default="", namespaces=ns) or "")[:4] or None,
                "url": e.findtext("a:id", default="", namespaces=ns),
                "abstract": " ".join((e.findtext("a:summary", default="", namespaces=ns) or "").split()),
            }
        )
    return out


def search_europepmc(query: str, n: int = 3) -> list[dict]:
    data = _get(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {"query": query, "format": "json", "pageSize": n, "resultType": "core"},
    )
    out = []
    for w in data.get("resultList", {}).get("result", [])[:n]:
        doi = w.get("doi")
        out.append(
            {
                "source": "Europe PMC",
                "title": _strip_tags(w.get("title") or ""),
                "year": w.get("pubYear"),
                "url": ("https://doi.org/" + doi) if doi else (w.get("fullTextUrlList", {}).get("fullTextUrl", [{}])[0].get("url") if w.get("fullTextUrlList") else ""),
                "abstract": _strip_tags(w.get("abstractText") or ""),
            }
        )
    return out


def search_semantic_scholar(query: str, n: int = 3) -> list[dict]:
    data = _get(
        "https://api.semanticscholar.org/graph/v1/paper/search",
        {"query": query, "limit": n, "fields": "title,abstract,year,url,externalIds"},
        timeout=10.0,
    )
    out = []
    for w in data.get("data", [])[:n]:
        out.append(
            {
                "source": "Semantic Scholar",
                "title": w.get("title") or "",
                "year": w.get("year"),
                "url": w.get("url") or "",
                "abstract": w.get("abstract") or "",
            }
        )
    return out


SOURCES = [
    ("OpenAlex", search_openalex),
    ("Crossref", search_crossref),
    ("arXiv", search_arxiv),
    ("Europe PMC", search_europepmc),
    ("Semantic Scholar", search_semantic_scholar),
]


def pick_query_sentences(extract_data: dict, cite_info: dict, max_queries: int = 6) -> list[dict]:
    blocks = extract_data["blocks"]
    body_ids = set(cite_info["body_block_ids"])
    masked = cite_info["masked_texts"]
    cands: list[dict] = []
    for b in blocks:
        if b["id"] not in body_ids or b.get("type") in ("heading", "table"):
            continue
        text = normalize_display(masked.get(str(b["id"]), b["text"]))
        for s, e, sent in split_sentences(text):
            cs = compact_with_map(sent)[0]
            # 选信息量足够的句子：中文 24-120 字，英文 60-300 字符
            if 24 <= len(cs) <= 140:
                # 排除纯列举/表格行
                if sent.count("|") >= 2:
                    continue
                cands.append({"block_id": b["id"], "sentence": sent, "len": len(cs)})
    if not cands:
        return []
    # 均匀抽样 + 优先较长句
    cands.sort(key=lambda x: -x["len"])
    pool = cands[: max(max_queries * 4, max_queries)]
    step = max(1, len(pool) // max_queries)
    picked = [pool[i] for i in range(0, len(pool), step)][:max_queries]
    return picked


def compare_with_sources(extract_data: dict, cite_info: dict, max_queries: int = 6, sleep_s: float = 0.25) -> dict:
    """对抽取出的代表性句子查询公开源并计算片段命中度。"""
    queries = pick_query_sentences(extract_data, cite_info, max_queries=max_queries)
    errors: list[str] = []
    matches: list[dict] = []
    calls = 0
    for q in queries:
        lang = detect_lang(q["sentence"])
        for name, fn in SOURCES:
            if name == "arXiv" and lang == "zh":
                continue  # arXiv 以英文为主，中文查询无意义
            try:
                results = fn(q["sentence"], 3)
                calls += 1
            except Exception as e:  # 网络/限流/解析失败都不致命
                errors.append(f"{name}: {type(e).__name__}: {str(e)[:120]}")
                continue
            finally:
                time.sleep(sleep_s)
            for r in results:
                target = (r.get("title") or "") + " " + (r.get("abstract") or "")
                if not target.strip():
                    continue
                if lang == "en":
                    hit = word_containment(q["sentence"], target, n=4)
                    title_hit = word_containment(q["sentence"], r.get("title") or "", n=3)
                    hi, mid, lo = 0.35, 0.20, 0.08
                else:
                    hit = containment(q["sentence"], target, n=3)
                    title_hit = containment(q["sentence"], r.get("title") or "", n=3)
                    hi, mid, lo = 0.45, 0.25, 0.12
                score = max(hit, title_hit)
                if score >= lo:
                    level = "high" if score >= hi else ("medium" if score >= mid else "low")
                    matches.append(
                        {
                            "query_block_id": q["block_id"],
                            "query_sentence": q["sentence"],
                            "source": r["source"],
                            "title": r.get("title") or "",
                            "year": r.get("year"),
                            "url": r.get("url") or "",
                            "containment": score,
                            "title_containment": title_hit,
                            "level": level,
                        }
                    )
    # 去重（同来源同标题保留最高分）
    dedup: dict[tuple[str, str], dict] = {}
    for m in matches:
        key = (m["source"], m["title"].lower())
        if key not in dedup or m["containment"] > dedup[key]["containment"]:
            dedup[key] = m
    matches = sorted(dedup.values(), key=lambda m: -m["containment"])
    return {
        "enabled": True,
        "queries_checked": len(queries),
        "api_calls": calls,
        "matches": matches,
        "errors": errors[:12],
        "note": "公开源仅覆盖标题/摘要与开放全文线索，中文文献覆盖弱，不能替代知网/维普/万方。",
    }
