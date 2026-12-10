# Kết quả router v3 (bản cuối, 10/12/2026)

- Dữ liệu: một bộ, `data/benchmark/requests.jsonl` (3.561 train + 304 test); 480 câu tự nhiên chỉ để đo phân nhóm.
- Request chuẩn OpenAI, **không metadata** (không `domain`, `use_case`).
- Bộ đoán: e5-small + PCA-64 + 24 đặc trưng + LightGBM, IRT 2PL đạt/trượt, P hiệu chỉnh isotonic.
- 5 chế độ chọn trên OOF (`scripts/v3/chia_muc.py`), quy tắc λ.
- Số dưới đo qua chính dịch vụ (`scripts/v3/e2e_test_service.py`, `scripts/v3/bao_cao_cuoi.py`). 100 % tiền = dùng Carbon cho mọi câu.

Bảng đầy đủ (model đơn, 5 chế độ, so ở cùng mức tiền): [`bang_ket_qua.html`](bang_ket_qua.html).

## 5 chế độ

| Chế độ | λ | % đúng / % tiền |
|---|---|---|
| sieu_tiet_kiem | 33,66 | 92,4 / 1,6 |
| tiet_kiem | 1,724 | 95,1 / 3,2 |
| can_bang | 0,4029 | 96,4 / 8,7 |
| dam_bao | 0,1260 | 96,7 / 17,8 |
| dam_bao_cao | 14,53 (sàn P 0,975) | 98,4 / 46,7 |

So: Haiku 90,1 / 1,7; Hydrogen 97,7 / 28,9; Carbon 98,4 / 100; Neon, Opus 98,7 / 82–86.

## Bộ đoán

- Log-loss trên ô (OOF): 0,280, ECE 0,003.
- Đúng nhóm: test 87,8 %, 480 câu tự nhiên 62,9 % (Biến đổi 10 %, Kiến thức 46 % là hai nhóm yếu).
- Độ khó b: tương quan 0,43 với b thật trên OOF; câu khó bị đoán dễ hơn. Đây là giới hạn chính.
