"""Collect real plans and evaluate one case against a stable database snapshot."""
import json
import math

from psycopg import ClientCursor, sql

from .classifier import classify_signals
from .seeder import DIMENSIONS, data_files, vector_text

PREDICATES = {
    "tenant": "tenant_id = %s",
    "not_archived_sql": "tenant_id = %s AND is_archived != true",
    "not_archived_or_null": "tenant_id = %s AND is_archived IS DISTINCT FROM true",
}
INDEX = "documents_embedding_hnsw"
EXPLAIN = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
BASE = {
    "enable_seqscan": "on",
    "enable_indexscan": "on",
    "enable_indexonlyscan": "on",
    "enable_bitmapscan": "on",
    "max_parallel_workers_per_gather": "0",
    "hnsw.ef_search": "40",
    "hnsw.iterative_scan": "off",
    "hnsw.max_scan_tuples": "20000",
}
EXACT = dict(enable_indexscan="off", enable_indexonlyscan="off", enable_bitmapscan="off")
ANN = dict(enable_seqscan="off")


def cases():
    directory = data_files().joinpath("cases")
    return [json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(directory.iterdir(), key=lambda f: f.name) if f.name.endswith(".json")]


def walk(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from walk(child)


def read_plan(document):
    root = document["Plan"]
    nodes = []
    for node in walk(root):
        loops = node["Actual Loops"]
        nodes.append({
            "type": node["Node Type"],
            "index": node.get("Index Name"),
            "relation": node.get("Relation Name"),
            "loops": loops,
            "rows_out": node["Actual Rows"] * loops,
            "rows_removed_filter": node.get("Rows Removed by Filter", 0) * loops,
            "shared_hit_blocks": node.get("Shared Hit Blocks", 0),
            "shared_read_blocks": node.get("Shared Read Blocks", 0),
            "total_ms_per_loop": node["Actual Total Time"],
        })
    scans = [node for node in nodes if node["relation"] == "documents"]
    return {
        "nodes": nodes,
        "hnsw": any(node["index"] == INDEX for node in nodes),
        "scan_rows_observed": sum(node["rows_out"] + node["rows_removed_filter"] for node in scans),
        "execution_ms": document["Execution Time"],
        "planning_ms": document["Planning Time"],
        "shared_hit_blocks": root.get("Shared Hit Blocks", 0),
        "shared_read_blocks": root.get("Shared Read Blocks", 0),
    }


def query(case, predicate, exact=False):
    vector = vector_text(1 if i == case["query_axis"] else 0 for i in range(DIMENSIONS))
    tie_break = ", id" if exact else ""
    statement = (
        "SELECT id, embedding <=> %s::vector AS distance, is_archived, meta ? 'status' AS has_status\n"
        "FROM documents\n"
        f"WHERE {PREDICATES[predicate]}\n"
        f"ORDER BY distance{tie_break}\n"
        "LIMIT %s"
    )
    return sql.SQL(statement), (vector, case["tenant"], case["k"])


def probe(conn, case, predicate, *, exact=False, iterative=False):
    settings = BASE | (EXACT if exact else ANN)
    if iterative:
        settings["hnsw.iterative_scan"] = "strict_order"
    commands = [sql.SQL("SET LOCAL {} = {}").format(
        sql.SQL(name), sql.Literal(value)) for name, value in settings.items()]
    for command in commands:
        conn.execute(command)
    statement, params = query(case, predicate, exact)
    explained = sql.SQL(EXPLAIN) + statement
    document = conn.execute(explained, params).fetchone()[0][0]
    rows = conn.execute(statement, params).fetchall()
    summary = read_plan(document)
    if exact and any(node["index"] for node in summary["nodes"]):
        raise RuntimeError("Exact baseline unexpectedly used an index")
    if document["Plan"]["Actual Rows"] != len(rows):
        raise RuntimeError("EXPLAIN and result query disagree on row count")
    with ClientCursor(conn) as cursor:
        replay = cursor.mogrify(explained, params)
    return {
        "rows": [{"id": row[0], "distance": row[1], "is_archived": row[2], "has_status": row[3]} for row in rows],
        "metrics": summary,
        "explain": document,
        "replay_sql": ";\n".join(["BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY",
                                   *(c.as_string(conn) for c in commands), replay,
                                   "ROLLBACK"]) + ";",
    }


def recall(observed, reference):
    ids = {row["id"] for row in observed}
    return len(ids.intersection(row["id"] for row in reference)) / len(reference) if reference else None


def diagnose(conn, case):
    k = case["k"]
    predicate = case["predicate"]
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        probes = {"user_ann": probe(conn, case, predicate)}
        probes["exact_original"] = probe(conn, case, predicate, exact=True)
        evidence = {
            "candidates": conn.execute(
                "SELECT count(*) FROM documents WHERE " + PREDICATES[predicate],
                (case["tenant"],),
            ).fetchone()[0]
        }
        if case.get("probe") == "iterative":
            vector = vector_text(1 if i == case["query_axis"] else 0 for i in range(DIMENSIONS))
            evidence["hot_before_niche"] = conn.execute(
                "SELECT count(*) FROM documents WHERE tenant_id = 'tenant_hot' "
                "AND (embedding <=> %s::vector) < %s",
                (vector, probes["exact_original"]["rows"][0]["distance"]),
            ).fetchone()[0] if probes["exact_original"]["rows"] else None
            probes["iterative"] = probe(conn, case, predicate, iterative=True)
        if "repair_predicate" in case:
            repaired = case["repair_predicate"]
            probes["exact_policy"] = probe(conn, case, repaired, exact=True)
            probes["policy_ann"] = probe(conn, case, repaired)
            evidence["policy_candidates"] = conn.execute(
                "SELECT count(*) FROM documents WHERE " + PREDICATES[repaired],
                (case["tenant"],),
            ).fetchone()[0]

    user = probes["user_ann"]
    exact = probes["exact_original"]
    evidence["same_sql_recall"] = recall(user["rows"], exact["rows"])
    if "iterative" in probes:
        evidence["iterative_recall"] = recall(probes["iterative"]["rows"], exact["rows"])
    if "exact_policy" in probes:
        policy = probes["exact_policy"]["rows"]
        original = {row["id"] for row in exact["rows"]}
        missed = [row for row in policy if row["id"] not in original]
        evidence.update(
            core_missed=len(missed),
            core_missed_ids=[row["id"] for row in missed],
            null_missing_status=sum(row["is_archived"] is None and not row["has_status"] for row in missed),
            user_policy_recall=recall(user["rows"], policy),
            repaired_policy_recall=recall(probes["policy_ann"]["rows"], policy),
            user_top1_distance=user["rows"][0]["distance"] if user["rows"] else None,
            policy_top1_distance=policy[0]["distance"] if policy else None,
        )
        if evidence["user_top1_distance"] is not None and evidence["policy_top1_distance"] is not None:
            evidence["top1_distance_delta"] = evidence["user_top1_distance"] - evidence["policy_top1_distance"]

    iterative = probes.get("iterative")
    signals = classify_signals(
        candidates=evidence["candidates"], k=k, user_rows=len(user["rows"]),
        hnsw=user["metrics"]["hnsw"],
        iterative_rows=len(iterative["rows"]) if iterative else 0,
        iterative_hnsw=iterative["metrics"]["hnsw"] if iterative else False,
        original_recall=evidence["same_sql_recall"], policy_missed=evidence.get("core_missed", 0),
        iterative_recall=evidence.get("iterative_recall"),
        repaired_policy_recall=(evidence.get("repaired_policy_recall")
                                if probes.get("policy_ann", {}).get("metrics", {}).get("hnsw") else None),
    )
    classification = signals["primary_diagnosis"]
    specification = case["acceptance"]
    failures = []
    if not user["metrics"]["hnsw"] or ("policy_ann" in probes and not probes["policy_ann"]["metrics"]["hnsw"]):
        failures.append("expected an HNSW plan for the ANN probe")
    if classification != case["expected"]:
        failures.append(f"expected {case['expected']}, got {classification}")
    if not specification["user_min"] <= len(user["rows"]) <= specification["user_max"]:
        failures.append(f"unexpected User ANN row count: {len(user['rows'])}")
    for key in ("candidates", "same_sql_recall", "iterative_recall", "hot_before_niche",
                "core_missed", "null_missing_status"):
        if key in specification and specification[key] != evidence.get(key):
            failures.append(f"{key} expected {specification[key]}, got {evidence.get(key)}")
    if iterative and len(iterative["rows"]) != specification["fixed_rows"]:
        failures.append("iterative scan did not fill K")
    if "exact_policy" in probes and not (
        evidence.get("top1_distance_delta", -math.inf) > 0
    ):
        failures.append("policy ground truth did not improve Top-1")
    if "exact_policy" in probes:
        repaired, original = evidence["repaired_policy_recall"], evidence["user_policy_recall"]
        if repaired is None or original is None or repaired <= original:
            failures.append("repaired predicate did not improve business Recall@K")
    return {"case": case, "classification": classification, "signals": signals, "evidence": evidence,
            "probes": probes, "failures": failures}
