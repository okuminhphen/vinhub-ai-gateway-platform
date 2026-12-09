# Kết quả V3 (chạy đêm 09/12/2026)

## 1. Tóm tắt

- **Bộ đoán v3 đã train xong và chạy được** (`artifacts/predictor/v3`). Dữ liệu: bộ viết lại đã sửa, 3.561 câu train, IRT 2PL đạt/trượt, σ_b thay bảng isotonic.
- **Trên test 304 câu, v3 ngang v2, chưa hơn rõ.** Log-loss: v3 0,2045, v2 0,2037, v1 0,2074. Các chênh lệch chỉ khoảng 1–3 câu, trong khi 1 câu bằng 0,33 điểm %.
- **Quy tắc λ hơn quy tắc ngưỡng ở cùng mức tiền.** Đây là cải tiến rõ nhất, đúng với cả v1, v2 và v3, cả trên OOF lẫn trên test:
  - OOF v3, chế độ can_bang, cùng 8,4% tiền: ngưỡng đúng 86,7%, λ đúng 92,3%.
  - Test, để đúng bằng Hydrogen (97,7%): ngưỡng cần khoảng 29–32% tiền Carbon, λ cần 16–24%.
- **Ngưỡng mới (0,60 / 0,70 / 0,80 / 0,90 / 0,98) rẻ hơn ngưỡng cũ nhưng đúng ít hơn** ở tiet_kiem, can_bang và dam_bao. Lý do: τ thấp hơn thì chọn model rẻ hơn.
- **Giá theo từng câu ước tính sát hơn** (sai số tương đối trên test 3,4 so với 6,1 của giá cố định). Tuy vậy, dùng nó để xếp thứ tự trong quy tắc ngưỡng gần như không đổi kết quả.
- **Sửa bộ đoán b: không có cách nào giúp.** b đoán bị co về trung bình, câu khó bị đoán dễ hơn tới khoảng 1,9. Thử hai cách sửa (ánh xạ đơn điệu, kéo giãn) đều không cải thiện việc chọn model. Gốc vấn đề là đặc trưng đoán b còn yếu: tương quan OOF chỉ 0,46.
- **`irt-router report test` đã sửa** để tính P bằng bộ đoán đang dùng. Chạy lại v2 ra đúng số câu đúng của báo cáo V2 ở cả 9 mức τ (274, 274, 280, 287, 289, 288, 291, 299, 300).

**Bạn cần chọn** (chưa đổi gì trong bản đang chạy, mặc định vẫn là v2):

| Chọn | Phương án |
|---|---|
| Bộ đoán | v2 (đang chạy) hay v3 (σ_b) hay v3 + isotonic |
| Quy tắc | `threshold` (cũ) hay `lambda` (mới). Cả hai đã có trong code, đổi bằng 1 dòng cấu hình |
| Ngưỡng | cũ (0,50 / 0,80 / 0,85 / 0,95 / 0,98) hay mới (0,60 / 0,70 / 0,80 / 0,90 / 0,98) |

Nếu chỉ chọn một thay đổi, nên chọn quy tắc λ.

## 2. V3 khác V2 ở đâu (không tính IRT)

| | V2 | V3 |
|---|---|---|
| Dữ liệu train | 7.120 dòng = 3.560 câu gốc + 3.560 bản viết lại cũ | 3.561 câu, chỉ bản viết lại |
| Chất lượng bản viết lại | 648 câu hỏng (mất lựa chọn, mất ví dụ, mất tài liệu), 58 câu còn dòng nhãn | đã sửa cả 648 + 58; không còn dấu vân tay |
| Test | 305 câu | 304 câu (câu không model nào đạt chuyển sang train) |
| Hiệu chỉnh P | bảng isotonic, hạ P mọi câu như nhau | σ_b riêng từng câu, từ 2 LightGBM phân vị 10% và 90% của b; isotonic vẫn giữ để so |
| Quy tắc chọn | rẻ nhất có P ≥ τ | giữ quy tắc đó, thêm max P − λ × giá (λ chọn trên OOF), đổi qua cấu hình |
| Giá | một giá cố định mỗi model | giá theo từng câu = token vào × giá vào + token ra trung bình theo (model, nhóm) × giá ra; bảng giá đã soát lại |
| Ngưỡng | 0,50 / 0,80 / 0,85 / 0,95 / 0,98 | 0,60 / 0,70 / 0,80 / 0,90 / 0,98 (giữ bản cũ trong `policies.yaml`) |
| `report test` | luôn đọc P đã lưu của v1 | tính lại P bằng bộ đoán đang dùng (`--saved` cho cách cũ) |
| Giữ nguyên | e5-small, PCA-64, 45 đặc trưng, xóa 20% metadata khi train, nhãn nhóm cũ | như V2 |

## 3. Số liệu

Ghi chú về số liệu:
- Tiền là chi phí thật của các ô đã chọn, tính theo % so với dùng Carbon cho mọi câu.
- Test có 304 câu, cả 12 model đều trả lời thật. Hydrogen đúng 97,7% với 28,9% tiền; Carbon 98,4%; oracle 100% với 3,6%.
- OOF có 1.988 câu train đủ 12 ô (5 fold, IRT fit riêng từng fold). Trên OOF chỉ đo được v3, vì v1 và v2 đã train trên chính các câu này.

### 3.1 Cùng mức tiền với Hydrogen

Mỗi ô ghi: % đúng khi tốn bằng Hydrogen · % tiền cần để đúng bằng Hydrogen.

| Tập | Bộ đoán | Ngưỡng | Ngưỡng + giá theo câu | λ |
|---|---|---|---|---|
| test viết lại | v1 | 96,7% · 30,0% | 96,7% · 29,7% | 97,0% · 34,8% |
| test viết lại | v2 | 98,0% · 28,8% | 98,4% · 27,9% | 98,0% · 15,8% |
| test viết lại | v3 σ_b | 97,4% · 32,3% | 97,4% · 31,5% | 97,7% · 24,3% |
| test viết lại | v3 isotonic | 95,7% · 29,7% | 97,7% · 28,7% | 97,7% · 18,6% |
| test bỏ metadata | v1 | 95,7% · 31,8% | 97,4% · 31,5% | 97,7% · 13,9% |
| test bỏ metadata | v2 | 97,4% · 33,3% | 97,7% · 27,9% | 97,7% · 26,4% |
| test bỏ metadata | v3 σ_b | 95,7% · 30,6% | 97,4% · 29,1% | 97,4% · 34,6% |
| test bản gốc | v1 | 95,7% · 29,5% | 98,0% · 28,7% | 98,0% · 27,4% |
| test bản gốc | v2 | 97,4% · 32,5% | 97,7% · 26,7% | 97,7% · 14,9% |
| test bản gốc | v3 σ_b | 96,7% · 30,0% | 97,7% · 28,8% | 98,0% · 22,4% |
| OOF (Hydrogen 94,3% / 27,1%) | v3 σ_b | 92,5% · 32,1% | 93,3% · 29,7% | 95,4% · 22,0% |
| OOF | v3 isotonic | 92,2% · 33,2% | 93,7% · 29,9% | 95,1% · 21,4% |

### 3.2 Theo 5 chế độ, test 304 bản viết lại (% đúng / % tiền)

λ của từng chế độ được chọn trên OOF v3 sao cho tiền bằng quy tắc ngưỡng mới (bảng 3.3). Áp nguyên λ đó cho v1 và v2.

| Chế độ | Bộ đoán | Ngưỡng cũ | Ngưỡng mới | Ngưỡng mới + giá theo câu | λ |
|---|---|---|---|---|---|
| sieu_tiet_kiem | v1 | 90,5% / 2,0% | 90,5% / 2,5% | 89,8% / 2,3% | 93,4% / 2,6% |
| sieu_tiet_kiem | v2 | 90,5% / 2,1% | 90,8% / 2,3% | 90,5% / 2,1% | 93,1% / 2,3% |
| sieu_tiet_kiem | v3 σ_b | 90,5% / 1,7% | 90,5% / 1,7% | 86,8% / 1,5% | 91,8% / 2,1% |
| sieu_tiet_kiem | v3 isotonic | 90,5% / 1,8% | 91,1% / 2,2% | 89,8% / 2,0% | 93,1% / 2,3% |
| tiet_kiem | v1 | 93,8% / 9,1% | 90,8% / 4,0% | 92,1% / 3,6% | 96,1% / 6,1% |
| tiet_kiem | v2 | 94,1% / 8,2% | 91,8% / 6,2% | 92,8% / 2,5% | 96,4% / 4,7% |
| tiet_kiem | v3 σ_b | 92,4% / 6,1% | 91,1% / 2,3% | 90,1% / 2,1% | 94,7% / 4,3% |
| tiet_kiem | v3 isotonic | 93,1% / 9,9% | 91,1% / 3,0% | 91,4% / 2,9% | 95,7% / 6,0% |
| can_bang | v1 | 95,1% / 15,7% | 93,8% / 9,1% | 95,1% / 7,4% | 96,1% / 9,9% |
| can_bang | v2 | 95,4% / 10,1% | 94,1% / 8,2% | 94,4% / 7,4% | 96,4% / 9,9% |
| can_bang | v3 σ_b | 93,4% / 13,9% | 92,4% / 6,1% | 92,8% / 5,8% | 95,7% / 9,0% |
| can_bang | v3 isotonic | 94,1% / 14,6% | 93,1% / 9,9% | 93,4% / 7,9% | 96,4% / 10,0% |
| dam_bao | v1 | 97,7% / 30,0% | 95,7% / 19,4% | 96,1% / 19,1% | 96,1% / 21,7% |
| dam_bao | v2 | 96,1% / 26,7% | 94,7% / 18,9% | 95,7% / 18,6% | 96,7% / 21,5% |
| dam_bao | v3 σ_b | 97,0% / 31,7% | 94,4% / 22,0% | 95,7% / 18,8% | 97,0% / 21,5% |
| dam_bao | v3 isotonic | 98,4% / 31,3% | 95,1% / 16,0% | 96,4% / 14,4% | 97,4% / 17,2% |
| dam_bao_cao | v1 | 98,4% / 49,3% | 98,4% / 49,3% | 98,4% / 49,3% | 98,4% / 49,4% |
| dam_bao_cao | v2 | 98,7% / 46,4% | 98,7% / 46,4% | 98,7% / 46,4% | 98,7% / 46,5% |
| dam_bao_cao | v3 σ_b | 98,4% / 51,2% | 98,4% / 51,2% | 98,4% / 51,2% | 98,4% / 51,1% |
| dam_bao_cao | v3 isotonic | 98,4% / 43,5% | 98,4% / 43,5% | 98,4% / 43,5% | 98,4% / 43,6% |

### 3.3 OOF v3, 1.988 câu (% đúng / % tiền so với Carbon)

| Chế độ | Bộ đoán | Ngưỡng cũ | Ngưỡng mới | Ngưỡng mới + giá theo câu | λ |
|---|---|---|---|---|---|
| sieu_tiet_kiem | v3 σ_b | 82,0% / 1,7% | 83,2% / 1,8% | 75,9% / 1,5% | 84,5% / 1,8% |
| tiet_kiem | v3 σ_b | 86,7% / 8,4% | 84,4% / 3,2% | 78,7% / 3,1% | 87,7% / 3,2% |
| can_bang | v3 σ_b | 88,6% / 14,4% | 86,7% / 8,4% | 85,4% / 8,3% | 92,3% / 8,4% |
| dam_bao | v3 σ_b | 94,6% / 33,3% | 91,0% / 23,9% | 91,9% / 22,2% | 94,0% / 23,9% |
| dam_bao_cao | v3 σ_b | 96,4% / 49,7% | 96,4% / 49,7% | 96,4% / 49,6% | 96,4% / 49,7% |

λ đã chọn: sieu_tiet_kiem 3,08; tiet_kiem 0,79; can_bang 0,39; dam_bao 0,33 (sàn P ≥ 0,90); dam_bao_cao 0,13 (sàn P ≥ 0,98).

### 3.4 Độ tin của P (log-loss trên các ô, thấp hơn là tốt)

| | OOF v3 | test viết lại | test bỏ metadata | test bản gốc |
|---|---|---|---|---|
| v1 (isotonic) | – | 0,2074 | 0,2124 | 0,2055 |
| v2 (isotonic) | – | 0,2037 | 0,2083 | 0,2025 |
| v3 σ_b | 0,2834 (ECE 0,022) | 0,2045 | **0,2072** | 0,2028 |
| v3 isotonic | 0,2762 (ECE 0,002) | 0,2057 | 0,2095 | 0,2049 |
| v3 không hiệu chỉnh | 0,3262 (ECE 0,069) | 0,2108 | 0,2178 | 0,2112 |

σ_b chọn hệ số s = 2,0 trên OOF (log-loss 0,311 khi s = 0, xuống 0,274 khi s = 2). σ_b sửa được phần lớn độ tự tin thái quá của P thô. Trên OOF, isotonic vẫn hiệu chỉnh tốt hơn một chút. Trên test, σ_b tốt hơn isotonic và ngang v2.

### 3.5 Phân nhóm

| | test viết lại | test bỏ metadata | 480 câu tự nhiên |
|---|---|---|---|
| v1 | – | – | 53,1% |
| v2 | – | – | 69,0% |
| v3 | 94,1% | 86,8% | 68,3% |

Trên 480 câu tự nhiên, v3 vẫn yếu ở hai nhóm: Biến đổi 30% và Kiến thức 55%. Gán lại nhãn nhóm (mục 5.4) chưa làm vì chưa có lệnh.

### 3.6 Độ lệch b (mục 5.3, OOF v3)

- Tương quan giữa b đoán và b thật là 0,46. Sai số tuyệt đối trung bình 1,04; lệch trung bình −0,44 (đoán dễ hơn thật).
- Theo 5 nhóm độ khó thật: câu dễ nhất bị đoán khó hơn 0,77, câu khó nhất bị đoán dễ hơn 1,93. Đây là hiện tượng co về trung bình.
- Đã thử hai cách sửa trên OOF, đều không tốt hơn khi chọn model:
  - ánh xạ đơn điệu b đoán sang b thật (cross-fit)
  - kéo giãn b theo độ lệch chuẩn (50% và 100%)
- **Kết luận:** chưa áp bản sửa b nào. Muốn đoán b tốt hơn cần đặc trưng tốt hơn, không thể chỉ sửa đầu ra.

### 3.7 Giá

Chi tiết ở `reports/v3/soat_gia.md`.
- Đơn giá khớp ở mọi nguồn.
- `cost_usd_mat` khớp công thức ở 100% ô.
- Neon không có giá gốc riêng (đang mượn giá của Carbon).
- Chi phí của các model chat-* được quy đổi từ số ký tự, nên có thể thấp hơn thực tế khoảng 2 lần.
- DeepSeek và Hydrogen trên tập 1.988 câu gần như cùng giá (2,36 so với 2,37 m$/câu).
- Giá theo câu dùng token ra **trung bình** theo (model, nhóm). Không dùng trung vị vì trung vị làm giá thấp đi 23–51%.

## 4. Đã sửa gì trong code (chưa commit)

**Dữ liệu và train**
- `scripts/v3/prepare_features.py`: embedding và đặc trưng, đi đúng đường của runtime.
- `scripts/v3/fit_irt_folds.py`: IRT 5 fold. `suyluan_0610` vào fold 4.
- `scripts/v3/train_predictor.py`: OOF, gói cuối, σ_b, isotonic tùy chọn.
- `scripts/v3/evaluate.py`: toàn bộ số liệu ở mục 3 → `reports/v3/ket_qua_danh_gia.json`.

**Gói và cấu hình**
- `artifacts/predictor/v3/`: gói bộ đoán v3.
- `artifacts/registry/models_v3.json`: sổ model v3 (θ 2PL, SE bootstrap, giá đã soát, token ra trung bình).
- `configs/policies_v3.yaml`: ngưỡng mới, λ, cả hai quy tắc. `configs/policies.yaml` của v2 giữ nguyên.

**Code nguồn**
- `src/irt_router/predictor/runtime.py`: P theo σ_b khi gói có `uncertainty: sigma_b`. `IRT_ROUTER_UNCERTAINTY=isotonic` để chạy v3 với isotonic. Đã kiểm khớp với script đánh giá: sai lệch 1e-16.
- `src/irt_router/policy/engine.py`: thêm `selection_rule` (`threshold` / `lambda`) đặt được trong file, theo chế độ, hoặc theo request (`metadata.selection_rule`, header `x-router-selection-rule`). Có thêm `lambda`, `lambda_floor`, `lambda_cost_ref_usd`, và biến `IRT_ROUTER_POLICIES`.
- `src/irt_router/service/app.py`: ưu tiên token ra trung bình.
- `src/irt_router/evaluation/router_vs_single.py` và `src/irt_router/cli.py`: `report test [--predictor --registry --text | --saved]`. Regression gate vẫn dùng P đã lưu, vì nó gắn với `test_item_params.npz`.
- `scripts/build_registry.py`: thêm hỗ trợ v3.
- `src/irt_router/__init__.py`: bỏ phần ghi GRM.

**Bảng `report test` mới**
- `reports/v3/bang_test_304_v2_goc.md`
- `reports/v3/bang_test_304_v3.md`

Chạy v3:

```powershell
$env:IRT_ROUTER_PREDICTOR="artifacts/predictor/v3"; $env:IRT_ROUTER_REGISTRY="artifacts/registry/models_v3.json"; $env:IRT_ROUTER_POLICIES="configs/policies_v3.yaml"
```

## 5. Lưu ý

- Test chỉ có 304 câu và các model đều rất mạnh: Hydrogen đã đúng 97,7%. Chênh 1 câu là 0,33 điểm, nên phần lớn khác biệt giữa v1, v2 và v3 trên test là nhiễu. Kết luận chắc nhất là kết luận đúng ở mọi tập: λ hơn ngưỡng.
- λ chỉ được chọn trên OOF của v3. Engine ước tính token vào từ số ký tự và lấy nhóm có xác suất cao nhất, còn script đánh giá dùng `req_est_in_tok` và kỳ vọng theo p(nhóm), nên giá trong engine có thể lệch nhẹ so với lúc đánh giá.
- Chưa làm: gán lại nhãn nhóm (5.4), SE của b trong fit IRT, đo lại giá chat-* qua API. Chưa commit.
