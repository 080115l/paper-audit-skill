"""生成测试样例：txt / docx / pdf（含标题、引用、参考文献、重复段、AI 腔段落）。"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "sample"
SAMPLE.mkdir(parents=True, exist_ok=True)

TITLE = "基于深度学习的图像识别方法研究"

P1 = (
    "近年来，深度学习技术在图像识别领域得到了广泛应用。随着数据规模的不断扩大，"
    "卷积神经网络在特征提取方面展现出显著优势。研究表明，更深层的网络结构能够提取更抽象的特征[1]。"
    "因此，如何在保证精度的同时降低计算成本，成为该领域的重要问题。"
)

P2 = (
    "首先，本文对现有的图像识别方法进行了系统梳理。其次，分析了卷积神经网络的基本结构与训练流程。"
    "最后，通过实验验证了所提方法的有效性。综上所述，本文研究具有重要意义，能够为相关研究提供有力支撑。"
)

# 与 P2 前半句完全重复，用于触发连续 13 字重复
P3 = (
    "需要说明的是，首先，本文对现有的图像识别方法进行了系统梳理。其次，分析了卷积神经网络的基本结构与训练流程。"
    "在实验部分，我们采用了公开数据集，并按照 7:2:1 的比例划分训练集、验证集与测试集（张三，2020）。"
    "实验结果表明，所提方法在测试集上取得了 93.5% 的准确率，较基线模型提升了 2.1 个百分点。"
)

P4 = (
    "First, we review existing image recognition methods. Second, we analyze the structure of convolutional neural networks. "
    "Finally, experiments demonstrate the effectiveness of the proposed method. It is worth noting that the results underscore "
    "the pivotal role of data augmentation, and this study provides a robust and seamless framework for future research."
)

P5 = (
    "综上所述，本文围绕图像识别任务展开研究，验证了数据增强与网络深度对识别性能的影响。"
    "值得注意的是，本文方法在低分辨率图像上仍存在一定局限，后续可结合注意力机制进一步改进。"
)

REFS = [
    "[1] 张三, 李四. 卷积神经网络研究综述[J]. 计算机学报, 2020, 43(5): 1-15.",
    "[2] Smith J, Doe A. Deep learning for image recognition[J]. Pattern Recognition, 2021, 110: 107-120.",
]

PARAS = [P1, P2, P3, P4, P5]


def make_txt() -> Path:
    lines = [TITLE, "", "摘要：本文研究图像识别方法。", ""] + [p for para in PARAS for p in (para, "")] + ["参考文献"] + REFS
    p = SAMPLE / "sample.txt"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def make_docx() -> Path:
    from docx import Document

    doc = Document()
    doc.add_heading(TITLE, level=1)
    doc.add_heading("1 引言", level=2)
    for para in PARAS[:3]:
        doc.add_paragraph(para)
    # 表格
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "模型", "准确率"
    t.cell(1, 0).text, t.cell(1, 1).text = "ResNet-50", "93.5%"
    doc.add_heading("2 Related Work", level=2)
    doc.add_paragraph(P4)
    doc.add_paragraph(P5)
    doc.add_heading("参考文献", level=1)
    for r in REFS:
        doc.add_paragraph(r)
    p = SAMPLE / "sample.docx"
    doc.save(str(p))
    return p


def make_pdf() -> Path:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 60
    lines: list[tuple[str, float]] = [(TITLE, 16.0), ("摘要：本文研究图像识别方法。", 10.5)]
    for para in PARAS:
        lines.append((para, 10.5))
    lines.append(("参考文献", 12.0))
    lines += [(r, 10.5) for r in REFS]
    for text, size in lines:
        rect = pymupdf.Rect(50, y, 545, 842 - 50)
        rc = page.insert_textbox(rect, text, fontname="china-s", fontsize=size, lineheight=1.35)
        # 计算实际占用高度：剩余空间
        used = rect.height - rc
        y += used + 6
        if y > 760:
            page = doc.new_page(width=595, height=842)
            y = 60
    p = SAMPLE / "sample.pdf"
    doc.save(str(p))
    doc.close()
    return p


if __name__ == "__main__":
    print(make_txt())
    print(make_docx())
    print(make_pdf())
