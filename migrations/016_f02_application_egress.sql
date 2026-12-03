-- Feature 009: Quản lý quyền gửi dữ liệu ra nhà cung cấp ngoài ở cấp ứng dụng.
ALTER TABLE applications
    ADD COLUMN IF NOT EXISTS allow_external_egress BOOLEAN NOT NULL DEFAULT FALSE;
