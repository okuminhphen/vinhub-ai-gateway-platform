-- 030: Bật function_calling cho 5 model mạnh của Router IRT v3.
-- Migration 027 bỏ cờ này vì sổ model của router ghi supports_tools = false cho chúng. Giá trị false đó
-- không phải kết quả thử: cột tools_ok trong vendor_models.yaml để trống (chưa thử) và build_registry.py
-- đổi ô trống thành false. Sổ model đã sửa (ô trống = không chặn), nên catalog ghi lại cho khớp.
-- Chỉ đụng model do 027 thêm và chưa có cờ, để không ghi đè giá trị Admin đã tự chỉnh.

UPDATE models
SET capabilities = capabilities || '{"function_calling": true}'::jsonb
WHERE metadata_source = 'irt_router_v3'
  AND id IN (
      'irt_openai-gpt-6-2-sol',
      'irt_openai-gpt-6-2-astra',
      'irt_anthropic-claude-sonnet-5-5',
      'irt_anthropic-claude-opus-5-5',
      'irt_google-gemini-4-carbon'
  )
  AND NOT (capabilities ? 'function_calling');
