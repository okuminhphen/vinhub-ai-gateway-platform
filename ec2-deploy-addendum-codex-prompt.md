# Bổ sung cho prompt Demo Day EC2: sau review PR #121

Claude đã review PR #121 (`release/ec2-demo-jobs`, `8cf1182`) và **đạt**. Merge #121 vào `develop` qua GitHub (merge commit, không `--admin`). Các mục dưới đây bổ sung cho phần 3 và phần 4 của `ec2-demo-day-codex-prompt.md`. Vẫn chỉ làm phần 3 khi Phụng nhắn "deploy".

## Phần 3: kiểm tra bắt buộc trước `up`

Bộ compose trong repo được viết lại từ file trên EC2. Nếu tên project, tên volume hoặc cấu hình service lệch với bản đang chạy, `up` có thể tạo DB rỗng hoặc dựng lại container ngoài dự kiến. Trước khi chạy `up`:

1. `docker volume ls` phải thấy volume PostgreSQL và Redis đang được container hiện tại dùng (`docker inspect` container postgres, xem mục Mounts). Đó phải đúng là volume mà bộ compose mới sẽ gắn (`smartroute_postgres-data`, `smartroute_redis-data`). Nếu khác tên, DỪNG và báo.
2. So `docker compose config` của bộ file cũ trên EC2 với bộ file mới, cùng file env và cùng tag image cũ. Chỉ được khác ở service `jobs`. Mọi khác biệt khác (mạng, port, volume, biến môi trường, mount nginx) phải liệt kê. Gặp khác biệt chưa giải thích được thì DỪNG.
3. Chọn lúc không có người dùng thật đang dùng. Migration `018` cần khóa độc quyền trên `requests`.
4. Sau `up`: tên volume và số request hoặc trace trong DB phải giữ như trước deploy (đếm bằng SELECT trước và sau).

## Phần 3: biến F01 trên EC2

Đặt giống backend dev đang chạy `policy_v23`, trừ `F01_CLASSIFIER_PROVIDER_ID`. Dev dùng provider `local_demo_openai`, còn EC2 giữ ID provider OpenAI của production.

| Biến | EC2 hiện tại | Đặt thành |
| --- | --- | --- |
| `F01_CLASSIFIER_MODEL` | `gpt-4o-mini` | `gpt-6-luna` |
| `F01_CLASSIFIER_PROMPT_VERSION` | `v1` | đúng giá trị dev (theo khảo sát của bạn là `v2`) |
| `F01_REQUEST_TIMEOUT_MS` | 20000 | 60000 |
| `F01_ATTEMPT_TIMEOUT_MS` | 8000 | 24000 |
| `F01_MAX_COST_USD` | 0.01 | 0.03 |
| `F01_MAX_OUTPUT_TOKENS` | 2048 | 1536 |
| `F01_GENERATOR_REASONING_EFFORT` | mặc định | `none` |

Giá classifier (`F01_CLASSIFIER_PRICE_IN`/`OUT`) lấy theo dev. Kiểm production gọi được `gpt-6-luna` bằng key OpenAI của production (probe một lượt, chi phí nhỏ, ghi lại). Nếu không gọi được, DỪNG, đừng tự đổi sang classifier khác.

## Phần 4: giá catalog trước khi tạo policy

Đổi giá catalog làm snapshot policy đổi, nên phải chốt giá **trước** khi tạo policy và chạy hồi quy trên production.

- Gemini 3.5 Flash-Lite: **Phụng đã duyệt ngày 05/12** đổi thành 0,30/2,50 USD mỗi triệu token input/output. Đây là giá Standard đã xác minh ngày 02/12 và đã dùng trong báo cáo Pair 2. Làm sau khi deploy xong và trước khi tạo policy demo.
- GPT-OSS 120B: KHÔNG tự đổi. Ghi giá đang niêm yết trên trang Groq kèm thời điểm xem, để Phụng đối chiếu với giá của tài khoản rồi quyết.

Cập nhật giá qua API hoặc màn catalog F03, không UPDATE thẳng DB. Ghi giá cũ, giá mới và thời điểm đổi trong báo cáo.

## Phần 5: thời gian chờ cảnh báo

Với cửa sổ 1 giờ, cảnh báo hiện sau khoảng 10–75 phút. Diễn tập phải xong trước giờ demo ít nhất 2 giờ, để cảnh báo đã có sẵn trên dashboard. Giữ ngưỡng thấp tới hết buổi demo, trừ khi Phụng nói khác. Ghi giờ UTC của cửa sổ đã sinh cảnh báo vào runbook.
