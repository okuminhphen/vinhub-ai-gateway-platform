# Đo scale ngang Gateway với Router IRT

Phép đo dùng Gateway HTTP, PostgreSQL, Redis và Router IRT v3 trên máy local. Provider thay bằng phản hồi tổng hợp ở 0, 20, 2.000 hoặc 8.000 ms. Bộ đo không đánh giá chất lượng câu trả lời.

## Chuẩn bị

Mở PowerShell tại worktree chứa benchmark. Thay `<repo-goc>` bằng đường dẫn checkout gốc có `.venv` và `.env` của Gateway.

```powershell
$repo = '<repo-goc>'
$py = Join-Path $repo '.venv\Scripts\python.exe'
$infraEnv = Join-Path $repo '.env'
```

Dùng một database PostgreSQL riêng cho thử nghiệm. Đặt `P135_TEST_POSTGRES_URL` hoặc truyền `--env-file` trỏ đến file có `POSTGRES_USER`, `POSTGRES_PASSWORD` và `POSTGRES_PORT`. Runner mặc định chọn database `p135_test`, tạo schema riêng rồi dọn schema sau đo. Đặt `P135_TEST_REDIS_URL` nếu dùng cổng Redis riêng. Giữ cả PostgreSQL, Redis và địa chỉ router ở loopback.

```powershell
& $py -m pip install -r requirements.txt
docker compose --env-file $infraEnv -f infrastructure.yml up -d --wait postgres redis router
# Chỉ chạy câu sau nếu chưa có database test.
docker compose --env-file $infraEnv -f infrastructure.yml exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" p135_test'
```

Lần đầu build router lấy encoder và dependency. Sau khi có image, router chạy offline. Mặc định đo `http://127.0.0.1:8090` và đọc mẫu CPU/RAM từ container `p135-infra-router-1`. Nếu dùng port hoặc tên container riêng thì truyền `--router-url` và `--router-container`. Đóng ứng dụng tốn CPU trước khi đo và để máy yên. Ô có CPU nền trên 15% được gắn cảnh báo.

## Đo tải đầy đủ và đối chứng

```powershell
$out = 'eval/results/gateway-scale-benchmark-irt'
$fake = Join-Path $env:TEMP 'p135-scale-irt-fake'
& $py -m eval.run_scale_benchmark --router real --env-file $infraEnv --seconds 35 --output-dir $out
& $py -m eval.run_scale_benchmark --router fake --env-file $infraEnv --configs 6x10 --concurrency 500 `
  --upstream-ms 0,20,2000,8000 --seconds 35 --output-dir $fake
& $py -m eval.run_scale_benchmark --render-only --output-dir $out `
  --compare-fake (Join-Path $fake 'report.json')
```

Ma trận chính có 60 ô. Dự kiến khoảng 45–60 phút tùy máy với `--seconds 35`, cộng vài phút cho đối chứng. Bốn ô fake chỉ dùng để đối chiếu ở mức 500 đồng thời. Nếu dừng giữa chừng, giữ nguyên tham số và thêm `--resume`. `--render-only` sinh lại báo cáo từ JSON đã lưu.

- `1x0@develop` đo đường đọc và event loop trên develop `0e66f04` với một backend và không pool. Các ô `@develop` có pool bật pool để đo riêng hiệu ứng của pool. Các ô còn lại dùng đường đọc đã tối ưu. Bản benchmark chạy các tiến trình Uvicorn riêng và máy bắn tải chia đều giữa chúng.
- Tổng trần pool của mọi backend cộng phần dùng ngoài phép đo phải thấp hơn `max_connections`. Hết thời hạn mượn kết nối thì nhận HTTP 503.
- Dấu † cho biết thông lượng gần trần của máy bắn tải. Độ trễ máy bắn tải và độ trễ Gateway trong F04 được ghi riêng. Overhead trừ thời gian provider giả, bao gồm IRT. Cổng trạng thái là **sập** khi lỗi trên 5%, không có request thành công hoặc có backend thoát. **Lag** khi overhead p95 trên 2.000 ms. Các ô còn lại là **ổn**.
- Trước mỗi ô real, runner chờ bộ đếm hoàn tất của IRT ổn định. Timeout ở Gateway có thể để lại suy luận đang chờ trong Router.
- Phần IRT ghi p50/p95 từ trace F04 của quyết định thành công, số timeout, số request dùng model mặc định và mẫu CPU/RAM Docker. Nếu router thật chậm hơn đối chứng cùng cấu hình, kiểm tra thêm hàng đợi của tiến trình suy luận, CPU nền và trần máy bắn tải trước khi quy kết.

## Demo request thật có phí

Chạy sau khi báo cáo benchmark đã có `report.json`. Dùng `$py` và `$infraEnv` đã đặt ở phần chuẩn bị.

### 1. Bật Router IRT

```powershell
docker compose --env-file $infraEnv -f infrastructure.yml up -d --no-deps --no-recreate router
```

```powershell
(Invoke-RestMethod 'http://127.0.0.1:8090/health').status
```

Chờ kết quả `ok`. Cổng 8000 có thể vẫn phục vụ container dev trong suốt demo.

### 2. Chọn DB IRT

Chọn rõ một DB IRT đã có sẵn, ví dụ `p135_irt`. Xác nhận DB bạn chọn dành cho demo, vì request thật sẽ ghi trace vào DB đó. Launcher dựng URL PostgreSQL từ `POSTGRES_*` trong `.env` gốc. Lúc khởi động, launcher kiểm tra migration 027/028, danh sách migration và checksum so với worktree. Launcher từ chối DB dev dùng chung `p135`, DB còn migration chưa áp dụng và DB có migration mới hơn backend.

```powershell
$db = 'p135_irt'
```

### 3. Chạy Gateway 8010 và Dashboard 5173

Mở hai cửa sổ PowerShell tại worktree. Trong mỗi cửa sổ, đặt lại `$py`, `$infraEnv` và `$db` như ở các bước trên.

**Cửa sổ 1 — Gateway.** Launcher dùng key provider từ `.env` gốc và đặt `ROUTER_URL=http://127.0.0.1:8090`. Origin Dashboard được thêm vào CORS của chính tiến trình demo.

```powershell
& $py -m eval.run_irt_demo_gateway --env-file $infraEnv --database $db --serve
```

**Cửa sổ 2 — Dashboard.** Nếu worktree chưa có dependency frontend, chạy `npm --prefix client ci` trước.

```powershell
& $py -m eval.run_irt_demo_dashboard
```

Mở [Dashboard demo](http://localhost:5173/login). Dashboard gọi API tại `http://127.0.0.1:8010`. CSP cho phép kết nối tới API này. Sau khi đăng nhập, Dashboard dùng Bearer token lưu trong session của tab. Nếu đổi cổng, truyền cùng một `--dashboard-origin http://localhost:CỔNG` cho cả hai launcher và mở đúng URL đó. Khi một cổng bận, launcher báo lỗi và dừng.

### 4. Tạo app, áp dụng Routing Policy IRT và tạo Gateway key

1. Đăng nhập bằng tài khoản **Platform Admin** đã có trong DB được chọn.
2. Mở **Applications** → **+ Tạo ứng dụng**. Chọn app vừa tạo, bấm **Bật gửi ra ngoài** và xác nhận. Trạng thái app cần là **Đang chạy** và **Gửi ra provider ngoài: Bật**.
3. Mở **Routing Policy**. Dùng một policy IRT đã có hoặc bấm **+ Tạo policy**, đặt tên, chọn model IRT đang bật mà Gateway có key provider, rồi **Lưu bản nháp**. Bấm **Áp dụng**, chọn đúng app, nhập lý do, đánh dấu **Xác nhận phiên bản**, rồi bấm **Áp dụng cho app đã chọn**. Mở số app được gán trên policy để kiểm tra phiên bản hiện áp dụng cho app.
4. Quay lại **Applications**, chọn app và bấm **+ Tạo key** → **Tạo key**. Sao chép key ngay tại hộp thoại vì key đầy đủ chỉ hiện một lần.

Các thao tác trên ghi app, policy, key và audit vào DB được chọn. Lượt demo thật cũng ghi trace vào DB đó.

Nếu quên mật khẩu admin, chạy khối sau từ một cửa sổ PowerShell ở worktree, với cùng `$infraEnv` và `$db`. Lệnh kiểm tra DB khớp migration rồi mới gọi `src.manage_user`. Nhập mật khẩu qua lời nhắc của CLI.

```powershell
$previousDbUrl = $env:DATABASE_URL
try {
    $demoDsn = & $py -c 'import sys; from dotenv import dotenv_values; from eval.irt_demo_preflight import local_database_url, read_irt_catalog; dsn = local_database_url(dotenv_values(sys.argv[1]), sys.argv[2]); read_irt_catalog(dsn, for_startup=True); print(dsn)' $infraEnv $db
    if ($LASTEXITCODE -ne 0 -or -not $demoDsn) { throw 'DB chưa khớp với Gateway demo.' }
    $env:DATABASE_URL = $demoDsn
    & $py -m src.manage_user change-password --email (Read-Host 'Email admin trong DB demo')
} finally {
    $env:DATABASE_URL = $previousDbUrl
    Remove-Variable demoDsn,previousDbUrl -ErrorAction SilentlyContinue
}
```

Trong cửa sổ thứ ba tại worktree, chạy lại lệnh dưới đây để xác nhận ID app và phiên bản policy. Lệnh chỉ đọc và không in key.

```powershell
& $py -m eval.run_irt_demo_gateway --env-file $infraEnv --database $db --list-apps
```

### 5. Kiểm tra rồi chạy demo

`--database` phải là cùng DB đã chọn cho Gateway 8010. Nếu dùng `DATABASE_URL` hoặc `P135_DEMO_DATABASE_URL` thay cho `--database`, DSN đó phải trỏ tới PostgreSQL của chính Gateway. Preflight kiểm tra `/ready`, migration, catalog router và policy. Khi có key, nó còn kiểm tra `/v1/models` bằng chính key đó. Policy lưu cùng kiểu `smart_routing` cho Jev và IRT, nên runner xác nhận quyết định thực tế từ trace F04 sau từng request. Nó ghi `not_irt` rồi dừng nếu router dùng fallback, trace thiếu hoặc strategy sai. Chi phí đã xác minh của request vừa gửi vẫn được cộng vào báo cáo.

Có thể chạy preflight riêng mà không cần báo cáo benchmark. Có thể đặt Gateway key trong session để kiểm tra cả app và policy. Nếu chưa có key, lệnh chỉ kết luận điều kiện của Gateway, DB và router.

```powershell
& $py -m eval.run_e2e_live_demo --preflight-only --env-file $infraEnv --database $db --base-url http://127.0.0.1:8010
```

Khi muốn chạy có phí:

```powershell
try {
    $env:P135_GATEWAY_KEY = [Net.NetworkCredential]::new('', (Read-Host 'Gateway key' -AsSecureString)).Password
    & $py -m eval.run_e2e_live_demo --env-file $infraEnv --database $db --base-url http://127.0.0.1:8010 `
      --count 12 --max-usd 0.30 --confirm-spend --output-dir $out
} finally {
    Remove-Item Env:P135_GATEWAY_KEY -ErrorAction SilentlyContinue
}
```

### 6. Tắt Dashboard và Gateway demo

Nhấn `Ctrl+C` ở cửa sổ Dashboard 5173, sau đó nhấn `Ctrl+C` ở cửa sổ Gateway 8010.

### Ước lượng chi phí

Ngân sách mặc định là 0,30 USD và trần trả lời mặc định là 512 token mỗi lượt gọi model. Theo 12 mức giá trong [migration 027](../../migrations/027_irt_router_v3.sql), dự toán bảo thủ cho một request là khoảng **0,075–0,078 USD** với 12 câu mặc định, hoặc tối đa **0,083 USD** nếu dùng đủ 20 câu. Dự toán tính đủ 512 token đầu ra cho từng model trong chuỗi và chặn trên đầu vào bằng hai lần số byte UTF-8 cộng 256. Khi chạy, script dùng giá trong catalog của Gateway.

Với một lượt gọi dùng khoảng 100 token đầu vào và 100–400 token đầu ra, chi phí dự kiến theo giá trên là **0,000045–0,00315 USD/request** nếu model trả lời là Qwen Flash, GPT-5.6 Luna hoặc Gemini 4 Hydrogen. Model đắt hơn, token suy luận và fallback có thể làm số đó tăng. Chi phí ghi nhận lấy từ usage và giá trong trace F04.

Script dừng trước khi gửi câu tiếp theo nếu dự toán vượt phần ngân sách còn lại, hoặc dừng sau lượt vừa ghi nhận nếu tổng phí đã vượt trần. Nếu thiếu dữ liệu tính phí hoặc mất kết nối, runner lưu trạng thái chưa xác định rồi dừng. Mỗi báo cáo ghi một lượt demo. Trong `REPORT.md`, số lượt gọi model và mã lỗi lượt đầu nếu có giúp nhận ra fallback, cùng model được IRT chọn, model thực trả lời, token, chi phí và request ID để tra dashboard.

## Demo cân bằng tải qua Nginx

### Thông điệp chính

Nói một câu trước khi chạy lệnh nào:

> Các bản Gateway dùng chung PostgreSQL và Redis để xác thực request và áp dụng policy. Khi một bản dừng, các bản còn lại vẫn phục vụ.

Các lệnh bên dưới chỉ gọi `GET /v1/models`. Phần demo có phí dùng lệnh riêng ở trên.

### Chuẩn bị

Chạy từ thư mục gốc của worktree và dùng `$py`, `$infraEnv` đã đặt ở phần chuẩn bị. Cần Docker Desktop đang chạy và một Gateway key của app có policy đang active.

```powershell
docker compose --env-file $infraEnv -f infrastructure.yml up -d --wait
```

```powershell
$env:SCALE_DEMO_ENV_FILE = $infraEnv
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

### Cảnh 1 — Request được chia cho các bản

```powershell
& $py scripts/scale_demo.py balance
```

Output liệt kê số lượt mỗi bản đã trả, lấy từ header `X-Upstream` do nginx gắn. Ba dòng xấp xỉ 20 lượt mỗi bản.

Lời nói: "Sáu mươi request cùng một Gateway key, ba bản chia nhau trả lời. Không có sticky session. Bản nào nhận cũng xác thực được key và đọc được policy, vì cả hai nằm ở PostgreSQL."

### Cảnh 2 — Tắt một bản, đổi cấu hình, hệ thống vẫn chạy

Mở hai cửa sổ terminal. Ở cửa sổ thứ nhất:

```powershell
& $py scripts/scale_demo.py watch --seconds 90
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

### Cảnh 3 — Thông lượng theo số bản và theo pool

Chạy ba lần với ba cấu hình, mỗi lần ghi lại bảng script in ra.

```powershell
& $py scripts/scale_demo.py load --label "3 bản, pool 10"
```

Giảm xuống một bản rồi cho nginx đọc lại danh sách:

```powershell
dc up -d --scale gateway=1 --no-recreate; dc exec proxy nginx -s reload
```

```powershell
& $py scripts/scale_demo.py load --label "1 bản, pool 10"
```

Tắt pool, chạy lại ba bản:

```powershell
$env:SCALE_DEMO_POOL_MAX_SIZE = "0"; dc up -d --scale gateway=3 --wait; dc exec proxy nginx -s reload
```

```powershell
& $py scripts/scale_demo.py load --label "3 bản, không pool"
```

Số dùng để kết luận lấy từ [benchmark trước và sau nâng cấp](#đo-tải-đầy-đủ-và-đối-chứng), vì benchmark đó đo cả đường `POST /v1/chat/completions`.

Lời nói: "Mỗi request vào Gateway cần vài truy vấn PostgreSQL để xác thực key, đọc policy và ghi trace. Không có pool thì mỗi truy vấn là một lần bắt tay kết nối mới. Có pool thì mỗi bản giữ tối đa mười kết nối và dùng lại. Ba bản là ba mươi kết nối, nằm dưới trần một trăm của PostgreSQL. Con số này là thứ nhóm kiểm soát khi thêm bản."

Trả về trạng thái ban đầu và dọn dẹp:

```powershell
Remove-Item Env:SCALE_DEMO_POOL_MAX_SIZE
Remove-Item Env:P135_GATEWAY_KEY -ErrorAction SilentlyContinue
dc down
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
