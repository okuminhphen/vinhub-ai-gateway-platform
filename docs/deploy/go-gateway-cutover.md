# Chuyển traffic `/v1` sang Gateway Go

Hướng dẫn cho stack `smartroute` trên máy chủ, theo [đặc tả 013](../../specs/013-go-gateway/spec.md). Mọi lệnh chạy trong thư mục chứa các file Compose ([deploy/ec2](../../deploy/ec2/README.md)).

**Quay về Python ngay khi có sự cố:**

```bash
sudo ./go-share.sh 0
```

Request mới về Python trong khoảng hai giây. Client đang giữ sẵn kết nối rảnh có thể gửi thêm một request theo tỷ lệ cũ trong 10 giây đầu. Request đang chạy ở Go vẫn được trả lời xong.

## Cách hoạt động

- Nginx chia từng request `/v1` theo tỷ lệ trong `nginx/gateway/share.conf`. Bản trong repo để 0%.
- Go tự phục vụ app bật cache phản hồi khi hai Gateway dùng cùng `APP_ENV`, `F01_RESPONSE_CACHE_REDIS_URL` (Redis ≥ 7.4), `F01_RESPONSE_CACHE_KEY` và `F01_RESPONSE_CACHE_TIMEOUT_MS` (mặc định 50 ms). Go cũ, gói cấu hình cũ hoặc thiếu cấu hình kho thì app này vẫn chạy trên Python. Regex tự viết và A/B cũng chuyển sang Python.
- Trước khi tăng tỷ lệ Go, dùng app thử đã bật cache gửi hai lần cùng câu hỏi tổng hợp. Kiểm tra `X-Gateway-Cache` lần lượt là `miss` và `hit`, ID khác nhau và `cache_source_request_id` trỏ tới lượt đầu.
- Nginx không kết nối được Go thì gửi request mới sang Python. Request đang chạy lúc Go chết đột ngột sẽ lỗi `502`, và không được gửi lại vì có thể đã tốn tiền gọi model.
- Đăng nhập, dashboard và Playground không đi qua Go.

## Chuẩn bị một lần

Mỗi mức tăng traffic, và lượt thử đầu tiên với model thật, cần chủ repo duyệt.

1. Triển khai bản backend và router có token nội bộ theo [deploy/ec2/README.md](../../deploy/ec2/README.md#token-nội-bộ-giữa-backend-và-router). So file Nginx trên máy chủ với bản trong repo trước khi chép, vì máy chủ có thể có chỉnh riêng như `least_conn`, `keepalive` và giới hạn tốc độ. Giữ lại các chỉnh đó. Nginx phải từ bản 1.27.4 trở lên.
2. Kiểm tra file env đã có `TRACE_ASYNC_ENABLED=true` và `POLICY_CACHE_TTL_S=5`. Thiếu biến đầu thì Go chuyển mọi request chat sang Python.
3. Build image từ cùng commit với backend rồi đẩy lên registry:

   ```bash
   docker build -t <registry>/vinhub-gateway:<commit> gateway/
   docker push <registry>/vinhub-gateway:<commit>
   ```

4. Sinh cặp khóa riêng cho Go bằng `python -m src.services.internal_auth gateway-2026-12`. Sau đó sửa file env:

   | Biến | Giá trị |
   |---|---|
   | `EC2_GATEWAY_IMAGE` | Image vừa build |
   | `GATEWAY_DB_PASSWORD` | Kết quả của `openssl rand -hex 32` |
   | `GATEWAY_INTERNAL_AUTH_SIGNING_KEY` | Khóa riêng vừa sinh |
   | `INTERNAL_AUTH_PUBLIC_KEYS` | Thêm khóa công khai vừa sinh, cách khóa cũ bằng dấu phẩy |
   | `IRT_ROUTER_AUTH_PUBLIC_KEYS` | Thêm cùng khóa công khai đó |

   Mỗi bản Go mở tối đa 10 kết nối PostgreSQL. Bốn backend và một bản Go dùng tối đa 50 trên 100 kết nối.

5. Khai báo lệnh Compose có thêm `compose.gateway.yml`. Làm lại bước này mỗi khi mở phiên SSH mới:

   ```bash
   export EC2_RUNTIME_ENV_FILE="$EC2_ENV_FILE"
   export GATEWAY_DB_PASSWORD="$(sudo sed -n 's/^GATEWAY_DB_PASSWORD=//p' "$EC2_ENV_FILE")"
   dc=(sudo --preserve-env=EC2_RUNTIME_ENV_FILE,GATEWAY_DB_PASSWORD docker compose --env-file "$EC2_ENV_FILE"
       -f compose.yml -f compose.public.yml -f compose.https.yml -f compose.gateway.yml)
   "${dc[@]}" config --quiet
   ```

6. Tạo tài khoản PostgreSQL chỉ đọc cho Go. Lệnh này chạy lại được:

   ```bash
   "${dc[@]}" exec -T -e GATEWAY_DB_PASSWORD postgres \
     sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < postgres/gateway-role.sql
   ```

7. Bật Go. Tỷ lệ vẫn là 0% nên chưa có request nào tới Go:

   ```bash
   sudo ./go-share.sh
   "${dc[@]}" up -d --wait backend router
   "${dc[@]}" up -d --wait gateway proxy public-proxy
   ```

8. Kiểm tra Go đọc được key và cấu hình. Lệnh này chỉ lấy danh sách model, không tốn tiền. Dán Gateway key khi được hỏi, rồi nhấn Enter:

   ```bash
   read -rs GATEWAY_KEY && export GATEWAY_KEY
   sudo --preserve-env=GATEWAY_KEY docker exec -e GATEWAY_KEY smartroute-backend-1 python -c "
   import os, urllib.request
   request = urllib.request.Request('http://gateway:8100/v1/models', headers={'Authorization': 'Bearer ' + os.environ['GATEWAY_KEY']})
   print(urllib.request.urlopen(request, timeout=10).read()[:300])"
   unset GATEWAY_KEY
   ```

## Tăng traffic

Các mức là 5, 25, 50 và 100. Giữ mỗi mức ít nhất 24 giờ.

```bash
sudo ./go-share.sh 5
```

Sau khi đổi, kiểm tra ngay và vài lần trong ngày:

```bash
sudo ./go-share.sh report 1h
"${dc[@]}" logs --since 1h gateway | grep -E '"level":"(WARN|ERROR)"' | tail -20
```

`report` đếm theo Gateway đã trả lời. Chỉ tăng tiếp khi:

- Tỷ lệ `5xx` của Go không cao hơn Python trong cùng khoảng thời gian.
- Dòng "Chia cho Go nhưng Python trả lời" bằng 0. Khác 0 nghĩa là Go từng không nhận kết nối.
- Dashboard hiện trace và chi phí của các request mới.

Đưa về 0% khi tỷ lệ lỗi của Go cao hơn Python, chi phí hoặc model được chọn khác thường, hoặc log Go có lỗi lặp lại mà chưa rõ nguyên nhân.

## Việc thường gặp

**Cập nhật Go lên bản mới.** Đổi `EC2_GATEWAY_IMAGE`, rồi:

```bash
sudo ./go-share.sh 0
"${dc[@]}" up -d --wait gateway
sudo ./go-share.sh 25
```

Lệnh `up` có thể chờ tới 80 giây để request đang chạy kịp xong. Dòng cuối đặt lại tỷ lệ đang dùng trước đó.

**Chép bản phát hành mới lên máy chủ.** `share.conf` trong repo là 0%, nên traffic sẽ về Python ở lần Nginx nạp lại cấu hình tiếp theo. Chạy lại `go-share.sh` với tỷ lệ mong muốn.

**Đổi mật khẩu PostgreSQL của Go.** Đưa về 0%, đổi `GATEWAY_DB_PASSWORD`, chạy lại bước 5, 6 và lệnh `up -d --wait gateway`.

**Gỡ hẳn Go.** Đưa về 0% trước. Trace chưa gửi được nằm trong volume `gateway-traces`, nên đừng xóa volume khi Redis vừa có sự cố.

```bash
sudo ./go-share.sh 0
"${dc[@]}" rm --stop --force gateway
```

Khi tỷ lệ là 0% và không có container Go, log Nginx có dòng `gateway could not be resolved`. Dòng này vô hại.

## Kết quả diễn tập

Hai lượt liên tiếp ngày 27/12/2026, tải đều 12 request mỗi giây, hãng model và router giả lập, mỗi câu trả lời mất khoảng hai giây:

| Bước | Request bị rớt | Ghi chú |
|---|---:|---|
| Tăng 0%, 5%, 25%, 50%, 100% | 0 | |
| Từ 100% về 0% | 0 | Request cuối tới Go sau 1,9 và 2,2 giây. 25 request đang chạy đều xong |
| Dừng Go đúng cách khi đang ở 100% | 0 | Python nhận thay |
| Bật lại Go | 0 | Go nhận lại request sau khoảng 10 giây |
| Giết Go đột ngột khi đang ở 100% | 26 | Đúng các request đang chạy ở Go. Request mới sang Python |

Mọi request trả lời thành công đều có trace: 1.416 và 1.470. Tài khoản PostgreSQL của Go đọc được bảng key, không đọc được bảng trace và không ghi được.

Diễn tập chưa thử model thật, HTTPS có traffic, nhiều bản backend, hoặc router ở máy khác.

Chạy lại trên máy phát triển, không tốn tiền:

```bash
docker compose -f eval/gateway_baseline.compose.yml build gateway gateway-go
python -m eval.rehearse_go_cutover
```
