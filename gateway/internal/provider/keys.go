package provider

import (
	"context"
	"errors"
	"strings"
	"sync"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/fernet"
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
	ciphers     []fernet.Key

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
		secret, ok := fernet.Parse(text)
		if !ok {
			return nil, errors.New("PROVIDER_CREDENTIAL_ENCRYPTION_KEY must hold Fernet keys separated by commas")
		}
		keys.ciphers = append(keys.ciphers, secret)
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
		if text, ok := candidate.Open(sealed, time.Time{}, 0); ok {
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
