-- 027: Router IRT v3 thay Jev; catalog chỉ còn 12 model của router.
-- 1. Mỗi hãng của router một provider, Gateway gọi thẳng API của hãng bằng key riêng:
--      irt_openai    https://api.openai.com/v1                                OPENAI_API_KEY
--      irt_google    https://generativelanguage.googleapis.com/v1beta         GEMINI_API_KEY
--      irt_anthropic https://api.anthropic.com/v1                             ANTHROPIC_API_KEY
--      irt_deepseek  https://api.deepseek.com/v1                              DEEPSEEK_API_KEY
--      irt_alibaba   https://dashscope-intl.aliyuncs.com/compatible-mode/v1   DASHSCOPE_API_KEY
--    Hãng chưa có key thì Gateway không nạp model của hãng đó, router không chọn tới.
-- 2. Thêm 12 model của router v3 (tên API, giá USD / 1 triệu token, có hỗ trợ tools hay không lấy từ
--    router/artifacts/registry/models.json).
-- 3. Tắt mọi model cũ (provider ngoài 5 provider trên). Bật lại được:
--    UPDATE models SET enabled = true WHERE id = '...'.
-- 4. Policy smart_routing: bỏ danh sách model/provider/fallback cũ (toàn model đã tắt) và ngưỡng
--    min_selection_probability của Jev. Router v3 tự chọn theo chế độ suy từ chiến lược của policy.
-- Thêm model mới về sau: đăng ký θ ở router (router/docs/them_model_moi.md) rồi thêm model cùng tên API
-- vào provider đúng hãng.

INSERT INTO providers (id, name, base_url, secret_ref, kind, status)
VALUES
    ('irt_openai', 'Router IRT · OpenAI', 'https://api.openai.com/v1', 'OPENAI_API_KEY', 'external', 'active'),
    ('irt_google', 'Router IRT · Google', 'https://generativelanguage.googleapis.com/v1beta', 'GEMINI_API_KEY', 'external', 'active'),
    ('irt_anthropic', 'Router IRT · Anthropic', 'https://api.anthropic.com/v1', 'ANTHROPIC_API_KEY', 'external', 'active'),
    ('irt_deepseek', 'Router IRT · DeepSeek', 'https://api.deepseek.com/v1', 'DEEPSEEK_API_KEY', 'external', 'active'),
    ('irt_alibaba', 'Router IRT · Alibaba', 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1', 'DASHSCOPE_API_KEY', 'external', 'active')
ON CONFLICT (id) DO NOTHING;

INSERT INTO models (id, provider_id, model_name, enabled, capabilities, display_name, description, metadata_source)
VALUES
    ('irt_anthropic-claude-haiku-5-5', 'irt_anthropic', 'claude-haiku-5-5', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'claude-haiku-5-5', 'Router IRT v3 model (anthropic)', 'irt_router_v3'),
    ('irt_alibaba-qwen-flash', 'irt_alibaba', 'qwen-flash', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'qwen-flash', 'Router IRT v3 model (alibaba)', 'irt_router_v3'),
    ('irt_google-gemini-3-1-flash-lite', 'irt_google', 'gemini-3.1-flash-lite', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gemini-3.1-flash-lite', 'Router IRT v3 model (google)', 'irt_router_v3'),
    ('irt_openai-gpt-5-6-luna', 'irt_openai', 'gpt-5.6-luna', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gpt-5.6-luna', 'Router IRT v3 model (openai)', 'irt_router_v3'),
    ('irt_deepseek-deepseek-v4-flash', 'irt_deepseek', 'deepseek-v4-flash', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'deepseek-v4-flash', 'Router IRT v3 model (deepseek)', 'irt_router_v3'),
    ('irt_google-gemini-4-hydrogen', 'irt_google', 'gemini-4-hydrogen', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gemini-4-hydrogen', 'Router IRT v3 model (google)', 'irt_router_v3'),
    ('irt_openai-gpt-6-2-sol', 'irt_openai', 'gpt-6.2-sol', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'gpt-6.2-sol', 'Router IRT v3 model (openai)', 'irt_router_v3'),
    ('irt_anthropic-claude-sonnet-5-5', 'irt_anthropic', 'claude-sonnet-5-5', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'claude-sonnet-5-5', 'Router IRT v3 model (anthropic)', 'irt_router_v3'),
    ('irt_google-gemini-4-neon', 'irt_google', 'gemini-4-neon', true, '{"chat": true, "text": true, "max_output_tokens": 8192, "function_calling": true}'::jsonb, 'gemini-4-neon', 'Router IRT v3 model (google)', 'irt_router_v3'),
    ('irt_anthropic-claude-opus-5-5', 'irt_anthropic', 'claude-opus-5-5', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'claude-opus-5-5', 'Router IRT v3 model (anthropic)', 'irt_router_v3'),
    ('irt_google-gemini-4-carbon', 'irt_google', 'gemini-4-carbon', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'gemini-4-carbon', 'Router IRT v3 model (google)', 'irt_router_v3'),
    ('irt_openai-gpt-6-2-astra', 'irt_openai', 'gpt-6.2-astra', true, '{"chat": true, "text": true, "max_output_tokens": 8192}'::jsonb, 'gpt-6.2-astra', 'Router IRT v3 model (openai)', 'irt_router_v3')
ON CONFLICT DO NOTHING;

INSERT INTO model_prices (model_id, effective_from, price_in, price_out)
SELECT v.model_id, v.effective_from, v.price_in, v.price_out
FROM (VALUES
    ('irt_anthropic-claude-haiku-5-5', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.1, 0.5),
    ('irt_alibaba-qwen-flash', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.05, 0.4),
    ('irt_google-gemini-3-1-flash-lite', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.25, 1.5),
    ('irt_openai-gpt-5-6-luna', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.2, 1.2),
    ('irt_deepseek-deepseek-v4-flash', TIMESTAMPTZ '2026-12-01 00:00:00+00', 0.3, 1.2),
    ('irt_google-gemini-4-hydrogen', TIMESTAMPTZ '2026-12-01 00:00:00+00', 1.5, 7.5),
    ('irt_openai-gpt-6-2-sol', TIMESTAMPTZ '2026-12-01 00:00:00+00', 2.0, 10.0),
    ('irt_anthropic-claude-sonnet-5-5', TIMESTAMPTZ '2026-12-01 00:00:00+00', 2.0, 10.0),
    ('irt_google-gemini-4-neon', TIMESTAMPTZ '2026-12-01 00:00:00+00', 4.0, 20.0),
    ('irt_anthropic-claude-opus-5-5', TIMESTAMPTZ '2026-12-01 00:00:00+00', 4.0, 20.0),
    ('irt_google-gemini-4-carbon', TIMESTAMPTZ '2026-12-01 00:00:00+00', 4.0, 20.0),
    ('irt_openai-gpt-6-2-astra', TIMESTAMPTZ '2026-12-01 00:00:00+00', 8.0, 40.0)
) AS v(model_id, effective_from, price_in, price_out)
WHERE EXISTS (SELECT 1 FROM models WHERE models.id = v.model_id)
ON CONFLICT DO NOTHING;

UPDATE models SET enabled = false
WHERE provider_id NOT IN ('irt_openai', 'irt_google', 'irt_anthropic', 'irt_deepseek', 'irt_alibaba')
  AND enabled = true;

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
