ALTER TABLE f05_configs ADD COLUMN approved_by text;
ALTER TABLE f03_activations ADD COLUMN reason text;

CREATE INDEX f05_runs_regression_policy_created_idx
    ON f05_runs ((payload #>> '{request,policy_version}'), created_at DESC, run_id DESC)
    WHERE payload #>> '{request,kind}' = 'regression';
