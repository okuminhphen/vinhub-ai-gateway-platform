package auth

import (
	"context"
	"errors"
	"log/slog"
	"os"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/redis/go-redis/v9"
)

func testRedis(t *testing.T) *redis.Client {
	t.Helper()
	address := os.Getenv("P135_TEST_REDIS_URL")
	if address == "" {
		t.Skip("set P135_TEST_REDIS_URL to a dedicated Redis database")
	}
	options, err := redis.ParseURL(address)
	if err != nil {
		t.Fatal("P135_TEST_REDIS_URL is not a Redis URL")
	}
	client := redis.NewClient(options)
	t.Cleanup(func() { _ = client.Close() })
	return client
}

func take(t *testing.T, limiter *Limiter, appID string) int {
	t.Helper()
	wait, err := limiter.Take(t.Context(), appID)
	if err != nil {
		t.Fatal(err)
	}
	return wait
}

func TestLimiterInMemory(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		limiter := NewLimiter(nil, 2, "test", slog.New(slog.DiscardHandler))
		if a, b := take(t, limiter, "app"), take(t, limiter, "app"); a != 0 || b != 0 {
			t.Errorf("the first two requests waited %d and %d", a, b)
		}
		time.Sleep(30500 * time.Millisecond)
		if wait := take(t, limiter, "app"); wait != 30 {
			t.Errorf("wait = %d; want 30 (29.5 rounded up)", wait)
		}
		if wait := take(t, limiter, "other"); wait != 0 {
			t.Errorf("another application waited %d", wait)
		}
		time.Sleep(29500 * time.Millisecond)
		if wait := take(t, limiter, "app"); wait != 0 {
			t.Errorf("wait after a minute = %d", wait)
		}
	})
}

func TestLimiterCanBeOff(t *testing.T) {
	limiter := NewLimiter(nil, 0, "test", slog.New(slog.DiscardHandler))
	for range 100 {
		if wait := take(t, limiter, "app"); wait != 0 {
			t.Fatalf("wait = %d", wait)
		}
	}
}

func TestLimiterCountsInRedis(t *testing.T) {
	client := testRedis(t)
	environment := "go-test-" + t.Name()
	key := "p135:gateway-rate:" + environment + ":app"
	t.Cleanup(func() { client.Del(context.WithoutCancel(t.Context()), key) })
	// Hai tiến trình cùng một hạn mức.
	first := NewLimiter(client, 3, environment, slog.New(slog.DiscardHandler))
	second := NewLimiter(client, 3, environment, slog.New(slog.DiscardHandler))
	for i, limiter := range []*Limiter{first, second, first} {
		if wait := take(t, limiter, "app"); wait != 0 {
			t.Fatalf("request %d waited %d", i, wait)
		}
	}
	for _, limiter := range []*Limiter{first, second} {
		if wait := take(t, limiter, "app"); wait < 55 || wait > 60 {
			t.Errorf("wait over the limit = %d", wait)
		}
	}
	if count := client.ZCard(t.Context(), key).Val(); count != 3 {
		t.Errorf("Redis counted %d requests; refused ones must not count", count)
	}
	if ttl := client.PTTL(t.Context(), key).Val(); ttl <= 0 || ttl > time.Minute {
		t.Errorf("key lives for %v", ttl)
	}
}

func TestLimiterWithoutRedis(t *testing.T) {
	log := &strings.Builder{}
	client := redis.NewClient(&redis.Options{Addr: "127.0.0.1:1", DialTimeout: 100 * time.Millisecond, MaxRetries: -1, DialerRetries: 1})
	defer func() { _ = client.Close() }()
	limiter := NewLimiter(client, 1, "test", slog.New(slog.NewJSONHandler(log, nil)))
	if wait := take(t, limiter, "app"); wait != 0 {
		t.Errorf("the first request waited %d", wait)
	}
	started := time.Now()
	for range 20 {
		if wait := take(t, limiter, "app"); wait != 60 {
			t.Errorf("wait = %d; the process should still count", wait)
		}
	}
	if elapsed := time.Since(started); elapsed > rateTimeout {
		t.Errorf("20 requests took %v; Redis should be left alone for a while", elapsed)
	}
	if text := log.String(); strings.Count(text, "\n") != 1 || strings.Contains(text, "127.0.0.1") {
		t.Errorf("log = %s", text)
	}
}

func TestLimiterStopsForACallerThatLeft(t *testing.T) {
	client := testRedis(t)
	limiter := NewLimiter(client, 1, "test", slog.New(slog.DiscardHandler))
	ctx, leave := context.WithCancel(t.Context())
	leave()
	if _, err := limiter.Take(ctx, "gone"); !errors.Is(err, context.Canceled) {
		t.Errorf("Take = %v", err)
	}
	if limiter.paused() {
		t.Error("a caller that left was taken for a Redis failure")
	}
}
