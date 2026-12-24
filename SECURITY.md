# Chính sách bảo mật

## Báo cáo lỗ hổng

**Không** mở public issue cho lỗ hổng bảo mật.

Dùng [GitHub Security Advisories của repo](https://github.com/okuminhphen/vinhub-ai-gateway-platform/security/advisories/new)
để báo cáo riêng tư. Vui lòng mô tả: loại lỗ hổng, file/dòng liên quan, các bước
tái hiện, và tác động bạn đánh giá. Không gửi key, token hay dữ liệu người dùng thật trong báo cáo.

Chúng tôi sẽ phản hồi trong vòng 7 ngày làm việc.

## Bảo mật riêng của P-135

### Gateway key (F02)

- Key có dạng `gw_...`, chỉ hiện đầy đủ **một lần** khi tạo. Backend lưu SHA-256 và tiền tố hiển thị, không lưu bản thô.
- Mỗi key thuộc đúng một application. Thu hồi key (`DELETE /api/v1/keys/{id}`) hoặc tắt application chặn xác thực mới ngay, trước khi gọi provider.
- Bộ che PII của Gateway che cả key `gw_...` nếu nó xuất hiện trong prompt hoặc phản hồi model.
- Nghi lộ key: thu hồi key cũ, tạo key mới, cập nhật ứng dụng tích hợp, rồi xem Request Traces của app để tìm lượt gọi lạ.

### Provider key (F03)

- Key OpenAI, Gemini, Groq chỉ nằm ở server: biến môi trường (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`) hoặc bảng `provider_credentials` được mã hoá bằng `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` (Fernet). API và dashboard chỉ trả 4 ký tự cuối.
- `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` không nằm trong PostgreSQL. Mất khoá này thì không giải mã được key đã lưu; lộ khoá này cùng bản sao database thì coi như lộ mọi provider key.

### PII và egress (F01)

- Chỉ app trong `F01_EXTERNAL_EGRESS_APP_IDS` được gửi dữ liệu ra provider ngoài.
- Gateway che PII (email, số điện thoại Việt Nam, CCCD, số thẻ qua kiểm tra Luhn, bí mật nhận diện được) trước **mọi** lượt gọi ra ngoài: classifier, model chính, fallback và eval live. Không che được an toàn thì không gửi.
- Phản hồi của model được lọc lại trước khi trả về. Trace F04 chỉ lưu metadata và số mục đã che, không lưu nội dung prompt.

### Đích nhận cảnh báo (F04)

- Mật khẩu `F04_ALERT_SMTP_PASSWORD` và các URL webhook trong `F04_ALERT_SLACK_DESTINATIONS` là bí mật. Lưu tại máy chủ hoặc kho secret của môi trường triển khai, ngoài Git và cấu hình frontend.
- Management API trả tham chiếu đích `destination_ref` cùng kênh và trạng thái cấu hình. Giá trị đích, URL webhook và thông tin đăng nhập SMTP nằm ở phía server. Outbox chỉ giữ tham chiếu và metadata của cảnh báo chi phí.

### Tài khoản dashboard

- Đăng nhập có giới hạn tần suất và khoá tạm sau nhiều lần sai. Đăng xuất, khoá tài khoản hoặc đổi mật khẩu thu hồi mọi access token đang có.
- Tạo, khoá và thu hồi phiên tài khoản bằng `python -m src.manage_user`. Lệnh đọc mật khẩu từ terminal, không nhận qua tham số.

### Quy trình xoay key

| Loại | Khi nào | Cách làm |
| --- | --- | --- |
| Gateway key | Nghi lộ, nhân sự rời dự án, định kỳ theo app | Tạo key mới trên dashboard, đổi ở ứng dụng tích hợp, thu hồi key cũ |
| Provider key | Nghi lộ, đổi tài khoản hãng | Tạo key mới ở hãng, cập nhật ở trang Models (hoặc biến môi trường) và xác minh lại, rồi huỷ key cũ ở hãng |
| `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` | Nghi lộ khoá hoặc bản sao database | Theo [quy trình xoay khoá](docs/security/key-rotation.md): đặt key mới lên đầu danh sách, chạy `python -m src.manage_credentials re-encrypt`, rồi bỏ key cũ. Khoá cache `F01_RESPONSE_CACHE_KEY` là khoá riêng; đổi nó chỉ làm cache hiện có thành cache miss |
| `AUTH_SECRET` | Nghi lộ | Đặt giá trị mới (≥ 32 ký tự) và khởi động lại backend. Mọi người phải đăng nhập lại |
| Mật khẩu PostgreSQL/Redis | Nghi lộ, đổi máy chủ | Đổi trong dịch vụ, cập nhật `.env` của server, khởi động lại |

## Nếu bạn lỡ commit một API key

Xoá key khỏi file rồi commit tiếp là **chưa đủ** — giá trị cũ vẫn nằm trong git
history và trong mọi bản clone/fork đã tồn tại. Coi như key đã lộ hoàn toàn.

Làm theo thứ tự này:

1. **Xoay key ngay (rotate).** Đây là bước duy nhất thật sự vô hiệu hoá key cũ.
   Mọi bước còn lại chỉ là dọn dẹp.
2. Thay bằng placeholder trong file, commit.
3. Báo maintainer. Chỉ maintainer quyết định có viết lại history hay không
   (dùng [git-filter-repo](https://github.com/newren/git-filter-repo) rồi force-push,
   mọi người phải re-clone). Không tự force-push lên `develop` hoặc `main`.
4. Maintainer kiểm tra fork và cache của GitHub.

## Bảo mật khi làm việc trong repo

- **Không bao giờ** đặt key thật vào `.env.example` — file đó được commit.
  Key thật đặt trong `.env` (đã có trong `.gitignore`).
- `AI_LOG_API_KEY` là key **riêng của từng đội**, lấy từ link mời của BTC.
  Không chia sẻ, không commit.
- Chạy `python scripts/check_local.py` trước khi push. Bước `secrets` quét file sắp commit
  tìm key và giá trị lấy từ `.env`; bước `audit` kiểm tra lỗ hổng phụ thuộc Python, npm và mã `src/`.
- Thư mục `.ai-log/` chứa nội dung prompt của bạn. Kiểm tra trước khi public
  một repo có sẵn log — prompt có thể vô tình chứa dữ liệu nhạy cảm.
- Checklist cấu hình repo cho admin: [docs/security/repo-hardening.md](docs/security/repo-hardening.md).
