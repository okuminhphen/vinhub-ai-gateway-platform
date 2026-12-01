# Chuẩn bị lượt held-out Router v2 ngày 04/12

Khóa candidate trước khi nhận đường dẫn và SHA-256 của Người 4. Dùng artifact từ lượt fit trên dev đã duyệt. Lệnh khóa offline.

```powershell
python -m eval.run_router_heldout_final --lock --model eval/results/router-v2/model.json --candidate-lock eval/results/router-v2/heldout-candidate.json
```

Chỉ người vận hành được giao chạy lệnh sau ngày bàn giao. Các app của bộ test cần hoạt động trong PostgreSQL và được cấp egress F01. Kiểm tra quota của hai model sinh, classifier và judge trước lượt duy nhất.

```powershell
python -m eval.run_router_heldout_final --model eval/results/router-v2/model.json --candidate-lock eval/results/router-v2/heldout-candidate.json --sealed-test <tệp-ngoài-repo> --expected-sha256 <sha-256> --budget-usd <trần-USD-đã-duyệt>
```

Chạy Fixed-cheap, Fixed-strong, Rules-only, GPT-5.4 nano v1 và Router v2 qua F01. Ca JSON/reference dùng scorer có sẵn. Ca rubric dùng judge đã ghim cấu hình. Ca tool hỗ trợ giao thức fixture pilot với bảng DB theo app. Chi phí G-Core cộng generator và router, còn tiền judge được ghi chung trong sổ ngân sách. Cấu hình này không thay policy đang hoạt động.

Ước tính trước khi duyệt ngân sách, với cặp Gemini Flash-Lite/GPT-5.4 mini, 150–200 ca text, giả sử một lượt sinh cho mỗi chiến lược và 500 token vào/600 token ra mỗi lượt. Nếu mỗi ca có hai lượt strong và ba lượt cheap thì phí sinh khoảng 1,05–1,40 USD. Cộng phí classifier, embedding, judge và lượt sinh thêm do tool hay fallback. Dùng cặp, quota và giới hạn đã chốt để duyệt trần của lượt thật.

Tiến độ, lock theo SHA test và báo cáo tổng hợp nằm ở `eval/results/heldout-final/<sha-256>/`, bị Git bỏ qua. Mã ca trong tiến độ là số thứ tự, không ghi ID gốc, prompt, đáp án hay phản hồi. Nếu tiến trình bị ngắt, giữ tiến độ và khóa để nhóm kiểm tra. Cùng SHA test không chạy lại. Cổng G-Core thiếu dữ liệu nếu phần chất lượng hoặc chi phí Router v2/Fixed-strong thiếu ca.
