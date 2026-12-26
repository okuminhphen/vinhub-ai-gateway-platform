-- Tài khoản PostgreSQL chỉ đọc của Gateway Go. Chạy lại được, và dùng lại file này khi đổi mật khẩu.
-- Mật khẩu lấy từ biến GATEWAY_DB_PASSWORD, nên không nằm trong lệnh hoặc lịch sử shell.
-- Cách chạy: docs/deploy/go-gateway-cutover.md
\set ON_ERROR_STOP on
\getenv password GATEWAY_DB_PASSWORD
SELECT length(:'password') >= 32 AS long_enough \gset
\if :long_enough
\else
  \warn GATEWAY_DB_PASSWORD must have at least 32 characters
  SELECT 1 / 0;
\endif

-- Không để PostgreSQL ghi câu lệnh có mật khẩu vào log khi lệnh lỗi hoặc chạy chậm.
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SET log_min_duration_statement = -1;

BEGIN;
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'vinhub_gateway') AS missing \gset
\if :missing
  CREATE ROLE vinhub_gateway;
\endif
ALTER ROLE vinhub_gateway LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'password';
ALTER ROLE vinhub_gateway SET default_transaction_read_only = on;
GRANT USAGE ON SCHEMA public TO vinhub_gateway;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM vinhub_gateway;
GRANT SELECT ON api_keys, applications, provider_credentials TO vinhub_gateway;
COMMIT;
