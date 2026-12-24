package auth

import (
	"crypto/ed25519"
	"encoding/base64"
	"strings"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

// testPublicKey do Python tính từ cùng khóa riêng, nên test cũng chứng minh hai bên đọc khóa giống nhau.
const testPublicKey = "A6EHv_POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg"

func testSigningKey() string {
	seed := make([]byte, ed25519.SeedSize)
	for i := range seed {
		seed[i] = byte(i)
	}
	return base64.RawURLEncoding.EncodeToString(seed)
}

func TestTokenIsWhatPythonVerifies(t *testing.T) {
	for _, value := range []string{"gateway:" + testSigningKey(), " gateway : " + testSigningKey() + "= "} {
		signer, err := NewTokenSigner(value)
		if err != nil {
			t.Fatal(err)
		}
		signed, err := signer.Sign(AIService)
		if err != nil {
			t.Fatal(err)
		}
		public, _ := base64.RawURLEncoding.DecodeString(testPublicKey)
		claims := jwt.MapClaims{}
		token, err := jwt.ParseWithClaims(signed, claims, func(*jwt.Token) (any, error) { return ed25519.PublicKey(public), nil },
			jwt.WithValidMethods([]string{"EdDSA"}), jwt.WithAudience("ai-service"), jwt.WithIssuedAt(), jwt.WithExpirationRequired())
		if err != nil || token.Header["kid"] != "gateway" {
			t.Fatalf("token = %v, %v", token, err)
		}
		issued, _ := claims.GetIssuedAt()
		expires, _ := claims.GetExpirationTime()
		// FastAPI từ chối token sống quá 60 giây.
		if life := expires.Sub(issued.Time); life != time.Minute || len(claims) != 3 {
			t.Errorf("claims = %v", claims)
		}
	}
}

func TestBadSigningKeysAreNotShown(t *testing.T) {
	key := testSigningKey()
	for _, value := range []string{"", key, ":" + key, "gateway:", "gateway:" + key[:20], "gateway:" + key + "AAAA", "gateway:!" + key[1:]} {
		if signer, err := NewTokenSigner(value); err == nil || signer != nil {
			t.Errorf("%q was accepted", value)
		} else if strings.Contains(err.Error(), key[:20]) {
			t.Errorf("the error shows the key: %v", err)
		}
	}
}
