# IRT V5 thử nghiệm cho F01

V5 giữ lõi 2PL, bộ dự đoán LightGBM và bộ nhận diện phép tính của V4. Hai mô hình
logistic dự đoán 8 lĩnh vực và 12 tác vụ từ embedding E5 đã có. Ridge ước lượng tỷ lệ
trượt trong 5 model có độ phủ lớn nhất. Bốn ngưỡng thử nghiệm 7%, 18%, 32% và 50%
chia dự đoán thành 5 mức. Tín hiệu ngôn ngữ có thể điều chỉnh kết quả, ví dụ yêu cầu
chứng minh. Mức khó và rủi ro chưa được chuyên gia gán nhãn.

Trong chế độ cân bằng, V5 giữ các bộ lọc của policy. Với định nghĩa và một số thao tác
ngắn độc lập, chọn ứng viên chi phí ước tính thấp hơn nếu đủ ngưỡng. Khi cần ưu tiên
chất lượng cho rủi ro cao hoặc câu rất khó, đòi hỏi dự đoán tăng ít nhất 5 điểm phần
trăm, chi phí tăng tối đa 0,002 USD và không vượt 2 lần lựa chọn gốc. Với các ứng viên
gần điểm, dùng chênh lệch kết quả trên các câu đã chấm theo cặp lĩnh vực và tác vụ,
cần ít nhất 25 quan sát mỗi model. Chi phí không được tăng trong bước phân xử này.
Các con số là lựa chọn thử nghiệm. Chính sách từ client vẫn ưu tiên khi có ngưỡng hoặc
quy tắc chọn tường minh. Cờ `external_data` chỉ cho biết cần nguồn dữ liệu khác.

## Chạy lại trên Windows

Từ gốc P-135, cần Docker Desktop, image CPU chứa E5 đã cache, bộ lưu trữ v2 và
một [lượt V4 tin cậy](../v4/README.md) có `checkpoint/v3`. Không nạp pickle từ nguồn lạ.
Script tạo thư mục mới trong `router/data/work`. Không ghi đè V3 hay V4.

```powershell
$env:IRT_TRIAL_RUN = "irt-trial-20261214-174255"
$env:IRT_V5_RUN = "irt-v5-" + (Get-Date -Format "yyyyMMdd-HHmmss")
./router/training/v5/run.ps1 -Archive .worktrees/irt-router-v2/router/data -V4Run $env:IRT_TRIAL_RUN -V5Run $env:IRT_V5_RUN
```

Để chỉ đo lại bản đã train, đặt `IRT_V5_RUN` bằng tên lượt hiện có và thêm
`-CompareOnly`. Kết quả tại `router/data/work/<tên>/comparison.json`. Chi phí
`estimated_usd` là ước tính của policy. `cost_proxy` là giá trị từ ma trận lưu trữ,
có các ô thiếu số token thực. Cả hai đều không phải hóa đơn. 40 prompt và các cặp
biến thể chỉ đo quyết định chọn model. 304 câu lưu trữ có kết quả chấm của từng model.

## Đo qua Gateway

Dùng PostgreSQL test riêng trong `P135_TEST_POSTGRES_URL` và Python có dependency
backend. Không đặt các biến dưới đây cho tiến trình production.

```powershell
$compose = @("-f","router/training/v4/compose.trial.yml","-f","router/training/v5/compose.yml")
docker compose @compose up -d --wait
$env:P135_IRT_V3_URL = "http://" + (docker compose @compose port v3 8090)
$env:P135_IRT_V4_URL = "http://" + (docker compose @compose port v4 8090)
$env:P135_IRT_V5_URL = "http://" + (docker compose @compose port v5 8090)
python -m pytest tests/postgres/test_irt_trial.py -v -s
docker compose @compose down
```

Các ca này tạo schema tạm, gọi Gateway FastAPI bằng TestClient và gọi IRT qua HTTP.
LiteLLM trả lời giả lập. Kiểm tra lựa chọn, trace, fallback và giới hạn ứng viên.
Để nối một Gateway thử nghiệm cục bộ khác, đặt riêng `ROUTER_URL` của nó bằng
`P135_IRT_V5_URL` khi container còn chạy. Bỏ biến này và khởi động lại để dùng cấu hình cũ.
