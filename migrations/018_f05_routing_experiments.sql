CREATE TABLE f05_routing_experiments (
    application_id text NOT NULL REFERENCES applications(id),
    id text NOT NULL,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'running', 'stopped', 'completed')),
    manifest jsonb NOT NULL,
    actor_id text NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    started_at timestamptz,
    ended_at timestamptz,
    stop_reason text,
    evidence_expiry timestamptz,
    cost_committed numeric NOT NULL DEFAULT 0 CHECK (cost_committed >= 0),
    PRIMARY KEY (application_id, id)
);
CREATE UNIQUE INDEX f05_routing_experiment_running
ON f05_routing_experiments (application_id) WHERE status = 'running';

CREATE TABLE f05_routing_experiment_actions (
    application_id text NOT NULL,
    experiment_id text NOT NULL,
    actor_id text NOT NULL REFERENCES users(id),
    idempotency_key text NOT NULL,
    input_hash text NOT NULL,
    action text NOT NULL CHECK (action IN ('start', 'stop')),
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (application_id, actor_id, idempotency_key),
    FOREIGN KEY (application_id, experiment_id) REFERENCES f05_routing_experiments (application_id, id)
);

CREATE TABLE f05_routing_assignments (
    application_id text NOT NULL,
    experiment_id text NOT NULL,
    request_id text NOT NULL,
    unit_hash text NOT NULL,
    assigned_arm text NOT NULL CHECK (assigned_arm IN ('A', 'B')),
    served_arm text NOT NULL CHECK (served_arm IN ('A', 'B')),
    served_policy_version text NOT NULL REFERENCES routing_policy_versions(version),
    served_config_hash text NOT NULL,
    mismatch_reason text,
    status text CHECK (status IN ('success', 'error', 'cancelled')),
    latency_ms integer,
    measured_cost numeric,
    fallback_used boolean,
    PRIMARY KEY (application_id, experiment_id, request_id),
    FOREIGN KEY (application_id, experiment_id) REFERENCES f05_routing_experiments (application_id, id)
);

CREATE TABLE f05_routing_reservations (
    application_id text NOT NULL,
    experiment_id text NOT NULL,
    request_id text NOT NULL,
    reserved_usd numeric NOT NULL CHECK (reserved_usd > 0),
    measured_cost numeric,
    status text NOT NULL CHECK (status IN ('reserved', 'settled', 'unknown_usage', 'released_before_dispatch')),
    PRIMARY KEY (application_id, experiment_id, request_id),
    FOREIGN KEY (application_id, experiment_id, request_id)
        REFERENCES f05_routing_assignments (application_id, experiment_id, request_id)
);

ALTER TABLE requests ADD COLUMN experiment jsonb;


ALTER TABLE requests DROP CONSTRAINT requests_cache_bypass_reason_check;
ALTER TABLE requests ADD CONSTRAINT requests_cache_bypass_reason_check CHECK (cache_bypass_reason IN (
    'disabled', 'egress_denied', 'preview', 'client', 'safety', 'pii', 'safety_check', 'store_unavailable', 'experiment'
));
