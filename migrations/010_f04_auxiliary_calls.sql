-- Lượt gọi LLM phụ của một request (classifier F01). Chi phí request gồm cả các lượt này.
-- Model classifier không nằm trong catalog F03, nên bảng không tham chiếu models/model_prices.
CREATE TABLE request_auxiliary_calls (
    request_id text COLLATE "C" NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    attempt_number integer NOT NULL CHECK (attempt_number > 0),
    model_id text NOT NULL,
    dispatched_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('success', 'timeout', 'error', 'cancelled')),
    latency_ms integer CHECK (latency_ms >= 0),
    error_code text,
    prompt_tokens integer CHECK (prompt_tokens >= 0),
    completion_tokens integer CHECK (completion_tokens >= 0),
    total_tokens integer CHECK (total_tokens >= 0),
    cost_usd numeric CHECK (cost_usd >= 0 AND cost_usd < 'Infinity'::numeric),
    PRIMARY KEY (request_id, attempt_number),
    CHECK (num_nonnulls(prompt_tokens, completion_tokens, total_tokens) IN (0, 3)),
    CHECK (total_tokens = prompt_tokens::bigint + completion_tokens)
);
CREATE INDEX request_auxiliary_calls_model_dispatch_idx ON request_auxiliary_calls (model_id, dispatched_at DESC);
