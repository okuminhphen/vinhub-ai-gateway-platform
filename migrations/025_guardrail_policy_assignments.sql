ALTER TABLE guardrail_active_policy ADD COLUMN policy_id text;

UPDATE guardrail_active_policy AS active
SET policy_id = versions.policy_id
FROM guardrail_policy_versions AS versions
WHERE active.version = versions.version;

ALTER TABLE guardrail_policy_versions
    ADD CONSTRAINT guardrail_policy_versions_policy_version_key UNIQUE (policy_id, version);

ALTER TABLE guardrail_active_policy
    ALTER COLUMN policy_id SET NOT NULL,
    DROP CONSTRAINT guardrail_active_policy_pkey,
    DROP CONSTRAINT guardrail_active_policy_version_fkey,
    ADD PRIMARY KEY (application_id, policy_id),
    ADD CONSTRAINT guardrail_active_policy_policy_version_fkey
        FOREIGN KEY (policy_id, version) REFERENCES guardrail_policy_versions(policy_id, version) ON DELETE RESTRICT;

ALTER TABLE guardrail_activations
    DROP CONSTRAINT guardrail_activations_action_check,
    ADD CONSTRAINT guardrail_activations_action_check CHECK (action IN ('activate', 'rollback', 'detach'));
