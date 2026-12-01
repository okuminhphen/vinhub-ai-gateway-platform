-- Claim của worker eval có heartbeat: claim im quá 2 phút được worker khác nhận lại.
-- owner phân biệt worker hiện giữ claim với worker cũ đã mất claim.
ALTER TABLE f05_run_claims ADD COLUMN owner text;
ALTER TABLE f05_run_claims ADD COLUMN heartbeat_at timestamptz;
UPDATE f05_run_claims SET heartbeat_at = claimed_at;
ALTER TABLE f05_run_claims ALTER COLUMN heartbeat_at SET DEFAULT statement_timestamp();
ALTER TABLE f05_run_claims ALTER COLUMN heartbeat_at SET NOT NULL;

-- Chỉ run failed do lỗi hạ tầng mới được chạy tiếp. Run failed trước đây giữ false.
ALTER TABLE f05_runs ADD COLUMN resumable boolean NOT NULL DEFAULT false;
