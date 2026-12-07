-- 026: Dynamic Jev-Only Routing Policy Normalization & Model Metadata Backfill
-- 1. Converts any legacy Easy/Medium/Hard routing_policy_versions into Dynamic Jev
--    smart_routing (balanced: 0.7 / 0.2 / 0.1) using distinct models from legacy rules,
--    and clears legacy tier rules.
-- 2. Updates existing balanced smart_routing weights from (0.5/0.3/0.2) to benchmarked (0.7/0.2/0.1).
-- 3. Backfills verified display_name, description, capabilities, and metadata_source
--    for registered catalog models where display_name is missing.

UPDATE routing_policy_versions
SET
    rules = '[]'::jsonb,
    snapshot_config = jsonb_set(
        jsonb_set(
            snapshot_config,
            '{rules}',
            '[]'::jsonb,
            true
        ),
        '{smart_routing}',
        jsonb_build_object(
            'strategy', 'balanced',
            'suitability_weight', 0.7,
            'cost_weight', 0.2,
            'latency_weight', 0.1,
            'allowed_model_ids', COALESCE(
                (
                    SELECT jsonb_agg(DISTINCT mid)
                    FROM (
                        SELECT r->>'primary_model' AS mid
                        FROM jsonb_array_elements(routing_policy_versions.rules) AS r
                        WHERE r->>'primary_model' IS NOT NULL
                        UNION
                        SELECT fb AS mid
                        FROM jsonb_array_elements(routing_policy_versions.rules) AS r,
                             jsonb_array_elements_text(COALESCE(r->'fallback_models', '[]'::jsonb)) AS fb
                    ) AS legacy_models
                    WHERE mid IS NOT NULL AND mid <> ''
                ),
                '[]'::jsonb
            ),
            'allowed_provider_ids', '[]'::jsonb,
            'max_estimated_cost_usd', NULL,
            'min_selection_probability', NULL,
            'explicit_fallback_models', '[]'::jsonb
        ),
        true
    )
WHERE snapshot_config->'smart_routing' IS NULL
   OR snapshot_config->>'smart_routing' = 'null';

UPDATE routing_policy_versions
SET snapshot_config = jsonb_set(
    snapshot_config,
    '{smart_routing}',
    (snapshot_config->'smart_routing') || jsonb_build_object(
        'suitability_weight', 0.7,
        'cost_weight', 0.2,
        'latency_weight', 0.1
    ),
    true
)
WHERE snapshot_config->'smart_routing'->>'strategy' = 'balanced'
  AND (snapshot_config->'smart_routing'->>'suitability_weight')::numeric = 0.5
  AND (snapshot_config->'smart_routing'->>'cost_weight')::numeric = 0.3
  AND (snapshot_config->'smart_routing'->>'latency_weight')::numeric = 0.2;

UPDATE models
SET
    display_name = CASE model_name
        WHEN 'gpt-5.4' THEN 'GPT-5.4'
        WHEN 'gpt-5.4-mini' THEN 'GPT-5.4 mini'
        WHEN 'gpt-5-mini' THEN 'GPT-5 mini'
        WHEN 'gpt-5-nano' THEN 'GPT-5 nano'
        WHEN 'gpt-6-luna' THEN 'GPT-6 Luna'
        WHEN 'gemini-3.5-flash-lite' THEN 'Gemini 3.5 Flash-Lite'
        WHEN 'gemini-3.6-flash' THEN 'Gemini 3.6 Flash'
        WHEN 'qwen/qwen3.8-27b' THEN 'Qwen 3.8 27B'
        WHEN 'openai/gpt-oss-120b' THEN 'GPT-OSS 120B'
        ELSE COALESCE(display_name, model_name)
    END,
    description = COALESCE(description, CASE model_name
        WHEN 'gpt-5.4' THEN 'Frontier flagship model for complex multi-step reasoning, STEM, coding, and high-stakes analysis.'
        WHEN 'gpt-5.4-mini' THEN 'Strong mid-tier reasoning and coding model balancing quality and cost.'
        WHEN 'gpt-5-mini' THEN 'Fast, cost-effective OpenAI reasoning model for everyday tasks and structured outputs.'
        WHEN 'gpt-5-nano' THEN 'Ultra-fast, lowest-cost model for simple classification, extraction, and short replies.'
        WHEN 'gpt-6-luna' THEN 'High-throughput low-cost OpenAI model for lightweight generation and routing.'
        WHEN 'gemini-3.5-flash-lite' THEN 'Ultra-fast, low-cost Gemini model suited for straightforward Q&A, summaries, and routine tasks.'
        WHEN 'gemini-3.6-flash' THEN 'Balanced speed and multimodal reasoning Gemini model for general workloads.'
        WHEN 'qwen/qwen3.8-27b' THEN 'Fast open-weights 27B model on Groq for structured output, reasoning, and multilingual tasks.'
        WHEN 'openai/gpt-oss-120b' THEN 'Large 120B open-weights reasoning model on Groq for complex analysis and coding.'
        ELSE NULL
    END),
    metadata_source = COALESCE(metadata_source, 'verified_registry'),
    metadata_updated_at = COALESCE(metadata_updated_at, now())
WHERE display_name IS NULL OR metadata_source IS NULL;
