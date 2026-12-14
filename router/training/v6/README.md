# F01 · IRT V6 thử nghiệm tiếng Việt

**V6 phân loại độ khó tốt hơn V5 nhưng chỉ thay đổi lựa chọn model của 5 câu dễ.**
Trên 96 câu từ trung bình đến siêu khó, hai bản chọn cùng model ở cả 96 câu.
Giữ V3 làm mặc định. Cần có kết quả chấm câu trả lời của nhiều model cho các bài
khó trước khi quyết định thay đổi policy.

## Chạy thử V6

Từ thư mục gốc của nhánh `codex/irt-v6-trial`, chạy lệnh sau với Docker Compose v2.
Bản thử đã có predictor và registry V6. Lần build đầu cần mạng để lấy thư viện và
encoder E5, sau đó router chạy trên CPU. Không cần API key khi chỉ kiểm tra định tuyến.

```sh
docker compose -f router/compose.v6.yml up -d --build --wait
```

Mở [health](http://127.0.0.1:8096/health) để xác nhận `predictor` là `v6_semantic`.
Có thể thử `POST /route` tại [Swagger](http://127.0.0.1:8096/docs) với JSON sau.

```json
{
  "model": "auto",
  "mode": "can_bang",
  "messages": [{"role": "user", "content": "2+ 2 = mấy"}],
  "metadata": {"max_latency_ms": 24000}
}
```

Xem `model`, `router_version`, `signals.complexity` và `reason`. Thử thay bằng
“Chứng minh 2+2=4 từ các tiên đề Peano” để kiểm tra bộ nhận diện phép tính.
Router chỉ chọn model. Để thử qua Gateway chạy trên máy host, đặt
`ROUTER_URL=http://127.0.0.1:8096` trong môi trường riêng của backend và khởi động
lại backend. Chọn Auto với policy IRT cho phép nhiều ứng viên. Gateway dùng provider
thật có thể phát sinh phí. Kiểm tra `gateway_metadata.routing_reason` là `IRT router v6`.

Để dừng, chạy `docker compose -f router/compose.v6.yml down`. Nếu đã đổi Gateway,
khôi phục `ROUTER_URL` cũ rồi khởi động lại backend. Các phần huấn luyện và so
sánh nhiều phiên bản ở cuối tài liệu chỉ cần khi tái tạo thí nghiệm.

## Kết quả ngày 14/12/2026

Lượt `irt-v6-vi-02` sử dụng [120 câu gốc](../independent/holdout.jsonl) thuộc
12 lĩnh vực, mỗi lĩnh vực có 2 câu ở mỗi mức. Cộng thêm 120 biến thể dấu câu,
60 câu diễn đạt lại và [12 cặp đối chiếu độ dài](../independent/length.jsonl)
là 324 yêu cầu mỗi phiên bản, tổng cộng 1.296 quyết định qua HTTP.
Chạy Auto cân bằng với cùng 12 ứng viên, giới hạn 24 giây. V3, V4, V5 đều lặp
lại đúng 324 lựa chọn của từng bản ở lượt `independent-vi-01`.

| Chỉ số | V3 | V4 | V5 | V6 |
|---|---:|---:|---:|---:|
| Tương quan hạng Spearman giữa b và mức đã gán | 0,024 | 0,628 | 0,628 | 0,624 |
| Tương quan hạng giữa nhãn 5 mức và mức đã gán | — | — | 0,374 | 0,789 |
| Khớp chính xác mức khó trên 120 câu | — | — | 22 | 57 |
| Lệch tối đa một mức trên 120 câu | — | — | 63 | 101 |
| Xếp câu khó ngắn trên câu dễ dài theo nhãn | — | — | 5/12 | 11/12 |
| Xếp đúng thứ tự theo b | 1/12 | 0/12 | 0/12 | 0/12 |
| Đổi model khi thay dấu kết câu | 32/120 | 27/120 | 26/120 | 2/120 |
| Đổi model khi viết lại | 27/60 | 26/60 | 27/60 | 26/60 |
| Chọn Sol ở nhóm dễ | 1/24 | 4/24 | 3/24 | 1/24 |
| Chi phí ước tính cho 120 câu gốc, USD | 0,1228613 | 0,0895129 | 0,0892265 | 0,0885581 |
| Đúng trên bộ lưu trữ đã chấm riêng | 294/304 | 294/304 | 294/304 | 294/304 |

V3 và V4 không xuất nhãn 5 mức. Chi phí là ước tính của router theo từng yêu cầu.
V6 giảm 0,75% so với V5 và 27,92% so với V3. Trên 304 câu đã chấm, V6 đổi
8 model so với V5 và giữ nguyên kết quả đúng hoặc sai của từng câu. Lượt V6
đầu tiên (`irt-v6-vi-01`) đạt 59/120 và 293/304. Sau khi sửa chuẩn hóa dấu
hỏi cho câu nghi vấn, đã huấn luyện lại và chạy lại toàn bộ phép so sánh trên.

### Phân loại của V6

| Mức gán trước | Dự đoán dễ | Trung bình | Khó | Rất khó | Siêu khó | V5 đúng | V6 đúng |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dễ | 19 | 5 | 0 | 0 | 0 | 13 | 19 |
| Trung bình | 1 | 18 | 5 | 0 | 0 | 7 | 18 |
| Khó | 2 | 12 | 9 | 0 | 1 | 2 | 9 |
| Rất khó | 0 | 8 | 12 | 4 | 0 | 0 | 4 |
| Siêu khó | 0 | 1 | 7 | 9 | 7 | 0 | 7 |

V6 nhận ra 20/48 câu thuộc hai mức cao nhất nếu gộp hai mức thành một nhóm.
Trong 21 câu V6 xếp vào nhóm này có một câu thực tế được gán mức khó.
Với 13/21 câu, ngay cả khi chỉ xét trần chi phí tăng thêm, không có ứng viên
nào cải thiện xác suất IRT từ 2 điểm phần trăm so với model đã chọn.
Đây là xác suất dự đoán. Độ dài và mức gán ở bộ chính tương quan mạnh (0,915).
Các cặp đối chiếu cho thấy điểm b vẫn dễ xếp thấp câu khó ngắn.

| Lĩnh vực, mỗi dòng 10 câu | V5 đúng mức | V6 đúng mức |
|---|---:|---:|
| Phần mềm và hệ phân tán | 3 | 6 |
| Tài chính và kế toán | 2 | 2 |
| Quy tắc hợp đồng giả định | 2 | 5 |
| Y tế và thống kê sức khỏe | 0 | 4 |
| Toán học | 1 | 6 |
| Khoa học dữ liệu | 3 | 5 |
| Vật lý và năng lượng | 1 | 3 |
| Logistics và vận hành | 3 | 5 |
| Giáo dục | 1 | 5 |
| Môi trường và khí hậu | 2 | 6 |
| Ngôn ngữ và biên tập | 3 | 6 |
| Bất động sản và quy hoạch | 1 | 4 |

- Câu tính diện tích lô đất 6 × 17 m chuyển từ Sol sang Haiku. Các mã đổi
  model so với V5 là `03-02`, `04-01`, `05-01`, `08-02`, `12-02`.
- Yêu cầu dẫn xuất phương trình Black–Scholes chuyển từ nhãn dễ lên rất khó
  nhưng cả bốn phiên bản vẫn chọn Luna.
- Khi chạy qua Gateway thử nghiệm với PostgreSQL và provider giả lập,
  `2+ 2 = mấy` đi Haiku khi mở đủ 12 model, đi Luna khi chỉ cho phép OpenAI.
  120 phép tính nhỏ của V6 đi Haiku 112 lần, Luna 8 lần.

**Giới hạn đánh giá.** Hai tệp độc lập được kiểm tra SHA-256. Đối chiếu sau
khi chuẩn hóa Unicode, chữ hoa thường và bỏ dấu câu, khoảng trắng cho thấy
không có câu trùng giữa 720 mẫu huấn luyện V6 và 324 yêu cầu. Điều này chưa
loại trừ trùng ý. Kết quả các phiên bản trước đã được dùng để định hướng thiết kế
V6 nên đây là phép kiểm tra hồi quy. Nhãn do người soạn đặt trước, chưa được
chuyên gia xác nhận. Bộ độc lập chỉ đo quyết định định tuyến và mức khó.
Không gọi provider thật và không suy ra chất lượng câu trả lời từ giá model.

## Cách hoạt động

V6 giữ lõi IRT, bộ hiệu chỉnh xác suất và bộ nhận diện phép tính của V5.
[Bộ phân loại mới](../../src/irt_router/policy/semantic.py) dùng lại embedding E5,
thêm TF-IDF và các dấu hiệu ngôn ngữ. Hồi quy logistic học 5 mức từ
[90 yêu cầu gốc](intents.txt), mỗi yêu cầu có 8 cách dẫn nhập. Đánh giá chéo
5 phần giữ các biến thể cùng nhóm đạt 463/720. Điểm `semantic_score` là kỳ vọng
trên 5 mức trước khi áp dụng quy tắc, tách biệt với tham số b của IRT.
Chuẩn hóa áp dụng trên bản sao dùng dự đoán. Câu có lịch sử, công cụ, định dạng
có cấu trúc hoặc yêu cầu dữ liệu ngoài đã nhận diện không dùng nhãn mới.

Trong chế độ cân bằng, nhánh mới chỉ xét các ứng viên đã qua bộ lọc khi xác
suất lớp cao nhất đạt 0,55. Với câu dễ, cho phép giảm tối đa 7 điểm phần trăm
xác suất dự đoán và vẫn phải đạt ngưỡng của policy. Với câu rất khó hoặc siêu khó,
đòi hỏi tăng ít nhất 2 điểm phần trăm, giới hạn chi phí tăng thêm lần lượt
0,003 và 0,006 USD. Các ngưỡng này dùng cho thử nghiệm.

## Chạy lại trong PowerShell từ gốc dự án

Cần Python 3.12 với httpx, Docker và [các gói V3–V5 tin cậy](../v5/README.md).
Huấn luyện trên CPU với image có sẵn E5, không kết nối mạng và không gắn bộ test.
Để dùng bản đã train, thay hai dòng tạo V6 bằng `$env:IRT_V6_RUN = "irt-v6-vi-02"`.

```powershell
$env:IRT_TRIAL_RUN = "irt-trial-20261214-174255"
$env:IRT_V5_RUN = "irt-v5-20261214-174255"
$env:IRT_V6_RUN = "irt-v6-" + (Get-Date -Format "yyyyMMdd-HHmmss")
./router/training/v6/train.ps1 -V5Run $env:IRT_V5_RUN -V6Run $env:IRT_V6_RUN
$compose = @("-f","router/training/v4/compose.trial.yml","-f","router/training/v5/compose.yml","-f","router/training/v6/compose.yml")
docker compose @compose up -d --wait
$ports = foreach ($v in "v3","v4","v5","v6") { ((docker compose @compose port $v 8090) -split ":")[-1] }
$dest = "router/data/work/$env:IRT_V6_RUN/independent-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python router/training/independent/run.py $dest @ports
python router/training/independent/run.py "$dest/length" @ports --length
python router/training/independent/summarize.py $dest
docker compose @compose down
```

Để kiểm tra Gateway, trước lệnh `down` đặt `P135_TEST_POSTGRES_URL` trỏ tới
PostgreSQL test riêng, đặt các biến URL tương ứng và chạy trong môi trường test.

```powershell
foreach ($v in "v3","v4","v5","v6") {
    Set-Item "env:P135_IRT_$($v.ToUpper())_URL" ("http://" + (docker compose @compose port $v 8090))
}
python -m pytest tests/postgres/test_irt_trial.py -v -s
```

Lượt đo lưu `details.csv`, `length.csv`, `summary.json` và lý do chọn model
trong từng tệp JSONL. Các gói model và kết quả cục bộ nằm dưới `router/data/work`.

### Đối chiếu 304 câu đã chấm

Dùng bộ lưu trữ v2 và checkpoint E5 của V4. Lệnh sau ghi `comparison.json`
trong thư mục V6. Dùng thư mục của lượt mới nếu cần giữ kết quả cũ.

```powershell
$router = (Resolve-Path router).Path
$archive = (Resolve-Path .worktrees/irt-router-v2/router/data).Path
$v4 = "$router/data/work/$env:IRT_TRIAL_RUN"
$v5 = "$router/data/work/$env:IRT_V5_RUN"
$v6 = "$router/data/work/$env:IRT_V6_RUN"
docker run --rm --pull never --network none --cpus 3 --memory 3g `
    -e PYTHONPATH=/app/src:/app/training/v4 -e IRT_ROUTER_NUM_THREADS=3 `
    -e OPENBLAS_NUM_THREADS=2 -e OMP_NUM_THREADS=2 `
    -v "${v4}:/v4:ro" -v "${v5}:/v5:ro" -v "${v6}:/v6" `
    -v "${v4}/checkpoint:/app/data:ro" -v "${archive}/test:/test:ro" `
    -v "${router}/src:/app/src:ro" -v "${router}/artifacts:/app/artifacts:ro" `
    -v "${router}/configs:/app/configs:ro" -v "${router}/training:/app/training:ro" `
    p135-microbatch-20261213:irt-final nice -n 15 python /app/training/v5/compare.py --include-v6
```
