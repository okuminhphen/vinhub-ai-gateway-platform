# Triển khai VinHub trên EC2

Bộ Compose này dùng cho stack `smartroute` đang chạy nginx trên EC2. `compose.yml` khai báo backend, frontend nội bộ, PostgreSQL, Redis, proxy nội bộ, worker `jobs` và service `router` (router IRT v3). `compose.public.yml` thêm frontend public và cổng HTTP cho ACME. `compose.https.yml` thêm cổng HTTPS và mount chứng chỉ Let’s Encrypt. Dùng cả ba file theo đúng thứ tự. `compose.gateway.yml` thêm Gateway Go cho `/v1`, chỉ dùng khi làm theo [hướng dẫn chuyển traffic](../../docs/deploy/go-gateway-cutover.md).

## Chuẩn bị bản phát hành

1. Chọn commit `develop` đã duyệt. Sao lưu DB, kiểm tra archive bằng `pg_restore --list` và lưu lại tag image, Compose, cấu hình nginx và env hiện hành trước khi đổi bản chạy.
2. Build backend và hai image frontend từ cùng commit. Gắn tag theo commit. Khi build frontend, truyền `NEXT_PUBLIC_API_BASE_URL` phù hợp với origin nội bộ hoặc public đã cấu hình.
3. Giữ file env hiện hành và giá trị production trên máy chủ. Dùng [env.example](env.example) để đối chiếu tên biến. Nếu tạo env mới từ danh sách này, bỏ các dòng tùy chọn chưa cấu hình để backend dùng giá trị mặc định. Đặt ba biến image theo tag mới. Giữ nguyên thông tin kết nối PostgreSQL và các volume hiện có. Giữ `EC2_PROXY_BIND_HOST` ở loopback. Trỏ `EC2_ACME_WEBROOT` và `EC2_CERT_DIR` tới các thư mục đang dùng cho việc cấp và gia hạn chứng chỉ. Đặt `P135_DOMAIN` theo hostname của chứng chỉ. `compose.https.yml` dùng biến này để đặt `GATEWAY_PUBLIC_BASE_URL=https://<P135_DOMAIN>` cho backend, nhờ đó tab Code của Playground hiện URL HTTPS thay vì IP và `http`. Nếu chỉ chạy `compose.yml` mà không có lớp HTTPS, đặt `GATEWAY_PUBLIC_BASE_URL` trong file env. Nếu file env nằm ngoài thư mục Compose, dùng đường dẫn tuyệt đối trong `EC2_RUNTIME_ENV_FILE`.
4. Chép các file Compose và thư mục `nginx/` từ bản phát hành đã duyệt. Giữ Compose project `smartroute` và kiểm tra cấu hình bằng `config --quiet` trước khi đổi container. Nginx thay `P135_DOMAIN` vào mẫu lúc khởi động và giữ các biến nginx như `$request_uri`.

Sau khi có lệnh deploy, chạy từ thư mục chứa ba file Compose. `EC2_ENV_FILE` là đường dẫn đến env production, còn `EC2_RUNTIME_ENV_FILE` chỉ định cùng file cho backend và jobs.

```bash
export EC2_RUNTIME_ENV_FILE="$EC2_ENV_FILE"
dc=(sudo --preserve-env=EC2_RUNTIME_ENV_FILE docker compose --env-file "$EC2_ENV_FILE"
    -f compose.yml -f compose.public.yml -f compose.https.yml)
"${dc[@]}" config --quiet
"${dc[@]}" up -d --wait
"${dc[@]}" ps
"${dc[@]}" logs --tail 100 jobs
```

Kiểm tra `/health`, migration mới nhất và log lượt đầu của `jobs`. Chỉ sửa policy hoặc bật A/B theo quy trình duyệt riêng.

## Giới hạn Gateway

Gateway mặc định dùng `32768` byte ước lượng cho đầu vào và `0,10 USD/request` cho chi phí. Để trống hai ô trong mẫu nghĩa là bỏ các dòng `F01_MAX_INPUT_TOKENS` và `F01_MAX_COST_USD` khỏi file env chạy thật để dùng mặc định. Khi đặt giá trị khác, fingerprint runtime thay đổi và bằng chứng F05 cũ có thể hiện trạng thái lệch.

## Router IRT

Request `model="auto"` do service `router` chọn model. Mã ở thư mục `router/` của repo này (bộ đoán v6): encoder `multilingual-e5-small` và LightGBM chạy trên CPU, không gọi LLM, không cần khóa API. Router chỉ trả tên model; backend gọi thẳng API của hãng sở hữu model bằng key riêng (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `DASHSCOPE_API_KEY`). Hãng thiếu key thì router không chọn model của hãng đó. Cần khoảng 2 GB RAM trống (ví dụ `t3.medium` nếu chung máy với backend và PostgreSQL). Ảnh nặng khoảng 2,5 GB vì chứa sẵn torch CPU và encoder, nên chạy không cần mạng.

Encoder (~470 MB) không nằm trong git: lúc build, Dockerfile tải nó từ Hugging Face và đóng vào ảnh. Build ảnh một lần ở máy có mạng, đẩy lên registry rồi đặt `EC2_ROUTER_IMAGE`:

```bash
docker build -t <registry>/irt-router:<commit> router/
docker push <registry>/irt-router:<commit>
```

Không có registry: `docker save <registry>/irt-router:<commit> | gzip > router.tar.gz`, chép sang server, `docker load < router.tar.gz`.

**Migration 027 khi nâng từ bản Jev.** Lúc khởi động, backend tự chạy `027_irt_router_v3.sql`: tạo 5 provider `irt_*`, tắt mọi model cũ và xóa danh sách model, provider được phép, dự phòng chỉ định và ngưỡng xác suất trong snapshot của mọi routing policy. Không khôi phục được bằng cách quay lại image cũ. Sao lưu DB (`pg_dump -Fc`) và kiểm tra archive trước khi đổi image. Sau khi lên, kiểm tra các model `irt_*` đang bật, rồi mở Routing Policy và lưu lại phiên bản nếu cần giới hạn model.

**Migration 028 xóa hẳn catalog cũ.** Ngay sau 027, `028_drop_pre_irt_catalog.sql` xóa mọi provider ngoài 5 provider `irt_*` cùng model, lịch sử giá, key đã lưu, quan sát chất lượng F04 của chúng, và **mọi request có lượt gọi tới model cũ** (kèm lượt gọi, lượt phụ, dòng A/B). Overview và Request Traces mất số liệu thời Jev. Phải có bản `pg_dump -Fc` đã kiểm tra trước khi deploy. Phiên bản routing policy cũ vẫn ghim model cũ trong snapshot: sau khi lên, với mỗi policy đang áp dụng, bấm "Phiên bản mới" rồi kích hoạt bản mới (bản mới chỉ ghim model `irt_*`).

**Thời gian chờ.** Model suy luận (gpt-6.2-sol, gemini-4-*) thường cần 10–25 giây cho câu khó. Mặc định mới là `F01_ATTEMPT_TIMEOUT_MS=25000`, `F01_REQUEST_TIMEOUT_MS=60000`; mỗi lượt thực tế dùng tối đa 2/5 trần request. Giữ `F01_MAX_COST_USD` đủ cao (mặc định 0,10) để trần chi phí không cắt bớt token đầu ra của model đắt.

Backend gọi `ROUTER_URL=http://router:8090` trong mạng nội bộ của stack. Không mở cổng router ra ngoài. Mọi đường dẫn của router trừ `/health` cần token nội bộ, xem mục dưới. Router lần đầu cần khoảng 15–30 giây để nạp model. Nếu router chưa sẵn sàng hoặc lỗi, gateway dùng `ROUTER_DEFAULT_MODEL` rồi các model còn lại theo giá/độ trễ, nên traffic không bị chặn. Kiểm tra bằng `"${dc[@]}" exec router python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8090/health').read()[:200])"`.

### Token nội bộ giữa backend và router

Backend ký mỗi lượt gọi router bằng khóa riêng, router kiểm tra bằng khóa công khai. Bản production đang chạy chưa ký, nên bật theo hai bước để request không bị từ chối giữa chừng:

1. Sinh một cặp khóa bằng `python -m src.services.internal_auth fastapi-2026-12`.
2. Đặt `INTERNAL_AUTH_SIGNING_KEY` và `INTERNAL_AUTH_PUBLIC_KEYS` cho backend. Khi chưa có Gateway Go, `INTERNAL_AUTH_PUBLIC_KEYS` để khóa công khai của chính backend. Đặt `IRT_ROUTER_AUTH_PUBLIC_KEYS` cho router với cùng khóa công khai đó và `IRT_ROUTER_AUTH_MODE=warn`.
3. Triển khai image mới của router và backend. Ở chế độ `warn`, router vẫn phục vụ request thiếu token và ghi một dòng `internal auth: request would be rejected` mỗi phút cho từng lý do.
4. Khi log không còn dòng đó, đổi `IRT_ROUTER_AUTH_MODE=enforce` rồi khởi động lại router.

Router chạy ở máy khác thì đồng hồ hai máy không được lệch quá 5 giây. Nếu backend ký sai khóa, router trả `401` và Gateway dùng `ROUTER_DEFAULT_MODEL`. `/health/router` vẫn báo `ok` vì `/health` không kiểm tra token, nên hãy gửi thử một request `auto` sau khi đổi khóa. Cách đổi khóa ở [key-rotation.md](../../docs/security/key-rotation.md#khoá-token-nội-bộ-spec-013).

## Worker cảnh báo và Policy Advisor

`jobs` dùng cùng image và cấu hình backend. Compose đợi backend healthy sau khi migration hoàn tất. Worker không mở cổng. Tắt healthcheck HTTP kế thừa từ image backend, rồi kiểm tra lượt chạy đầu qua log. Mạng mặc định của stack có đường ra ngoài cho SMTP và Slack khi cấu hình đích gửi.

Job kiểm tra cửa sổ cảnh báo đã đóng mỗi 300 giây, dọn dữ liệu theo lịch giữ lại và phân tích Policy Advisor theo lịch riêng. Ngưỡng cảnh báo hỗ trợ cửa sổ 1 hoặc 24 giờ UTC, với thời gian chờ dữ liệu đến muộn mặc định 10 phút. Dashboard có thể hiện cảnh báo khi hai kênh gửi ngoài đều tắt. Giữ `F05_ROUTING_EXPERIMENT_LIVE_APPS` trống cho đến khi app được duyệt thử nghiệm live. Xem [cấu hình các biến F04/F05](../../docs/deploy/https.md#job-nền-trên-ec2).

## Cấu hình chịu tải & DB Hardening (Production 2 Server)

Bản production đang chạy **4 backend replica** (`DATABASE_POOL_MAX_SIZE=10` mỗi replica → tổng tối đa `40/100` kết nối PostgreSQL) nối tới **5 Router IRT microbatch** trên GCP qua hầm mạng **WireGuard (`wg0`)**, kết hợp Nginx `least_conn`, `keepalive 128`, pacing `80 r/s` và **DB Hardening**:

| Biến môi trường | Mặc định code | Khuyến nghị Production | Mục đích |
| --- | --- | --- | --- |
| `DATABASE_POOL_MAX_SIZE` | `0` | `10` (× 4 replica) | Connection pool PostgreSQL mỗi tiến trình backend |
| `OBSERVABILITY_METRICS_CACHE_TTL_S` | `15` | `15` | Cache Redis cho báo cáo tổng hợp F04 (kèm SQL `statement_timeout=10s`) |
| `TRACE_ASYNC_ENABLED` | `false` | `true` | Bật đường ghi trace 3 tầng: Redis Stream → Fallback PG → Disk Spool |
| `TRACE_FLUSH_INTERVAL_S` / `TRACE_FLUSH_BATCH_SIZE` | `5` / `500` | `5` / `500` | Chu kỳ & kích thước lô xả Redis Stream xuống PostgreSQL (`XACK` sau `COMMIT`) |
| `TRACE_SPOOL_PATH` | `/app/data/trace_spool.jsonl` | Volume bền vững | Disk spool dự phòng (`fsync`, khóa liên tiến trình) khi cả Redis & PG gián đoạn |
| `POLICY_CACHE_TTL_S` / `POLICY_STALE_MAX_S` | `0` / `60` | `5` / `30` | Cache Policy/Guardrail ký HMAC, giữ luồng chat chạy xuyên qua sự cố PG tạm thời |

Bật bền vững cho Redis (`appendonly yes`, `appendfsync everysec`) và gắn volume bền vững cho `TRACE_SPOOL_PATH`. Xem số liệu kiểm chứng trước/sau trên 500.000 dòng tại [system-benchmark-2026-12-14.md](../../docs/g3/system-benchmark-2026-12-14.md).
