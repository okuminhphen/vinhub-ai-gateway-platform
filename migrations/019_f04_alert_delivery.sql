CREATE TABLE f04_alert_destinations (
    application_id text NOT NULL REFERENCES applications(id),
    channel text NOT NULL CHECK (channel IN ('email', 'slack')),
    destination_ref text NOT NULL,
    actor_id text NOT NULL REFERENCES users(id),
    PRIMARY KEY (application_id, channel, destination_ref)
);

CREATE TABLE f04_alert_deliveries (
    alert_id text NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    application_id text NOT NULL REFERENCES applications(id),
    channel text NOT NULL CHECK (channel IN ('email', 'slack')),
    destination_ref text NOT NULL,
    metadata jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'sending', 'sent', 'retry_wait', 'failed', 'ambiguous')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    next_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    lease_owner text,
    lease_until timestamptz,
    error_code text,
    PRIMARY KEY (alert_id, channel, destination_ref)
);
CREATE INDEX f04_alert_deliveries_claim ON f04_alert_deliveries (next_at)
WHERE status IN ('pending', 'retry_wait');
CREATE INDEX f04_alert_deliveries_app ON f04_alert_deliveries (application_id, alert_id);

