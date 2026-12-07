-- 027: Router IRT v1 thay hẳn Jev.
-- 1. Thêm provider llm_gateway (gateway LLM tương thích OpenAI) và các model mà router IRT v1 chọn được.
--    base_url chỉ là nhãn: URL thật lấy từ LLM_GATEWAY_BASE_URL, key từ LLM_GATEWAY_API_KEY.
--    gemini-4-neon chưa có tên API nên chưa thêm. Giá: USD / 1 triệu token.
-- 2. Tắt mọi model cũ (provider khác llm_gateway): chỉ dùng danh sách model của router.
--    Bật lại được: UPDATE models SET enabled = true WHERE id = '...'.
-- 3. Policy smart_routing: bỏ danh sách model/provider/fallback cũ (toàn là model đã tắt) và xóa
--    min_selection_probability (trường này nay là τ riêng của policy; giá trị cũ là ngưỡng của Jev).
-- Thêm model mới về sau: đăng ký θ ở router rồi thêm model cùng tên API vào provider llm_gateway.

INSERT INTO providers (id, name, base_url, secret_ref, kind, status)
VALUES ('llm_gateway', 'LLM Gateway (router IRT v1)', 'llm-gateway://env', 'LLM_GATEWAY_API_KEY', 'external', 'active')
ON CONFLICT (id) DO NOTHING;

INSERT INTO models (id, provider_id, model_name, enabled, capabilities, display_name, description, metadata_source)
VALUES
    ('llm_gateway-claude-haiku-5-5', 'llm_gateway', 'claude-haiku-5-5', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'claude-haiku-5-5', 'Router IRT v1 candidate (anthropic) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-qwen-flash', 'llm_gateway', 'qwen-flash', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'qwen-flash', 'Router IRT v1 candidate (alibaba) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-gemini-3-1-flash-lite', 'llm_gateway', 'gemini-3.1-flash-lite', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gemini-3.1-flash-lite', 'Router IRT v1 candidate (google) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-gpt-5-6-luna', 'llm_gateway', 'gpt-5.6-luna', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gpt-5.6-luna', 'Router IRT v1 candidate (openai) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-deepseek-v4-flash', 'llm_gateway', 'deepseek-v4-flash', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'deepseek-v4-flash', 'Router IRT v1 candidate (deepseek) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-gemini-4-hydrogen', 'llm_gateway', 'gemini-4-hydrogen', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gemini-4-hydrogen', 'Router IRT v1 candidate (google) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-gpt-6-2-sol', 'llm_gateway', 'gpt-6.2-sol', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'gpt-6.2-sol', 'Router IRT v1 candidate (openai) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-claude-sonnet-5-5', 'llm_gateway', 'claude-sonnet-5-5', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'claude-sonnet-5-5', 'Router IRT v1 candidate (anthropic) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-claude-opus-5-5', 'llm_gateway', 'claude-opus-5-5', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'claude-opus-5-5', 'Router IRT v1 candidate (anthropic) via LLM gateway', 'irt_router_v1'),
    ('llm_gateway-gemini-4-carbon', 'llm_gateway', 'gemini-4-carbon', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'gemini-4-carbon', 'Router IRT v1 candidate (google) via LLM gateway', 'irt_router_v1')
ON CONFLICT DO NOTHING;

INSERT INTO model_prices (model_id, effective_from, price_in, price_out)
SELECT v.model_id, v.effective_from, v.price_in, v.price_out
FROM (VALUES
    ('llm_gateway-claude-haiku-5-5', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.1, 0.5),
    ('llm_gateway-qwen-flash', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.05, 0.4),
    ('llm_gateway-gemini-3-1-flash-lite', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.25, 1.5),
    ('llm_gateway-gpt-5-6-luna', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.2, 1.2),
    ('llm_gateway-deepseek-v4-flash', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.3, 1.2),
    ('llm_gateway-gemini-4-hydrogen', TIMESTAMPTZ '2026-12-01 00:00:00+00', 1.5, 7.5),
    ('llm_gateway-gpt-6-2-sol', TIMESTAMPTZ '2026-12-01 00:00:00+00', 2.0, 10.0),
    ('llm_gateway-claude-sonnet-5-5', TIMESTAMPTZ '2026-12-01 00:00:00+00', 2.0, 10.0),
    ('llm_gateway-claude-opus-5-5', TIMESTAMPTZ '2026-12-01 00:00:00+00', 4.0, 20.0),
    ('llm_gateway-gemini-4-carbon', TIMESTAMPTZ '2026-12-01 00:00:00+00', 4.0, 20.0)
) AS v(model_id, effective_from, price_in, price_out)
WHERE EXISTS (SELECT 1 FROM models WHERE models.id = v.model_id)
ON CONFLICT DO NOTHING;

UPDATE models SET enabled = false
WHERE provider_id <> 'llm_gateway' AND enabled = true;

UPDATE routing_policy_versions
SET snapshot_config = jsonb_set(
    snapshot_config,
    '{smart_routing}',
    (snapshot_config->'smart_routing') || jsonb_build_object(
        'allowed_model_ids', '[]'::jsonb,
        'allowed_provider_ids', '[]'::jsonb,
        'explicit_fallback_models', '[]'::jsonb,
        'min_selection_probability', NULL
    ),
    true
)
WHERE jsonb_typeof(snapshot_config->'smart_routing') = 'object';
