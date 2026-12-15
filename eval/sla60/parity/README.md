# Đo đối chứng với bản sao production

Dùng Python 3.12 trên máy điều phối và hai máy Linux có Docker Compose, systemd, cgroup v2. Cần quyền SSH và sudo đã cấp. Đây là phép đo có tải trên tài nguyên dùng chung, chỉ chạy trong khung giờ đã thống nhất. Không có lệnh thay đổi production. Dùng thư mục riêng chưa tồn tại `/tmp/vhpar` mode 700 ở mỗi đầu, không tái sử dụng tài nguyên của lần chạy khác. Trong các bước dưới, thư mục riêng local được gọi là OUT, có SSH config tên hosts với alias parEC và parGC.

1. Từ gốc repo chạy `python eval/sla60/parity/prepare.py OUT/src`. Bộ tạo dùng lại server, ghi pool, hook socket, pg, bảng latency và hàm delay của SLA60. Chép src tới thư mục riêng cả hai máy. Chạy `inputs.py` trong thư mục private của checkout để lấy 304 bản ghi đầu từ blob 305 câu test v2. Cần lịch sử Git có blob này. Chỉ chuyển prompts.json đến GCP.
2. Cả hai máy khởi động bộ theo dõi trước khi tạo tải, thay SIDE bằng ec2 hoặc gcp. Kiểm tra dịch vụ hoạt động và host.jsonl liên tục. Monitor lấy mẫu khoảng mỗi giây. Dừng khi health công khai lỗi, CPU nhóm production trên 90% 15 mẫu liên tiếp hoặc MemAvailable dưới 800.000 KiB. Monitor EC2 có thể dừng toàn bộ đường vào bản sao bằng docker kill. Monitor GCP dừng driver. File stop ngăn lượt kế tiếp. Giới hạn 14.400 mẫu.

```bash
sudo systemd-run --unit=vhparwatch --working-directory="$PWD" -p StandardOutput=file:$PWD/host.jsonl /usr/bin/python3 -u "$PWD/src/watch.py" SIDE
```

3. EC2 chạy các lệnh sau từ thư mục riêng. Không xuất nội dung compose.json, data/session, policy.json hoặc TLS key. Tài khoản tổng hợp, secret và chứng chỉ được tạo tại chỗ. Kiểm tra mọi replica healthy và so lại diff theo tên biến.

```bash
python3 src/clone.py
cp src/tune.py .
dc(){ sudo docker compose -p vhpar -f compose.json "$@"; }
dc up -d postgres redis
dc exec -T postgres pg_isready
dc run --rm --no-deps -T backend python /bench/seed_many.py
dc up -d backend internal public
sudo systemd-run --unit=vhparpg --working-directory="$PWD" -p StandardOutput=file:$PWD/pg.txt /usr/bin/docker exec vhpar-backend-1 python /bench/pg.py
```

4. GCP dùng `python:3.11-slim`, cài aiohttp 3.13.3 vào deps trong thư mục riêng bằng pip --target qua container tạm. Chép src/driver.py ra thư mục riêng. Chạy `python3 src/reference.py` để lấy mix trực tiếp, rồi `python3 src/inputs.py` để tạo forced.json. Nếu khác 125 DeepSeek cần đối chiếu lại phân bố trước khi chạy. Dùng scp -3 qua máy điều phối để chép forced.json vào src của EC2 và chép data/session cùng tls.crt từ EC2 sang GCP (session mode 600). Không chuyển khóa hay request production.
5. Chạy từ gốc repo trên máy điều phối, ví dụ một sóng bằng `python eval/sla60/parity/waves.py OUT Natural,1500,80,500,0,0 F800,800,80,800,0,0`. Mỗi đối số là tên, burst, rate, tổng gửi, RPS đặt (0 cho một sóng), cờ hai proxy. Tên bắt đầu F dùng độ trễ cưỡng bức ở lần thử đầu, các lần sau dùng đúng model. Dùng tên duy nhất, theo thứ tự trong JSON và khoảng nghỉ như waves.py. Giữ app dưới 60/phút, không chạy song song hai driver. Cần kiểm health trước mỗi lượt. Bài soak dùng FSoak,1500,80,8400,14,0. Hai máy cần giữ đồng bộ đồng hồ.
6. Chờ trace xả hết. Chạy bash src/export.sh trên EC2. Giải nén ec.tgz vào OUT/ec và chép đúng các file kết quả từng lượt cùng host.jsonl, mix.json, forced.json từ GCP vào OUT/gc. Chạy `python eval/sla60/parity/results.py OUT`. Kiểm tra checksum, đối chiếu HTTP, trace, số lần thử và cờ blocked trước khi kết luận. Giữ file thô có ID trong vùng riêng.
7. Dọn đúng compose project bằng `dc down -v --remove-orphans`. Kiểm tra volume ẩn danh, network, container, cổng 8443 trên IP WireGuard. Khi xong theo dõi, tạo file finish trên mỗi máy, kiểm tra monitor đã dừng rồi chỉ xóa thư mục tạm đã xác minh. Kiểm lại cả hai cụm production, các bộ đếm WireGuard và health.

Test offline bằng `python -m pytest tests/test_prod_parity.py -q`. Kết quả test không xác nhận trạng thái của hạ tầng live.
