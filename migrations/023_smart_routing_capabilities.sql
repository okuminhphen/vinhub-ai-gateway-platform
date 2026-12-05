-- 023: Dynamic Capability-aware Smart Routing (Jev Decision Model)
-- Safe additive migration: preserves all legacy tables/columns while adding
-- normalized model metadata columns and explainable routing_decision traces.

ALTER TABLE models
    ADD COLUMN IF NOT EXISTS display_name text,
    ADD COLUMN IF NOT EXISTS description text,
    ADD COLUMN IF NOT EXISTS metadata_source text,
    ADD COLUMN IF NOT EXISTS metadata_updated_at timestamptz;

ALTER TABLE request_traces
    ADD COLUMN IF NOT EXISTS routing_decision jsonb;
