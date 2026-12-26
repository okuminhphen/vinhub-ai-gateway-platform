-- name: FindProviderKey :one
-- Cùng điều kiện với resolve_provider_key trong src/services/provider_credentials.py.
SELECT ciphertext FROM provider_credentials WHERE ref = $1 AND provider_id = $2;
