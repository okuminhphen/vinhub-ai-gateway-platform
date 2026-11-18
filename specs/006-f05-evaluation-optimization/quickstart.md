# Chạy demo F05 bằng fixture

Bản demo dùng nhánh `codex/006-f05-evaluation-optimization`, phát triển từ `6a81143`. Benchmark, regression và chia sẻ báo cáo chạy bằng dataset, execution, scorer, bảng giá và clock fixture. Hai server demo chỉ bind loopback. Repo và quyền chia sẻ của preview nằm trong bộ nhớ và mất khi khởi động lại.

## 1. Chuẩn bị checkout sạch

Clone từ repo có nhánh demo rồi chạy các lệnh từ thư mục gốc. Dùng Python 3.11 và Node.js 24 như môi trường đã kiểm thử. Không cần tạo `.env` hay cấp API key.

```powershell
git switch codex/006-f05-evaluation-optimization
py -3.11 -m venv .venv
.venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
npm.cmd --prefix client ci
```

Cờ `-X utf8` cho pip đọc được các chú thích tiếng Việt trong `requirements.txt` trên Windows. Trên macOS/Linux, tạo môi trường bằng `python3.11 -m venv .venv`, dùng `.venv/bin/python` thay cho `.venv/Scripts/python.exe` và dùng `npm` thay cho `npm.cmd`.

## 2. Khởi động preview

Terminal 1 từ gốc repo, chạy API fixture:

```powershell
.venv/Scripts/python.exe -m tests.fixtures.f05.preview --scenario pass
```

Terminal 2 từ gốc repo, build và chạy frontend:

```powershell
$env:NEXT_PUBLIC_F05_PREVIEW = "1"
$env:NEXT_PUBLIC_EVALUATION_API_BASE_URL = "http://127.0.0.1:8015"
npm.cmd --prefix client run build
npm.cmd --prefix client run start -- --hostname 127.0.0.1 --port 3015
```

Mở [Evaluation](http://127.0.0.1:3015/evaluations). Nếu cổng 8015 hoặc 3015 đang do một preview khác sử dụng, dừng preview đó trước khi chạy. Dùng cùng một API process từ lúc chạy benchmark tới khi thử chia sẻ và thu hồi.

## 3. Admin chạy benchmark hai chiến lược

1. Tại **Evaluation**, chọn **Benchmark** và `team_synthetic/development_fixture_v1`. Chọn **Chạy đánh giá**.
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

1. Sau benchmark, giữ trang Admin mở. Trong **Chia sẻ báo cáo**, chọn `app_001` rồi chọn **Chia sẻ**. Mở link được tạo trong tab mới để dễ quay lại trang Admin.
2. Link `/applications/app_001/evaluation-reports/{report_id}` tự dùng vai trò Engineer fixture của `app_001`. Báo cáo chỉ có `app_001` và hai case `dev_1`, `dev_2`. Kiểm tra cả chi tiết case lẫn **Xuất JSON**. Màn Engineer chỉ có thao tác đọc và export.
3. Để thử cách ly, Admin có thể chia sẻ cùng report cho `app_002`. Mở URL thay `app_001` bằng `app_002` với cùng phiên Engineer fixture. Màn hình báo không tìm thấy.
4. Quay lại Admin, chọn `app_001` rồi **Thu hồi**. Tải lại link của `app_001` hoặc chọn **Xuất JSON** ở tab Engineer đang mở. Quyền đọc bị thu hồi và dữ liệu không còn hiển thị.

Harness dùng token riêng `Bearer f05-preview-admin` và `Bearer f05-preview-engineer` nếu cần gọi API trực tiếp. Cổng API là `http://127.0.0.1:8015/api/v1`. Admin POST `/admin/evaluations/reports/{report_id}/shares` với `{"application_id":"app_001"}`, Engineer GET `/applications/{app_id}/evaluation-reports/{report_id}`, `/cases` hoặc `/export`. Admin DELETE `/admin/evaluations/reports/{report_id}/shares/{app_id}` để thu hồi. [Hợp đồng API](contracts/evaluation-api.md)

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

Xem [tasks](tasks.md) cho D01–D08, eval port F01, đăng nhập F02, snapshot/giá F03, nguồn quality F04 và persistence/worker/artifact G1. Những hạng mục này giữ mở trên nhánh demo. Khi có quyền và ngân sách thực tế, kiểm lại ranh giới giá theo UTC, timeout/fallback, dữ liệu thiếu, resume worker, thu hồi quyền và bằng chứng cho F03. [Hợp đồng tích hợp](contracts/integration.md)
