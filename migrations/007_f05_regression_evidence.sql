CREATE TABLE f05_regression_approvals (
    policy_version text PRIMARY KEY REFERENCES routing_policy_versions(version) ON DELETE RESTRICT,
    approval jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT statement_timestamp()
);

CREATE TABLE f05_regression_records (
    run_id text PRIMARY KEY,
    policy_version text NOT NULL REFERENCES routing_policy_versions(version) ON DELETE RESTRICT,
    metadata jsonb NOT NULL,
    evidence jsonb NOT NULL,
    measurements jsonb NOT NULL,
    retain_until timestamptz NOT NULL
);

CREATE INDEX f05_regression_records_retention_idx ON f05_regression_records(retain_until);
