"""Load the deterministic, synthetic demo fixture into an empty database."""
from importlib.resources import files
from pathlib import Path

import numpy as np
from psycopg.types.json import Jsonb

SEED = 20261202
ROWS = 50_000
DIMENSIONS = 128


def data_files():
    bundled = files("pgv_doctor").joinpath("data")
    if bundled.is_dir():
        return bundled
    return Path(__file__).resolve().parents[2]


def vector_text(vector):
    return "[" + ",".join(str(float(x)) for x in vector) + "]"


def fixture():
    rng = np.random.default_rng(SEED)
    vectors = rng.standard_normal((ROWS, DIMENSIONS), dtype=np.float32)
    vectors[:, :4] = 0
    vectors *= .025 / np.linalg.norm(vectors, axis=1, keepdims=True)

    # Continuous arcs from a shared direction give HNSW a path into each query
    # neighborhood. Purely orthogonal background vectors create a distance plateau.
    boundaries = np.linspace(1744, ROWS - 16, 4, dtype=int)
    bands = [
        (0, 4, 0, .99, .96),
        (4, 1204, 1, .98, .8001),
        (1204, 1704, 1, .80, .56),
        (1704, 1712, 2, .99, .985),
        (1712, 1744, 2, .81, .50),
        (ROWS - 16, ROWS, 2, .982, .818),
    ]
    for axis, ceiling in enumerate((.959, .5599, .4999)):
        bands.append((boundaries[axis], boundaries[axis + 1], axis, .005, ceiling))
    for start, stop, axis, first, last in bands:
        scores = np.linspace(first, last, stop - start, dtype=np.float32)
        vectors[start:stop, 3] = np.sqrt(1 - .025**2 - scores**2)
        vectors[start:stop, axis] = scores
    tenants = ["tenant_rare"] * 4 + ["tenant_hot"] * 1200 + ["tenant_niche"] * 500
    tenants += ["tenant_semantic"] * 40
    tenants += ["tenant_background"] * (ROWS - len(tenants))
    nulls = set(range(1704, 1712))
    nulls.update(rng.choice(np.arange(1744, ROWS), 20_000 - len(nulls), replace=False).tolist())
    for i in rng.permutation(ROWS).tolist():
        vector = vectors[i]
        archived = None if i in nulls else (i >= 1744 and i % 5 == 0)
        meta = {} if i in nulls else {"status": "archived" if archived else "active"}
        yield i + 1, vector_text(vector), tenants[i], archived, Jsonb(meta)


def seed(conn):
    schema = data_files().joinpath("sql", "schema.sql").read_text(encoding="utf-8")
    table, index = schema.split("CREATE INDEX", maxsplit=1)
    with conn.transaction():
        conn.execute("SET LOCAL maintenance_work_mem = '512MB'")
        conn.execute("SET LOCAL max_parallel_maintenance_workers = 0")
        conn.execute(table)
        with conn.cursor().copy("COPY documents (id, embedding, tenant_id, is_archived, meta) FROM STDIN") as copy:
            for row in fixture():
                copy.write_row(row)
        conn.execute("CREATE INDEX" + index)
        conn.execute("ANALYZE documents")
