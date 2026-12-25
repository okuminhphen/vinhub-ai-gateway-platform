-- name: FindKey :one
-- Cùng điều kiện với authorize_chat trong src/services/postgres_applications.py.
SELECT k.id, k.application_id, k.expires_at, a.status = 'active' AS application_active
FROM api_keys k
JOIN applications a ON a.id = k.application_id
WHERE k.key_hash = $1
  AND k.revoked_at IS NULL
  AND (k.expires_at IS NULL OR k.expires_at > statement_timestamp());
