# F03 — Quickstart kiểm chứng

Chạy backend và hạ tầng theo [README](../../README.md#chạy-hạ-tầng-và-backend-bằng-docker-compose). Các ca PostgreSQL dùng DB thử với `P135_TEST_POSTGRES_URL`, theo [F02 quickstart](../003-f02-application-integration/quickstart.md#chạy-với-postgresql). Test browser cần hai vai trò từ F02 T023. Cấu hình provider hoặc judge thật chỉ cần cho mốc live đã duyệt.

1. **US1.** Đăng nhập Admin, tạo provider/model và hai bản giá có mốc UTC. Khởi động lại backend rồi đọc lại catalog. Kiểm tra giá trước/đúng mốc đổi, kiểm tra Engineer không thấy secret hoặc model ngoài phạm vi.
2. **US2.** Tạo draft có ba mức độ khó. Validate policy hợp lệ và policy có model tắt. Đọc candidate và active trước/sau khi sửa. Active giữ nguyên, version cũ còn đọc được, app ngoài phạm vi bị chặn. Chạy [mốc local](../001-aip-01-gateway/feature-map.md#tích-hợp-luồng-thật) khi F01 T022 sẵn sàng.
3. **US3.** Dùng [luồng held-out F05](../006-f05-evaluation-optimization/quickstart.md) sau khi có cổng evidence thật. Thử thiếu report, FAIL, sai snapshot, hết hạn hoặc thiếu xác nhận rồi thử PASS có Admin confirm. Kiểm tra một active, audit đúng actor/run và rollback có gate. Chạy ca cạnh tranh trên DB thử.

```powershell
python -m pytest tests/test_api/test_admin_policy.py tests/test_api/test_evaluation_activation.py -v
python -m pytest tests/ -v
```

Khi bàn giao S5, chạy `npm run lint` và `npm run build` trong `client/`. Kiểm tra hai vai trò theo quy trình duyệt của client và đính kèm kết quả trong PR.
