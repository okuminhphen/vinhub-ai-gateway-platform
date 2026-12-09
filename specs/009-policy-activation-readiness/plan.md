# Kế hoạch F03-09 — Kiểm tra điều kiện kích hoạt policy

## Tóm tắt

Màn Policies hiện tự suy ra điều kiện từ báo cáo F05 và kết quả validate. Backend kiểm tra thêm sự thay đổi của catalog, liên kết bằng chứng và runtime khi kích hoạt. Cho màn Policies đọc kết quả từ backend để Admin biết điều kiện đang chặn.

## Thiết kế kỹ thuật

1. Tái sử dụng kiểm tra cấu hình, catalog và bằng chứng trong `src/services/activation.py`. Kiểm tra trước dùng giao dịch chỉ đọc. Khi kích hoạt hoặc khôi phục, giữ cơ chế xác nhận, khóa và ghi audit của F03.
2. Thêm API theo policy và version, nhận mã regression tùy chọn. Giao dịch PostgreSQL chỉ đọc dùng snapshot nhất quán và đọc bằng chứng F05 không đặt khóa hàng. Khi ghi, F05 tiếp tục giữ khóa cùng giao dịch để việc kiểm tra và kích hoạt nhất quán. [Hợp đồng F03](../../docs/Contracts.md#33-f03--provider-model--routing-policy)
3. Nối API trong `client/src/lib/f03Api.ts` và render trạng thái trong panel review hiện có. Báo cáo F05 vẫn cung cấp số đo. Nút xác nhận và kích hoạt dựa trên trạng thái backend và thời hạn bằng chứng. Xóa kết quả và xác nhận khi đổi mã. Kiểm tra lại sau lỗi kích hoạt.
4. Kiểm thử bằng store bộ nhớ và nguồn F05 giả lập, sau đó kiểm tra giao dịch PostgreSQL, lint/build và luồng trên trình duyệt. Dùng quy trình duyệt UI trong `client/AGENTS.md`.

## Đối chiếu nguyên tắc

| Nguyên tắc | Cách áp dụng |
| --- | --- |
| Spec và kiểm thử | Kiểm quyền, lý do chặn, tương thích luồng kích hoạt và cập nhật sau khi đã kiểm tra. |
| Ranh giới FE và BE | Backend phân xử điều kiện. Frontend hiển thị kết quả, bước xử lý và số đo F05. |
| Phê duyệt production | Admin xác nhận và backend kiểm tra lại đúng phiên bản và bằng chứng khi ghi. |
| Dữ liệu vận hành | Dùng mã lý do và lỗi cấu hình đã lọc. Kiểm tra chỉ đọc, giữ nguyên schema và quyền theo vai trò. |
