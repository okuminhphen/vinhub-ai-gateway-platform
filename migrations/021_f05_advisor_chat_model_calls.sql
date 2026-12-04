CREATE TABLE f05_policy_chat_model_calls (
    application_id text NOT NULL,
    actor_id text NOT NULL,
    session_id text NOT NULL,
    idempotency_key text NOT NULL,
    call_number integer NOT NULL CHECK (call_number > 0),
    model_id text NOT NULL,
    dispatched_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('success', 'error')),
    finish_reason text,
    latency_ms integer NOT NULL CHECK (latency_ms >= 0),
    prompt_tokens integer CHECK (prompt_tokens >= 0),
    completion_tokens integer CHECK (completion_tokens >= 0),
    reasoning_tokens integer CHECK (reasoning_tokens >= 0),
    cost_usd numeric CHECK (cost_usd >= 0 AND cost_usd < 'Infinity'::numeric),
    tools text[] NOT NULL,
    PRIMARY KEY (application_id, actor_id, session_id, idempotency_key, call_number),
    FOREIGN KEY (application_id, actor_id, session_id)
        REFERENCES f05_policy_chat_sessions(application_id, actor_id, id) ON DELETE CASCADE
);
