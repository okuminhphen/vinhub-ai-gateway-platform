# Đo Gateway với mock 15 giây

Chạy từ thư mục gốc trên máy có Python 3.12+, OpenSSH, gcloud đã xác thực, host key EC2 đã biết và quyền sudo không tương tác trên cả hai VM. Cần có sẵn các image trong A.yml và B.yml cùng image IRT đơn ghi trong run.py. Kiểm tra trước máy đích, WireGuard và thời gian cho phép dùng chung tài nguyên với production. Trên Windows đặt gcloud.cmd trên PATH.

```powershell
python eval/sla60/run.py --ec2 $env:BENCH_EC2 --key $env:BENCH_KEY --project $env:BENCH_PROJECT --out "$env:TEMP/sla60-$([guid]::NewGuid())"
```

BENCH_EC2 có dạng user@host, BENCH_KEY là đường dẫn SSH key, BENCH_PROJECT là ID dự án GCP. Thư mục đích phải mới. Giữ riêng dữ liệu gốc có ID request và tên máy. Chỉ chia sẻ summary.json sau khi kiểm tra. Dùng `python eval/sla60/analyze.py <thư-mục-kết-quả>` để tính lại. Test offline bằng `python -m pytest tests/test_sla60_benchmark.py -q`.

## Cách chạy

- run.py dùng stack Compose vhzero-sla, DB zero, dữ liệu mới cho mỗi cấu hình. A gọi một IRT 1 vCPU chỉ bind IP WireGuard cổng 8091, restart Gateway giữa các sóng. Xóa IRT tạm trước khi B gọi cụm thật cổng 8090. Không publish cổng EC2. Tài khoản và policy do seed.py, policy.py tạo trong stack đo.
- Monitor kiểm tra health công khai khoảng mỗi giây, đọc /proc và cgroup v2. Dừng tải khi health lỗi, CPU container production vượt 90% máy 15 mẫu liên tục hoặc MemAvailable dưới 800.000 KiB. Kiểm tra health riêng trước mỗi lượt. Nếu mất máy điều khiển, vào /tmp/vhsla15 trên EC2 và dùng sudo bash src/stop.sh để ngắt riêng tải đo. Kiểm tra trạng thái trước khi dọn đúng project và đúng ID IRT đã tạo.
- server.py thay acompletion trong tiến trình, chặn socket ngoài DB, Redis và IRT chỉ định. Dữ liệu usage 40 token vào, 20 ra là giả lập. Client bypass cache, timeout 75 giây. Không dùng key provider. Các mốc A/B, sweep, quá tải và soak trong run.sh và more.sh. Tổng thời gian có cả lúc chờ các request sau timeout kết thúc.
- select_rate.py chọn burst cao nhất nhận đủ, không lỗi và không quá 60 giây. Tốc độ soak bằng 70% RPS tốt nhất của sóng B đạt cùng điều kiện, làm tròn tới số nguyên. Đây là ước lượng từ sóng, cần xem kết quả soak để đánh giá độ ổn định.
- Bài Variable dùng 304 prompt từ tasks.json có hậu tố riêng. estimates.json tính theo ttfat_s + mean_completion_tokens_train / tok_s từ hai bảng latency_public và cost_latency_table trong router/artifacts/cost_latency. DeepSeek dùng giả định 1.993 token để mô phỏng khoảng 39 giây. Test kiểm tra lại từng giá trị. Độ dao động ±20% do SHA-256 của thứ tự, model và lượt thử quyết định. Lỗi timeout được mô phỏng bằng HTTPX ReadTimeout tại ngân sách Gateway truyền vào.
- Máy chạy Linux với Docker Compose, systemd, Python 3.9+ và các đường dẫn cgroup kiểu system.slice. Driver chạy cùng máy EC2 và dùng aiohttp từ image, nên CPU máy gồm cả chi phí phát tải. Quy trình tái sử dụng logic tạo dữ liệu, policy và phát tải của lượt 13–14/12, bổ sung đối chiếu F04, timing, đo tài nguyên và timeout.
