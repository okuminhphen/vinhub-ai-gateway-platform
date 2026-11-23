CREATE TABLE alert_thresholds (
    id text PRIMARY KEY,
    metric text NOT NULL CHECK (metric IN ('total_cost_usd', 'p95_latency_ms')),
    application_id text REFERENCES applications(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE alert_threshold_versions (
    threshold_id text NOT NULL REFERENCES alert_thresholds(id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    threshold numeric NOT NULL CHECK (threshold > 0 AND threshold < 'Infinity'::numeric),
    window_hours integer NOT NULL CHECK (window_hours IN (1, 24)),
    enabled boolean NOT NULL,
    effective_from timestamptz NOT NULL,
    PRIMARY KEY (threshold_id, version)
);
CREATE INDEX alert_threshold_versions_effective_idx
    ON alert_threshold_versions (threshold_id, effective_from DESC, version DESC);

CREATE TABLE alert_evaluation_checkpoints (
    window_hours integer PRIMARY KEY CHECK (window_hours IN (1, 24)),
    last_evaluated_window_end timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE alerts (
    id text PRIMARY KEY,
    threshold_id text NOT NULL,
    threshold_version integer NOT NULL,
    metric text NOT NULL CHECK (metric IN ('total_cost_usd', 'p95_latency_ms')),
    application_id text REFERENCES applications(id) ON DELETE RESTRICT,
    threshold numeric NOT NULL CHECK (threshold > 0 AND threshold < 'Infinity'::numeric),
    measured_value numeric NOT NULL CHECK (measured_value >= 0 AND measured_value < 'Infinity'::numeric),
    window_start timestamptz NOT NULL,
    window_end timestamptz NOT NULL CHECK (window_end > window_start),
    created_at timestamptz NOT NULL,
    FOREIGN KEY (threshold_id, threshold_version)
        REFERENCES alert_threshold_versions(threshold_id, version) ON DELETE RESTRICT,
    UNIQUE (threshold_id, threshold_version, window_start)
);
CREATE INDEX alerts_scope_window_idx ON alerts (application_id, window_end DESC, id DESC);
CREATE INDEX alerts_created_at_idx ON alerts (created_at);

CREATE TABLE f05_report_shares (
    grant_id text PRIMARY KEY,
    report_id text NOT NULL,
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    granted_by text NOT NULL,
    granted_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);
CREATE UNIQUE INDEX f05_report_shares_active_uidx
    ON f05_report_shares (report_id, application_id)
    WHERE revoked_at IS NULL;
CREATE INDEX f05_report_shares_app_idx ON f05_report_shares (application_id, report_id);

CREATE TABLE f04_quality_observations (
    source text PRIMARY KEY,
    observation_id text NOT NULL UNIQUE,
    report_id text NOT NULL,
    run_id text NOT NULL,
    grant_id text NOT NULL REFERENCES f05_report_shares(grant_id) ON DELETE RESTRICT,
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    model_id text NOT NULL REFERENCES models(id) ON DELETE RESTRICT,
    model_revision text NOT NULL,
    model_configuration_hash text NOT NULL,
    strategy text NOT NULL CHECK (strategy IN ('fixed_model', 'intelligent_router')),
    rubric_version text NOT NULL,
    rubric_hash text NOT NULL,
    scorer_version text NOT NULL,
    dataset_id text NOT NULL,
    dataset_version text NOT NULL,
    dataset_split text NOT NULL CHECK (dataset_split = 'development'),
    source_type text NOT NULL CHECK (source_type IN ('fixture', 'live', 'imported_benchmark')),
    score double precision CHECK (score >= 0 AND score <= 1),
    coverage_available integer NOT NULL CHECK (coverage_available >= 0),
    coverage_expected integer NOT NULL CHECK (coverage_expected >= coverage_available),
    min_samples integer NOT NULL DEFAULT 1 CHECK (min_samples > 0),
    minimum_coverage numeric NOT NULL DEFAULT 1.0 CHECK (minimum_coverage > 0 AND minimum_coverage <= 1),
    publication_policy_version text NOT NULL,
    publication_policy_hash text NOT NULL,
    evaluated_at timestamptz NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    valid_until timestamptz NOT NULL CHECK (valid_until > evaluated_at),
    revoked_at timestamptz
);
CREATE INDEX f04_quality_observations_lookup_idx
    ON f04_quality_observations (application_id, model_id, evaluated_at DESC);
