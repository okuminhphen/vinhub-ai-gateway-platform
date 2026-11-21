CREATE TABLE f03_active_policy (
    scope_key text PRIMARY KEY,
    application_id text REFERENCES applications(id) ON DELETE RESTRICT,
    version text NOT NULL REFERENCES routing_policy_versions(version) ON DELETE RESTRICT,
    CHECK (scope_key = CASE WHEN application_id IS NULL THEN 'global' ELSE 'app:' || application_id END)
);

CREATE TABLE f03_activations (
    id text PRIMARY KEY,
    sequence bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    action text NOT NULL CHECK (action IN ('activate', 'rollback')),
    policy_id text NOT NULL REFERENCES routing_policies(id) ON DELETE RESTRICT,
    application_id text REFERENCES applications(id) ON DELETE RESTRICT,
    version text NOT NULL REFERENCES routing_policy_versions(version) ON DELETE RESTRICT,
    previous_version text REFERENCES routing_policy_versions(version) ON DELETE RESTRICT,
    actor_id text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    evaluation_run_id text NOT NULL,
    created_at timestamptz NOT NULL
);

CREATE TABLE f03_audit_log (
    id text PRIMARY KEY,
    event jsonb NOT NULL,
    actor_id text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL
);
