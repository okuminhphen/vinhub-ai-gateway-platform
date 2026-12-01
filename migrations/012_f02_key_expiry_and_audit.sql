-- F02: hạn dùng tuỳ chọn của Gateway key và nhật ký audit thao tác quản trị.
ALTER TABLE api_keys ADD COLUMN expires_at timestamptz CHECK (expires_at IS NULL OR expires_at > created_at);

-- Không lưu key, mật khẩu hay secret. actor_id NULL khi thao tác chạy từ CLI vận hành (actor_label ghi tên lệnh).
CREATE TABLE f02_audit_events (
    id text PRIMARY KEY,
    occurred_at timestamptz NOT NULL,
    actor_id text REFERENCES users(id) ON DELETE RESTRICT,
    actor_label text NOT NULL,
    action text NOT NULL,
    target_type text NOT NULL CHECK (target_type IN ('application', 'api_key', 'user', 'application_member')),
    target_id text NOT NULL,
    application_id text REFERENCES applications(id) ON DELETE RESTRICT,
    details jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX f02_audit_events_recent_idx ON f02_audit_events (occurred_at DESC, id DESC);
