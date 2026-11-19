CREATE TABLE users (
    id text PRIMARY KEY,
    email text NOT NULL UNIQUE CHECK (email = lower(btrim(email))),
    role text NOT NULL CHECK (role IN ('ai_engineer', 'platform_admin')),
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE applications (
    id text PRIMARY KEY,
    owner_id text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    name text NOT NULL,
    description text,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX applications_owner_name_idx ON applications (owner_id, lower(name));

CREATE TABLE application_members (
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    user_id text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    can_read boolean NOT NULL DEFAULT false,
    can_manage boolean NOT NULL DEFAULT false,
    can_use_playground boolean NOT NULL DEFAULT false,
    PRIMARY KEY (application_id, user_id)
);
CREATE INDEX application_members_user_idx ON application_members (user_id, application_id);

CREATE TABLE api_keys (
    id text PRIMARY KEY,
    application_id text NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    name text NOT NULL,
    key_hash text NOT NULL UNIQUE CHECK (key_hash ~ '^[0-9a-f]{64}$'),
    prefix text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz CHECK (revoked_at >= created_at)
);
CREATE INDEX api_keys_application_idx ON api_keys (application_id, created_at DESC, id DESC);

CREATE TABLE providers (
    id text PRIMARY KEY,
    name text NOT NULL UNIQUE,
    base_url text NOT NULL,
    secret_ref text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('internal', 'external')),
    status text NOT NULL CHECK (status IN ('active', 'disabled')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE models (
    id text PRIMARY KEY,
    provider_id text NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
    model_name text NOT NULL,
    enabled boolean NOT NULL,
    context_limit integer CHECK (context_limit > 0),
    capabilities jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, model_name)
);

CREATE TABLE model_prices (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_id text NOT NULL REFERENCES models(id) ON DELETE RESTRICT,
    effective_from timestamptz NOT NULL,
    price_in numeric CHECK (price_in >= 0 AND price_in < 'Infinity'::numeric),
    price_out numeric CHECK (price_out >= 0 AND price_out < 'Infinity'::numeric),
    UNIQUE (model_id, effective_from),
    UNIQUE (model_id, id)
);

CREATE TABLE routing_policies (
    id text PRIMARY KEY,
    name text NOT NULL,
    created_by text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX routing_policies_author_idx ON routing_policies (created_by);

CREATE TABLE routing_policy_versions (
    version text PRIMARY KEY,
    policy_id text NOT NULL REFERENCES routing_policies(id) ON DELETE RESTRICT,
    seq integer NOT NULL UNIQUE CHECK (seq > 0),
    created_by text NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    rules jsonb NOT NULL,
    constraints jsonb NOT NULL,
    snapshot_config jsonb NOT NULL
);
CREATE INDEX routing_policy_versions_policy_idx ON routing_policy_versions (policy_id, created_at DESC);
