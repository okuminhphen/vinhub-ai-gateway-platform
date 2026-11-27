# F03 — Quickstart kiểm chứng

Chạy backend và hạ tầng theo [README](../../README.md#khởi-động). Các ca PostgreSQL dùng DB thử với `P135_TEST_POSTGRES_URL`, theo [F02 quickstart](../003-f02-application-integration/quickstart.md#chạy-với-postgresql). Test browser cần hai vai trò từ F02 T023. Chạy catalog và validate bằng dữ liệu thử, với PostgreSQL và hai tài khoản đã được tạo bằng `python -m src.manage_user`.

1. **US1.** Đăng nhập Admin, tạo provider/model và hai bản giá có mốc UTC. Khởi động lại backend rồi đọc lại catalog. Kiểm tra giá trước/đúng mốc đổi, kiểm tra Engineer không thấy secret hoặc model ngoài phạm vi.
2. **US2.** Tạo draft có ba mức độ khó. Validate policy hợp lệ và policy có model tắt, thiếu giá, thiếu tuyến `default` hoặc có `quality_floor` khi nguồn chất lượng chưa được nối. Đọc candidate và active trước/sau khi sửa. Active giữ nguyên, version cũ còn đọc được, app ngoài phạm vi bị chặn. Chạy [mốc local](../001-aip-01-gateway/feature-map.md#tích-hợp-luồng-thật) khi F01 T022 sẵn sàng.
3. **US3.** Dùng [luồng held-out F05](../006-f05-evaluation-optimization/quickstart.md) sau khi có cổng evidence thật. Thử thiếu report, FAIL, sai snapshot, hết hạn hoặc thiếu xác nhận rồi thử PASS có Admin confirm. Kiểm tra một active, audit đúng actor/run và rollback có gate. Chạy ca cạnh tranh trên DB thử.

```powershell
python -m pytest tests/postgres/test_f03_catalog.py tests/test_api/test_admin_policy.py tests/test_api/test_evaluation_activation.py -v
python -m pytest tests/ -v
ruff check src/ tests/
```

Khi bàn giao S5, chạy `npm run lint` và `npm run build` trong `client/`. Kiểm tra hai vai trò theo quy trình duyệt của client và đính kèm kết quả trong PR.

## Key riêng theo kết nối

- Cấp một khóa Fernet cho backend qua `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` ở kho cấu hình bí mật của môi trường. Giữ khóa này cùng quy trình sao lưu và khôi phục PostgreSQL. Startup áp dụng migration 006.
- Đăng nhập Platform Admin, vào **Models → Providers**, nhập key do hãng cấp vào **API key** rồi chọn **Xác minh và lưu**. Sau đó thêm hoặc gọi thử model thuộc đúng provider. API phản hồi bằng đuôi key đã che.
- Với kết nối chưa được policy active dùng, **Sửa → Thay API key** xác minh và lưu một phiên bản mới. Với kết nối đã được dùng trong production, thêm kết nối ứng viên, xác minh model và đưa chúng vào phiên bản policy mới. Cổng F05 và Admin confirmation quyết định phiên bản được áp dụng.

## Catalog local T010 — 2026-11-20

Sau khi Engineer tạo app PostgreSQL, đặt LIVE_DEMO_APP_ID cùng model, đơn giá và ngân sách trong .env rồi chạy python -m src.manage_demo --admin-email demo.admin@example.test từ gốc worktree. Cần Admin có sẵn và app đang active. Thao tác seed có thể lặp, giữ định danh theo cấu hình và lưu secret_ref=OPENAI_API_KEY.

Đã seed hai lần cho app app_1b6abaabec054c489937a5c12fdd5970. Version local_v_e8e993653d774d8f3c78c22f và model local_model_6c13251734cdef30 tham chiếu đúng FK trace. Cả ba nhãn chỉ có một ứng viên. Gateway chỉ có snapshot của app đã cấu hình. Test PostgreSQL chứng minh app khác không nhận route và seed lặp giữ một version. Các lượt Playground/Gateway thật đã ghi trace thành công.

[Thông số, lệnh chạy và kết quả live](../002-f01-prompt-routing/quickstart.md#demo-một-model-thật-local--2026-11-20) · [Seed catalog](../../src/manage_demo.py) · [Test PostgreSQL](../../tests/postgres/test_local_model_demo.py)

Kiểm tra cuối mốc demo đạt 468 test backend, gồm PostgreSQL schema thử; ruff check src/ tests/ đạt. Các test tự động dùng provider giả lập. Ba phản hồi live thành công có tổng chi phí ước tính 0.00001475 USD.

### Catalog tùy chọn cho fallback Gemini

Chạy `python -m src.manage_demo --admin-email demo.admin@example.test --with-gemini` để nạp snapshot hai model cho app demo. Có thể nạp trước khi điền key. PostgreSQL lưu tên biến `GEMINI_API_KEY` trong `secret_ref`. Lặp lại cùng cấu hình giữ nguyên version. Backend chọn snapshot hai model khi bật demo và đọc được key Gemini từ môi trường server. [Nghiệm thu fallback F01](../002-f01-prompt-routing/quickstart.md#fallback-gemini-local)
