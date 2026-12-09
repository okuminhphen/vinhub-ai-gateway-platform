## Tóm tắt

Thêm chế độ định tuyến nhị phân và quy trình dev → public-test có khóa ngưỡng cho runner benchmark Jev, kèm kết quả đo live ngày 08/12/2026 trên hai cặp model.

Phạm vi chỉ gồm `eval/`, `prompts/` và `docs/`. Không đổi `src/`, `migrations/` hay `client/`, nên hành vi Gateway không thay đổi.

## Thay đổi

- **Chế độ định tuyến mới trong `eval/run_jev_public_benchmark.py`:** `choice_suitability` (chỉ hỏi năng lực, kèm tỷ lệ đúng đo trên dev) và `binary_escalation` (hỏi Jev xác suất model rẻ trả lời đúng, leo thang khi thấp hơn ngưỡng). Prompt nhị phân nằm ở `prompts/jev_binary_escalation.md`.
- **Quét ngưỡng trên dev:** τ từ 0,05 đến 0,95, tính AUC cho nhãn "model rẻ sai" và bootstrap ghép cặp 95% so với random có cùng số lượt gọi model mạnh. Cổng dev (AUC > 0,60 và hơn random) khóa một ngưỡng cho public-test; runner từ chối public-test khi cấu hình lệch với khóa.
- **Tái sử dụng ma trận câu trả lời:** `--reuse-strong-from`, `--reuse-gemini-from`, `--reuse-cheap-from`. Nhánh tái sử dụng không cần API key và không gọi nhà cung cấp.
- **`--lock-margin {5,3}`:** chọn mốc chất lượng dùng để khóa ngưỡng. Mặc định 5 giữ nguyên cấu hình và hash khóa của các lượt đã chạy.
- **Báo cáo dev** ghi rõ khi model rẻ một mình đã thỏa mốc chất lượng.
- **`docs/ROUTING_BENCHMARK.md`:** hướng dẫn chạy, bảng kết quả, và đăng ký trước mốc 3 pp cho cặp Flash-Lite (commit trước lượt gọi Jev đầu tiên của cặp đó).

## Kết quả đo

Mô tả model `production`, Jev `jev-1.14.0`, GPT-5.4 `reasoning_effort=low`. "Hơn random" là chênh lệch độ chính xác so với random cùng số lượt gọi model mạnh, bootstrap 95%.

### Cặp `gpt-4o-mini` ↔ `gpt-5.4`, binary tại τ = 0,70

| Tập | Số ca | Luôn rẻ | Luôn mạnh | Binary | % gọi mạnh | % chi phí | AUC | Hơn random (pp) | Kết quả |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|:---:|
| MMLU-Pro dev | 120 | 42,50% | 86,67% | 82,50% | 87,5% | 99,1% | 0,662 | +1,35 [−1,67, +4,27] | Cổng dev mở |
| MATH-500 dev | 100 | 63,00% | 83,00% | 79,00% | 39,0% | 68,7% | 0,812 | +8,20 [+3,70, +12,52] | Cổng dev mở |
| MMLU-Pro public-test | 300 | 36,33% | 85,00% | 78,33% | 84,0% | 97,0% | 0,605 | +1,12 [−1,05, +3,45] | **FAIL** |
| MATH-500 public-test | 400 | 72,75% | 89,00% | 85,75% | 37,8% | 69,1% | 0,777 | +6,87 [+4,73, +9,06] | Tiêu chí thống kê thỏa |

### Cặp production `gemini-3.5-flash-lite` ↔ `gpt-5.4`, `--lock-margin 3`

| Tập | Số ca | Luôn rẻ | Luôn mạnh | Binary tại τ\* | % gọi mạnh | % chi phí | AUC | Hơn random (pp) | Cổng dev |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|:---:|
| MMLU-Pro dev | 120 | 80,83% | 86,67% | 84,17% (τ = 0,85) | 35,8% | 76,0% | 0,724 | +1,24 [−0,75, +3,60] | Mở |
| MATH-500 dev | 100 | 81,00% | 83,00% | 81,00% (τ = 0,05) | 0,0% | 24,4% | 0,611 | +0,00 | Dừng |

MMLU-Pro public-test (300 ca, ngưỡng khóa 0,85): binary đạt 82,67% ở 73,8% chi phí, gọi model mạnh 32,7% số ca, AUC 0,646, hơn random +0,81 [−1,29, +2,91] → **FAIL**. Luôn Flash-Lite đạt 80,33% ở 20,0% chi phí. MATH-500 public-test không chạy vì cổng dev dừng.

Kết luận cho cặp production: chưa có biến thể Jev nào cho mức cải thiện phân biệt được với random, nên PR này không đề xuất đổi router trong `src/`.

## Điều cần biết khi review

- **MATH-500 public-test ghi nhãn `INSUFFICIENT_DATA`.** Đối chứng `fixed gemini-3.5-flash-lite` không thu được vì key Gemini hết hạn mức miễn phí 500 request/ngày. `fixed_gemini.jsonl` của lượt đó có 141 dòng lỗi 429 thật và 259 dòng thêm tay ghi `not_run:`. Báo cáo giữ nguyên như runner sinh ra; tiêu chí đăng ký trước (cận dưới bootstrap lớn hơn 0) được thỏa.
- **Hạn chế chưa sửa:** khi model rẻ là `gpt-4o-mini`, `collect-jev` đòi đủ ma trận đối chứng Gemini kể cả khi chạy `--arms cheap,strong`. Logic cổng không đổi trong PR này.
- **File `.jsonl` từng ca không nằm trong PR** (theo `.gitignore`). Bốn file mỗi thư mục kết quả là `REPORT.md`, `report.json`, `profile.json`, `routing_experiment.json`.
- **Public-test đã dùng xong** cho cặp `gpt-4o-mini` (MMLU-Pro, MATH-500) và cặp Flash-Lite (MMLU-Pro). Không chọn lại ngưỡng rồi chạy lại trên các tập đó.

## Kiểm thử

Chạy trên nhánh sau khi merge `origin/develop` (`5325151`):

- `python -m pytest eval/test_jev_public_benchmark.py -q` → **15 passed** (12 test cũ không sửa, 3 test mới cho `--reuse-cheap-from`, `--lock-margin` và trường hợp model rẻ đã thỏa mốc).
- `python -m pytest tests/ -q` → **1455 passed, 153 skipped** (các test PostgreSQL bị bỏ qua vì thiếu `P135_TEST_POSTGRES_URL`).
- `ruff check eval/ prompts/` → sạch.
- `python scripts/check_local.py --only lint` → **FAIL 1 lỗi ở `src/main.py`** (thứ tự import của `trace_simulation`). Lỗi này có sẵn trên `origin/develop` và file đó giống hệt `develop` trong nhánh này.

Kiểm tra không tốn tiền:

- `lock_sha256` của hai lượt public-test đã chạy không đổi khi tính lại bằng mã mới.
- Chạy `--mode mock` trọn vòng dev → public-test cho cặp Flash-Lite với `--lock-margin 3`.
- `collect-fixed --mode live` với hai cờ reuse và không có API key: chép đúng 97/104 (MMLU-Pro dev), 81/83 (MATH-500 dev), 241/255 (MMLU-Pro public-test), 0 lượt gọi; ma trận Flash-Lite hỏng của MATH-500 public-test bị từ chối.

Chi phí live của toàn bộ phép đo: khoảng 0,41 USD.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
