// Package fernet dùng chung định dạng bản mã với cryptography của Python.
package fernet

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"math"
	"time"
)

// Parse đọc một khóa Fernet ở dạng base64url.
func Parse(encoded string) (Key, bool) {
	raw, err := base64.URLEncoding.DecodeString(encoded)
	if err != nil || len(raw) != 32 {
		return Key{}, false
	}
	return Key(raw), true
}

// Seal mã hóa với IV mới, trả chuỗi rỗng nếu thời điểm Unix âm.
func (f Key) Seal(plain []byte, now time.Time) string {
	stamp := now.Unix()
	if stamp < 0 {
		return ""
	}
	const header = 1 + 8 + aes.BlockSize
	padding := aes.BlockSize - len(plain)%aes.BlockSize
	signed := make([]byte, header+len(plain)+padding)
	signed[0] = 0x80
	binary.BigEndian.PutUint64(signed[1:9], uint64(stamp))
	iv := signed[9:header]
	rand.Read(iv)
	data := signed[header:]
	copy(data, plain)
	for i := len(plain); i < len(data); i++ {
		data[i] = byte(padding)
	}
	block, _ := aes.NewCipher(f[16:])
	cipher.NewCBCEncrypter(block, iv).CryptBlocks(data, data) //nolint:gosec // IV mới từ crypto/rand cho mỗi bản mã
	mac := hmac.New(sha256.New, f[:16])
	mac.Write(signed)
	return base64.URLEncoding.EncodeToString(mac.Sum(signed))
}

// Key đọc bản mã do thư viện cryptography của Python tạo (https://github.com/fernet/spec).
type Key [32]byte

// Open kiểm tra tuổi bản mã khi ttl > 0. Key hãng không có hạn.
func (f Key) Open(token []byte, now time.Time, ttl int) ([]byte, bool) {
	const header, signature = 1 + 8 + aes.BlockSize, sha256.Size // phiên bản, thời điểm tạo, IV
	data := make([]byte, base64.URLEncoding.DecodedLen(len(token)))
	size, err := base64.URLEncoding.Decode(data, token)
	if err != nil || size < header+aes.BlockSize+signature || data[0] != 0x80 {
		return nil, false
	}
	signed, tag := data[:size-signature], data[size-signature:size]
	mac := hmac.New(sha256.New, f[:16])
	mac.Write(signed)
	if !hmac.Equal(mac.Sum(nil), tag) {
		return nil, false
	}
	stamp := binary.BigEndian.Uint64(signed[1:9])
	if stamp > math.MaxInt64 {
		return nil, false
	}
	if ttl > 0 && (int64(stamp)-60 > now.Unix() || now.Unix()-int64(stamp) > int64(ttl)) {
		return nil, false
	}
	text := signed[header:]
	block, err := aes.NewCipher(f[16:])
	if err != nil || len(text)%aes.BlockSize != 0 {
		return nil, false
	}
	cipher.NewCBCDecrypter(block, signed[header-aes.BlockSize:header]).CryptBlocks(text, text)
	padding := int(text[len(text)-1])
	if padding == 0 || padding > aes.BlockSize {
		return nil, false
	}
	for _, b := range text[len(text)-padding:] {
		if int(b) != padding {
			return nil, false
		}
	}
	return text[:len(text)-padding], true
}
