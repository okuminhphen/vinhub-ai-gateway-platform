-- Cờ an toàn của request. Giá trị cho phép được kiểm ở model backend (SafetyFlag),
-- nên thêm cờ mới không cần đổi schema.
ALTER TABLE requests ADD COLUMN safety_flags text[] NOT NULL DEFAULT '{}';
