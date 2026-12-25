package auth

import (
	"crypto/ed25519"
	"encoding/base64"
	"errors"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

const (
	// InternalTokenHeader tách khỏi Authorization, vốn mang Gateway key của ứng dụng.
	InternalTokenHeader = "X-Internal-Token"
	// AIService là tên service nhận token khi gọi FastAPI.
	AIService = "ai-service"
	// Router là tên service nhận token khi gọi router IRT.
	Router = "irt-router"

	tokenLifetime = time.Minute
)

// TokenSigner ký token nội bộ để FastAPI biết request đến từ Gateway (src/services/internal_auth.py kiểm tra).
type TokenSigner struct {
	kid string
	key ed25519.PrivateKey
}

// NewTokenSigner đọc khóa dạng "kid:base64url" của INTERNAL_AUTH_SIGNING_KEY.
func NewTokenSigner(value string) (*TokenSigner, error) {
	kid, encoded, _ := strings.Cut(value, ":")
	kid = strings.TrimSpace(kid)
	seed, err := base64.RawURLEncoding.DecodeString(strings.TrimRight(strings.TrimSpace(encoded), "="))
	if err != nil || kid == "" || len(seed) != ed25519.SeedSize {
		// Không đưa giá trị hay lỗi gốc vào thông báo, vì đây là khóa riêng.
		return nil, errors.New("INTERNAL_AUTH_SIGNING_KEY must be kid:base64url with a 32-byte Ed25519 key")
	}
	return &TokenSigner{kid: kid, key: ed25519.NewKeyFromSeed(seed)}, nil
}

// Sign tạo token cho một lần gọi service nhận.
func (s *TokenSigner) Sign(audience string) (string, error) {
	now := time.Now()
	token := jwt.NewWithClaims(jwt.SigningMethodEdDSA, jwt.MapClaims{
		"aud": audience, "iat": now.Unix(), "exp": now.Add(tokenLifetime).Unix(),
	})
	token.Header["kid"] = s.kid
	return token.SignedString(s.key)
}
