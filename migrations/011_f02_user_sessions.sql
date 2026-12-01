-- F02: thu hồi phiên phía server và trạng thái tài khoản.
-- token_version tăng khi đăng xuất, khoá tài khoản hoặc đổi mật khẩu; access token mang version cũ bị từ chối.
ALTER TABLE users
    ADD COLUMN token_version integer NOT NULL DEFAULT 0 CHECK (token_version >= 0),
    ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled'));
