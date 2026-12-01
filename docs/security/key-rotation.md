# Xoay khoá mã hoá provider key và khoá cache

## `PROVIDER_CREDENTIAL_ENCRYPTION_KEY`

Provider key nhập qua trang Models được lưu trong bảng `provider_credentials`, mã hoá bằng Fernet. Biến `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` nhận một hoặc nhiều key, cách nhau bằng dấu phẩy:

- Key **đầu tiên** mã hoá mọi dữ liệu mới.
- **Mọi** key trong danh sách giải mã được dữ liệu cũ (MultiFernet).
- Có key không hợp lệ thì backend coi như chưa cấu hình kho key và từ chối lưu provider key mới.

### Quy trình

1. Sinh key mới:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
2. Đặt key mới **lên đầu**, giữ key cũ phía sau, rồi khởi động lại backend:
   ```
   PROVIDER_CREDENTIAL_ENCRYPTION_KEY=<key-mới>,<key-cũ>
   ```
   Backend vẫn đọc được provider key cũ; key nhập mới được mã hoá bằng key mới.
3. Kiểm tra rồi mã hoá lại toàn bộ bằng key mới:
   ```bash
   python -m src.manage_credentials check        # số dòng giải mã được, không ghi gì
   python -m src.manage_credentials re-encrypt   # mã hoá lại trong một giao dịch
   ```
   Nếu còn dòng không giải mã được bằng các key đang cấu hình, lệnh không đổi dòng nào và báo số dòng lỗi. Thêm key cũ còn thiếu vào danh sách rồi chạy lại.
4. Bỏ key cũ khỏi danh sách và khởi động lại backend.
5. Huỷ mọi bản sao của key cũ.

Lệnh không in provider key ra màn hình. Sao lưu database trước bước 3.

## Khoá cache phản hồi (`F01_RESPONSE_CACHE_KEY`, spec 007)

Khoá này băm nội dung đã che PII thành key cache trong Redis (HMAC), để người đọc được Redis không dò lại được prompt. Khoá cache không dùng MultiFernet:

- Đổi `F01_RESPONSE_CACHE_KEY` làm **mọi mục cache hiện có không còn trùng**: request sau đó là cache miss và gọi provider như bình thường cho đến khi cache đầy lại. Không mất dữ liệu nghiệp vụ; mục cũ tự hết hạn theo TTL.
- Đổi khi nghi lộ khoá, hoặc cùng lúc xoay các bí mật khác của server. Chi phí là một đợt cache miss.
- `F01_RESPONSE_CACHE_KEY` tách riêng với `PROVIDER_CREDENTIAL_ENCRYPTION_KEY`; xoay khoá provider không ảnh hưởng cache và ngược lại.
