# Chạy demo F05 bằng fixture

Demo dùng đăng nhập và quyền app F02 cho Overview, Request Traces và Evaluation. Gateway HTTP và Playground dùng chung router F01, nhận policy active từ F03 và ghi cùng loại trace vào F04. Provider, dataset, execution eval, scorer, bảng giá và clock eval dùng fixture. Hai server demo chỉ bind loopback. Dữ liệu trong bộ nhớ mất khi khởi động lại.

## 1. Chuẩn bị checkout sạch

Clone từ repo có nhánh demo rồi chạy các lệnh từ thư mục gốc. Dùng Python 3.11 và Node.js 24 như môi trường đã kiểm thử. Không cần tạo `.env` hay cấp API key.

```powershell
py -3.11 -m venv .venv
.venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
npm.cmd --prefix client ci
```

Cờ `-X utf8` cho pip đọc được các chú thích tiếng Việt trong `requirements.txt` trên Windows. Trên macOS/Linux, tạo môi trường bằng `python3.11 -m venv .venv`, dùng `.venv/bin/python` thay cho `.venv/Scripts/python.exe` và dùng `npm` thay cho `npm.cmd`.

## 2. Khởi động preview

Terminal 1 từ gốc repo, chạy app FastAPI chính với các nguồn demo được inject rõ ràng.

```powershell
$env:APP_ENV = "development"
$env:CORS_ORIGINS = "http://127.0.0.1:3017"
.venv/Scripts/python.exe -m tests.fixtures.g1_integration_preview --scenario pass
```

Terminal 2 từ gốc repo, build và chạy frontend.

```powershell
$env:NEXT_PUBLIC_G1_DEMO = "1"
$env:NEXT_PUBLIC_G1_DEMO_POLICY_VERSION = "policy_v2"
$env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:8017"
npm.cmd --prefix client run build
npm.cmd --prefix client run start -- --hostname 127.0.0.1 --port 3017
```

Mở [Dashboard](http://127.0.0.1:3017/login). API và frontend bind loopback. Dùng cửa sổ trình duyệt riêng cho mỗi phiên hoặc đăng xuất khi đổi vai trò. Tài khoản dưới đây được tạo bởi harness cục bộ và API login F02 cấp token.

| Vai trò | Email | Mật khẩu demo | Phạm vi |
| --- | --- | --- | --- |
| Platform Admin | `admin@example.test` | `admin-pass-123` | Toàn hệ thống, gồm quản lý Evaluation và ngưỡng F04 |
| AI Engineer A | `engineer.a@example.test` | `engineer-a-pass` | IT Helpdesk |
| AI Engineer B | `engineer.b@example.test` | `engineer-b-pass` | HR Assistant |

Để thử F04, đăng nhập Engineer A, mở **Playground** và gửi `[fallback] Synthetic request`. Chọn **View Trace** rồi đối chiếu mã request và hai attempt `model_strong` timeout, `model_balanced` thành công. Mở lại chính URL đó trong phiên B để kiểm tra thông báo **Không tìm thấy trace**. B có thể gửi prompt tổng hợp không có `[fallback]` để tạo trace thành công cho HR Assistant. Admin mở **Overview** hoặc **Request Traces** để thấy cả hai app.

Để thử API bên ngoài, tạo Gateway key trong **Applications & Keys**, gửi Bearer key vào `GET /v1/models` hoặc `POST /v1/chat/completions` trên API cổng 8017. Dùng `model=auto` và cùng prompt có `[fallback]`. So khớp `x-request-id`, `gateway_metadata.request_id` và chi tiết Request Traces. Thu hồi key trong dashboard rồi gửi lại để kiểm tra `401`.

Preview seed policy `policy_v1` đang active và ứng viên `policy_v2` của F03. Biến `NEXT_PUBLIC_G1_DEMO_POLICY_VERSION` được đọc khi build để Evaluation gửi đúng ứng viên. Test tích hợp chạy regression F05 và gọi API activate F03. Phiên bản active và model định tuyến chỉ đổi sau PASS khớp policy cùng xác nhận Admin. Evidence này có `eligible_for_production=false`.

## 3. Admin chạy benchmark hai chiến lược

1. Đăng nhập Admin. Tại **Evaluation**, chọn **Benchmark** và `team_synthetic/development_fixture_v1`. Chọn **Chạy đánh giá**.
2. Khi hoàn tất, đối chiếu **Fixed Model** với **Intelligent Routing** trên 4 cặp. Báo cáo có quality, cost, latency, success rate và coverage cho từng chiến lược. Router có fallback, một case provider error, một latency thiếu và một latency đo được bằng 0.
3. Lọc kết quả theo chiến lược hoặc tác vụ. Mở case để xem lần gọi model và xuất JSON. Khi coverage chi phí chưa đủ, số tiền hiện trong report chỉ là phần đã đo.

Đối chiếu qua CLI nếu cần artifact. Mỗi lượt ghi `report.json` và `cases.json` trong thư mục run ID riêng.

```powershell
.venv/Scripts/python.exe eval/run_routing_eval.py --mode fixture --kind benchmark --dataset-id team_synthetic --dataset-version development_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --output-dir data/f05-demo
```

## 4. Regression trả ba kết quả

Dùng terminal thứ ba từ gốc repo để chạy cả ba scenario mà vẫn giữ báo cáo chia sẻ đang mở. CLI `--strict` trả 0 cho PASS, 1 cho FAIL/thiếu dữ liệu và 2 cho lỗi chạy hoặc ghi artifact.

```powershell
foreach ($scenario in @("pass", "fail", "insufficient_data")) {
    $json = .venv/Scripts/python.exe eval/run_routing_eval.py --mode fixture --kind regression --dataset-id team_synthetic --dataset-version heldout_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --criteria-version criteria_fixture_v1 --fixture-scenario $scenario --strict --output-dir data/f05-demo
    $exitCode = $LASTEXITCODE
    $result = $json | ConvertFrom-Json
    [pscustomobject]@{
        Scenario = $scenario
        Gate = $result.regression.status
        ExitCode = $exitCode
        Report = $result.report_path
    }
}
```

| Scenario | Gate | Kết quả nhận biết |
| --- | --- | --- |
| `pass` | `pass` (exit 0) | Đủ 4/4 cặp. Candidate quality 1, cost 0,005 USD và p95 1.000 ms. |
| `fail` | `fail` (exit 1) | Candidate quality 0,75 và quality delta −0,25. |
| `insufficient_data` | `insufficient_data` (exit 1) | p95 chỉ có 3/4 mẫu. |

Để xem từng trạng thái trên UI, khởi động lại **API** với `--scenario pass`, `--scenario fail` hoặc `--scenario insufficient_data`, tải lại trang Evaluation rồi chạy **Regression held-out**. Hoàn thành hoặc xuất benchmark cần giữ trước khi restart. Mọi report fixture có `eligible_for_production=false`. Artifact regression ẩn response held-out.

## 5. Engineer chỉ đọc báo cáo đã chia sẻ cho app mình

1. Sau benchmark, Admin chọn app ID của IT Helpdesk trong **Chia sẻ báo cáo** rồi chọn **Chia sẻ**. Có thể đối chiếu ID ở **Applications & Keys**. Sao chép URL báo cáo.
2. Mở URL trong phiên Engineer A. Report, case và **Xuất JSON** giới hạn trong IT Helpdesk, gồm `dev_1` và `dev_2`. Nếu mở link khi chưa đăng nhập, Dashboard quay lại đúng báo cáo sau login.
3. Chia sẻ cùng report cho HR Assistant. Engineer B xem được link B nhưng nhận 404 khi mở link dùng ID IT Helpdesk. Engineer A nhận 404 khi mở link B.
4. Quay lại Admin, chọn ID IT Helpdesk rồi **Thu hồi**. Tải lại link A hoặc chọn **Xuất JSON** trong tab A đang mở để xác nhận dữ liệu bị gỡ. Link B vẫn đọc được.

API tại `http://127.0.0.1:8017/api/v1` dùng token từ `POST /auth/login`. Các kiểm tra thiếu evidence, FAIL, PASS sai version và PASS đúng version nhưng thiếu confirm chạy qua API F03 bằng adapter test. Launcher loopback inject nguồn gate fixture để demo activate trong bộ nhớ. App chạy với cấu hình mặc định dùng nguồn gate rỗng và từ chối activation vì thiếu evidence. [Hợp đồng API](contracts/evaluation-api.md)

## 6. Chạy lại test

```powershell
.venv/Scripts/python.exe -m pytest tests/ -v
.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py
npm.cmd --prefix client run lint
npm.cmd --prefix client run test:evaluations
```

Chạy build và test typed client lần lượt vì cả hai dùng thư mục `.next`. [Kết quả bản demo](validation.md#nghiệm-thu-bản-demo-độc-lập)

## Tích hợp và provider thật

Quality publication phía fixture dùng `quality_router_fixture_v1` hoặc `quality_fixed_fixture_v1`. Consumer test gọi `QualityService.resolve_quality` và chuyển kết quả vào `metrics_by_model`. Điểm chỉ gắn model thực sự trả kết quả, và thu hồi chia sẻ sẽ ngừng xuất điểm qua resolver. T041 phụ trách kết nối API F04. [Hợp đồng quality](contracts/integration.md#f05--f04-quality)

Xem [tasks](tasks.md) cho D01–D08, eval port F01, snapshot/giá F03, nguồn quality F04 và persistence/worker/artifact G1. Các hạng mục production còn mở được ghi theo từng task. Khi có quyền và ngân sách thực tế, kiểm lại ranh giới giá theo UTC, timeout/fallback, dữ liệu thiếu, resume worker, thu hồi quyền và bằng chứng cho F03. [Hợp đồng tích hợp](contracts/integration.md)
## Hồi quy live cho PhungAPP

Trên môi trường production, evaluator giữ file dataset đã duyệt và file tiêu chí trong thư mục riêng. Hai file được tạo cho PhungAPP trong `data/evaluation/phungapp/` của checkout. Nếu app được tạo lại ở production, gắn bộ test với ID của app trong DB đích và duyệt lại phiên bản dữ liệu. Lấy ID của policy ứng viên, Platform Admin được phép và model đối chứng đã ghim từ catalog của cùng môi trường.

```bash
python -m src.manage_regression --policy-id POLICY_ID --version POLICY_VERSION \
  --actor-id PLATFORM_ADMIN_ID --baseline FLASH_LITE_MODEL_ID \
  --dataset /evaluator/heldout-synthetic-v1.json --criteria /evaluator/criteria-v1.json --budget 1.20
```

Lệnh lấy ứng viên đã lưu, dùng quyền egress, giới hạn token, ngân sách và classifier của cấu hình F01 production. Nó lưu báo cáo đã hoàn tất, số đo từng ca đã bỏ nội dung phản hồi và bằng chứng. Bước đầu in ID lượt chạy. Nếu tiến trình bị ngắt, đối soát các lượt đã gửi trước khi khởi chạy lại. Lượt chạy này chạy trong tiến trình evaluator.

Để chạy live cho `localhost`, thêm `--local` và giữ `APP_ENV=development`. Tùy chọn này yêu cầu PostgreSQL trên loopback và tắt demo. Cấu hình hồi quy ghi nhận môi trường để bằng chứng cục bộ không mở cổng kích hoạt trên production.

Sau khi kết quả live đạt, nhập ID tại Policies, dùng **Kiểm tra báo cáo**, kiểm tra đúng phiên bản và xác nhận của Admin rồi chọn **Kích hoạt phiên bản**. Cấu hình F01 phải khớp với cấu hình gateway đang chạy. Thiết lập lịch chạy `python -m src.manage_regression --purge-expired` hằng ngày để xóa bản ghi quá 90 ngày.
