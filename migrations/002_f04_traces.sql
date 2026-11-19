CREATE TABLE requests (
    id text COLLATE "C" PRIMARY KEY,
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    policy_version_id text REFERENCES routing_policy_versions(version) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    status text NOT NULL CHECK (status IN ('success', 'error', 'cancelled')),
    task_type text,
    difficulty text CHECK (difficulty IN ('easy', 'medium', 'hard')),
    confidence double precision CHECK (confidence BETWEEN 0 AND 1),
    selected_model_id text REFERENCES models(id) ON DELETE RESTRICT,
    actual_model_id text REFERENCES models(id) ON DELETE RESTRICT,
    routing_reason text,
    fallback_models jsonb,
    fallback_used boolean NOT NULL DEFAULT false,
    pii_masked_count integer CHECK (pii_masked_count >= 0),
    latency_ms integer CHECK (latency_ms >= 0),
    cost_usd numeric CHECK (cost_usd >= 0 AND cost_usd < 'Infinity'::numeric),
    error_code text,
    prompt_tokens integer CHECK (prompt_tokens >= 0),
    completion_tokens integer CHECK (completion_tokens >= 0),
    total_tokens integer CHECK (total_tokens >= 0),
    CHECK (num_nonnulls(prompt_tokens, completion_tokens, total_tokens) IN (0, 3)),
    CHECK (total_tokens = prompt_tokens::bigint + completion_tokens),
    CHECK ((task_type IS NULL) = (difficulty IS NULL)),
    CHECK (task_type IS NOT NULL OR confidence IS NULL),
    CHECK ((selected_model_id IS NULL) = (policy_version_id IS NULL)),
    CHECK (selected_model_id IS NOT NULL OR actual_model_id IS NULL)
);
CREATE INDEX requests_application_history_idx ON requests (application_id, created_at DESC, id DESC);
CREATE INDEX requests_history_idx ON requests (created_at DESC, id DESC);

CREATE TABLE request_attempts (
    request_id text COLLATE "C" NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    attempt_number integer NOT NULL CHECK (attempt_number > 0),
    model_id text NOT NULL REFERENCES models(id) ON DELETE RESTRICT,
    dispatched_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('success', 'timeout', 'error', 'cancelled')),
    latency_ms integer CHECK (latency_ms >= 0),
    error_code text,
    prompt_tokens integer CHECK (prompt_tokens >= 0),
    completion_tokens integer CHECK (completion_tokens >= 0),
    total_tokens integer CHECK (total_tokens >= 0),
    model_price_id bigint,
    cost_usd numeric CHECK (cost_usd >= 0 AND cost_usd < 'Infinity'::numeric),
    PRIMARY KEY (request_id, attempt_number),
    FOREIGN KEY (model_id, model_price_id) REFERENCES model_prices(model_id, id) ON DELETE RESTRICT,
    CHECK (num_nonnulls(prompt_tokens, completion_tokens, total_tokens) IN (0, 3)),
    CHECK (total_tokens = prompt_tokens::bigint + completion_tokens)
);
CREATE INDEX request_attempts_model_dispatch_idx ON request_attempts (model_id, dispatched_at DESC);
