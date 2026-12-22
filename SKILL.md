---
name: paper-audit
slug: paper-audit
version: 1.0.0
displayName: "论文体检"
summary: "论文提交前自查：多格式抽取、引用剥离、本地查重、公开学术源比对、AI 痕迹检查、带约束的去 AI 味改写与复检，输出 HTML 报告。"
description: 论文体检（Paper Audit）：论文自查与去 AI 味改写——多格式抽取（docx/pdf/txt/md/html）、剥离引用与参考文献、本地连续重复+近似重复检测、公开学术源比对、AI 写作痕迹检查、带硬约束的改写校验与复检，输出 HTML/JSON 报告。当用户说"论文查重""查重率太高""降重""去AI味""AI痕迹""AIGC检测""论文自查""论文体检""帮我看下这篇论文重复率"时使用。不替代知网/维普/万方/Turnitin。
triggers:
  - 论文查重
  - 查重率太高
  - 降重
  - 去AI味
  - AI痕迹
  - AIGC检测
  - 论文自查
  - 论文体检
---

# 论文体检（Paper Audit / paper-audit）：论文自查 + 去 AI 味

一个本地优先的论文体检技能。**定位是提交前自查**，不是知网/维普/万方/Turnitin 的替代品，也不能保证通过任何 AIGC 检测。

- 中文名：论文体检　英文名：Paper Audit　标识：`paper-audit`
- 品牌物料：`assets/cover.png`（1200×630 主封面）、`assets/covers/`（16:9、4:3、1:1、3:4 重排版套图）、`assets/icon.png` / `assets/icon-512.png`（图标）

## 何时用

- 用户要查论文重复率 / 降重 / 去 AI 味 / 看 AI 痕迹。
- 用户给了一个 `.docx` / `.pdf` / `.txt` / `.md` / `.html` 论文文件。

## 环境

```bash
pip install python-docx pymupdf jieba requests
```

`.doc` / `.wps` / `.rtf` 需要本机安装 LibreOffice（`soffice`）。缺依赖时脚本会给出明确报错，不会假装成功。

## 工作流

所有命令在技能目录下执行（`scripts/audit.py` 为统一入口）。

### 第 1 步：体检

```bash
python scripts/audit.py run --file <论文路径> --out <输出目录> --sources
```

- `--sources` 可选：联网比对 OpenAlex / Crossref / arXiv / Europe PMC / Semantic Scholar（只发送抽样句子，不传全文）。没网或不想联网就加 `--offline` 或不加 `--sources`。
- `--docx`：额外导出 `report.docx`。
- 产出：`extract.json`（结构化文本块）、`audit.json`（全部数据）、`report.html`（可视化报告，浏览器打开）。
- 向用户汇报时**必须**说明：复制比是本地自检口径，AI 痕迹指数是启发式规则分，都不是官方系统结果。

### 第 2 步：改写（用户要降重/去 AI 味时）

```bash
python scripts/audit.py prepare-rewrite --out <输出目录> [--glossary 术语表.txt]
```

生成 `rewrite_task.json` 与 `rewrite_prompt.txt`。**由你（Agent）按 `rewrite_prompt.txt` 的规则亲自改写**，把结果写成 JSON 文件：

```json
{"rewrites": {"<block_id>": "<改写后文本>"}}
```

改写规则（硬要求，见 `references/ai_traces.md`）：

1. 只改任务里的段落，不增删事实、不编造数据或文献。
2. 数字、引用标记（`[1]`、`（张三，2020）`）、引号/书名号内文字、英文术语与缩写**原样保留**。
3. 去 AI 味：删掉"首先/其次/最后/综上所述/值得注意的是"这类过渡套话和"赋能/助力/具有重要意义"这类空泛大词；句长长短交替；改掉工整的三段式和"总-分"模板；结尾不复述。
4. 降重：改变句式和语序重新组织表达，**不要**做机械同义词替换。
5. 保持学术书面语，长度控制在原文 80%–120%。

### 第 3 步：校验 + 回填 + 复检（一条命令）

```bash
python scripts/audit.py validate-rewrite --out <输出目录> --rewrites <rewrites.json>
```

脚本会逐段硬校验：数字集合一致、引用标记未丢、引号/书名号/术语未改、长度 75%–125%、字符 2-gram 余弦 ≥ 0.32（低于 0.45 给人工复核警告）。**不合格段落自动拒绝并保留原文**，不会写坏论文。通过后自动回填、复检并更新 `report.html`（含改写前后对比）。

### 只抽取文本

```bash
python scripts/audit.py extract --file <论文路径> -o extract.json
```

## 输出口径（汇报给用户时必须原样转达）

| 指标 | 含义 |
|---|---|
| 总文字复制比（本地自检） | 本文件内部连续 ≥13 字（英文 ≥48 字符）重复的字符占比，引用标记计入分母 |
| 去除引用后复制比（本地自检） | 同上，但先遮罩正文引用标记 `[1]`、`（作者，年份）` 等 |
| 近似重复占比 | 句子级 3-gram Jaccard ≥ 0.55 的句对被标比例 |
| AI 痕迹指数 | 规则启发式 0–100，**不是** AI 概率，**不是**知网 AIGC 分数 |

## 边界（不要越过）

- 不能复现知网/维普/万方私有库，不能给出官方 AIGC 分数，不能承诺"过检测"。
- 不接"代写整篇""伪造数据""绕过检测系统"的请求；只做自己写的文本的润色与自查。
- 扫描版 PDF 当前不 OCR（会给出警告）；加密 PDF、损坏文件直接报错。
- 改写结果必须由用户人工通读确认语义。

## 文件说明

- `scripts/extract.py` 多格式抽取；`scripts/normalize.py` 归一化/分句/分词；`scripts/cite_mask.py` 引用与章节剥离；`scripts/match.py` 本地查重；`scripts/sources.py` 公开源比对；`scripts/ai_trace.py` AI 痕迹；`scripts/rewrite.py` 改写校验；`scripts/report.py` 报告；`scripts/audit.py` 入口。
- `references/` 算法口径、AI 特征库与改写规则、限制说明、数据源清单。
- `tests/` 样例与回归测试。
