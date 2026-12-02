# pgvector-filter-doctor

RAG 过滤检索召回诊断工具。用一张合成表重放三类问题：过滤后的候选真的不够、HNSW 搜索预算被挤占，以及 SQL 三值逻辑与业务谓词不一致。首个后端是 pgvector。Python 运行时只依赖 NumPy 与 psycopg，不需要 GPU 或 Web 服务。

## 快速重放

需要 Docker Compose、uv 和 Python 3.11+。也可使用隔离的 PostgreSQL 17 实例与 pgvector 0.8.0。

```sh
docker compose up -d --wait
uv venv --python 3.12
uv pip install -e '.[test]'
.venv/bin/python -m pytest
export PGV_DOCTOR_DSN='postgresql://pgv_doctor:demo-local-only@127.0.0.1:55432/pgv_doctor'
.venv/bin/pgv-doctor demo-all
docker compose down
```

`demo-all` 用于空数据库，遇到已存在的 `documents` 会报错且不会清空表。已装载同一份合成数据时，可用 `.venv/bin/pgv-doctor diagnose --case 02` 重放单个反例，或用 `seed` 只装载数据。Compose 中的口令只用于本地实验。默认报告目录可用 `--out` 指定。验收失败时仍会保留报告并返回非零退出码。

## 如何读结果

| 归因 | 要核对的证据 |
|---|---|
| `CANDIDATE_INSUFFICIENT` | 原谓词只有 4 条满足条件，即使精确检索也无法填满 Top-10。 |
| `ANN_BUDGET_EXHAUSTED` | 有 500 条候选，但最近的候选之前排了 1,200 条其他租户记录。两次计划均须走 HNSW，且 `strict_order` 要能补齐 10 条。 |
| `FILTER_SEMANTICS_MISMATCH` | `is_archived != true` 排除 NULL。相对原 SQL 的召回率仍可达 100%。将 NULL 纳入指定业务谓词后，独立精确基线会暴露原谓词漏掉的近邻。 |

每个反例的 ANN、原谓词精确基线、修复探针在同一个只读 Repeatable Read 事务中执行。ANN 探针用 `enable_seqscan=off` 让规划器优先选择 HNSW，并校验实际计划。原始 ANN 探针保留 `ef_search=40`、`iterative_scan=off`。精确基线关闭索引、仅索引和位图扫描。Recall 的分母是对应精确 Top-K 实际返回条数，因此候选不足时仍应结合绝对返回数量来读。允许 NULL 是案例显式指定的业务语义，应按实际业务定义取舍。JSON 字段缺少 `status` 是独立的观测证据，并非该 WHERE 条件的另一项。

[离线报告](reports/demo_report.html) 可展开最小重放 SQL 和真实执行计划。[JSON](reports/demo_summary.json) 另存查询结果 ID、余弦距离、计划节点和归因证据。观测扫行统计扫描节点输出与过滤掉的元组，不代表 HNSW 内部走访数。本次实验为单机 5 万条 128 维定向构造合成数据，9 次执行计划根节点的 `Shared Read Blocks` 均为 0。耗时仅代表本次热缓存单次观测。

JSON 的 `classification` 保留主归因。新增的 `signals` 同时保留候选不足、语义偏差、ANN 召回损失和迭代扫描恢复的独立证据。ANN 召回损失以同一谓词下的精确结果为基线。

MIT · 见 [LICENSE](LICENSE)。
