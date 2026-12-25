-- What Grafana may read (OBS-4): figures only. No document, no message, no user name.
CREATE SCHEMA IF NOT EXISTS dashboard;
CREATE OR REPLACE VIEW dashboard.calls AS
    SELECT created_at, agent, model, valid, input_tokens + output_tokens AS tokens, latency_ms FROM public.llm_calls;
CREATE OR REPLACE VIEW dashboard.runs AS
    SELECT created_at, name, duration_ms, error IS NOT NULL AS failed FROM public.runs;
CREATE OR REPLACE VIEW dashboard.feedback AS
    SELECT created_at, payload->>'value' AS value FROM public.interactions WHERE kind = 'feedback';

SELECT 'CREATE ROLE grafana' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'grafana') \gexec
ALTER ROLE grafana LOGIN PASSWORD :'password';
GRANT USAGE ON SCHEMA dashboard TO grafana;
GRANT SELECT ON ALL TABLES IN SCHEMA dashboard TO grafana;
