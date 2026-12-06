-- 022: Enterprise Guardrail Policies (1 App = 1 Policy, versioned) & direct routing activations

ALTER TABLE f03_activations
    ALTER COLUMN evaluation_run_id DROP NOT NULL;

CREATE TABLE guardrail_policies (
    id text PRIMARY KEY,
    application_id text NOT NULL UNIQUE REFERENCES applications(id) ON DELETE RESTRICT,
    name text NOT NULL,
    created_by text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL
);

CREATE TABLE guardrail_policy_versions (
    version text PRIMARY KEY,
    policy_id text NOT NULL REFERENCES guardrail_policies(id) ON DELETE RESTRICT,
    seq integer NOT NULL UNIQUE,
    config_hash text NOT NULL,
    snapshot_config jsonb NOT NULL,
    created_by text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL
);

CREATE INDEX idx_guardrail_policy_versions_policy_seq
    ON guardrail_policy_versions (policy_id, seq DESC);

CREATE TABLE guardrail_active_policy (
    application_id text PRIMARY KEY REFERENCES applications(id) ON DELETE RESTRICT,
    version text NOT NULL REFERENCES guardrail_policy_versions(version) ON DELETE RESTRICT
);

CREATE TABLE guardrail_activations (
    id text PRIMARY KEY,
    sequence bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    action text NOT NULL CHECK (action IN ('activate', 'rollback')),
    policy_id text NOT NULL REFERENCES guardrail_policies(id) ON DELETE RESTRICT,
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    version text NOT NULL REFERENCES guardrail_policy_versions(version) ON DELETE RESTRICT,
    previous_version text REFERENCES guardrail_policy_versions(version) ON DELETE RESTRICT,
    actor_id text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    reason text,
    created_at timestamptz NOT NULL
);
