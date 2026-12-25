package runtimeconfig

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"testing"
	"testing/synctest"
	"time"
)

const (
	rules  = "rules-hash"
	ttl    = 5 * time.Second
	maxAge = time.Minute
)

// fakeService là FastAPI giả: trả cấu hình theo mã phiên bản hiện tại, hoặc err.
type fakeService struct {
	mu      sync.Mutex
	version string
	err     error
	delay   time.Duration
	age     time.Duration // gói đã cũ bao lâu lúc FastAPI trả về
	rules   string
	calls   []string
}

func (f *fakeService) fetch(ctx context.Context, appID string) (*Config, error) {
	f.mu.Lock()
	f.calls = append(f.calls, appID)
	version, err, delay, age, hash := f.version, f.err, f.delay, f.age, f.rules
	f.mu.Unlock()
	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	case <-time.After(delay):
	}
	if err != nil {
		return nil, err
	}
	config := &Config{CacheVersion: version, LoadedAt: time.Now().Add(-age)}
	config.SafetyRules.SHA256 = hash
	return config, nil
}

func newTestStore(t *testing.T, ttl, maxAge time.Duration) (*Store, *fakeService) {
	t.Helper()
	service := &fakeService{version: "v1", rules: rules}
	return NewStore(service.fetch, NewVersions(nil), ttl, maxAge, rules, slog.New(slog.DiscardHandler)), service
}

func load(t *testing.T, store *Store, appID, version string) *Config {
	t.Helper()
	config, err := store.For(t.Context(), appID, version)
	if err != nil {
		t.Fatalf("For(%s, %q) = %v", appID, version, err)
	}
	return config
}

func TestBundleIsHeldUntilTheVersionChanges(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		// Request đầu tiên chưa biết mã, vì tên khóa Redis nằm trong gói.
		first := load(t, store, "app", "")
		for range 2 {
			if load(t, store, "app", "v1") != first {
				t.Error("the bundle was not reused")
			}
		}
		load(t, store, "other", "v1")

		service.version = "v2"
		if got := load(t, store, "app", "v2"); got.CacheVersion != "v2" {
			t.Errorf("after a change the application still has %q", got.CacheVersion)
		}
		time.Sleep(ttl)
		load(t, store, "app", "v2")
		if got := strings.Join(service.calls, " "); got != "app other app app" {
			t.Errorf("fetches: %s", got)
		}
	})
}

// Không có Redis thì không biết cấu hình đã đổi chưa, nên chỉ tin gói cũng được lấy lúc không có Redis.
func TestBundleWithoutAKnownVersion(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		load(t, store, "app", "v1")
		load(t, store, "app", "")
		if len(service.calls) != 2 {
			t.Errorf("%d fetches after losing Redis; want 2", len(service.calls))
		}
		service.version = ""
		time.Sleep(ttl)
		load(t, store, "app", "")
		load(t, store, "app", "")
		if len(service.calls) != 3 {
			t.Errorf("%d fetches without Redis; want 3", len(service.calls))
		}
	})
}

func TestCacheCanBeOff(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, 0, 0)
		service.version = ""
		load(t, store, "app", "")
		load(t, store, "app", "")
		service.err = errUnreachable
		if _, err := store.For(t.Context(), "app", ""); !errors.Is(err, ErrUnavailable) || len(service.calls) != 3 {
			t.Errorf("For = %v after %d fetches", err, len(service.calls))
		}
	})
}

func TestOldBundleWhileTheServiceIsDown(t *testing.T) {
	for name, test := range map[string]struct {
		version string        // mã trong Redis lúc FastAPI lỗi
		age     time.Duration // gói đã cũ bao lâu lúc FastAPI trả về
		wait    time.Duration
		failure error
		allowed bool
	}{
		"inside the limit":            {"v1", 0, maxAge, errUnreachable, true},
		"service answers with errors": {"v1", 0, maxAge, errors.New("AI service answered 500"), true},
		"over the limit":              {"v1", 0, maxAge + time.Millisecond, errUnreachable, false},
		"already old when received":   {"v1", 30 * time.Second, maxAge - 29*time.Second, errUnreachable, false},
		"configuration changed":       {"v2", 0, ttl, errUnreachable, false},
		"Redis is down too":           {"", 0, ttl, errUnreachable, false},
		"policy was removed":          {"v1", 0, ttl, ErrNoPolicy, false},
	} {
		t.Run(name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				store, service := newTestStore(t, ttl, maxAge)
				service.age = test.age
				held := load(t, store, "app", "v1")
				time.Sleep(test.wait)
				service.err = test.failure

				got, err := store.For(t.Context(), "app", test.version)

				want := ErrUnavailable
				if errors.Is(test.failure, ErrNoPolicy) {
					want = ErrNoPolicy
				}
				if test.allowed && (err != nil || got != held) || !test.allowed && (!errors.Is(err, want) || got != nil) {
					t.Errorf("For = %v, %v", got, err)
				}
			})
		})
	}
}

func TestRemovedPolicyIsForgotten(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		load(t, store, "app", "v1")
		time.Sleep(ttl)
		service.err = ErrNoPolicy
		_, _ = store.For(t.Context(), "app", "v1")
		service.err = errUnreachable
		if _, err := store.For(t.Context(), "app", "v1"); !errors.Is(err, ErrUnavailable) {
			t.Errorf("For = %v; the removed policy came back", err)
		}
	})
}

func TestOutagePausesFetches(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		service.err = fmt.Errorf("%w: refused", errUnreachable)
		for range 3 {
			if _, err := store.For(t.Context(), "app", ""); !errors.Is(err, ErrUnavailable) {
				t.Fatalf("For = %v", err)
			}
		}
		if len(service.calls) != 1 {
			t.Errorf("%d fetches right after a failure; want 1", len(service.calls))
		}
		time.Sleep(outagePause)
		service.err = nil
		load(t, store, "app", "")
	})
}

func TestConcurrentRequestsShareOneFetch(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		service.delay = time.Second
		var group sync.WaitGroup
		results := make([]*Config, 50)
		for i := range results {
			group.Go(func() { results[i], _ = store.For(t.Context(), "app", "v1") })
		}
		// Người gọi đầu tiên bỏ đi không được làm hỏng những người còn lại.
		ctx, leave := context.WithCancel(t.Context())
		group.Go(func() {
			if _, err := store.For(ctx, "app", "v1"); !errors.Is(err, context.Canceled) {
				t.Errorf("a caller that left got %v", err)
			}
		})
		time.Sleep(time.Millisecond)
		leave()
		group.Wait()
		if len(service.calls) != 1 || results[0] == nil || slices.ContainsFunc(results, func(c *Config) bool { return c != results[0] }) {
			t.Errorf("%d fetches for 50 requests", len(service.calls))
		}
	})
}

func TestStuckServiceDoesNotHoldRequests(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		service.delay = time.Hour
		started := time.Now()
		if _, err := store.For(t.Context(), "app", ""); !errors.Is(err, ErrUnavailable) || time.Since(started) != fetchTimeout {
			t.Errorf("For = %v after %v", err, time.Since(started))
		}
	})
}

func TestDifferentSafetyRulesNeedPython(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		store, service := newTestStore(t, ttl, maxAge)
		if got := load(t, store, "app", "v1").Unsupported; len(got) != 0 {
			t.Errorf("unsupported = %v", got)
		}
		service.rules = "newer"
		if got := load(t, store, "other", "v1").Unsupported; !slices.Equal(got, []string{UnsafeRules}) {
			t.Errorf("unsupported = %v", got)
		}
	})
}
