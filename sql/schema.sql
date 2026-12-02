CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id bigint PRIMARY KEY,
    embedding vector(128) NOT NULL,
    tenant_id text NOT NULL,
    is_archived boolean,
    meta jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- The fixture loader defers everything from this point until after COPY.
CREATE INDEX documents_embedding_hnsw ON documents
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
