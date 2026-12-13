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

`bang_ket_qua.html` có hai cột độ trễ (thêm 13/12/2026):

- **Trễ TB (s, ước tính):** trung bình 304 câu của model được chọn. Độ trễ mỗi ô là **ước tính** = thời gian tới token trả lời đầu tiên + token ra / tốc độ sinh token, theo số công bố của Artificial Analysis (`artifacts/cost_latency/latency_public.json`). Không phải đo trên hạ tầng của nhóm. Muốn số đo thật, chạy 304 câu test qua API (`irt-router add-model run-test`, xem [`../them_model_moi.md`](../them_model_moi.md#đo-độ-trễ-thật-cho-model-đã-có); khoảng 10 USD cho đủ 12 model, cần duyệt trước khi chạy).
- **Router quyết định (ms, p50 / p95):** thời gian một lần `POST /route`, đo trong tiến trình trên máy chạy script; cộng thêm vào độ trễ của model. Tham khảo: p50 ≈ 125 ms, p95 ≈ 460 ms trên CPU 1 luồng ([`../kien_truc.md`](../kien_truc.md)). Khi nhiều request đến cùng lúc, router xếp hàng nên thời gian này tăng.

| Chế độ | % đúng | % tiền | Trễ TB ước tính (λ / τ) | Router quyết định p50 / p95 |
|---|---|---|---|---|
| sieu_tiet_kiem | 92,4 | 1,6 | 8,9 s / 9,8 s | 115 / 460 ms |
| tiet_kiem | 95,1 | 3,2 | 17,4 s / 9,6 s | 119 / 410 ms |
| can_bang | 96,4 | 8,7 | 22,9 s / 9,5 s | 134 / 523 ms |
| dam_bao | 96,7 | 17,8 | 20,0 s / 20,2 s | 127 / 483 ms |
| dam_bao_cao | 98,4 | 46,7 | 15,0 s / 15,0 s | 138 / 496 ms |

So: Sol 4,9 s; Sonnet 5,4 s; Luna 5,5 s; Haiku 9,8 s; Hydrogen 11,7 s; Opus 16,7 s; Neon 26,3 s; DeepSeek 34,9 s; Carbon 36,5 s.

- Router **tối ưu tiền, không tối ưu thời gian**. Ở `can_bang` router chọn DeepSeek cho 127/304 câu (rẻ, đúng nhiều nhưng ước tính ~39 s mỗi câu), riêng phần này góp 16,3 s vào mức trung bình 22,9 s. Quy tắc τ ít chọn DeepSeek hơn nên nhanh hơn (9,5 s) nhưng đúng ít hơn (91,8 %).
- `dam_bao_cao` đúng ngang Carbon (98,4 %) với 15,0 s so với 36,5 s và chưa tới nửa tiền.
- Thời gian router quyết định (~0,1 s) không đáng kể so với thời gian model trả lời.
- Request cần nhanh: gửi `x-router-max-latency-ms` để loại model ước tính chậm hơn mức đó, hoặc dùng `candidates` để bỏ DeepSeek.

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
