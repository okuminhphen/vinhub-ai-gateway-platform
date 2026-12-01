# Chuẩn bị lượt held-out Router v2 ngày 04/12

## Hiệu chuẩn GPT-4o trên dev

Xuất 60 kết quả rubric đã có phản hồi và verdict từ ma trận dev đã chấm. Dùng thư mục mới trong `data/`. Gửi `ballot.json` và bản sao `rating-template.json` cho hai người chấm độc lập. Mỗi người điền mã riêng vào `rater` và một giá trị `true` hoặc `false` cho đủ 60 câu. Giữ `judge-key.json` cho người tổng hợp.

```powershell
python -m eval.calibrate_router_judge export --dataset eval/datasets/clean_v2/dev.jsonl --matrix data/clean-v2-matrix --out data/router-judge-calibration
python -m eval.calibrate_router_judge score --ballot data/router-judge-calibration/ballot.json --judge-key data/router-judge-calibration/judge-key.json --ratings data/router-judge-calibration/rater-a.json data/router-judge-calibration/rater-b.json --out data/router-judge-calibration/calibration.json
```

Báo agreement và Cohen’s kappa trên 120 đối chiếu với GPT-4o, kèm số đo từng người và giữa hai người. Cổng dùng agreement gộp ≥ 85% hoặc kappa gộp ≥ 0,6. Nếu mọi điểm thuộc một lớp và kappa không xác định, dùng agreement. Thiếu 60 kết quả dev hoặc thiếu phiếu của một người thì dừng. Lệnh hiệu chuẩn dùng dữ liệu đã lưu và chạy offline.

## Khóa, chạy và công bố

Khóa candidate trước khi nhận đường dẫn và SHA-256 của Người 4. Dùng artifact từ lượt fit trên dev đã duyệt và `calibration.json` đạt. Lệnh khóa offline gắn hash mô hình, hai classifier, hash prompt judge và SHA-256 calibration.

```powershell
python -m eval.run_router_heldout_final --lock --model eval/results/router-v2/model.json --candidate-lock eval/results/router-v2/heldout-candidate.json --calibration data/router-judge-calibration/calibration.json
```

Chỉ người vận hành được giao chạy lệnh sau ngày bàn giao. Các app của bộ test cần hoạt động trong PostgreSQL và được cấp egress F01. Kiểm tra quota của hai model sinh, classifier và judge trước lượt duy nhất.

```powershell
python -m eval.run_router_heldout_final --model eval/results/router-v2/model.json --candidate-lock eval/results/router-v2/heldout-candidate.json --calibration data/router-judge-calibration/calibration.json --sealed-test <tệp-ngoài-repo> --expected-sha256 <sha-256> --budget-usd <trần-USD-đã-duyệt>
```

Chạy sáu chiến lược qua F01, gồm Fixed-cheap, Fixed-strong, Rules-only, Classifier v1, Classifier production và Router v2. Baseline production dùng GPT-5.4 nano, prompt v4, confidence 0,70, timeout 2.500 ms và trần 64 token đầu ra. Báo hai cổng G-Core riêng cho ca chấm tự động (JSON, reference và tool) và toàn bộ ca. Delta Router v2 so với Fixed-strong có bootstrap 95% trên cặp đủ điểm. Chi phí G-Core cộng generator và router, còn tiền judge được ghi chung trong sổ ngân sách.

Ước tính trước khi duyệt ngân sách, với cặp Gemini Flash-Lite/GPT-5.4 mini, 150–200 ca text, giả sử một lượt sinh cho mỗi chiến lược và 500 token vào/600 token ra mỗi lượt. Nếu mỗi ca có ba lượt strong và ba lượt cheap thì phí sinh khoảng 1,51–2,02 USD. Cộng phí classifier, embedding, judge và lượt sinh thêm do tool hay fallback. Dùng cặp, quota và giới hạn đã chốt để duyệt trần của lượt thật.

Tiến độ, lock theo SHA test và báo cáo tổng hợp nằm ở `eval/results/heldout-final/<sha-256>/`, bị Git bỏ qua. Mã ca trong tiến độ là số thứ tự, không ghi ID gốc, prompt, đáp án hay phản hồi. Nếu tiến trình bị ngắt, giữ tiến độ và khóa để nhóm kiểm tra. Cùng SHA test không chạy lại. Cổng G-Core thiếu dữ liệu nếu phần chất lượng hoặc chi phí Router v2/Fixed-strong thiếu ca.

```powershell
python -m eval.run_router_heldout_final publish --sha256 <sha-256>
```

Lệnh công bố kiểm schema tổng hợp và sao chép riêng `report.json` sang `eval/results/heldout-final-published/<sha-256>/`. Tệp này có thể commit để làm bằng chứng.
