"""生成 HTML 自查报告（自包含 CSS，无外部资源）与导出 docx。"""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path

from normalize import normalize_display

CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f5f6f8;color:#1f2328;font:15px/1.65 -apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:28px 18px 60px}
h1{font-size:24px;margin:0 0 6px}
h2{font-size:18px;margin:28px 0 10px;padding-left:10px;border-left:4px solid #2563eb}
.sub{color:#57606a;font-size:13px;margin-bottom:14px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 14px}
.card .k{font-size:12px;color:#57606a}
.card .v{font-size:24px;font-weight:700;margin-top:4px}
.card .v small{font-size:12px;font-weight:400;color:#57606a}
.note{background:#fff8e6;border:1px solid #f0d58c;border-radius:8px;padding:10px 14px;font-size:13px;color:#6b4e00;margin:12px 0}
.warn{background:#fff1f0;border-color:#ffa39e;color:#a8071a}
.panel{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;margin-top:10px}
.panel p{margin:8px 0}
mark.exact{background:#ffd7d7;color:#a8071a;border-bottom:2px solid #cf1322;padding:0 1px;border-radius:2px}
mark.near{background:#fff1b8;color:#7c5a00;border-bottom:2px solid #d4a017;padding:0 1px;border-radius:2px}
.legend{font-size:13px;color:#57606a;margin:6px 0 0}
.chip{display:inline-block;font-size:12px;padding:1px 8px;border-radius:999px;margin:2px 4px 2px 0;border:1px solid #d0d7de;background:#f6f8fa}
.chip.high{background:#ffe7e5;border-color:#ffa39e;color:#a8071a}
.chip.medium{background:#fff7d6;border-color:#f0d58c;color:#7c5a00}
.chip.low{background:#e6f4ea;border-color:#b7e1c1;color:#1e6b3a}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}
th,td{border:1px solid #e5e7eb;padding:7px 9px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#f6f8fa;font-weight:600;color:#424a53}
.small{font-size:12px;color:#57606a}
.footer{margin-top:28px;font-size:12px;color:#8c959f;text-align:center}
code{background:#f6f8fa;padding:1px 5px;border-radius:4px;font-size:12px}
details{margin-top:8px}
summary{cursor:pointer;color:#2563eb;font-size:13px}
@media (prefers-color-scheme: dark){body{background:#0d1117;color:#e6edf3}.card,.panel{background:#161b22;border-color:#30363d}th{background:#21262d;color:#c9d1d9}th,td{border-color:#30363d}.sub,.card .k,.legend,.small{color:#8b949e}}
"""


def _esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def _chip(level: str, label: str | None = None) -> str:
    lv = level if level in ("high", "medium", "low") else "low"
    zh = {"high": "高", "medium": "中", "low": "低"}[lv]
    return f'<span class="chip {lv}">{_esc(label or zh)}</span>'


def highlight(text: str, spans: list[dict]) -> str:
    """按原始偏移合并高亮区间，输出转义后的 HTML。"""
    if not spans:
        return "<br>".join(_esc(p) for p in text.split("\n"))
    clean: list[tuple[int, int, str]] = []
    for sp in sorted(spans, key=lambda x: x["start"]):
        s, e = max(0, sp["start"]), min(len(text), sp["end"])
        if e <= s:
            continue
        kind = sp["kind"]
        if clean and s <= clean[-1][1]:
            ps, pe, pk = clean[-1]
            clean[-1] = (ps, max(pe, e), "exact" if "exact" in (pk, kind) else kind)
        else:
            clean.append((s, e, kind))
    out, cur = [], 0
    for s, e, kind in clean:
        out.append(_esc(text[cur:s]))
        cls = "exact" if kind == "exact" else "near"
        out.append(f'<mark class="{cls}">{_esc(text[s:e])}</mark>')
        cur = e
    out.append(_esc(text[cur:]))
    return "".join(out).replace("\n", "<br>")


def build_html(audit: dict) -> str:
    extract = audit["extract"]
    cite = audit["cite"]
    local = audit["local"]
    ai = audit["ai_trace"]
    sources = audit.get("sources") or {}
    rewrite_info = audit.get("rewrite") or {}
    m = local["metrics"]

    rep = sources.get("repeats", local.get("repeats", []))
    blocks = {b["id"]: b for b in extract["blocks"]}
    norm_texts = local.get("normalized_texts", {})
    highlights = local.get("highlights", {})

    parts: list[str] = []
    parts.append(f"<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>论文自查报告 - {_esc(extract.get('name',''))}</title><style>{CSS}</style></head><body><div class='wrap'>")
    parts.append(f"<h1>论文自查报告</h1><div class='sub'>文件：{_esc(extract.get('name',''))} ｜ 格式：{_esc(extract.get('format',''))} ｜ 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>")

    parts.append("<div class='note'><b>口径声明：</b>本报告是本地自查 + 公开源线索，<b>不是</b>知网/维普/万方/Turnitin 的官方查重或 AIGC 检测结果，数值不可与学校系统直接对比。“AI 痕迹指数”是启发式规则分，不是 AI 概率。</div>")

    if extract.get("warnings"):
        parts.append("<div class='note warn'><b>抽取警告：</b>" + "；".join(_esc(w) for w in extract["warnings"]) + "</div>")

    cards = [
        ("总文字复制比（本地自检）", f"{m['raw_copy_ratio_pct']}%", f"连续≥{m['min_match_chars']}字/字符重复"),
        ("去除引用后复制比（本地自检）", f"{m['citation_adjusted_ratio_pct']}%", f"已剥离引用标记 {cite.get('citation_count',0)} 处"),
        ("近似重复占比", f"{m['near_dup_ratio_pct']}%", f"{m.get('near_dup_pair_count',0)} 对近似句"),
        ("AI 痕迹指数", f"{ai.get('overall_index',0)}", f"{_esc({'high':'高','medium':'中','low':'低'}.get(ai.get('overall_level','low'),'低'))} · 规则启发式"),
        ("标记段落", f"{len(rep)} 处重复", f"{ai.get('flagged_count',0)} 段有 AI 痕迹"),
        ("正文字数（约）", f"{m['body_chars']}", "CJK 按字/英文按词 去除后"),
    ]
    parts.append("<div class='cards'>")
    for k, v, sub in cards:
        parts.append(f"<div class='card'><div class='k'>{_esc(k)}</div><div class='v'>{v}</div><div class='small'>{_esc(sub)}</div></div>")
    parts.append("</div>")

    # 查重
    parts.append("<h2>一、本地查重明细</h2>")
    parts.append("<div class='panel'><div class='legend'><mark class='exact'>红底</mark> 连续重复片段　<mark class='near'>黄底</mark> 句级近似重复</div>")
    if not highlights:
        parts.append("<p>未检测到达到阈值的本地重复片段。</p>")
    else:
        shown = sorted((int(k) for k in highlights.keys()), key=lambda bid: -sum(x["end"] - x["start"] for x in highlights[str(bid)]))[:6]
        for bid in shown:
            # 高亮坐标是在遮罩文本（引用标记 1:1 替换为 ▢）上算的，长度与原文一致，展示原文即可
            txt = normalize_display(blocks.get(bid, {}).get("text", "")) or norm_texts.get(str(bid), "")
            parts.append(f"<p><span class='chip'>段落 #{bid}</span> {highlight(txt, highlights[str(bid)])}</p>")
    parts.append("</div>")

    if rep:
        parts.append("<div class='panel'><b>重复片段清单（按长度排序）</b><table><tr><th>段落</th><th>长度</th><th>出现次数</th><th>片段</th></tr>")
        for r in rep[:20]:
            parts.append(f"<tr><td>#{r['block_id']}</td><td>{r['char_len']}</td><td>{r['occurrences']}</td><td>{_esc(r['text'][:160])}</td></tr>")
        parts.append("</table></div>")

    # 公开源
    parts.append("<h2>二、公开源比对（OpenAlex / Crossref / arXiv / Europe PMC / Semantic Scholar）</h2>")
    if not sources.get("enabled"):
        parts.append("<div class='panel'><p>本次未启用联网比对。需要时用 <code>--sources</code> 运行（需联网）。公开源只覆盖标题/摘要与开放全文线索，覆盖不了知网/维普/万方私有库。</p></div>")
    else:
        ms = sources.get("matches", [])
        parts.append(f"<div class='panel'><p>代表性句子 {sources.get('queries_checked',0)} 句，API 调用 {sources.get('api_calls',0)} 次，命中 {len(ms)} 条（片段重合度≥0.12 才列出）。</p>")
        if ms:
            parts.append("<table><tr><th>位置</th><th>原句</th><th>公开源</th><th>候选文献</th><th>重合度</th></tr>")
            for x in ms[:20]:
                parts.append(
                    f"<tr><td>#{x['query_block_id']}</td><td>{_esc(x['query_sentence'])}</td><td>{_esc(x['source'])} {_chip('high' if x['level']=='high' else ('medium' if x['level']=='medium' else 'low'))}</td>"
                    f"<td><a href='{_esc(x.get('url') or '#')}' target='_blank' rel='noopener'>{_esc(x['title'])}</a> <span class='small'>{_esc(str(x.get('year') or ''))}</span></td><td>{x['containment']:.2f}</td></tr>"
                )
            parts.append("</table>")
        else:
            parts.append("<p>未命中公开源片段（不代表不存在抄袭，公开源覆盖有限）。</p>")
        if sources.get("errors"):
            parts.append("<details><summary>部分接口失败（不影响其他结果）</summary><ul>" + "".join(f"<li>{_esc(e)}</li>" for e in sources["errors"]) + "</ul></details>")
        parts.append("</div>")

    # AI trace
    parts.append("<h2>三、AI 写作痕迹（启发式规则）</h2>")
    flagged = [p for p in ai.get("paragraphs", []) if p["level"] != "low"]
    parts.append(f"<div class='panel'><p>共检查 {ai.get('paragraphs_checked',0)} 段，其中高 {ai.get('high_count',0)} 段、中 {ai.get('medium_count',0)} 段。整体指数 {ai.get('overall_index',0)}（{_chip(ai.get('overall_level','low'))}）。</p>")
    if flagged:
        parts.append("<table><tr><th>段落</th><th>程度/指数</th><th>命中特征</th><th>建议</th></tr>")
        for p in flagged[:15]:
            feats = "；".join(f"{h['feature']}" + (f"（{','.join(t['term'] for t in h['terms'][:3])}）" if h.get('terms') else "") for h in p["hits"])
            parts.append(
                f"<tr><td>#{p['block_id']}<br><span class='small'>{_esc(p['preview'])}…</span></td><td>{_chip(p['level'])} {p['trace_index']}</td>"
                f"<td>{_esc(feats)}</td><td>{_esc(' '.join(p['suggestions']))}</td></tr>"
            )
        parts.append("</table>")
    else:
        parts.append("<p>未发现明显模板化/AI 痕迹段落。</p>")
    parts.append("</div>")

    # 改写对照
    if rewrite_info:
        parts.append("<h2>四、改写校验</h2><div class='panel'>")
        v = rewrite_info.get("validate", {})
        parts.append(f"<p>提交 {len(v.get('results', []))} 段，通过 <b>{v.get('accepted_count',0)}</b> 段，拒绝 <b>{v.get('rejected_count',0)}</b> 段。</p>")
        if v.get("results"):
            parts.append("<table><tr><th>段落</th><th>结果</th><th>说明</th><th>改写后</th></tr>")
            for r in v["results"]:
                why = "；".join(r.get("reasons", []) + r.get("warnings", [])) or "通过"
                new = r.get("rewritten") or _esc(r.get("reasons", [""])[0] if r.get("reasons") else "未通过，保留原文")
                parts.append(f"<tr><td>#{r['block_id']}</td><td>{_chip('low' if r['status']!='rejected' else 'high', r['status'])}</td><td>{_esc(why)}</td><td>{_esc(new)[:400]}</td></tr>")
            parts.append("</table>")
        parts.append("</div>")
        after = rewrite_info.get("after_metrics")
        if after:
            parts.append("<h2>五、改写后复检对比</h2><div class='panel'><table><tr><th>指标</th><th>改写前</th><th>改写后</th></tr>")
            parts.append(f"<tr><td>估计复制比（本地）</td><td>{m['estimated_copy_ratio_pct']}%</td><td>{after['estimated_copy_ratio_pct']}%</td></tr>")
            parts.append(f"<tr><td>AI 痕迹指数（启发式）</td><td>{ai.get('overall_index',0)}</td><td>{after.get('ai_overall_index',0)}</td></tr>")
            parts.append("</table><p class='small'>复检仍为启发式口径，不代表知网 AIGC 或查重系统结果。</p></div>")

    # 方法与限制
    parts.append("<h2>方法与限制</h2><div class='panel'>")
    parts.append("<p><b>抽取：</b>" + _esc(f"{extract.get('format')}，{extract.get('meta',{}).get('block_count',0)} 块，约 {extract.get('meta',{}).get('char_count',0)} 字符") + "。参考文献/目录/致谢/附录不参与本地查重；正文引用标记已遮罩。</p>")
    parts.append(f"<p><b>隐私：</b>文件只在本机处理；启用公开源比对时，只发送抽样句子的文本给公开学术 API，不整篇上传。</p>")
    parts.append("<p><b>限制：</b>① 本地查重只覆盖文件内部重复；② 公开源只有标题/摘要/开放全文线索，中文文献弱；③ 无 OCR 时扫描版 PDF 抽不到字；④ 知网/维普/万方私有库与官方 AIGC 分数无法复现；⑤ 改写必须人工通读确认语义。</p>")
    parts.append("</div>")
    parts.append("<div class='footer'>paper-audit skill · 本地生成 · 仅供参考</div>")
    parts.append("</div></body></html>")
    return "".join(parts)


def export_docx(audit: dict, out_path: Path) -> str | None:
    try:
        from docx import Document
    except Exception:
        return None
    doc = Document()
    doc.add_heading("论文自查报告（本地口径）", level=0)
    doc.add_paragraph(f"文件：{audit['extract'].get('name')}　生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    doc.add_paragraph("口径声明：本地自查 + 公开源线索，不是知网/维普/万方/Turnitin 官方结果。")
    m = audit["local"]["metrics"]
    ai = audit["ai_trace"]
    t = doc.add_table(rows=1, cols=2)
    t.style = "Table Grid"
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "指标", "值"
    for k, v in [
        ("总文字复制比（本地自检）", f"{m['raw_copy_ratio_pct']}%"),
        ("去除引用后复制比（本地自检）", f"{m['citation_adjusted_ratio_pct']}%"),
        ("近似重复占比", f"{m['near_dup_ratio_pct']}%"),
        ("AI 痕迹指数（启发式）", f"{ai.get('overall_index')} ({ai.get('overall_level')})"),
        ("引用标记数", str(audit["cite"].get("citation_count"))),
    ]:
        row = t.add_row().cells
        row[0].text, row[1].text = k, v
    doc.add_heading("本地重复片段", level=1)
    reps = audit["local"].get("repeats", [])
    if reps:
        for r in reps[:20]:
            doc.add_paragraph(f"[段落 #{r['block_id']}] 长度 {r['char_len']} × {r['occurrences']}：{r['text'][:160]}", style="List Bullet")
    else:
        doc.add_paragraph("未检测到。")
    doc.add_heading("AI 痕迹段落", level=1)
    flagged = [p for p in ai.get("paragraphs", []) if p["level"] != "low"]
    if flagged:
        for p in flagged[:15]:
            doc.add_paragraph(f"[段落 #{p['block_id']}] {p['level']} {p['trace_index']}：{'；'.join(h['feature'] for h in p['hits'])}", style="List Bullet")
    else:
        doc.add_paragraph("未发现明显痕迹。")
    doc.save(str(out_path))
    return str(out_path)
