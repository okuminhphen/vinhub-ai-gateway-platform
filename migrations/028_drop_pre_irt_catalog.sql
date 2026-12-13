-- 028: Xóa hẳn catalog thời trước router IRT (quyết định của nhóm, 10/12/2026).
-- Chỉ giữ 5 provider irt_* và model của chúng (migration 027). Mọi provider khác bị xóa cùng model, giá,
-- key đã lưu, và lịch sử có tham chiếu tới các model đó:
--   - request có selected_model_id hoặc actual_model_id là model cũ (request_attempts và
--     request_auxiliary_calls bị xóa theo qua ON DELETE CASCADE), cùng các request khác có lượt gọi
--     tới model cũ;
--   - dòng phân nhánh/dự trù A/B (f05_routing_assignments, f05_routing_reservations) của các request đó;
--   - quan sát chất lượng F04 của model cũ.
-- KHÔNG khôi phục được: sao lưu DB (pg_dump -Fc) trước khi deploy bản có migration này.
-- Snapshot routing policy là JSON (không có khóa ngoại) nên không bị sửa; phiên bản policy cũ còn ghim
-- model cũ cần tạo phiên bản mới trên dashboard (xem deploy/ec2/README.md).

CREATE TEMP TABLE pre_irt_models ON COMMIT DROP AS
SELECT m.id FROM models m WHERE m.provider_id NOT LIKE 'irt\_%';

CREATE TEMP TABLE pre_irt_requests ON COMMIT DROP AS
SELECT r.id FROM requests r
WHERE r.selected_model_id IN (SELECT id FROM pre_irt_models)
   OR r.actual_model_id IN (SELECT id FROM pre_irt_models)
UNION
SELECT a.request_id FROM request_attempts a WHERE a.model_id IN (SELECT id FROM pre_irt_models);

DELETE FROM f05_routing_assignments WHERE request_id IN (SELECT id FROM pre_irt_requests);
DELETE FROM f05_routing_reservations WHERE request_id IN (SELECT id FROM pre_irt_requests);
DELETE FROM requests WHERE id IN (SELECT id FROM pre_irt_requests);
DELETE FROM f04_quality_observations WHERE model_id IN (SELECT id FROM pre_irt_models);
DELETE FROM model_prices WHERE model_id IN (SELECT id FROM pre_irt_models);
DELETE FROM models WHERE id IN (SELECT id FROM pre_irt_models);
DELETE FROM provider_credentials WHERE provider_id NOT LIKE 'irt\_%';
DELETE FROM providers WHERE id NOT LIKE 'irt\_%';
