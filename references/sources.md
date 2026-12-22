# 公开学术源与覆盖边界

## 数据源（`scripts/sources.py`）

| 源 | 接口 | 覆盖 | 备注 |
|---|---|---|---|
| OpenAlex | `api.openalex.org/works?search=` | 2.5 亿+ 作品标题、摘要（倒排索引还原） | 中英文均可查，摘要非全文 |
| Crossref | `api.crossref.org/works?query.bibliographic=` | 期刊/会议元数据与部分摘要 | 中文摘要少 |
| arXiv | `export.arxiv.org/api/query` | 预印本标题+摘要 | 仅英文查询 |
| Europe PMC | `ebi.ac.uk/europepmc/webservices/rest/search` | 生物医学文献标题+摘要 | 中英文均可 |
| Semantic Scholar | `api.semanticscholar.org/graph/v1/paper/search` | 标题+摘要 | 匿名接口常 429，失败会记入 errors |

## 查询方式

- 从正文抽取代表性句子（有效字符 24–140，排除表格行），默认最多 6 句（`--max-queries`）。
- 只把抽样句子发给公开 API，不上传全文。
- 命中度：
  - 中文：字符 3-gram containment；高 ≥0.45，中 ≥0.25，低 ≥0.12。
  - 英文：词 4-gram containment；高 ≥0.35，中 ≥0.20，低 ≥0.08。
- 命中只表示「该句与候选文献标题/摘要有重合」，需要人工点开链接核对。

## 覆盖不到的部分（必须如实告知用户）

1. **知网、维普、万方、PaperPass 等私有比对库**：无公开 API，无授权，任何本技能都查不到。
2. **中文学位论文全文**：公开源基本只有摘要/元数据，查不到全文照搬。
3. **网络网页、公众号、博客**：本技能不抓取；需要时由 Agent 用联网搜索另行抽查。
4. **改写/翻译式抄袭**：字面与摘要重合度低时不会命中。
5. **Semantic Scholar 限流**：失败不影响其他源，但会少一路结果。
