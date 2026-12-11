-- F04 historical identities survive the removal of live F02/F03 records.
CREATE TABLE trace_applications (
    id text PRIMARY KEY,
    name text NOT NULL,
    retired_at timestamptz
);

CREATE TABLE trace_application_readers (
    application_id text NOT NULL REFERENCES trace_applications(id),
    user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (application_id, user_id)
);

CREATE TABLE trace_routing_policies (id text PRIMARY KEY);
CREATE TABLE trace_routing_versions (
    version text PRIMARY KEY,
    seq integer NOT NULL UNIQUE
);
CREATE TABLE trace_guardrail_policies (id text PRIMARY KEY);
CREATE TABLE trace_guardrail_versions (
    version text PRIMARY KEY,
    seq integer NOT NULL UNIQUE
);

INSERT INTO trace_applications (id, name) SELECT id, name FROM applications;
INSERT INTO trace_routing_policies SELECT id FROM routing_policies;
INSERT INTO trace_routing_versions SELECT version, seq FROM routing_policy_versions;
INSERT INTO trace_guardrail_policies SELECT id FROM guardrail_policies;
INSERT INTO trace_guardrail_versions SELECT version, seq FROM guardrail_policy_versions;

CREATE FUNCTION capture_trace_application() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO trace_applications (id, name) VALUES (NEW.id, NEW.name);
    ELSIF TG_OP = 'UPDATE' THEN
        UPDATE trace_applications SET name = NEW.name WHERE id = NEW.id;
    ELSE
        UPDATE trace_applications SET retired_at = statement_timestamp() WHERE id = OLD.id;
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER applications_trace_identity
AFTER INSERT OR UPDATE OF name OR DELETE ON applications
FOR EACH ROW EXECUTE FUNCTION capture_trace_application();

CREATE FUNCTION capture_trace_policy_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'routing_policies' THEN
        INSERT INTO trace_routing_policies VALUES (NEW.id);
    ELSIF TG_TABLE_NAME = 'routing_policy_versions' THEN
        INSERT INTO trace_routing_versions VALUES (NEW.version, NEW.seq);
    ELSIF TG_TABLE_NAME = 'guardrail_policies' THEN
        INSERT INTO trace_guardrail_policies VALUES (NEW.id);
    ELSE
        INSERT INTO trace_guardrail_versions VALUES (NEW.version, NEW.seq);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER routing_policies_trace_identity AFTER INSERT ON routing_policies
FOR EACH ROW EXECUTE FUNCTION capture_trace_policy_identity();
CREATE TRIGGER routing_versions_trace_identity AFTER INSERT ON routing_policy_versions
FOR EACH ROW EXECUTE FUNCTION capture_trace_policy_identity();
CREATE TRIGGER guardrail_policies_trace_identity AFTER INSERT ON guardrail_policies
FOR EACH ROW EXECUTE FUNCTION capture_trace_policy_identity();
CREATE TRIGGER guardrail_versions_trace_identity AFTER INSERT ON guardrail_policy_versions
FOR EACH ROW EXECUTE FUNCTION capture_trace_policy_identity();

-- Redirect existing historical references. Live associations retain their original constraints.
DO $$
DECLARE
    fk record;
BEGIN
    FOR fk IN
        WITH targets (original, archive) AS (VALUES
            ('applications'::regclass, 'trace_applications'::regclass),
            ('routing_policies'::regclass, 'trace_routing_policies'::regclass),
            ('routing_policy_versions'::regclass, 'trace_routing_versions'::regclass),
            ('guardrail_policies'::regclass, 'trace_guardrail_policies'::regclass),
            ('guardrail_policy_versions'::regclass, 'trace_guardrail_versions'::regclass)
        )
        SELECT c.conrelid::regclass AS child, c.conname, a.attname AS child_column, t.archive
        FROM pg_constraint c
        JOIN targets t ON t.original = c.confrelid
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        WHERE c.contype = 'f' AND cardinality(c.conkey) = 1
          AND c.conrelid IN (
              'requests'::regclass, 'f02_audit_events'::regclass, 'f03_activations'::regclass,
              'guardrail_activations'::regclass, 'alert_thresholds'::regclass, 'alerts'::regclass,
              'f04_alert_destinations'::regclass, 'f04_alert_deliveries'::regclass,
              'f04_quality_observations'::regclass, 'f05_report_shares'::regclass,
              'f05_optimization_analysis'::regclass, 'f05_policy_chat_sessions'::regclass,
              'f05_policy_proposals'::regclass, 'f05_policy_decisions'::regclass,
              'f05_routing_experiments'::regclass, 'f05_routing_assignments'::regclass,
              'f05_regression_approvals'::regclass, 'f05_regression_records'::regclass
          )
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I, ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES %s ON DELETE RESTRICT',
                       fk.child, fk.conname, fk.conname, fk.child_column, fk.archive);
    END LOOP;
END;
$$;


-- Assign old requests to active applications for reporting without changing the source ACL.
ALTER TABLE requests ADD COLUMN reporting_application_id text
    REFERENCES trace_applications(id) ON DELETE RESTRICT;
CREATE INDEX requests_reporting_application_idx ON requests (reporting_application_id, created_at DESC, id DESC)
    WHERE reporting_application_id IS NOT NULL;
