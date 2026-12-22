"""paper-audit 统一入口。

用法：
  python audit.py run --file 论文.docx --out out_dir [--sources] [--docx]
  python audit.py prepare-rewrite --out out_dir [--glossary terms.txt]
  python audit.py validate-rewrite --out out_dir --rewrites rewrites.json
  python audit.py extract --file 论文.pdf -o extract.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ai_trace  # noqa: E402
import cite_mask  # noqa: E402
import extract as extract_mod  # noqa: E402
import match  # noqa: E402
import report  # noqa: E402
import rewrite  # noqa: E402
import sources as sources_mod  # noqa: E402


def _load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _dump_json(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_glossary(path: str | None) -> list[str]:
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        return []
    terms = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        t = line.strip()
        if t and not t.startswith("#"):
            terms.append(t)
    return terms


def core_audit(extract_data: dict, with_sources: bool = False, max_queries: int = 6) -> dict:
    cite = cite_mask.analyze_citations(extract_data)
    local = match.analyze(extract_data, cite)
    ai = ai_trace.analyze(extract_data, cite)
    src = {"enabled": False}
    if with_sources:
        src = sources_mod.compare_with_sources(extract_data, cite, max_queries=max_queries)
    return {
        "extract": extract_data,
        "cite": {k: v for k, v in cite.items() if k != "masked_texts"},
        "local": local,
        "ai_trace": ai,
        "sources": src,
    }


def _print_summary(audit: dict) -> None:
    m = audit["local"]["metrics"]
    ai = audit["ai_trace"]
    cite = audit["cite"]
    print("=" * 56)
    print(f"文件: {audit['extract'].get('name')}  格式: {audit['extract'].get('format')}  块数: {audit['extract'].get('meta',{}).get('block_count')}")
    print(f"正文字数(约): {m['body_chars']}  引用标记: {cite.get('citation_count')}  参考文献条目: {cite.get('reference_entry_count')}")
    print(f"总文字复制比(本地自检): {m['raw_copy_ratio_pct']}%")
    print(f"去除引用后复制比(本地自检): {m['citation_adjusted_ratio_pct']}%")
    print(f"近似重复占比: {m['near_dup_ratio_pct']}%  估计复制比: {m['estimated_copy_ratio_pct']}%")
    print(f"连续重复片段: {m['exact_repeat_count']}  近似句对: {m['near_dup_pair_count']}")
    print(f"AI 痕迹指数(启发式): {ai.get('overall_index')} ({ai.get('overall_level')})  高:{ai.get('high_count')} 中:{ai.get('medium_count')} / 共{ai.get('paragraphs_checked')}段")
    if audit.get("sources", {}).get("enabled"):
        s = audit["sources"]
        print(f"公开源: 查 {s.get('queries_checked')} 句, 命中 {len(s.get('matches', []))} 条, 接口错误 {len(s.get('errors', []))}")
    if audit.get("rewrite"):
        v = audit["rewrite"].get("validate", {})
        print(f"改写: 通过 {v.get('accepted_count')} 段, 拒绝 {v.get('rejected_count')} 段")
    for w in audit["extract"].get("warnings", []):
        print(f"警告: {w}")
    print("提示: 以上均为本地/启发式口径，不是知网、维普、万方或 Turnitin 的官方结果。")
    print("=" * 56)


def cmd_run(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.from_extract:
        extract_data = _load_json(Path(args.from_extract))
    else:
        extract_data = extract_mod.extract(args.file)
        _dump_json(out / "extract.json", extract_data)
    audit = core_audit(extract_data, with_sources=bool(args.sources) and not args.offline, max_queries=args.max_queries)
    _dump_json(out / "audit.json", audit)
    html = report.build_html(audit)
    (out / "report.html").write_text(html, encoding="utf-8")
    if args.docx:
        p = report.export_docx(audit, out / "report.docx")
        if p:
            print(f"已导出 {p}")
    _print_summary(audit)
    print(f"报告: {out / 'report.html'}")
    print(f"数据: {out / 'audit.json'}")
    return 0


def cmd_prepare(args) -> int:
    out = Path(args.out)
    audit = _load_json(out / "audit.json")
    extract_data = _load_json(out / "extract.json")
    glossary = _read_glossary(args.glossary)
    task = rewrite.prepare(audit, extract_data, cite_mask.analyze_citations(extract_data), glossary)
    _dump_json(out / "rewrite_task.json", task)
    prompt = rewrite.render_prompt(task)
    (out / "rewrite_prompt.txt").write_text(prompt, encoding="utf-8")
    print(f"待改写段落: {task['task_count']}，已写出 {out / 'rewrite_task.json'} 与 {out / 'rewrite_prompt.txt'}")
    print("下一步：按 rewrite_prompt.txt 改写，把结果存成 JSON {\"rewrites\":{\"<block_id>\":\"<文本>\"}}，再运行 validate-rewrite。")
    return 0


def cmd_validate(args) -> int:
    out = Path(args.out)
    audit = _load_json(out / "audit.json")
    extract_data = _load_json(out / "extract.json")
    task = _load_json(out / "rewrite_task.json")
    rw = _load_json(Path(args.rewrites))
    rewrites = rw.get("rewrites", rw)
    validated = rewrite.validate(task, rewrites)
    _dump_json(out / "rewrite_validation.json", validated)
    for r in validated["results"]:
        msg = "通过" if r["status"].startswith("accepted") else "拒绝"
        detail = "；".join(r.get("reasons", []) + r.get("warnings", [])) or "ok"
        print(f"  段落 #{r['block_id']}: {msg} — {detail}")

    after_metrics = None
    if validated["accepted_count"] > 0:
        revised = rewrite.apply(extract_data, validated)
        _dump_json(out / "revised_extract.json", revised)
        re_audit = core_audit(revised, with_sources=False)
        after_metrics = {
            "estimated_copy_ratio_pct": re_audit["local"]["metrics"]["estimated_copy_ratio_pct"],
            "raw_copy_ratio_pct": re_audit["local"]["metrics"]["raw_copy_ratio_pct"],
            "near_dup_ratio_pct": re_audit["local"]["metrics"]["near_dup_ratio_pct"],
            "ai_overall_index": re_audit["ai_trace"]["overall_index"],
            "ai_overall_level": re_audit["ai_trace"]["overall_level"],
            "ai_high_count": re_audit["ai_trace"]["high_count"],
            "ai_medium_count": re_audit["ai_trace"]["medium_count"],
        }
        _dump_json(out / "reaudit.json", re_audit)

    audit["rewrite"] = {"validate": validated, "after_metrics": after_metrics}
    _dump_json(out / "audit.json", audit)
    (out / "report.html").write_text(report.build_html(audit), encoding="utf-8")
    print(f"通过 {validated['accepted_count']} / 拒绝 {validated['rejected_count']}；报告已更新: {out / 'report.html'}")
    if after_metrics:
        print(f"复检（本地口径）: 估计复制比 {after_metrics['estimated_copy_ratio_pct']}%，AI 痕迹指数 {after_metrics['ai_overall_index']} ({after_metrics['ai_overall_level']})")
    return 0


def cmd_extract(args) -> int:
    data = extract_mod.extract(args.file)
    if args.out:
        _dump_json(Path(args.out), data)
        print(f"已写出 {args.out}（{len(data['blocks'])} 块）")
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="paper-audit", description="论文自查（查重/引用剥离/公开源/AI痕迹/约束改写）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="执行完整自查")
    p.add_argument("--file", required=False, help="论文文件（docx/pdf/txt/md/html；doc/wps/rtf 需 LibreOffice）")
    p.add_argument("--from-extract", default=None, help="从已抽取的 extract.json 运行（用于改写后复检）")
    p.add_argument("--out", required=True, help="输出目录")
    p.add_argument("--sources", action="store_true", help="启用公开学术源联网比对")
    p.add_argument("--offline", action="store_true", help="强制离线（忽略 --sources）")
    p.add_argument("--max-queries", type=int, default=6, help="公开源最多查几句（默认 6）")
    p.add_argument("--docx", action="store_true", help="额外导出 report.docx")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("prepare-rewrite", help="生成改写任务与提示词")
    p.add_argument("--out", required=True)
    p.add_argument("--glossary", default=None, help="术语表（每行一个），改写时必须保留")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("validate-rewrite", help="校验改写结果并复检")
    p.add_argument("--out", required=True)
    p.add_argument("--rewrites", required=True, help='JSON: {"rewrites": {"<block_id>": "<改写后文本>"}}')
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("extract", help="仅抽取文本")
    p.add_argument("--file", required=True)
    p.add_argument("-o", "--out", default=None)
    p.set_defaults(func=cmd_extract)

    args = ap.parse_args(argv)
    if args.cmd == "run" and not args.file and not args.from_extract:
        ap.error("run 需要 --file 或 --from-extract")
    try:
        return args.func(args)
    except Exception as e:
        print(f"错误：{type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
