-- 031: Bật structured_output cho các model của Router IRT.
-- Gateway nay nhận response_format, và bộ lọc chỉ giữ model có cờ này; thiếu cờ thì mọi request JSON báo NO_ROUTE.
-- Theo tài liệu hãng: OpenAI và Gemini nhận json_object, json_schema; Claude chỉ nhận json_schema strict;
-- DeepSeek và qwen-flash chỉ nhận json_object. LiteLLMProvider đổi phần hãng không nhận thành câu hướng dẫn.
-- Chỉ đụng model do 027 thêm và chưa có cờ, để không ghi đè giá trị Admin đã tự chỉnh.

UPDATE models
SET capabilities = capabilities || '{"structured_output": true}'::jsonb
WHERE metadata_source = 'irt_router_v3'
  AND NOT (capabilities ? 'structured_output');
