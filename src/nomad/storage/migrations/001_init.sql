-- NOMAD PostgreSQL 16 + pgvector initial migration (Phase 4)
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS tasks (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    channel_thread_id TEXT,
    goal TEXT NOT NULL,
    success_criteria_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL,
    dry_run BOOLEAN NOT NULL DEFAULT FALSE,
    budget_json JSONB NOT NULL,
    usage_json JSONB NOT NULL,
    plan_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    parent_task_id UUID,
    error_reason TEXT,
    result_summary TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_tasks_user_status ON tasks(user_id, status);
CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at DESC);

CREATE TABLE IF NOT EXISTS checkpoints (
    id UUID PRIMARY KEY,
    task_id UUID NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    status TEXT NOT NULL,
    plan_json JSONB NOT NULL,
    messages_json JSONB NOT NULL,
    taint_state_json JSONB NOT NULL,
    usage_json JSONB NOT NULL,
    idempotency_keys_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(task_id, seq)
);

CREATE TABLE IF NOT EXISTS trace_events (
    id UUID PRIMARY KEY,
    task_id UUID NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    data_json JSONB NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(task_id, seq)
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq BIGINT PRIMARY KEY,
    id UUID NOT NULL UNIQUE,
    task_id UUID,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    prev_hash CHAR(64) NOT NULL,
    entry_hash CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION nomad_audit_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: % is forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_immutable ON audit_log;
CREATE TRIGGER trg_audit_immutable
BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION nomad_audit_immutable();

CREATE TABLE IF NOT EXISTS episodic_memories (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    task_id UUID,
    summary TEXT NOT NULL,
    key_events_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    outcome TEXT NOT NULL,
    embedding vector(128),
    importance DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    consolidated_into UUID,
    access_count INTEGER NOT NULL DEFAULT 0,
    last_accessed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_episodic_user ON episodic_memories(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS semantic_memories (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.85,
    provenance_task_id UUID,
    provenance_excerpt TEXT NOT NULL DEFAULT '',
    embedding vector(128),
    status TEXT NOT NULL DEFAULT 'active',
    superseded_by UUID,
    valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_until TIMESTAMPTZ,
    last_accessed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_semantic_user_status ON semantic_memories(user_id, status);
CREATE INDEX IF NOT EXISTS idx_semantic_fts ON semantic_memories
    USING gin (to_tsvector('english', subject || ' ' || predicate || ' ' || object_value));

CREATE TABLE IF NOT EXISTS skills (
    id UUID PRIMARY KEY,
    slug TEXT NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL,
    file_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    trigger_description TEXT NOT NULL,
    required_tools_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    parameters_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_task_id UUID,
    parent_version TEXT,
    verification_score DOUBLE PRECISION,
    metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding vector(128),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(slug, version)
);
