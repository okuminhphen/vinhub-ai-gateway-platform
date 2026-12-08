-- 028: Bổ sung hai model của router IRT v1 bản final (github.com/devouring-blade/irt-router) mà 027 chưa có.
--   gemini-4-neon  (google, có tools)   4 / 20 USD / 1 triệu token
--   gpt-6.2-astra  (openai, không tools) 8 / 40 USD / 1 triệu token
-- Tên API và giá lấy từ artifacts/registry/models.json của router (price_in_per_1m, price_out_per_1m,
-- capabilities.supports_tools). Đi qua provider llm_gateway như các model khác của router.

INSERT INTO models (id, provider_id, model_name, enabled, capabilities, display_name, description, metadata_source)
VALUES
    ('llm_gateway-gemini-4-neon', 'llm_gateway', 'gemini-4-neon', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gemini-4-neon', 'Router IRT v1 candidate (google) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-gpt-6-2-astra', 'llm_gateway', 'gpt-6.2-astra', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'gpt-6.2-astra', 'Router IRT v1 candidate (openai) via LLM gateway', 'irt_router_v1')
ON CONFLICT DO NOTHING;

INSERT INTO model_prices (model_id, effective_from, price_in, price_out)
SELECT v.model_id, v.effective_from, v.price_in, v.price_out
FROM (VALUES
    ('llm_gateway-gemini-4-neon', TIMESTAMPTZ '2026-12-01 00:00:00+00', 4.0, 20.0),
    ('llm_gateway-gpt-6-2-astra', TIMESTAMPTZ '2026-12-01 00:00:00+00', 8.0, 40.0)
) AS v(model_id, effective_from, price_in, price_out)
WHERE EXISTS (SELECT 1 FROM models WHERE models.id = v.model_id)
ON CONFLICT DO NOTHING;
