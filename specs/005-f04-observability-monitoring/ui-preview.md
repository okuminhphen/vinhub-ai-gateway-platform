# Preview F04 — Overview và Request Traces

**Đã chọn Điều tra cho T015.** Hai phương án dùng cùng dữ liệu mẫu, quyền và hợp đồng HTTP.

## Tổng quan

```text
┌─────────────┬─────────────────────────────────────────────────┐
│ SmartRoute  │ Overview                           [Vai trò ▾] │
│ Overview    │ [Ứng dụng ▾]  [Model ▾]  [Khoảng thời gian ▾]    │
│ Applications│ Requests   Chi phí   P95   Tỷ lệ lỗi   Fallback │
│ Playground  │ Requests theo ngày  │ Model trả kết quả         │
│ Traces      │ Request gần đây                   [Xem tất cả] │
│             │ ID        Ứng dụng    Trạng thái   Chi phí      │
└─────────────┴─────────────────────────────────────────────────┘
```

Ưu tiên KPI và biểu đồ để kiểm tra vận hành. Chọn mã trong bảng hoặc từ Playground để chuyển sang Request Traces và mở ngăn chi tiết của request tương ứng. Mục **Xem tất cả** mở lịch sử với bộ lọc hiện tại.

## Điều tra

```text
┌─────────────┬─────────────────────────────────────────────────┐
│ SmartRoute  │ Overview                           [Vai trò ▾] │
│ Overview    │ [Ứng dụng ▾]  [Model ▾]  [Khoảng thời gian ▾]    │
│ Applications│ Requests · Chi phí · P95 · Lỗi · Fallback      │
│ Playground  │ Request gần đây                   [Xem tất cả] │
│ Traces      │ ID        Ứng dụng    Trạng thái   Chi phí      │
│             │ Requests theo ngày  │ Model trả kết quả         │
└─────────────┴─────────────────────────────────────────────────┘
```

Đặt bảng ngay dưới KPI gọn để người dùng mở request nhanh. Request Traces hiển thị bảng và timeline cạnh nhau trên desktop, xếp dọc trên màn hình hẹp. Link từ Playground mở đúng request trong cùng bố cục.

## Dữ liệu để duyệt

- Admin xem tổng 5 request, AI Engineer A xem 3 request app A, AI Engineer B xem 2 request app B. Bộ lọc model dựa trên các attempt đã dispatch.
- `req_001` mở timeline gồm `model_strong` timeout và `model_balanced` thành công. Trace ghi 470 token của kết quả cuối, metrics cộng 590 token của cả hai lượt. Tổng chi phí của trace là 0,0051 USD.
- `req_004` thiếu chi phí và latency, hiển thị N/A. `req_005` có chi phí và latency bằng 0. Cửa sổ ngày 17/11 UTC có 0 request và số đo N/A. Khi có dữ liệu một phần, KPI ghi số mẫu đo được.
- S1 và S4 xác định bố cục, menu và luồng mở chi tiết. Bố cục tham khảo sidebar, nhóm lọc và KPI của Usage, cùng bảng và chi tiết của Logs tại commit được chỉ định. [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md) · [Usage LiteLLM](https://github.com/BerriAI/litellm/tree/6a1f81b9f8bd365718e781c50141fd3164721dbb/litellm/ui/litellm-dashboard/src/components/UsagePage) · [Logs LiteLLM](https://github.com/BerriAI/litellm/tree/6a1f81b9f8bd365718e781c50141fd3164721dbb/litellm/ui/litellm-dashboard/src/components/logs) · [Trace mẫu](../../tests/fixtures/f04_traces.json)

## Chạy Overview với trace mẫu

Từ gốc repo, mở hai cửa sổ PowerShell. API mẫu nạp trace, bảng giá và quyền ứng dụng vào app FastAPI trên loopback.

```powershell
$env:CORS_ORIGINS = "http://127.0.0.1:3014"
.venv/Scripts/python.exe -m tests.fixtures.f04_preview
```

```powershell
$env:NEXT_PUBLIC_F04_PREVIEW = "1"
$env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:8014"
npm.cmd --prefix client run dev -- --hostname 127.0.0.1 --port 3014
```

Mở [Overview mẫu](http://127.0.0.1:3014/overview). Chọn **Platform Admin**, **AI Engineer A** và **AI Engineer B** để đối chiếu 5/3/2 request. Để xem cửa sổ rỗng, chọn từ ngày 17/11/2026 đến trước ngày 18/11/2026 UTC.

## Duyệt Request Traces

- Từ Overview, chọn một Request ID để mở timeline hoặc chọn **Xem tất cả trace** để giữ bộ lọc khi sang lịch sử.
- Mở [Playground mẫu](http://127.0.0.1:3014/requests/playground-sample) rồi chọn **Xem trace của req_001**. Timeline ghi lượt timeout trước lượt thành công.
- Trong [Request Traces](http://127.0.0.1:3014/requests), Admin có hai trang lịch sử. `req_005` có chi phí và latency bằng 0. `req_004` có lỗi provider và số đo N/A. `req_003` đã hủy trước khi gửi lượt gọi model.
- Với **AI Engineer B**, mở [trace của app A](http://127.0.0.1:3014/requests?role=engineer_b&request_id=req_001) và [mã chưa tồn tại](http://127.0.0.1:3014/requests?role=engineer_b&request_id=req_unknown) để đối chiếu trạng thái **Không tìm thấy trace**.

## Duyệt cảnh báo

- Mở [Overview mẫu](http://127.0.0.1:3014/overview) với **Platform Admin**. Cửa sổ 08:00–09:00 UTC ngày 16/11 có cảnh báo chi phí app A (0,00768 USD vượt 0,005 USD) và cảnh báo P95 toàn hệ thống (11.620 ms vượt 9.000 ms).
- Mở **Quản lý ngưỡng cảnh báo** để tạo, sửa hoặc tắt một ngưỡng. Cảnh báo đã phát hiển thị số đo và ngưỡng lúc phát. Dữ liệu thử được khôi phục khi khởi động lại API mẫu.
- **AI Engineer A** thấy cảnh báo chi phí của app A. **AI Engineer B** thấy danh sách rỗng. Bộ lọc ứng dụng và khoảng ngày trên Overview áp dụng cho danh sách cảnh báo.
