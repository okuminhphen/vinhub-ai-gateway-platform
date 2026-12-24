// Package auth xác thực ứng dụng gọi Gateway và giới hạn số request của từng ứng dụng.
package auth

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/store"
)

// Kết quả kiểm tra key khi không cho request đi tiếp.
var (
	ErrInvalidKey  = errors.New("gateway key is missing, wrong, expired or revoked")
	ErrAppDisabled = errors.New("application is disabled")
	ErrUnavailable = errors.New("database is unavailable")
)

const (
	lookupTimeout = 5 * time.Second
	// Sau một lần mất kết nối, không hỏi lại PostgreSQL trong khoảng này để request không phải chờ liên tiếp.
	outagePause = 500 * time.Millisecond
	maxLeases   = 4096
)

// Caller là ứng dụng đã xác thực. Không chứa key.
type Caller struct {
	AppID string
	KeyID string
	// ConfigVersion là mã phiên bản cấu hình lúc kiểm tra key, rỗng khi chưa biết. Cả request dùng chung mã này.
	ConfigVersion string
}

// KeyFinder tìm một key còn hiệu lực theo mã băm.
type KeyFinder interface {
	FindKey(ctx context.Context, keyHash string) (store.FindKeyRow, error)
}

// Versions trả mã phiên bản cấu hình hiện tại, rỗng khi chưa biết. FastAPI đổi mã này mỗi lần thu hồi key hoặc sửa app.
type Versions interface {
	Current(ctx context.Context) string
}

// Keys kiểm tra Gateway key trong PostgreSQL ở mỗi request, nên key bị thu hồi mất hiệu lực ngay.
//
// Khi PostgreSQL mất kết nối, key vừa kiểm tra xong được dùng tiếp trong thời hạn lease, với điều kiện mã phiên bản
// cấu hình chưa đổi (giống PolicyCache.authenticate của FastAPI).
type Keys struct {
	finder   KeyFinder
	versions Versions
	lease    time.Duration
	logger   *slog.Logger

	mu      sync.Mutex
	leases  map[string]lease
	retryAt time.Time
}

type lease struct {
	caller  Caller
	version string
	until   time.Time
}

// NewKeys tạo bộ kiểm tra key. leaseTime bằng 0 thì mất PostgreSQL là từ chối ngay.
func NewKeys(finder KeyFinder, versions Versions, leaseTime time.Duration, logger *slog.Logger) *Keys {
	return &Keys{finder: finder, versions: versions, lease: leaseTime, logger: logger, leases: map[string]lease{}}
}

// Authenticate đọc header Authorization dạng "Bearer <key>".
func (k *Keys) Authenticate(ctx context.Context, authorization string) (Caller, error) {
	scheme, key, _ := strings.Cut(authorization, " ")
	if !strings.EqualFold(scheme, "bearer") || key == "" {
		return Caller{}, ErrInvalidKey
	}
	digest := sha256.Sum256([]byte(key))
	hash := hex.EncodeToString(digest[:])
	// Đọc mã trước khi tra key: nếu key bị thu hồi ngay sau đó, mã đổi và lease vừa cấp không dùng được nữa.
	version := k.versions.Current(ctx)
	row, err := k.find(ctx, hash)
	switch {
	case ctx.Err() != nil:
		return Caller{}, ctx.Err()
	case errors.Is(err, pgx.ErrNoRows):
		k.forget(hash)
		return Caller{}, ErrInvalidKey
	case err != nil:
		if isOutage(err) {
			if caller, ok := k.leased(ctx, hash, version); ok {
				return caller, nil
			}
		}
		return Caller{}, fmt.Errorf("%w: %w", ErrUnavailable, err)
	case !row.ApplicationActive:
		k.forget(hash)
		return Caller{}, ErrAppDisabled
	}
	caller := Caller{AppID: row.ApplicationID, KeyID: row.ID, ConfigVersion: version}
	until := time.Now().Add(k.lease)
	if row.ExpiresAt.Valid && row.ExpiresAt.Time.Before(until) {
		until = row.ExpiresAt.Time
	}
	k.remember(hash, lease{caller, version, until})
	return caller, nil
}

var errPaused = errors.New("waiting before the next database attempt")

func (k *Keys) find(ctx context.Context, hash string) (store.FindKeyRow, error) {
	k.mu.Lock()
	paused := time.Now().Before(k.retryAt)
	k.mu.Unlock()
	if paused {
		return store.FindKeyRow{}, errPaused
	}
	lookup, cancel := context.WithTimeout(ctx, lookupTimeout)
	defer cancel()
	row, err := k.finder.FindKey(lookup, hash)
	// Người gọi bỏ đi không phải là lỗi của PostgreSQL.
	if err != nil && ctx.Err() == nil && !errors.Is(err, pgx.ErrNoRows) {
		if isOutage(err) {
			k.mu.Lock()
			k.retryAt = time.Now().Add(outagePause)
			k.mu.Unlock()
		}
		logDatabaseError(ctx, k.logger, err)
	}
	return row, err
}

func (k *Keys) leased(ctx context.Context, hash, version string) (Caller, bool) {
	k.mu.Lock()
	granted, ok := k.leases[hash]
	k.mu.Unlock()
	if !ok || version == "" || granted.version != version || !time.Now().Before(granted.until) {
		return Caller{}, false
	}
	return granted.caller, k.versions.Current(ctx) == version
}

func (k *Keys) remember(hash string, granted lease) {
	k.mu.Lock()
	defer k.mu.Unlock()
	if granted.version == "" {
		delete(k.leases, hash)
		return
	}
	if len(k.leases) >= maxLeases {
		clear(k.leases)
	}
	k.leases[hash] = granted
}

func (k *Keys) forget(hash string) {
	k.mu.Lock()
	defer k.mu.Unlock()
	delete(k.leases, hash)
}

// isOutage phân biệt mất kết nối với lỗi do chính câu truy vấn, ví dụ thiếu quyền đọc bảng.
func isOutage(err error) bool {
	var server *pgconn.PgError
	if !errors.As(err, &server) {
		return true
	}
	// 08 lỗi kết nối, 53 hết tài nguyên, 57 server đang dừng hoặc khởi động lại.
	return strings.HasPrefix(server.Code, "08") || strings.HasPrefix(server.Code, "53") || strings.HasPrefix(server.Code, "57")
}

// logDatabaseError chỉ ghi loại lỗi, vì nội dung lỗi có thể chứa địa chỉ và tên đăng nhập PostgreSQL.
func logDatabaseError(ctx context.Context, logger *slog.Logger, err error) {
	kind := "connection"
	var server *pgconn.PgError
	if errors.As(err, &server) {
		kind = "sqlstate " + server.Code
	}
	logger.ErrorContext(ctx, "key lookup failed", slog.String("kind", kind))
}
