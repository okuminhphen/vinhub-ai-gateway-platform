// Package runtimeconfig giữ gói cấu hình theo app mà FastAPI đã tính sẵn.
package runtimeconfig

import (
	"context"
	"errors"
	"sync/atomic"
	"time"

	"github.com/redis/go-redis/v9"
)

const (
	versionTimeout = 100 * time.Millisecond
	versionPause   = 500 * time.Millisecond
)

// Versions đọc mã phiên bản cấu hình trong Redis. FastAPI đổi mã này khi key, app, policy, guardrail hoặc catalog đổi.
type Versions struct {
	client  redis.UniversalClient
	key     atomic.Pointer[string]
	retryAt atomic.Int64
}

// NewVersions tạo bộ đọc. client là nil thì luôn trả mã rỗng.
func NewVersions(client redis.UniversalClient) *Versions {
	return &Versions{client: client}
}

// Current trả mã hiện tại, rỗng khi chưa biết tên khóa hoặc không đọc được Redis.
func (v *Versions) Current(ctx context.Context) string {
	key := v.key.Load()
	if v.client == nil || key == nil || time.Now().UnixNano() < v.retryAt.Load() {
		return ""
	}
	call, cancel := context.WithTimeout(ctx, versionTimeout)
	defer cancel()
	version, err := v.client.Get(call, *key).Result()
	if err != nil {
		if !errors.Is(err, redis.Nil) && ctx.Err() == nil {
			v.retryAt.Store(time.Now().Add(versionPause).UnixNano())
		}
		return ""
	}
	return version
}

// Learn nhận tên khóa từ gói cấu hình, vì tên này do FastAPI tính từ địa chỉ PostgreSQL của nó.
func (v *Versions) Learn(key string) {
	if known := v.key.Load(); key != "" && (known == nil || *known != key) {
		v.key.Store(&key)
	}
}
