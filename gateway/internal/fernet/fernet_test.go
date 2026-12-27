package fernet

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"math"
	"testing"
	"time"
)

func TestTimestampBounds(t *testing.T) {
	var key Key
	now := time.Unix(math.MaxInt64, 0)
	token := key.Seal([]byte("cache"), now)
	if _, ok := key.Open([]byte(token), now, 60); !ok {
		t.Fatal("từ chối thời điểm lớn nhất hợp lệ")
	}
	// Ký lại để kiểm tra thời điểm, tránh bị loại vì sai chữ ký.
	raw, err := base64.URLEncoding.DecodeString(token)
	if err != nil {
		t.Fatal(err)
	}
	binary.BigEndian.PutUint64(raw[1:9], math.MaxInt64+1)
	signed := raw[:len(raw)-sha256.Size]
	mac := hmac.New(sha256.New, key[:16])
	mac.Write(signed)
	bad := base64.URLEncoding.EncodeToString(mac.Sum(signed))
	for _, ttl := range []int{0, 60} {
		if _, ok := key.Open([]byte(bad), now, ttl); ok {
			t.Fatalf("nhận thời điểm vượt int64 với TTL %d", ttl)
		}
	}
}
