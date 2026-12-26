package provider

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"strings"
	"sync"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/store"
)

const keyLookupTimeout = 5 * time.Second

var (
	errNoKey       = errors.New("no key is configured for this reference")
	errUnreadable  = errors.New("the stored key cannot be decrypted with PROVIDER_CREDENTIAL_ENCRYPTION_KEY")
	errKeyDatabase = errors.New("the stored key cannot be read from the database")
)

// SealedKeys tìm bản mã của một key mà Admin đã lưu trên dashboard.
type SealedKeys interface {
	FindProviderKey(ctx context.Context, arg store.FindProviderKeyParams) ([]byte, error)
}

// Keys trả key của hãng theo secret_ref trong gói cấu hình: key đặt trong biến môi trường, hoặc key Admin đã lưu.
type Keys struct {
	environment map[string]string
	sealed      SealedKeys
	ciphers     []fernet

	// Mỗi lần Admin đổi key, FastAPI tạo secret_ref mới, nên key đã đọc không bao giờ cũ.
	mu    sync.RWMutex
	known map[store.FindProviderKeyParams]string
}

// NewKeys nhận key trong biến môi trường, xếp theo tên biến. encryptionKeys là danh sách Fernet key cách nhau bằng dấu phẩy.
func NewKeys(environment map[string]string, sealed SealedKeys, encryptionKeys string) (*Keys, error) {
	keys := &Keys{environment: environment, sealed: sealed, known: map[store.FindProviderKeyParams]string{}}
	for text := range strings.SplitSeq(encryptionKeys, ",") {
		if text = strings.TrimSpace(text); text == "" {
			continue
		}
		secret, err := base64.URLEncoding.DecodeString(text)
		if err != nil || len(secret) != 32 {
			return nil, errors.New("PROVIDER_CREDENTIAL_ENCRYPTION_KEY must hold Fernet keys separated by commas")
		}
		keys.ciphers = append(keys.ciphers, fernet{signing: secret[:16], encryption: secret[16:]})
	}
	return keys, nil
}

// Key trả key để gọi model. Lỗi không bao giờ chứa key.
func (k *Keys) Key(ctx context.Context, model *runtimeconfig.Model) (string, error) {
	if !strings.HasPrefix(model.SecretRef, "credential_") {
		if key := strings.TrimSpace(k.environment[model.SecretRef]); key != "" {
			return key, nil
		}
		return "", errNoKey
	}
	reference := store.FindProviderKeyParams{Ref: model.SecretRef, ProviderID: model.ProviderID}
	k.mu.RLock()
	key := k.known[reference]
	k.mu.RUnlock()
	if key != "" {
		return key, nil
	}
	ctx, cancel := context.WithTimeout(ctx, keyLookupTimeout)
	defer cancel()
	sealed, err := k.sealed.FindProviderKey(ctx, reference)
	if err != nil {
		return "", errKeyDatabase // lỗi gốc có thể chứa địa chỉ và tên đăng nhập
	}
	// Bản mã gắn với đúng provider, để chép bản mã sang provider khác thì không dùng được.
	marker := reference.ProviderID + ":" + reference.Ref + ":"
	for _, candidate := range k.ciphers {
		if text, ok := candidate.open(sealed); ok {
			if key, ok = strings.CutPrefix(string(text), marker); ok && key != "" {
				k.mu.Lock()
				k.known[reference] = key
				k.mu.Unlock()
				return key, nil
			}
		}
	}
	return "", errUnreadable
}

// fernet đọc bản mã do thư viện cryptography của Python tạo (https://github.com/fernet/spec).
type fernet struct{ signing, encryption []byte }

func (f fernet) open(token []byte) ([]byte, bool) {
	const header, signature = 1 + 8 + aes.BlockSize, sha256.Size // phiên bản, thời điểm tạo, IV
	data := make([]byte, base64.URLEncoding.DecodedLen(len(token)))
	size, err := base64.URLEncoding.Decode(data, token)
	if err != nil || size < header+aes.BlockSize+signature || data[0] != 0x80 {
		return nil, false
	}
	signed, tag := data[:size-signature], data[size-signature:size]
	mac := hmac.New(sha256.New, f.signing)
	mac.Write(signed)
	if !hmac.Equal(mac.Sum(nil), tag) {
		return nil, false
	}
	text := signed[header:]
	block, err := aes.NewCipher(f.encryption)
	if err != nil || len(text)%aes.BlockSize != 0 {
		return nil, false
	}
	cipher.NewCBCDecrypter(block, signed[header-aes.BlockSize:header]).CryptBlocks(text, text)
	padding := int(text[len(text)-1])
	if padding == 0 || padding > aes.BlockSize {
		return nil, false
	}
	return text[:len(text)-padding], true
}
