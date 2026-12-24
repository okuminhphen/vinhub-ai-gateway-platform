package auth

import (
	"context"
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"fmt"
	"log/slog"
	"sync"
	"time"

	"github.com/redis/go-redis/v9"
)

const (
	rateWindow = time.Minute
	// Redis chậm hơn mức này được coi là không dùng được cho lượt đó.
	rateTimeout = 250 * time.Millisecond
	ratePause   = 5 * time.Second
)

// Đoạn Lua và khóa phải giống src/services/rate_limit.py, vì hai Gateway đếm chung. tests/test_gateway_shared.py so hai bản.
//
//go:embed sliding_window.lua
var slidingWindow string

// Limiter giới hạn số request mỗi phút của một ứng dụng, đếm chung với FastAPI trong Redis.
//
// Không có Redis hoặc Redis lỗi thì tạm đếm trong bộ nhớ của tiến trình này.
type Limiter struct {
	limit  int
	client redis.UniversalClient
	script *redis.Script
	prefix string
	logger *slog.Logger

	mu      sync.Mutex
	hits    map[string][]time.Time
	retryAt time.Time
}

// NewLimiter tạo bộ đếm. client là nil thì chỉ đếm trong bộ nhớ, limit bằng 0 thì không giới hạn.
func NewLimiter(client redis.UniversalClient, limit int, environment string, logger *slog.Logger) *Limiter {
	return &Limiter{
		limit: limit, client: client, script: redis.NewScript(slidingWindow),
		prefix: "p135:gateway-rate:" + environment + ":", logger: logger, hits: map[string][]time.Time{},
	}
}

// Take ghi nhận một request. Trả 0 khi được phép, hoặc số giây phải chờ khi đã đủ hạn mức.
func (l *Limiter) Take(ctx context.Context, appID string) (retryAfter int, err error) {
	if l.limit <= 0 {
		return 0, nil
	}
	if l.client == nil || l.paused() {
		return l.takeLocal(appID), nil
	}
	var member [16]byte
	_, _ = rand.Read(member[:])
	call, cancel := context.WithTimeout(ctx, rateTimeout)
	defer cancel()
	wait, err := l.script.Run(call, l.client, []string{l.prefix + appID},
		rateWindow.Milliseconds(), l.limit, hex.EncodeToString(member[:])).Int64()
	if ctx.Err() != nil {
		return 0, ctx.Err()
	}
	l.report(ctx, err)
	if err != nil {
		return l.takeLocal(appID), nil
	}
	return waitSeconds(time.Duration(wait) * time.Millisecond), nil
}

func (l *Limiter) paused() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return time.Now().Before(l.retryAt)
}

func (l *Limiter) report(ctx context.Context, err error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	wasDown := !l.retryAt.IsZero()
	if err == nil {
		l.retryAt = time.Time{}
	} else {
		l.retryAt = time.Now().Add(ratePause)
	}
	switch {
	case err != nil && !wasDown:
		// Chỉ ghi loại lỗi: nội dung có thể chứa địa chỉ Redis.
		l.logger.WarnContext(ctx, "rate limit counts in memory: Redis is unavailable", slog.String("type", fmt.Sprintf("%T", err)))
	case err == nil && wasDown:
		l.logger.InfoContext(ctx, "rate limit counts in Redis again")
	}
}

func (l *Limiter) takeLocal(appID string) int {
	l.mu.Lock()
	defer l.mu.Unlock()
	now := time.Now()
	hits := l.hits[appID]
	for len(hits) > 0 && now.Sub(hits[0]) >= rateWindow {
		hits = hits[1:]
	}
	if len(hits) >= l.limit {
		l.hits[appID] = hits
		return waitSeconds(rateWindow - now.Sub(hits[0]))
	}
	l.hits[appID] = append(hits, now)
	return 0
}

// waitSeconds làm tròn lên thành số giây cho header Retry-After.
func waitSeconds(wait time.Duration) int {
	if wait <= 0 {
		return 0
	}
	return int((wait + time.Second - 1) / time.Second)
}
