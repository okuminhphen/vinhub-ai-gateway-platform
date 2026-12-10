# Kết quả v3 (chốt 10/12/2026)

Bộ đoán v3: train trên 3.561 câu train của bộ viết lại đã sửa, IRT 2PL đạt/trượt, P hiệu chỉnh isotonic. Quy tắc λ, λ mỗi chế độ chọn trên OOF (`scripts/v3/lambda_isotonic.py`). Test: 304 câu, cả 12 model trả lời thật. % tiền so với dùng Carbon cho mọi câu.

## 1. Router theo 5 chế độ

| Chế độ | λ | % đúng / % tiền |
|---|---|---|
| sieu_tiet_kiem | 1,436 | 94,4 / 3,1 |
| tiet_kiem | 1,212 | 95,1 / 3,8 |
| can_bang | 0,275 | 96,7 / 13,0 |
| dam_bao | 0,355 (sàn 0,90) | 97,0 / 16,7 |
| dam_bao_cao | 0,100 (sàn 0,98) | 98,4 / 43,7 |

Chạy qua chính dịch vụ (`scripts/v3/e2e_test_service.py`), cùng thứ tự chế độ: có metadata 94,7/4,0 · 95,4/4,6 · 96,4/14,1 · 97,0/16,8 · 98,4/43,7; không metadata (như gateway P-135) 93,4/3,6 · 94,4/4,3 · 95,1/13,7 · 96,1/16,5 · 98,4/44,1.

## 2. Model dùng một mình

| Model | % đúng / % tiền |
|---|---|
| claude-haiku-5-5 | 90,1 / 1,7 |
| qwen-flash | 75,7 / 2,4 |
| gpt-5.6-luna | 92,8 / 7,6 |
| gemini-3.1-flash-lite | 84,9 / 7,7 |
| gemini-4-hydrogen | 97,7 / 28,9 |
| deepseek-v4-flash | 94,4 / 33,4 |
| gpt-6.2-sol | 97,4 / 34,7 |
| claude-sonnet-5-5 | 95,7 / 39,9 |
| gemini-4-neon | 98,7 / 82,4 |
| claude-opus-5-5 | 98,7 / 86,3 |
| gemini-4-carbon | 98,4 / 100,0 |
| gpt-6.2-astra | 98,0 / 116,5 |

Router đúng bằng Hydrogen (97,7 %) với 18,6 % tiền. Mức trần (chọn đúng model cho từng câu): 100 % đúng, 3,6 % tiền.

## 3. Bộ đoán

- Log-loss trên ô: OOF 0,276 (ECE 0,002), test 0,206.
- Đúng nhóm: OOF 97,2 %, test 94,1 %, 480 câu tự nhiên 68,3 % (Biến đổi 30 %, Kiến thức 55 % là hai nhóm yếu).
- Độ khó b: tương quan 0,46 với b thật trên OOF; câu khó bị đoán dễ hơn. Đây là giới hạn chính.

## 4. Đã thử, không dùng

- Độ bất định σ_b thay isotonic: kém hơn trên test, bỏ.
- Sửa đầu ra b (ánh xạ đơn điệu, kéo giãn): không giúp chọn model.
