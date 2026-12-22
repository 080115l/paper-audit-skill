"""端到端回归测试：python tests/test_pipeline.py"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SCRIPTS))

import make_sample  # noqa: E402


def run_cli(*args: str) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPTS / "audit.py"), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main() -> int:
    make_sample.make_txt()
    make_sample.make_docx()
    make_sample.make_pdf()
    tmp = Path(tempfile.mkdtemp(prefix="paper_audit_test_"))
    passed = 0

    def check(cond: bool, msg: str):
        nonlocal passed
        if not cond:
            raise AssertionError(msg)
        passed += 1
        print(f"  [PASS] {msg}")

    try:
        print("1) 三种格式抽取 + 完整自查（离线）")
        audits = {}
        for ext in ("txt", "docx", "pdf"):
            out = tmp / f"out_{ext}"
            r = run_cli("run", "--file", str(HERE / "sample" / f"sample.{ext}"), "--out", str(out), "--offline")
            check(r.returncode == 0, f"{ext} 运行成功: {r.stderr[:120]}")
            a = json.loads((out / "audit.json").read_text(encoding="utf-8"))
            audits[ext] = a
            check(a["extract"]["meta"]["block_count"] >= 8, f"{ext} 抽取到 >=8 个块")
            check(a["cite"]["citation_count"] == 2, f"{ext} 识别 2 处正文引用（实际 {a['cite']['citation_count']}）")
            check(a["cite"]["reference_entry_count"] == 2, f"{ext} 识别 2 条参考文献")
            check(a["local"]["metrics"]["exact_repeat_count"] >= 2, f"{ext} 检出连续重复片段")
            check(a["local"]["metrics"]["near_dup_pair_count"] >= 1, f"{ext} 检出近似句对")
            check(0 < a["local"]["metrics"]["raw_copy_ratio_pct"] < 40, f"{ext} 复制比在合理范围")
            check(a["ai_trace"]["high_count"] >= 1, f"{ext} 至少 1 段高痕迹")
            check((out / "report.html").exists() and (out / "report.html").stat().st_size > 3000, f"{ext} 生成 HTML 报告")

        a = audits["docx"]
        # 参考文献不参与正文块
        ref_ids = set(a["cite"]["excluded_block_ids"])
        body_ids = set(a["cite"]["body_block_ids"])
        check(ref_ids and not (ref_ids & body_ids), "参考文献块被排除出正文")
        # 引用标记 [1] 与 （张三，2020） 都被遮罩
        cites = [c["text"] for c in a["cite"]["citations"]]
        check("[1]" in cites and any("张三" in c for c in cites), f"引用标记识别正确: {cites}")

        print("2) 改写流程：校验 + 拒绝坏改写 + 复检")
        out = tmp / "out_docx"
        r = run_cli("prepare-rewrite", "--out", str(out))
        check(r.returncode == 0, "prepare-rewrite 成功")
        task = json.loads((out / "rewrite_task.json").read_text(encoding="utf-8"))
        check(task["task_count"] >= 3, f"生成 {task['task_count']} 个改写任务")
        # 任务原文必须保留引用标记（不能是遮罩符）
        t2 = [t for t in task["tasks"] if t["block_id"] == 2][0]
        check("[1]" in t2["original"], "任务原文保留引用标记 [1]")
        t4 = [t for t in task["tasks"] if t["block_id"] == 4][0]
        check("（张三，2020）" in t4["original"], "任务原文保留作者-年份引用（docx 块号 4）")

        # 坏改写：丢引用、改数字
        bad = {"rewrites": {"3": "首先，本文对现有的图像识别方法进行了系统梳理。其次，分析了卷积神经网络的基本结构与训练流程。最后，通过实验验证了所提方法的有效性。综上所述，本文研究具有重要意义，能够为相关研究提供有力支撑。",
                            "4": "在方法梳理部分，本文回顾了现有图像识别方法，并分析了卷积神经网络的基本结构与训练流程。实验采用公开数据集，按 7:2:1 划分训练集、验证集与测试集。所提方法在测试集上的准确率为 95%，比基线模型高 2.1 个百分点。"}}
        badp = out / "bad.json"
        badp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        r = run_cli("validate-rewrite", "--out", str(out), "--rewrites", str(badp))
        v = json.loads((out / "rewrite_validation.json").read_text(encoding="utf-8"))
        res = {x["block_id"]: x for x in v["results"]}
        check(res[3]["status"] == "rejected", "与原文相同的改写被拒绝")
        check(res[4]["status"] == "rejected" and any("引用" in x or "数字" in x for x in res[4]["reasons"]), f"丢引用/改数字被拒绝: {res[4]['reasons']}")

        # 好改写
        good = {"rewrites": {
            "3": "现有图像识别方法有哪些进展，本文先做了梳理；卷积神经网络的基本结构与训练流程也在分析之列。为检验所提方法是否有效，我们进一步开展了实验。相关结论可为后续研究提供参考。",
            "4": "在方法梳理部分，本文回顾了现有图像识别方法，并分析了卷积神经网络的基本结构与训练流程。实验采用公开数据集，训练集、验证集与测试集按 7:2:1 划分（张三，2020）。所提方法在测试集上的准确率为 93.5%，比基线模型高 2.1 个百分点。",
            "2": "深度学习在图像识别中的应用已经相当普遍。数据规模上去之后，卷积神经网络在特征提取上的优势变得明显；网络越深，抽出的特征越抽象[1]。接下来的现实问题是：精度要保住，计算开销还得降。",
            "7": "We survey existing image recognition methods, then examine how convolutional neural networks are structured. Experiments show the proposed method works. Data augmentation matters a lot here: it shapes how well the model generalizes, and the resulting pipeline can serve as a starting point for later work.",
        }}
        goodp = out / "good.json"
        goodp.write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8")
        r = run_cli("validate-rewrite", "--out", str(out), "--rewrites", str(goodp))
        check(r.returncode == 0, "validate-rewrite 成功")
        v2 = json.loads((out / "rewrite_validation.json").read_text(encoding="utf-8"))
        check(v2["accepted_count"] == 4 and v2["rejected_count"] == 0, f"好改写 4/4 通过: {v2['accepted_count']}")
        a2 = json.loads((out / "audit.json").read_text(encoding="utf-8"))
        before = a["local"]["metrics"]["estimated_copy_ratio_pct"]
        after = a2["rewrite"]["after_metrics"]["estimated_copy_ratio_pct"]
        check(after < before, f"改写后复制比下降 {before}% -> {after}%")
        check(a2["rewrite"]["after_metrics"]["ai_overall_index"] < a["ai_trace"]["overall_index"], "改写后 AI 痕迹指数下降")
        check((out / "report.html").exists(), "报告已更新")

        print("3) 异常输入")
        r = run_cli("run", "--file", str(tmp / "nope.docx"), "--out", str(tmp / "x"), "--offline")
        check(r.returncode != 0, "不存在的文件报错退出")
        badfmt = tmp / "a.xyz"
        badfmt.write_text("hello", encoding="utf-8")
        r = run_cli("run", "--file", str(badfmt), "--out", str(tmp / "y"), "--offline")
        check(r.returncode != 0 and "不支持的格式" in r.stderr, "不支持的格式明确报错")

        print(f"\n全部通过：{passed} 项断言")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
