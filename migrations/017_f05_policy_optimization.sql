CREATE TABLE f05_app_preferences (
    application_id text NOT NULL REFERENCES applications(id),
    version integer NOT NULL CHECK (version > 0),
    actor_id text NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    settings jsonb NOT NULL,
    PRIMARY KEY (application_id, version)
);

CREATE TABLE f05_policy_proposals (
    application_id text NOT NULL REFERENCES applications(id),
    id text NOT NULL,
    fingerprint text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    status text NOT NULL DEFAULT 'pending_review'
        CHECK (status IN ('pending_review', 'draft_created', 'dismissed', 'stale')),
    PRIMARY KEY (application_id, id)
);
CREATE UNIQUE INDEX f05_policy_pending_fingerprint
ON f05_policy_proposals (application_id, fingerprint) WHERE status = 'pending_review';
CREATE INDEX f05_policy_proposals_recent ON f05_policy_proposals (application_id, created_at DESC, id DESC);

CREATE TABLE f05_policy_decisions (
    application_id text NOT NULL,
    proposal_id text NOT NULL,
    actor_id text NOT NULL REFERENCES users(id),
    idempotency_key text NOT NULL,
    input_hash text NOT NULL,
    response jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (application_id, proposal_id),
    UNIQUE (application_id, actor_id, idempotency_key),
    FOREIGN KEY (application_id, proposal_id) REFERENCES f05_policy_proposals(application_id, id)
);

CREATE TABLE f05_policy_chat_sessions (
    application_id text NOT NULL REFERENCES applications(id),
    actor_id text NOT NULL REFERENCES users(id),
    id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    expires_at timestamptz NOT NULL,
    messages jsonb NOT NULL DEFAULT '[]',
    PRIMARY KEY (application_id, actor_id, id)
);
CREATE INDEX f05_policy_chat_expiry ON f05_policy_chat_sessions (expires_at);

CREATE TABLE f05_policy_chat_turns (
    application_id text NOT NULL,
    actor_id text NOT NULL,
    session_id text NOT NULL,
    idempotency_key text NOT NULL,
    input_hash text NOT NULL,
    response jsonb,
    claimed_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (application_id, actor_id, idempotency_key),
    FOREIGN KEY (application_id, actor_id, session_id)
        REFERENCES f05_policy_chat_sessions(application_id, actor_id, id) ON DELETE CASCADE
);

CREATE TABLE f05_optimization_analysis (
    application_id text NOT NULL REFERENCES applications(id),
    period_start timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'completed', 'skipped', 'failed')),
    owner text,
    lease_until timestamptz NOT NULL,
    attempts integer NOT NULL CHECK (attempts BETWEEN 1 AND 3),
    outcome jsonb,
    PRIMARY KEY (application_id, period_start)
);
