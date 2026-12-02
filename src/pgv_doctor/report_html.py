"""Render an offline report from the measured diagnostic records."""
from html import escape
from json import dumps

CSS = """
:root {
  --bg: #F8FAFC; --paper: #FFFFFF; --well: #F1F5F9;
  --line: #CBD5E1; --light-line: rgba(15,23,42,.08);
  --ink: #0F172A; --body: #334155; --secondary: #475569;
  --blue: #2563EB; --blue-tint: #EFF6FF; --blue-text: #1E40AF;
  --amber: #D97706; --amber-tint: #FEF3C7; --amber-text: #92400E;
  --red: #E11D48; --red-tint: #FFE4E6; --red-text: #9F1239;
  --mono: "SF Mono", Menlo, Consolas, monospace;
  font-family: "PingFang SC", "SF Pro Display", -apple-system, BlinkMacSystemFont, sans-serif;
  color: var(--ink);
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); }
main { max-width: 1200px; margin: auto; padding: 36px 32px 24px; }
header { border-top: 4px solid var(--ink); border-bottom: 1px solid var(--line); padding: 22px 0 20px; }
.kicker, .meta, .metric, .badge { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.kicker { color: var(--blue-text); font-size: 12px; letter-spacing: .11em; }
h1 { margin: 6px 0 10px; font-size: clamp(30px, 4vw, 54px); line-height: 1.15; letter-spacing: -.035em; }
h2 { margin: 0; font-size: clamp(19px, 2.5vw, 27px); letter-spacing: -.02em; }
p { margin: 0; line-height: 1.55; color: var(--body); }
.meta { display: flex; gap: 7px 20px; flex-wrap: wrap; margin-top: 18px; font-size: 12px; color: var(--body); }
.meta strong { color: var(--blue-text); }
article { margin-top: 14px; padding: 16px 18px 12px; border: 1px solid var(--light-line); border-radius: 10px; background: var(--paper); }
article header { border: 0; padding: 0 0 11px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 14px; }
.badge { padding: 4px 7px; border-radius: 4px; font-size: 11px; overflow-wrap: anywhere; }
.b01 { background: var(--amber-tint); color: var(--amber-text); }
.b02 { background: var(--blue-tint); color: var(--blue-text); }
.b03, .failed { background: var(--red-tint); color: var(--red-text); }
.columns { display: grid; grid-template-columns: minmax(230px, 1fr) minmax(0, 1.6fr); gap: 22px; align-items: start; margin-top: 12px; }
.chart { margin: 0; padding: 10px 12px; background: var(--well); border-radius: 8px; }
.chart figcaption { font-size: 12px; font-weight: 700; margin-bottom: 8px; }
.bar { display: grid; grid-template-columns: 90px 1fr 44px; gap: 6px; align-items: center; margin: 6px 0; font-size: 11px; }
.track { height: 8px; background: var(--line); border-radius: 2px; }
.track span { display: block; height: 100%; background: var(--blue); border-radius: 2px; }
.track .before { background: var(--red); }
.table { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 12px; white-space: nowrap; font-variant-numeric: tabular-nums; }
th, td { text-align: right; padding: 5px 7px; border-bottom: 1px solid var(--light-line); }
th { color: var(--secondary); font-weight: 600; }
th:first-child, td:first-child { text-align: left; padding-left: 0; }
details { margin-top: 8px; font-size: 12px; }
details details { margin-left: 12px; }
summary { cursor: pointer; color: var(--blue-text); padding: 2px 0; }
pre { background: var(--well); padding: 12px; overflow: auto; font-family: var(--mono); line-height: 1.5; }
footer { margin-top: 14px; font-size: 12px; }
@media (max-width: 750px) {
  main { padding: 20px 14px; }
  .columns { grid-template-columns: minmax(0, 1fr); gap: 8px; }
}
"""

LABELS = {
    "user_ann": "原始 ANN",
    "exact_original": "原 SQL 精确",
    "iterative": "迭代 ANN",
    "exact_policy": "业务精确",
    "policy_ann": "修正 ANN",
}


def chart(title, labels, values, maximum):
    bars = []
    for i, (label, value) in enumerate(zip(labels, values, strict=True)):
        width = value / maximum * 100
        tone = "before" if i == 0 else ""
        bars.append(f'<div class="bar"><span>{escape(label)}</span><div class="track" aria-hidden="true">'
                    f'<span class="{tone}" style="width:{width:.5f}%"></span></div>'
                    f'<span class="metric">{value:g}</span></div>')
    return f'<figure class="chart"><figcaption>{escape(title)}</figcaption>{"".join(bars)}</figure>'


def percent(value):
    return f"{value:.0%}" if value is not None else "无基线"


def panel(run):
    case, evidence, probes = run["case"], run["evidence"], run["probes"]
    case_id, k = case["id"], case["k"]
    user_rows = len(probes["user_ann"]["rows"])
    if case_id == "01":
        takeaway = f"原谓词只允许 {evidence['candidates']} 条，精确基线也补不齐 {k} 条。"
        figure = chart(f"返回条数 · 共用 0–{k} 尺度", ["原始 ANN", "原 SQL 精确", "目标 K"],
                       [user_rows, len(probes["exact_original"]["rows"]), k], k)
    elif case_id == "02":
        full = len(probes["iterative"]["rows"])
        takeaway = (f"{evidence['candidates']} 条满足过滤，但 {evidence['hot_before_niche']:,} 条其他租户记录排在最近的候选之前。"
                    f"严格迭代扫描将返回数从 {user_rows} 提到 {full}。")
        figure = chart(f"返回条数 · 共用 0–{k} 尺度", ["原始 ANN", "迭代 ANN", "原 SQL 精确"],
                       [user_rows, full, len(probes["exact_original"]["rows"])], k)
    else:
        takeaway = (f"原 SQL Recall@{k} 为 {percent(evidence['same_sql_recall'])}，业务基线召回率为 "
                    f"{percent(evidence['user_policy_recall'])}。漏掉的 {evidence['core_missed']} 条中有 "
                    f"{evidence['null_missing_status']} 条同时为 NULL 且缺少 status。仅改谓词后，"
                    f"ANN 业务召回率为 {percent(evidence['repaired_policy_recall'])}。")
        before, after = evidence["user_top1_distance"], evidence["policy_top1_distance"]
        if before is None or after is None:
            figure = '<p>缺少 Top-1 距离对照。</p>'
        else:
            maximum = max(.20, before, after)
            takeaway += f"Top-1 余弦距离从 {before:.4f} 变为 {after:.4f}。"
            figure = chart(f"Top-1 余弦距离 · 共用 0–{maximum:.2f} 尺度", ["原始 ANN", "业务精确"],
                           [round(before, 4), round(after, 4)], maximum)
    table_rows, details = [], []
    for key, probe in probes.items():
        m = probe["metrics"]
        label = LABELS[key]
        path = " → ".join(node["type"] for node in m["nodes"])
        table_rows.append(f"<tr><td>{label}</td><td>{len(probe['rows'])}</td><td>{m['scan_rows_observed']:,}</td>"
                          f"<td>{m['execution_ms']:.3f}</td><td>{m['shared_hit_blocks']:,}</td>"
                          f"<td>{m['shared_read_blocks']:,}</td></tr>")
        raw = escape(dumps(probe["explain"], indent=2, ensure_ascii=False))
        details.append(f"<details><summary>{label} · {escape(path)}</summary>"
                       f"<pre>{escape(probe['replay_sql'])}</pre><pre>{raw}</pre></details>")
    failed = f'<p class="failed">{escape("; ".join(run["failures"]))}</p>' if run["failures"] else ""
    return f"""
<article>
  <header><h2>{escape(case["title"])}</h2><span class="badge b{case_id}">{escape(run["classification"])}</span></header>
  <p>{escape(takeaway)}</p>{failed}
  <div class="columns">{figure}
    <div class="table"><table>
      <thead><tr><th>探针</th><th>返回</th><th>观测扫行</th><th>执行 ms</th><th>共享命中块</th><th>共享读块</th></tr></thead>
      <tbody>{"".join(table_rows)}</tbody>
    </table></div>
  </div>
  <details><summary>重放 SQL 与原始 EXPLAIN</summary>{"".join(details)}</details>
</article>"""


def render(summary):
    db = summary["database"]
    count = len(summary["cases"])
    meta = [f"PostgreSQL {db['postgres']} / pgvector {db['pgvector']}", f"{db['rows']:,} × {db['dimensions']} 维",
            f"seed {db['seed']}", f"全表 NULL {db['nullable_rows'] / db['rows']:.0%}"]
    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>pgvector-filter-doctor</title><style>{CSS}</style></head>
<body><main><header>
<div class="kicker">PGVECTOR FILTER DOCTOR / LOCAL DIAGNOSTICS</div>
<h1>同样是召回异常，原因有三种</h1>
<p>先数符合谓词的记录，再用精确检索核对索引，最后比较业务谓词。</p>
<div class="meta"><strong>{summary["passed"]}/{count} 组实测命中</strong>
{"".join(f"<span>{escape(item)}</span>" for item in meta)}</div>
</header>
{"".join(panel(run) for run in summary["cases"])}
<footer><p>ANN 探针优先使用 HNSW（enable_seqscan=off）。观测扫行为扫描节点返回与过滤丢弃的元组数，不含 HNSW 内部图节点访问，亦非物理读行数。共享读块为缓冲区 miss，仍可能命中操作系统缓存。执行时间为单次 EXPLAIN ANALYZE 观测，受缓存与主机负载影响。</p></footer>
</main></body></html>
"""
