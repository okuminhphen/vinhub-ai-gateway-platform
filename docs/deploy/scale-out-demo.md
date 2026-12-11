# Đo scale ngang Gateway với Router IRT

Phép đo dùng Gateway HTTP, PostgreSQL, Redis và Router IRT v3 trên máy local. Provider thay bằng phản hồi tổng hợp ở 0, 20, 2.000 hoặc 8.000 ms. Bộ đo không đánh giá chất lượng câu trả lời.

## Chuẩn bị

Dùng một database PostgreSQL riêng cho thử nghiệm. Đặt `P135_TEST_POSTGRES_URL` hoặc truyền `--env-file` trỏ đến file có `POSTGRES_USER`, `POSTGRES_PASSWORD` và `POSTGRES_PORT`. Runner mặc định chọn database `p135_test`, tạo schema riêng rồi dọn schema sau đo. Đặt `P135_TEST_REDIS_URL` nếu dùng cổng Redis riêng. Giữ cả PostgreSQL, Redis và địa chỉ router ở loopback.

```powershell
python -m pip install -r requirements.txt
docker compose --env-file .env -f infrastructure.yml up -d --wait postgres redis router
# Chỉ chạy câu sau nếu chưa có database test.
docker compose --env-file .env -f infrastructure.yml exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" p135_test'
```

Lần đầu build router lấy encoder và dependency. Sau khi có image, router chạy offline. Mặc định đo `http://127.0.0.1:8090` và đọc mẫu CPU/RAM từ container `p135-infra-router-1`. Nếu dùng port hoặc tên container riêng thì truyền `--router-url` và `--router-container`. Đóng ứng dụng tốn CPU trước khi đo và để máy yên. Ô có CPU nền trên 15% được gắn cảnh báo.

## Đo tải đầy đủ và đối chứng

```powershell
$out = 'eval/results/gateway-scale-benchmark-irt'
$fake = Join-Path $env:TEMP 'p135-scale-irt-fake'
python -m eval.run_scale_benchmark --router real --seconds 35 --output-dir $out
python -m eval.run_scale_benchmark --router fake --configs 6x10 --concurrency 500 `
  --upstream-ms 0,20,2000,8000 --seconds 35 --output-dir $fake
python -m eval.run_scale_benchmark --render-only --output-dir $out `
  --compare-fake (Join-Path $fake 'report.json')
```

Ma trận chính có 60 ô. Dự kiến khoảng 45–60 phút tùy máy với `--seconds 35`, cộng vài phút cho đối chứng. Bốn ô fake chỉ dùng để đối chiếu ở mức 500 đồng thời. Nếu dừng giữa chừng, giữ nguyên tham số và thêm `--resume`. `--render-only` sinh lại báo cáo từ JSON đã lưu.

- `1x0@develop` đo đường đọc và event loop trên develop `0e66f04` với một backend và không pool. Các ô `@develop` có pool bật pool để đo riêng hiệu ứng của pool. Các ô còn lại dùng đường đọc đã tối ưu. Bản benchmark chạy các tiến trình Uvicorn riêng và máy bắn tải chia đều giữa chúng.
- Tổng trần pool của mọi backend cộng phần dùng ngoài phép đo phải thấp hơn `max_connections`. Hết thời hạn mượn kết nối thì nhận HTTP 503.
- Dấu † cho biết thông lượng gần trần của máy bắn tải. Độ trễ máy bắn tải và độ trễ Gateway trong F04 được ghi riêng. Overhead trừ thời gian provider giả, bao gồm IRT. Cổng trạng thái là **sập** khi lỗi trên 5%, không có request thành công hoặc có backend thoát. **Lag** khi overhead p95 trên 2.000 ms. Các ô còn lại là **ổn**.
- Trước mỗi ô real, runner chờ bộ đếm hoàn tất của IRT ổn định. Timeout ở Gateway có thể để lại suy luận đang chờ trong Router.
- Phần IRT ghi p50/p95 từ trace F04 của quyết định thành công, số timeout, số request dùng model mặc định và mẫu CPU/RAM Docker. Nếu router thật chậm hơn đối chứng cùng cấu hình, kiểm tra thêm hàng đợi của tiến trình suy luận, CPU nền và trần máy bắn tải trước khi quy kết.

## Demo request thật có phí

Chạy sau khi có báo cáo. Gateway phải dùng cùng PostgreSQL với `DATABASE_URL` hoặc `P135_DEMO_DATABASE_URL`. Tạo Gateway key cho app đang active, có `allow_external_egress=true` và đang dùng một Routing Policy IRT. Lưu key trong `P135_GATEWAY_KEY` ở biến môi trường hoặc file `.env` cục bộ. Script không in key và chỉ gửi khi người chạy đặt `--confirm-spend`.

```powershell
python -m eval.run_e2e_live_demo --base-url http://127.0.0.1:8000 `
  --count 12 --max-usd 0.30 --confirm-spend --output-dir $out
```

Ngân sách cấu hình mặc định là 0,30 USD. Script dừng trước khi gửi câu tiếp theo nếu dự toán cho mọi fallback vượt tiền còn lại, hoặc dừng ngay nếu chi phí vừa ghi nhận đã vượt trần. Dự toán sử dụng giá catalog và trần token mỗi lần gọi. Chi phí ghi nhận theo usage và giá trong trace F04, gồm các lượt fallback đã tính được. Nếu thiếu dữ liệu tính phí hoặc request bị mất kết nối, runner lưu tình trạng chưa xác định và dừng. Không chạy lại trên cùng báo cáo có demo. Thời gian thường vài phút và phụ thuộc provider. Cùng `REPORT.md` sẽ có câu mẫu, model được IRT chọn, model thực trả lời, token, chi phí và request ID để tra dashboard.

## Demo cân bằng tải qua Nginx

### Thông điệp chính

Nói một câu trước khi chạy lệnh nào:

> Gateway của nhóm không nhớ gì giữa hai request. Mọi thứ cần nhớ nằm ở PostgreSQL và Redis. Vì vậy muốn chịu thêm tải thì thêm bản backend, và mất một bản thì hệ thống vẫn chạy.

Năm cảnh bên dưới lần lượt chứng minh câu đó. Mỗi cảnh có một con số hoặc một dòng output để khán giả tự đối chiếu.

### Chuẩn bị

Chạy từ thư mục gốc của repo. Cần Docker Desktop đang chạy, file `.env` đã dùng cho backend dev, và một Gateway key của app có policy đang active.

```powershell
docker compose -f infrastructure.yml up -d --wait
```

```powershell
$env:SCALE_DEMO_ENV_FILE = (Resolve-Path .env).Path
```

```powershell
function dc { docker compose --env-file $env:SCALE_DEMO_ENV_FILE -f deploy/scale-demo/compose.yml @args }
```

```powershell
dc up -d --build --wait
```

```powershell
dc ps
```

`dc ps` phải hiện ba container `p135-scale-demo-gateway-1` đến `-3` ở trạng thái `healthy` và một container `proxy`. Trạng thái healthy lấy từ `GET /ready`, tức mỗi bản đã nối được PostgreSQL. Load balancer nghe ở `http://127.0.0.1:8088`.

Nhập Gateway key vào biến môi trường mà không hiện lên màn hình:

```powershell
$env:P135_GATEWAY_KEY = [Net.NetworkCredential]::new('', (Read-Host 'Gateway key' -AsSecureString)).Password
```

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `SCALE_DEMO_REPLICAS` | 3 | Số bản backend khi `up`. |
| `SCALE_DEMO_POOL_MAX_SIZE` | 10 | Trần kết nối PostgreSQL của mỗi bản. Đặt 0 để tắt pool khi so sánh. |
| `SCALE_DEMO_RATE_LIMIT` | 60 | Giới hạn request chat mỗi phút cho một app. |
| `SCALE_DEMO_PORT` | 8088 | Cổng của load balancer trên máy local. |

Cảnh 1, 4 và 5 chỉ gọi `GET /v1/models` nên không tốn phí provider. Cảnh 2 gọi provider đúng một lần. Cảnh 3 không gọi provider khi app đã bật cache, và script dừng lại nếu cache chưa bật.

### Cảnh 1 — Request được chia cho các bản

```powershell
python scripts/scale_demo.py balance
```

Output liệt kê số lượt mỗi bản đã trả, lấy từ header `X-Upstream` do nginx gắn. Ba dòng xấp xỉ 20 lượt mỗi bản.

Lời nói: "Sáu mươi request cùng một Gateway key, ba bản chia nhau trả lời. Không có sticky session. Bản nào nhận cũng xác thực được key và đọc được policy, vì cả hai nằm ở PostgreSQL."

### Cảnh 2 — Miss ở một bản, hit ở bản khác

```powershell
python scripts/scale_demo.py cache
```

Lượt 1 có `cache=miss` và độ trễ của một lượt gọi model. Các lượt sau có `cache=hit`, độ trễ thấp hơn hẳn, cột `nguồn` trỏ về request ID của lượt 1 và cột `bản` đổi sang bản khác.

Lời nói: "Lượt đầu đi tới provider và tốn tiền. Các lượt sau do bản khác trả, lấy từ Redis, chi phí bằng 0. Cache nằm ngoài tiến trình nên thêm bản backend không làm giảm tỷ lệ hit. Nội dung trong Redis đã mã hoá, và request có PII thì không vào cache."

Nếu không có lượt hit, cột `cache` ghi lý do trong ngoặc. `disabled` là policy của app chưa bật cache. `egress_denied` là app chưa có quyền gửi ra ngoài. `store_unavailable` là backend thiếu `F01_RESPONSE_CACHE_KEY`.

### Cảnh 3 — Rate limit đếm chung

Đợi 60 giây sau cảnh 2 để cửa sổ đếm trôi qua, rồi chạy:

```powershell
python scripts/scale_demo.py ratelimit
```

Script gửi 2 lượt mồi rồi bắn 100 request cùng lúc. Dòng kết luận phải là 60 lượt qua tính cả lượt mồi, bằng `GATEWAY_RATE_LIMIT_PER_MINUTE`. Các lượt còn lại nhận `429` kèm `Retry-After`.

Lời nói: "Một trăm request rơi vào ba bản khác nhau, nhưng đúng sáu mươi lượt qua. Nếu mỗi bản tự đếm trong bộ nhớ thì con số này sẽ là một trăm tám mươi. Bộ đếm là một đoạn Lua chạy nguyên khối trong Redis và dùng đồng hồ của Redis, nên các bản không cần đồng bộ giờ."

### Cảnh 4 — Tắt một bản, đổi cấu hình, hệ thống vẫn chạy

Mở hai cửa sổ terminal. Ở cửa sổ thứ nhất:

```powershell
python scripts/scale_demo.py watch --seconds 90
```

Mỗi giây in một dòng: số lượt từng bản trả, số lỗi theo mã và dấu vân tay của danh sách model. Ở cửa sổ thứ hai, tắt một bản:

```powershell
docker stop p135-scale-demo-gateway-2
```

`docker stop` gửi tín hiệu dừng và cho bản đó tối đa 10 giây để trả xong request đang xử lý. Trong output, bản thứ hai biến mất, hai bản còn lại nhận phần của nó. Request đầu tiên gặp bản đã tắt chậm thêm tối đa 1 giây vì nginx chờ kết nối rồi mới chuyển bản. Bật lại:

```powershell
docker start p135-scale-demo-gateway-2
```

Lời nói: "Tôi vừa tắt một bản giữa lúc đang có tải. Load balancer thấy bản đó không nhận kết nối và chuyển request sang hai bản còn lại. Không ai mất phiên, vì không có phiên nào nằm trong bản vừa tắt. Đây cũng là cách nhóm triển khai phiên bản mới: thay từng bản một."

Vẫn để `watch` chạy, mở Dashboard đang dùng cùng PostgreSQL, vào trang Applications và bấm **Disable app** cho app của Gateway key đang dùng. Ngay dòng kế tiếp, cả ba bản cùng trả `FORBIDDEN`. Bấm **Enable app**, cả ba bản phục vụ lại. Thao tác này có ghi audit.

Lời nói: "Tôi vừa khoá một ứng dụng ở một nơi. Cả ba bản từ chối ngay ở request kế tiếp, không bản nào phải khởi động lại, vì không bản nào giữ bản sao cấu hình trong bộ nhớ. Thu hồi key, kích hoạt hay khôi phục policy cũng đi theo đúng đường này."

### Cảnh 5 — Thông lượng theo số bản và theo pool

Chạy ba lần với ba cấu hình, mỗi lần ghi lại bảng script in ra.

```powershell
python scripts/scale_demo.py load --label "3 bản, pool 10"
```

Giảm xuống một bản rồi cho nginx đọc lại danh sách:

```powershell
dc up -d --scale gateway=1 --no-recreate; dc exec proxy nginx -s reload
```

```powershell
python scripts/scale_demo.py load --label "1 bản, pool 10"
```

Tắt pool, chạy lại ba bản:

```powershell
$env:SCALE_DEMO_POOL_MAX_SIZE = "0"; dc up -d --scale gateway=3 --wait; dc exec proxy nginx -s reload
```

```powershell
python scripts/scale_demo.py load --label "3 bản, không pool"
```

Cảnh này chỉ gọi `GET /v1/models` để khán giả thấy số đổi ngay trên màn hình. Số dùng để kết luận lấy từ [benchmark trước và sau nâng cấp](#đo-tải-đầy-đủ-và-đối-chứng), vì benchmark đó đo cả đường `POST /v1/chat/completions`.

Lời nói: "Mỗi request vào Gateway cần vài truy vấn PostgreSQL để xác thực key, đọc policy và ghi trace. Không có pool thì mỗi truy vấn là một lần bắt tay kết nối mới. Có pool thì mỗi bản giữ tối đa mười kết nối và dùng lại. Ba bản là ba mươi kết nối, nằm dưới trần một trăm của PostgreSQL. Con số này là thứ nhóm kiểm soát khi thêm bản."

Trả về trạng thái ban đầu và dọn dẹp:

```powershell
Remove-Item Env:SCALE_DEMO_POOL_MAX_SIZE; dc down
```

### Câu hỏi khán giả hay hỏi

| Câu hỏi | Trả lời |
| --- | --- |
| Một nghìn user cùng lúc thì sao? | Tầng API thêm bản được vì không giữ state. Trần thật là quota của provider và một PostgreSQL chính. Gateway đã có rate limit theo app, ngân sách từng request và fallback khi provider trả 429. |
| Thêm bản có tăng được quota provider không? | Không. Quota gắn với key của provider. Thêm bản chỉ giúp Gateway không trở thành điểm nghẽn. |
| Redis chết thì sao? | Rate limit rơi về đếm trong bộ nhớ của từng bản, nên giới hạn thực tế nhân theo số bản cho đến khi Redis trở lại. Cache bị bỏ qua và request vẫn được phục vụ. Gateway không phụ thuộc Redis để trả lời. |
| PostgreSQL chết thì sao? | Gateway trả `503`. `GET /ready` của từng bản cũng trả `503`. Đây là điểm lỗi đơn hiện tại, bước tiếp theo là PostgreSQL được quản lý có bản dự phòng. |
| Sao không cache policy trong RAM cho nhanh? | Vì đổi lại là rủi ro sai. Thu hồi key hoặc khôi phục policy phải có hiệu lực ngay trên mọi bản. Nhóm chọn đọc lại từ PostgreSQL và giảm chi phí bằng pool. |
| Sao không dùng Kubernetes hay autoscaling? | Chưa cần ở quy mô này. Phần khó của scale ngang là không giữ state trong tiến trình, và phần đó đã xong. Chuyển sang nền tảng điều phối nào cũng dùng lại được `GET /ready` và trần pool. |
| Request đang chạy trên bản bị tắt thì sao? | Tắt có báo trước thì bản đó trả xong request đang xử lý. Tắt đột ngột thì request đang chạy trên bản đó lỗi, và nginx không tự gửi lại để tránh gọi provider hai lần. |

### Giới hạn cần nói thật

- nginx bản mã nguồn mở chỉ phát hiện bản lỗi khi kết nối thất bại. Nó không gọi `GET /ready`. Load balancer có kiểm tra chủ động, ví dụ ALB, mới dùng được endpoint này để loại bản mất PostgreSQL.
- Sau khi đổi số bản, nginx cần `reload` để đọc lại danh sách từ Docker DNS.
- Circuit breaker theo provider nằm trong bộ nhớ từng bản, nên mỗi bản tự đếm lỗi trước khi mở mạch.
- Lượt eval F05 chạy nền trong tiến trình của bản đã nhận. Tránh chạy eval trong lúc demo.
- Request A/B ở nhánh B giữ một kết nối trong lúc mở kết nối khác. Trần pool cần lớn hơn số request A/B đồng thời dự kiến.
- nginx, PostgreSQL và Redis trong demo đều chạy một bản. Demo này nói về tầng API.

Nguồn code: [Pool và migration](../../src/db.py) · [`/ready`](../../src/main.py) · [Compose demo](../../deploy/scale-demo/compose.yml) · [Cấu hình nginx](../../deploy/scale-demo/nginx.conf) · [Script demo](../../scripts/scale_demo.py) · [Script benchmark](../../eval/run_scale_benchmark.py)
