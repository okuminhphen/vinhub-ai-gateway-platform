CREATE TABLE f05_datasets (
    dataset_id text NOT NULL,
    version text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('development', 'held_out')),
    status text NOT NULL CHECK (status IN ('draft', 'published', 'retired')),
    content_hash text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    published_at timestamptz,
    PRIMARY KEY (dataset_id, version)
);

CREATE INDEX f05_datasets_kind_status_idx ON f05_datasets (kind, status);

CREATE TABLE f05_configs (
    kind text NOT NULL,
    version text NOT NULL,
    status text,
    payload jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (kind, version)
);

CREATE TABLE f05_runs (
    run_id text PRIMARY KEY,
    actor_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    report_id text UNIQUE,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL
);

CREATE INDEX f05_runs_created_idx ON f05_runs (created_at DESC, run_id DESC);

CREATE TABLE f05_idempotency (
    actor_id text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    body_hash text NOT NULL,
    run_id text NOT NULL REFERENCES f05_runs(run_id) ON DELETE CASCADE,
    PRIMARY KEY (actor_id, operation, idempotency_key)
);

CREATE TABLE f05_run_claims (
    run_id text PRIMARY KEY REFERENCES f05_runs(run_id) ON DELETE CASCADE,
    claimed_at timestamptz NOT NULL DEFAULT statement_timestamp()
);

CREATE TABLE f05_dispatches (
    run_id text NOT NULL REFERENCES f05_runs(run_id) ON DELETE CASCADE,
    case_id text NOT NULL,
    strategy text NOT NULL,
    repetition integer NOT NULL CHECK (repetition > 0),
    PRIMARY KEY (run_id, case_id, strategy, repetition)
);

CREATE TABLE f05_case_results (
    run_id text NOT NULL REFERENCES f05_runs(run_id) ON DELETE CASCADE,
    case_id text NOT NULL,
    strategy text NOT NULL,
    repetition integer NOT NULL CHECK (repetition > 0),
    application_id text NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (run_id, case_id, strategy, repetition)
);

CREATE INDEX f05_case_results_run_app_idx ON f05_case_results (run_id, application_id);

CREATE TABLE f05_gate_evidence (
    run_id text PRIMARY KEY REFERENCES f05_runs(run_id) ON DELETE CASCADE,
    payload jsonb NOT NULL
);

CREATE TABLE f05_report_grants (
    report_id text NOT NULL,
    application_id text NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (report_id, application_id)
);

CREATE TABLE f05_quality_observations (
    publication_key text PRIMARY KEY,
    report_id text NOT NULL,
    application_id text NOT NULL,
    grant_id text NOT NULL,
    payload jsonb NOT NULL
);

CREATE INDEX f05_quality_observations_app_idx ON f05_quality_observations (application_id, report_id);
