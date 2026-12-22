"""多格式论文文本抽取：docx / pdf / txt / md / html，输出结构化块。

设计目标：
- 不静默失败：不支持的格式、扫描件、加密文件都给出明确 warning 或 error。
- 尽量保留结构：标题 / 段落 / 表格 / 列表，供后续引用剥离与报告定位使用。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

SUPPORTED = {".txt", ".md", ".markdown", ".docx", ".pdf", ".html", ".htm"}
CONVERTIBLE = {".doc", ".wps", ".rtf", ".odt"}  # 需要本机 LibreOffice


def _clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _block(btype: str, text: str, **extra) -> dict:
    b = {"type": btype, "text": _clean(text)}
    b.update(extra)
    return b


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _md_to_blocks(text: str) -> list[dict]:
    blocks: list[dict] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r"^#{1,6}\s+", s):
            level = len(s) - len(s.lstrip("#"))
            blocks.append(_block("heading", re.sub(r"^#{1,6}\s+", "", s), level=level))
            continue
        # 去掉常见 markdown 行内标记
        s2 = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
        s2 = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s2)
        s2 = re.sub(r"(\*\*|__|`)", "", s2)
        s2 = re.sub(r"^[-*+]\s+", "", s2)
        s2 = re.sub(r"^\d+[.)]\s+", "", s2)
        if s2.strip():
            blocks.append(_block("paragraph", s2))
    return blocks


class _HtmlBlocks(HTMLParser):
    BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "th", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[dict] = []
        self._buf: list[str] = []
        self._tag: str | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag in self.BLOCK_TAGS:
            self._flush()
            self._tag = tag

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip == 0:
            self._buf.append(data)

    def _flush(self):
        text = "".join(self._buf).strip()
        self._buf = []
        if not text:
            self._tag = None
            return
        tag = self._tag or "p"
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.blocks.append(_block("heading", text, level=int(tag[1])))
        elif tag in ("td", "th"):
            self.blocks.append(_block("table_cell", text))
        elif tag == "li":
            self.blocks.append(_block("list", text))
        else:
            self.blocks.append(_block("paragraph", text))
        self._tag = None


def _html_to_blocks(text: str) -> list[dict]:
    p = _HtmlBlocks()
    p.feed(text)
    p._flush()
    return p.blocks


def extract_docx(path: Path, warnings: list[str]) -> list[dict]:
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(str(path))
    blocks: list[dict] = []
    body = doc.element.body

    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            # 段落文本
            texts = [t.text or "" for t in child.iter(qn("w:t"))]
            text = "".join(texts)
            if not text.strip():
                continue
            # 段落样式
            style = ""
            pPr = child.find(qn("w:pPr"))
            if pPr is not None:
                pStyle = pPr.find(qn("w:pStyle"))
                if pStyle is not None:
                    style = pStyle.get(qn("w:val")) or ""
            is_heading = bool(re.match(r"(?i)^(heading|标题|title)\s*\d*", style)) or style.lower() in ("title",)
            level = 0
            m = re.search(r"(\d+)", style)
            if is_heading and m:
                level = min(int(m.group(1)), 6)
            btype = "heading" if is_heading else "paragraph"
            blocks.append(_block(btype, text, style=style, level=level))
        elif tag == "tbl":
            rows = []
            for tr in child.iter(qn("w:tr")):
                cells = []
                for tc in tr.iter(qn("w:tc")):
                    ctext = "".join(t.text or "" for t in tc.iter(qn("w:t"))).strip()
                    cells.append(_clean(ctext))
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append(_block("table", "\n".join(rows)))
    # 脚注提示（python-docx 不暴露脚注正文）
    try:
        if (path.parent / "word" / "footnotes.xml").exists():
            warnings.append("docx 含脚注，当前版本未抽取脚注正文（仅正文与表格）。")
    except Exception:
        pass
    return blocks


def extract_pdf(path: Path, warnings: list[str]) -> list[dict]:
    try:
        import pymupdf  # type: ignore
    except Exception:
        import fitz as pymupdf  # type: ignore

    blocks: list[dict] = []
    doc = pymupdf.open(str(path))
    try:
        if getattr(doc, "needs_pass", False):
            raise RuntimeError("PDF 已加密，无法抽取文本。请先解密后再查。")
        total_chars = 0
        sizes: list[float] = []
        raw: list[tuple[str, float]] = []
        for page in doc:
            d = page.get_text("dict")
            for blk in d.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                lines = []
                for line in blk.get("lines", []):
                    spans = line.get("spans", [])
                    if not spans:
                        continue
                    text = "".join(s.get("text", "") for s in spans)
                    sz = max((s.get("size", 0) for s in spans), default=0)
                    sizes.append(sz)
                    lines.append((text, sz))
                if lines:
                    text = _clean("".join(t for t, _ in lines))
                    if text:
                        sz = max(s for _, s in lines)
                        raw.append((text, sz))
                        total_chars += len(text)
        if total_chars < 60:
            warnings.append("PDF 可抽取文字不足 60 字，可能是扫描件或图片型 PDF，当前版本未做 OCR。")
        if sizes:
            sizes_sorted = sorted(sizes)
            median = sizes_sorted[len(sizes_sorted) // 2]
            body_size = median
            # 正文字号：取出现次数最多的字号
            from collections import Counter

            body_size = Counter(round(s, 1) for s in sizes).most_common(1)[0][0]
            for text, sz in raw:
                if sz >= body_size * 1.18 and len(text) < 60:
                    blocks.append(_block("heading", text, level=1))
                else:
                    blocks.append(_block("paragraph", text))
        else:
            for text, _ in raw:
                blocks.append(_block("paragraph", text))
    finally:
        doc.close()
    return blocks


def _convert_with_libreoffice(path: Path, warnings: list[str]) -> Path:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError(
            f"格式 {path.suffix} 需要 LibreOffice 转换，但本机未找到 soffice。"
            "请安装 LibreOffice 或先把文件另存为 .docx。"
        )
    tmpdir = Path(tempfile.mkdtemp(prefix="paper_audit_"))
    try:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "docx", "--outdir", str(tmpdir), str(path)],
            check=True,
            capture_output=True,
            timeout=120,
        )
    except Exception as e:
        raise RuntimeError(f"LibreOffice 转换失败：{e}") from e
    out = tmpdir / (path.stem + ".docx")
    if not out.exists():
        raise RuntimeError("LibreOffice 转换未生成 docx 文件。")
    warnings.append(f"{path.suffix} 已通过 LibreOffice 转为 docx 后抽取。")
    return out


def extract(path: str | os.PathLike) -> dict:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"文件不存在：{p}")
    suffix = p.suffix.lower()
    warnings: list[str] = []

    if suffix in CONVERTIBLE:
        converted = _convert_with_libreoffice(p, warnings)
        try:
            blocks = extract_docx(converted, warnings)
            fmt = suffix.lstrip(".") + "->docx"
        finally:
            shutil.rmtree(converted.parent, ignore_errors=True)
    elif suffix == ".docx":
        blocks = extract_docx(p, warnings)
        fmt = "docx"
    elif suffix == ".pdf":
        blocks = extract_pdf(p, warnings)
        fmt = "pdf"
    elif suffix in (".txt",):
        blocks = [_block("paragraph", ln) for ln in _read_text_file(p).splitlines() if ln.strip()]
        fmt = "txt"
    elif suffix in (".md", ".markdown"):
        blocks = _md_to_blocks(_read_text_file(p))
        fmt = "md"
    elif suffix in (".html", ".htm"):
        blocks = _html_to_blocks(_read_text_file(p))
        fmt = "html"
    else:
        raise RuntimeError(
            f"不支持的格式：{suffix or '(无扩展名)'}。当前支持：{', '.join(sorted(SUPPORTED))}；"
            f"可经 LibreOffice 转换：{', '.join(sorted(CONVERTIBLE))}。"
        )

    # 统一编号与空块过滤
    clean_blocks = []
    for i, b in enumerate(blocks):
        if not b.get("text", "").strip():
            continue
        b = dict(b)
        b["id"] = len(clean_blocks)
        clean_blocks.append(b)

    text_all = "\n".join(b["text"] for b in clean_blocks)
    if not clean_blocks:
        warnings.append("未抽取到任何文本块。")

    return {
        "file": str(p),
        "name": p.name,
        "format": fmt,
        "warnings": warnings,
        "blocks": clean_blocks,
        "meta": {
            "block_count": len(clean_blocks),
            "char_count": len(re.sub(r"\s+", "", text_all)),
        },
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="抽取论文文本为结构化 JSON")
    ap.add_argument("file")
    ap.add_argument("-o", "--out", default=None, help="输出 JSON 路径，缺省打印到 stdout")
    args = ap.parse_args(argv)
    try:
        data = extract(args.file)
    except Exception as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    out = json.dumps(data, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(out, encoding="utf-8")
        print(f"已写出 {args.out}（{len(data['blocks'])} 块）")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
