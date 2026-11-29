ALTER TABLE requests
    ADD COLUMN cache text CHECK (cache IN ('hit', 'miss', 'bypass')),
    ADD COLUMN cache_bypass_reason text CHECK (cache_bypass_reason IN (
        'disabled', 'egress_denied', 'preview', 'client', 'safety', 'pii', 'safety_check', 'store_unavailable'
    )),
    ADD COLUMN cache_source_request_id text,
    ADD CONSTRAINT requests_cache_metadata_check CHECK (
        ((cache IS NOT DISTINCT FROM 'bypass') = (cache_bypass_reason IS NOT NULL))
        AND ((cache IS NOT DISTINCT FROM 'hit') = (cache_source_request_id IS NOT NULL))
        AND (cache IS DISTINCT FROM 'hit' OR (
            cache_source_request_id <> id AND status = 'success' AND NOT fallback_used
            AND actual_model_id IS NOT NULL AND cost_usd IS NOT DISTINCT FROM 0 AND total_tokens IS NULL
        ))
    );

CREATE INDEX f03_activations_app_sequence_idx ON f03_activations (application_id, sequence DESC);
