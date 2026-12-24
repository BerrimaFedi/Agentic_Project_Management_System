CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS projects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES users(id),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS threads (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id),
    project_id uuid NOT NULL REFERENCES projects(id),
    title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- project_id is NULL for the shared Scrum knowledge base
CREATE TABLE IF NOT EXISTS documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id uuid REFERENCES projects(id),
    filename text NOT NULL,
    sha256 text NOT NULL,
    warnings jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (project_id, filename)
);

CREATE TABLE IF NOT EXISTS chunks (
    id bigserial PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id),
    position int NOT NULL,
    section text NOT NULL,
    content text NOT NULL,
    embedding vector(384) NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_project ON chunks (project_id);
CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS analyses (
    id bigserial PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id),
    data jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS clarifications (
    id bigserial PRIMARY KEY,
    analysis_id bigint NOT NULL REFERENCES analyses(id),
    project_id uuid NOT NULL REFERENCES projects(id),
    key text NOT NULL,
    kind text NOT NULL,
    problem text NOT NULL,
    question text NOT NULL,
    sections jsonb NOT NULL DEFAULT '[]',
    answer text,
    UNIQUE (analysis_id, key)
);

CREATE TABLE IF NOT EXISTS backlog_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id uuid NOT NULL REFERENCES projects(id),
    parent_id uuid REFERENCES backlog_items(id) ON DELETE CASCADE,
    key text NOT NULL,
    type text NOT NULL CHECK (type IN ('epic', 'story', 'subtask', 'enabler', 'spike')),
    position int NOT NULL,
    data jsonb NOT NULL,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'rejected')),
    ticket_number int,
    ticket_url text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, key)
);

CREATE TABLE IF NOT EXISTS interactions (
    id bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    kind text NOT NULL,
    user_id uuid,
    session_id text,
    thread_id uuid,
    project_id uuid,
    trace_id text,
    payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS interactions_thread ON interactions (thread_id, id);

-- Append-only: the database itself refuses any change or deletion.
CREATE OR REPLACE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION 'interactions is append-only'; END $$;
CREATE OR REPLACE TRIGGER interactions_append_only BEFORE UPDATE OR DELETE ON interactions
    FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE OR REPLACE TRIGGER interactions_no_truncate BEFORE TRUNCATE ON interactions
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

CREATE TABLE IF NOT EXISTS llm_calls (
    id bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    user_id uuid, session_id text, thread_id uuid, project_id uuid, trace_id text,
    agent text NOT NULL,
    model text NOT NULL,
    output_schema text,
    attempt int NOT NULL DEFAULT 1,
    valid boolean NOT NULL,
    error text,
    input_tokens int NOT NULL DEFAULT 0,
    output_tokens int NOT NULL DEFAULT 0,
    latency_ms int NOT NULL
);

-- Phase B. Statements are repeatable, so an existing database is upgraded at start.
ALTER TABLE projects ADD COLUMN IF NOT EXISTS language text NOT NULL DEFAULT 'en';
ALTER TABLE projects ADD COLUMN IF NOT EXISTS mapping jsonb NOT NULL DEFAULT '{}';
ALTER TABLE threads ADD COLUMN IF NOT EXISTS archived boolean NOT NULL DEFAULT false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'spec';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS language text NOT NULL DEFAULT 'en';
UPDATE documents SET kind = 'guideline' WHERE project_id IS NULL AND kind = 'spec';
ALTER TABLE backlog_items ADD COLUMN IF NOT EXISTS published_hash text;
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS words tsvector
    GENERATED ALWAYS AS (to_tsvector('simple', section || ' ' || content)) STORED;
CREATE INDEX IF NOT EXISTS chunks_words ON chunks USING gin (words);

-- Tickets whose item no longer exists (merged stories): the next publication proposes to close them.
CREATE TABLE IF NOT EXISTS retired_tickets (
    id bigserial PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id),
    ticket_number int NOT NULL,
    title text NOT NULL,
    closed boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS runs (
    trace_id text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    user_id uuid, session_id text, thread_id uuid, project_id uuid,
    name text NOT NULL,
    duration_ms int NOT NULL,
    error text
);
