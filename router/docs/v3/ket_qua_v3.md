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

## Độ trễ

`bang_ket_qua.html` có hai cột độ trễ (thêm 13/12/2026, cần chạy lại script để điền số cho các dòng router):

- **Trễ TB (s, ước tính):** trung bình 304 câu của model được chọn. Độ trễ mỗi ô là **ước tính** = thời gian tới token trả lời đầu tiên + token ra / tốc độ sinh token, theo số công bố của Artificial Analysis (`artifacts/cost_latency/latency_public.json`). Không phải đo trên hạ tầng của nhóm. Muốn số đo thật, chạy 304 câu test qua API (`irt-router add-model run-test`, xem [`../them_model_moi.md`](../them_model_moi.md#đo-độ-trễ-thật-cho-model-đã-có); khoảng 10 USD cho đủ 12 model, cần duyệt trước khi chạy).
- **Router quyết định (ms, p50 / p95):** thời gian một lần `POST /route`, đo trong tiến trình trên máy chạy script; cộng thêm vào độ trễ của model. Tham khảo: p50 ≈ 125 ms, p95 ≈ 460 ms trên CPU 1 luồng ([`../kien_truc.md`](../kien_truc.md)). Khi nhiều request đến cùng lúc, router xếp hàng nên thời gian này tăng.

Vẽ lại bảng (không gọi API, cần `data/benchmark/` gồm `requests.jsonl` và `cell_cost_latency.npz`):

```
cd router
python training/v3/bao_cao_cuoi.py      # ghi reports/v3/bang_ket_qua.html và .json
copy reports\v3\bang_ket_qua.html docs\v3\bang_ket_qua.html
```

`--tu-json` chỉ vẽ lại từ JSON đã lưu; JSON của bản trước 13/12 chưa có độ trễ nên các ô độ trễ để trống.

## Bộ đoán

- Log-loss trên ô (OOF): 0,280, ECE 0,003.
- Đúng nhóm: test 87,8 %, 480 câu tự nhiên 62,9 % (Biến đổi 10 %, Kiến thức 46 % là hai nhóm yếu).
- Độ khó b: tương quan 0,43 với b thật trên OOF; câu khó bị đoán dễ hơn. Đây là giới hạn chính.
