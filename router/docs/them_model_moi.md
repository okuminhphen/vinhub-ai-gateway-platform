# Thêm model mới vào sổ

Mục tiêu: ước lượng năng lực `θ[m, g]` của model mới trên 6 nhóm hành vi **mà không train lại bộ đoán**, rồi ghi vào sổ. Tham số câu hỏi `(a, b)` giữ cố định; model mới chỉ cần làm một tập **câu mốc** đã chọn sẵn.

Thời gian làm: khoảng 1–2 giờ chờ API. Tiền: mode `full` ước tính 0,2–0,9 USD cho model giá tầm Luna/Flash (bước `plan` in số cụ thể theo giá bạn khai), cộng ~115 lượt giám khảo cho câu `llm_judge`/`ifeval`.

## 0. Chuẩn bị khóa

Sao chép `.env.example` thành `.env`, điền **một trong hai**:

- khóa riêng từng hãng (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`, `DASHSCOPE_API_KEY`), điểm cuối tương thích OpenAI khai trong `configs/providers.yaml`;
- hoặc một gateway tương thích OpenAI dùng chung: `GATEWAY_BASE_URL` + `GATEWAY_API_KEY` (ưu tiên hơn khóa riêng nếu đặt).

Giám khảo chéo hãng (`configs/judges.yaml`) cần khóa của hãng giám khảo: trả lời của Anthropic do Gemini chấm, các hãng khác do Claude Opus chấm. Chỉ cần khi có câu `llm_judge`/`ifeval` trong tập mốc (mặc định có).

`code_tests` cần Docker đang chạy (sandbox `--network none`, 512 MB, 1 CPU). `sql_exec` cần 6 file SQLite trong `data/benchmark/sql_dbs/`.

## 1. Lập kế hoạch (miễn phí)

```powershell
irt-router add-model plan --name gpt-6.3-nova --api-model gpt-6.3-nova --vendor openai --price-in 1.25 --price-out 10 --mode full
```

| `--mode` | Câu / nhóm | Tổng | SD θ dự kiến |
|---|---|---|---|
| `quick` | 20 | 120 | ≈ 0,44 (chỉ để xem nhanh, không qua gate) |
| `full` (mặc định) | 55 | 330 | ≈ 0,33 |
| `precise` | 100 | 600 | ≈ 0,27 |

Câu mốc chọn từ 3.561 câu train, mỗi nhóm trải đều theo độ khó `b` (dãy van der Corput trên phân vị), seed cố định nên hai lần `plan` cùng mode cho cùng tập câu. Kết quả ghi vào `data/work/<name>/`:

- `plan.json`: tên, giá, số câu theo nhóm và theo loại chấm, **ước tính chi phí** (token trung bình của 4 model mốc × giá bạn khai, kèm khoảng thấp–cao), số lượt giám khảo, số lần chạy sandbox;
- `anchor_ids.txt`, `anchor_requests.jsonl`: các request sẽ gửi.

Đọc `cost_estimate` rồi mới sang bước 2.

## 2. Chạy model trên câu mốc (tốn tiền)

```powershell
irt-router add-model run --name gpt-6.3-nova                        # dry-run: in lại ước tính, không gọi
irt-router add-model run --name gpt-6.3-nova --i-have-approval --concurrency 4
```

Mỗi dòng `responses.jsonl`: `item_id`, `response` (văn bản hoặc tool_calls), `prompt_tokens`, `completion_tokens`, `ttfat_s` (thời gian tới token đầu, đo bằng stream), `latency_s`, `error`. Chạy lại cùng lệnh sẽ **tiếp tục** từ câu chưa xong. `--limit 10` để thử vài câu trước.

## 3. Chấm

```powershell
irt-router add-model grade --name gpt-6.3-nova                      # chấm bằng code; câu cần giám khảo để passed=null
irt-router add-model grade --name gpt-6.3-nova --judge --i-have-approval   # gọi giám khảo cho llm_judge / ifeval
```

Ra `graded.jsonl`: `item_id`, `kind`, `passed` (true/false/null), `detail`. Câu `passed=null` bị bỏ khi fit (in trong `dropped`).

## 4. Ước lượng θ

```powershell
irt-router add-model fit --name gpt-6.3-nova
```

MAP với `a, b` cố định từ `irt_params.json`; prior `θ_chung ~ N(0,1)`, `δ_g ~ N(0, 0,5)`; SD theo Laplace (nghịch đảo Hessian). `fit.json` có `theta`, `theta_sd`, `per_group` (n, tỉ lệ đúng thô, cờ SD cao), `flagged_groups`.

## 5. Regression gate

```powershell
irt-router add-model gate --name gpt-6.3-nova                       # offline
irt-router add-model run-test --name gpt-6.3-nova --i-have-approval # tùy chọn: chạy 304 câu test (~ cùng tiền với bước 2)
irt-router add-model grade --name gpt-6.3-nova --responses-file responses_test.jsonl --out-file graded_test.jsonl --judge --i-have-approval
irt-router add-model gate --name gpt-6.3-nova --gate-mode test
```

| Kiểm | Điều kiện đạt |
|---|---|
| SD θ mỗi nhóm | ≤ 0,35 |
| Số câu mỗi nhóm | ≥ 15 |
| Mô phỏng 5 chế độ trên 304 câu test (chèn model mới vào thứ tự giá, P từ θ mới và tham số câu test) | in tỉ lệ model mới được chọn ở mỗi chế độ |
| `--gate-mode test` (có đúng/sai thật của model mới trên test) | % đúng của router không giảm > 0,5 điểm **và** tiền không tăng ở cả 5 chế độ so với sổ hiện tại |

`verdict` nói rõ đạt/không và vì sao. Gate offline chỉ "sơ bộ ổn": chưa biết model mới trả lời đúng hay sai trên test.

## 6. Ghi sổ và bật

```powershell
irt-router add-model register --name gpt-6.3-nova                   # enabled=false
irt-router add-model enable   --name gpt-6.3-nova
```

`register` ghi θ, SD, giá, `cost_per_request_usd` (token trung bình × giá; dùng token thật của model mới nếu đã chạy), `latency` lấy **đo thật** từ `responses.jsonl` (`source: measured`, TTFT trung vị và token/giây), `source: added`, ngày giờ. Sổ được ghi atomic và `registry_version` đổi.

Dịch vụ đang chạy: `POST /admin/reload` (Bearer token) để nạp sổ mới, không cần khởi động lại. Tắt khẩn: `irt-router add-model disable --name ...` rồi reload.

## Đo độ trễ thật cho model đã có

Độ trễ của 12 model trong sổ hiện là **ước tính** (`latency.source: estimated`). Để có số đo trên hạ tầng và khóa của bạn, chạy chính 304 câu test:

```powershell
irt-router add-model plan     --name chat-gpt-6.2-sol --api-model gpt-6.2-sol --vendor openai --price-in 1.75 --price-out 14
irt-router add-model run-test --name chat-gpt-6.2-sol --i-have-approval
```

`responses_test.jsonl` có `ttfat_s` và `latency_s` từng câu; `register` sẽ ghi `latency.source: measured`. Ước tính cho đủ 12 model × 304 câu khoảng 10 USD, bốn model đắt (Astra, Carbon, Opus, Neon) chiếm ~7 USD; `run-test` không có `--i-have-approval` chỉ in ước tính.

## Vì sao không cần train lại

Bộ đoán học `(a, b, nhóm)` của **câu hỏi**, không học gì về model. Model mới chỉ thêm một hàng `θ` vào sổ. Điều kiện ngầm: model mới có hồ sơ năng lực "cùng dạng" với 12 model đã fit (giỏi hơn ở câu dễ hơn). Nếu `fit.json` báo `flagged_groups` hoặc tỉ lệ đúng thô không đơn điệu theo `b`, tăng `--mode precise` hoặc xem lại bộ chấm cho model đó.
