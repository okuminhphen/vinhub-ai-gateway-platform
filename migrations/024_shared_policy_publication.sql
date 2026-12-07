-- Assignment tables already support multiple applications pointing to one version.
ALTER TABLE routing_policy_versions ADD COLUMN published_at timestamptz;
ALTER TABLE guardrail_policy_versions ADD COLUMN published_at timestamptz;

-- Legacy guardrails retain their owner and existing uniqueness constraint.
-- PostgreSQL permits multiple shared definitions with no owner.
ALTER TABLE guardrail_policies ALTER COLUMN application_id DROP NOT NULL;
