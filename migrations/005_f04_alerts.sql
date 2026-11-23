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

CREATE TABLE f04_quality_observations (
    source text PRIMARY KEY,
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    model_id text NOT NULL REFERENCES models(id) ON DELETE RESTRICT,
    score double precision NOT NULL CHECK (score >= 0 AND score <= 1),
    strategy text NOT NULL CHECK (strategy IN ('fixed_model', 'intelligent_router')),
    rubric_version text NOT NULL,
    dataset_version text NOT NULL,
    evaluated_at timestamptz NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    valid_until timestamptz NOT NULL CHECK (valid_until > evaluated_at),
    revoked_at timestamptz
);
CREATE INDEX f04_quality_observations_lookup_idx
    ON f04_quality_observations (application_id, model_id, evaluated_at DESC);
