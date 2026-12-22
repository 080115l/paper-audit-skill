# 论文体检（Paper Audit）

> 中文名：论文体检　英文名：Paper Audit　技能标识：`paper-audit`

论文自查 + 去 AI 味技能：多格式抽取、引用剥离、本地查重、公开学术源比对、AI 痕迹检查、带硬约束的改写校验与复检。

> 定位：提交前自查。**不是**知网/维普/万方/Turnitin 的替代品，不保证通过任何检测系统。

## 品牌物料

| 文件 | 规格 | 用途 |
|---|---|---|
| `assets/cover.png` | 1200×630 | 主封面 |
| `assets/covers/cover-16x9.png` | 1280×720 | 横版封面（与主封面同构图） |
| `assets/covers/cover-4x3.png` | 1200×900 | 4:3 封面，副标题与声明分两行 |
| `assets/covers/cover-1x1.png` | 1024×1024 | 方形封面，插画缩至 0.8 贴右 |
| `assets/covers/cover-3x4.png` | 1080×1440 | 竖版封面，插画在上、文字在下 |
| `assets/icon.png` | 1024×1024（透明圆角） | 应用图标 |
| `assets/icon-512.png` | 512×512 | 小尺寸图标 |

所有封面按目标比例重新排版文字（不是硬裁原图），由 `assets/make_brand.py` 从 `assets/raw/` 原图重建背景、贴插画、叠字导出，可重复运行。

## 安装

```bash
pip install -r requirements.txt
```

`.doc` / `.wps` / `.rtf` 需要本机有 LibreOffice（`soffice`）。扫描版 PDF 当前不 OCR（会警告）。

## 用法

```bash
# 1. 体检（离线）
python scripts/audit.py run --file 论文.docx --out out_dir --offline

# 1b. 体检（联网比对公开学术源，只发送抽样句子）
python scripts/audit.py run --file 论文.docx --out out_dir --sources

# 2. 生成改写任务
python scripts/audit.py prepare-rewrite --out out_dir --glossary terms.txt

# 3. 按 out_dir/rewrite_prompt.txt 改写，结果存为 rewrites.json
#    {"rewrites": {"3": "改写后文本", "4": "..."}}

# 4. 校验 + 回填 + 复检 + 更新报告
python scripts/audit.py validate-rewrite --out out_dir --rewrites rewrites.json
```

打开 `out_dir/report.html` 看报告；`audit.json` 是全量数据。

## 目录

```
paper-audit/
  SKILL.md                 # 技能说明（Agent 读取）
  scripts/
    audit.py               # 统一入口
    extract.py             # docx/pdf/txt/md/html 抽取（doc/wps/rtf 经 LibreOffice）
    normalize.py           # 归一化、分句、分词、相似度
    cite_mask.py           # 参考文献/目录/致谢/附录 + 正文引用遮罩
    match.py               # 连续 13 字重复、句级近似重复、指标
    sources.py             # OpenAlex/Crossref/arXiv/Europe PMC/Semantic Scholar
    ai_trace.py            # AI 写作痕迹规则库（中英）
    rewrite.py             # 改写任务/校验/回填
    report.py              # HTML/JSON/docx 报告
  references/              # 算法口径、AI 特征与改写规则、数据源、边界
  tests/                   # 样例生成 + 端到端回归测试
  demo/                    # 完整演示输出（含改写前后对比）
```

## 测试

```bash
python tests/test_pipeline.py
```

覆盖：txt/docx/pdf 抽取、引用与参考文献识别、重复与近似重复、AI 痕迹、改写通过/拒绝、复检下降、异常输入。

## 演示

`demo/report.html`：用 `tests/sample/sample.docx` 跑完体检→改写→复检的完整报告（估计复制比 12.05% → 5.43%，AI 痕迹指数 25.5 → 0.0，本地启发式口径）。

## 边界

- 不能查知网/维普/万方私有库，不能给官方 AIGC 分数。
- 公开源只有标题/摘要与开放全文线索，中文文献覆盖弱。
- 改写必须人工通读确认语义；拒绝“代写整篇/伪造数据/绕过检测”。
