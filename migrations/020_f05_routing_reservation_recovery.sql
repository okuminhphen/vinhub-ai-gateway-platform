ALTER TABLE f05_routing_reservations
    ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp();

CREATE INDEX f05_routing_reservations_recovery
    ON f05_routing_reservations (created_at) WHERE status = 'reserved';
