package runtimeconfig

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"time"
)

// Lỗi khi không có cấu hình để phục vụ một app.
var (
	ErrNoPolicy    = errors.New("application has no active routing policy")
	ErrUnavailable = errors.New("gateway configuration is unavailable")
)

const (
	fetchTimeout = 5 * time.Second
	// Sau một lần không nối được tới FastAPI, không gọi lại trong khoảng này để request không phải chờ liên tiếp.
	outagePause = 500 * time.Millisecond
	maxEntries  = 4096
)

// Fetcher lấy gói cấu hình mới của một app.
type Fetcher func(ctx context.Context, appID string) (*Config, error)

// Store giữ gói cấu hình của từng app.
//
// Gói chỉ dùng được khi mã phiên bản của nó đúng là mã hiện tại trong Redis, nên đổi policy có hiệu lực ngay ở request
// kế tiếp. Trong thời gian ttl thì không hỏi lại FastAPI. Quá ttl mà FastAPI không trả lời thì dùng tiếp gói cũ cho tới
// khi gói được maxAge.
type Store struct {
	fetch     Fetcher
	versions  *Versions
	ttl       time.Duration
	maxAge    time.Duration
	rulesHash string
	logger    *slog.Logger

	mu      sync.Mutex
	entries map[string]entry
	calls   map[callKey]*call
	retryAt time.Time
}

type entry struct {
	config    *Config
	fetchedAt time.Time
}

type callKey struct{ appID, version string }

// call là một lần gọi FastAPI đang chạy mà nhiều request cùng chờ.
type call struct {
	done   chan struct{}
	config *Config
	err    error
}

// NewStore tạo kho cấu hình. rulesHash là mã của bộ luật an toàn mà Gateway này đang chạy.
func NewStore(fetch Fetcher, versions *Versions, ttl, maxAge time.Duration, rulesHash string, logger *slog.Logger) *Store {
	return &Store{
		fetch: fetch, versions: versions, ttl: ttl, maxAge: maxAge, rulesHash: rulesHash, logger: logger,
		entries: map[string]entry{}, calls: map[callKey]*call{},
	}
}

// For trả gói cấu hình của app. version là mã phiên bản đọc trong Redis ở đầu request, rỗng khi chưa biết.
func (s *Store) For(ctx context.Context, appID, version string) (*Config, error) {
	s.mu.Lock()
	held, ok := s.entries[appID]
	// Lúc chưa biết mã thì chỉ tin gói cũng được lấy khi chưa có mã.
	ok = ok && held.config.CacheVersion == version
	if ok && time.Since(held.fetchedAt) < s.ttl {
		s.mu.Unlock()
		return held.config, nil
	}
	key := callKey{appID, version}
	running := s.calls[key]
	if running == nil {
		running = &call{done: make(chan struct{})}
		if time.Now().Before(s.retryAt) {
			running.err = ErrUnavailable
			close(running.done)
		} else {
			s.calls[key] = running
			// Tách khỏi request đang gọi, vì người gọi này bỏ đi thì những request khác vẫn cần kết quả.
			go s.refresh(context.WithoutCancel(ctx), key, running)
		}
	}
	s.mu.Unlock()

	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	case <-running.done:
	}
	if errors.Is(running.err, ErrUnavailable) && ok && s.usable(held) {
		return held.config, nil
	}
	return running.config, running.err
}

// usable tính tuổi từ lúc FastAPI đọc cấu hình, vì FastAPI cũng có thể đã trả một gói cũ khi mất PostgreSQL.
func (s *Store) usable(held entry) bool {
	return s.maxAge > 0 && max(time.Since(held.fetchedAt), time.Since(held.config.LoadedAt)) <= s.maxAge
}

func (s *Store) refresh(ctx context.Context, key callKey, running *call) {
	ctx, cancel := context.WithTimeout(ctx, fetchTimeout)
	defer cancel()
	config, err := s.fetch(ctx, key.appID)
	if err == nil {
		s.versions.Learn(config.CacheVersionKey)
		if config.SafetyRules.SHA256 != s.rulesHash {
			// Không áp dụng luật che dữ liệu khác với FastAPI. FastAPI phục vụ app này tới khi hai bên cùng phiên bản.
			s.logger.ErrorContext(ctx, "safety rules differ from the AI service", slog.String("application_id", key.appID))
			config.Unsupported = append(config.Unsupported, UnsafeRules)
		}
	} else if !errors.Is(err, ErrNoPolicy) {
		s.logger.ErrorContext(ctx, "configuration fetch failed", slog.String("error", err.Error()))
		err = fmt.Errorf("%w: %w", ErrUnavailable, err)
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	switch {
	case err == nil:
		if len(s.entries) >= maxEntries {
			clear(s.entries)
		}
		s.entries[key.appID] = entry{config, time.Now()}
	case errors.Is(err, ErrNoPolicy):
		delete(s.entries, key.appID)
	case errors.Is(err, errUnreachable):
		s.retryAt = time.Now().Add(outagePause)
	}
	running.config, running.err = config, err
	delete(s.calls, key)
	close(running.done)
}
