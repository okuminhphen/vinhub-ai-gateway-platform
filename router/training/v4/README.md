# Thử nghiệm IRT cho F01

Chạy từ gốc P-135 trên PowerShell với Docker Desktop. Cần image Linux có dependencies
của router, pytest và encoder E5 đã cache. Image mặc định là bản có sẵn trên máy thử.

```powershell
./router/training/v4/start.ps1 -Archive .worktrees/irt-router-v2/router/data
```

Lệnh in tên container và thư mục kết quả. Theo dõi bằng `docker logs -f <tên>`.
Container dùng CPU với hạn mức tương đương 4 lõi, nice 15, 3 GiB RAM, không gắn GPU,
không có mạng. Các thư mục đầu vào chỉ được đọc. Khi container kết thúc thành công,
kiểm tra `results.json` rồi dùng `docker rm <tên>` để bỏ bản sao tạm của dữ liệu.
Kết quả nằm trong `router/data/work/<tên>` và được Git bỏ qua.

## Dữ liệu và cách đọc kết quả

- Khôi phục từ `requests_rewritten.jsonl` và `responses.jsonl.gz` của hai tập v2.
  Chia theo ID trong IRT v3, đưa `suyluan_0610` vào train. Kiểm tra đủ 35.423 ô thật.
  Câu viết lại có thể khác bản v3 đã sửa. Nhãn đạt/trượt được dùng lại từ lần gọi cũ.
- Fit 2PL, chia 5 fold, tạo embedding, train LightGBM và hiệu chỉnh isotonic bằng script v3
  trong thư mục tạm. Giữ quy tắc v3 điền ô thiếu ở các câu cả 5 model rẻ đều đạt.
  Tập đánh giá gồm 304 câu có đủ nhãn thật của 12 model.
- Train riêng bộ phân loại trên 1.500 cặp câu tổng hợp dùng toán hạng hai chữ số.
  Nhãn chỉ mô tả loại tác vụ. Bộ này giới hạn ở cộng, trừ và nhân đơn lẻ. Với một
  tin nhắn độc lập có điểm nhận diện từ 0,95, thử quy tắc ngưỡng của chế độ cân bằng.
  Chỉ đổi khi đạt ngưỡng, chi phí dự đoán giảm và không có ghi đè riêng về cách chọn.
- Trong `results.json`, `v3` là predictor gốc, `retrained` là predictor train lại.
  Mỗi cặp `correct`, `counts`, `example`, `estimated_usd` lần lượt là trước và sau
  khi thêm bộ nhận diện. `correct` dùng 304 câu có nhãn. `counts` và `estimated_usd`
  dùng 120 lượt tính một chữ số, có thể lặp. `example` dùng riêng câu “2+ 2 = mấy”.
  Chi phí là ước tính của policy. Không có kết quả trả lời thật cho 120 lượt này.

## Thử lại một câu

Đặt `$name` bằng tên lượt train vừa xong. Chỉ nạp pickle từ lượt train tin cậy.
Thêm `--published` sau `replay.py` để thử bộ nhận diện với predictor gốc.

```powershell
$OutputEncoding = [Text.UTF8Encoding]::new($false)
'{"model":"auto","messages":[{"role":"user","content":"2+ 2 = mấy"}],"metadata":{"max_latency_ms":10000}}' |
    docker run -i --rm --network none --cpus 4 --memory 3g --memory-swap 3g `
    -v "${PWD}/router/data/work/${name}:/trial:ro" -v "${PWD}/router/training/v4:/trial-code:ro" `
    -v "${PWD}/router/src:/app/src:ro" -v "${PWD}/router/configs:/app/configs:ro" `
    -v "${PWD}/router/artifacts:/app/artifacts:ro" -e PYTHONPATH=/app/src `
    p135-microbatch-20261213:irt-final nice -n 15 python /trial-code/replay.py
```

## Chạy thử qua Gateway F01

Từ gốc repo, dùng một PostgreSQL riêng cho test và một lượt train tin cậy.
Compose chỉ khởi động hai dịch vụ chọn model trên localhost. Bộ test tự khởi động
FastAPI, tạo schema PostgreSQL riêng, kích hoạt policy thử và giả lập LiteLLM.
Hai biến URL thử nghiệm chỉ được đọc trong pytest.

```powershell
$env:IRT_TRIAL_RUN = $name
$file = "router/training/v4/compose.trial.yml"
docker compose -f $file up -d --wait
$env:P135_IRT_V3_URL = "http://" + (docker compose -f $file port v3 8090)
$env:P135_IRT_V4_URL = "http://" + (docker compose -f $file port v4 8090)
# P135_TEST_POSTGRES_URL trỏ tới PostgreSQL test trước khi chạy pytest.
python -m pytest tests/postgres/test_irt_trial.py -v -s
docker compose -f $file down
```

Để nối một tiến trình Gateway thử khác chạy trên máy, đặt `ROUTER_URL` cho riêng
tiến trình đó bằng URL V4 khi dịch vụ đang chạy. Khi quay về V3, dùng URL V3 và
khởi động lại Gateway. Tránh dùng chung cache phản hồi khi so sánh. Dịch vụ V4
nạp `arithmetic.pkl` cùng predictor và kiểm tra registry trước khi nhận request.
Gateway ghi phiên bản trong trace. Các lượt dùng model mặc định khi IRT lỗi hoặc
chỉ còn một model hợp lệ không được tính là lượt chọn của V4.
