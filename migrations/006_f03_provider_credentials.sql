ALTER TABLE providers ADD COLUMN credential_last4 text
    CHECK (credential_last4 IS NULL OR char_length(credential_last4) = 4);

CREATE TABLE provider_credentials (
    ref text PRIMARY KEY CHECK (ref ~ '^credential_[0-9a-f]{32}$'),
    provider_id text NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
    ciphertext bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX provider_credentials_provider_idx ON provider_credentials (provider_id, created_at DESC);
