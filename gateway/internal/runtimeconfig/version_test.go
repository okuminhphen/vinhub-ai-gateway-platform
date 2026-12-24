package runtimeconfig

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
)

func TestVersionsFollowRedis(t *testing.T) {
	address := os.Getenv("P135_TEST_REDIS_URL")
	if address == "" {
		t.Skip("set P135_TEST_REDIS_URL to a dedicated Redis database")
	}
	options, err := redis.ParseURL(address)
	if err != nil {
		t.Fatal("P135_TEST_REDIS_URL is not a Redis URL")
	}
	client := redis.NewClient(options)
	key := "vinhub:go-test:" + t.Name()
	t.Cleanup(func() { client.Del(context.WithoutCancel(t.Context()), key); _ = client.Close() })
	versions := NewVersions(client)
	check := func(step, want string) {
		t.Helper()
		if got := versions.Current(t.Context()); got != want {
			t.Errorf("%s: version = %q; want %q", step, got, want)
		}
	}

	check("before any bundle", "")
	versions.Learn("")
	check("bundle without a key", "")
	versions.Learn(key)
	check("key is not set yet", "")
	client.Set(t.Context(), key, "v1", time.Minute)
	check("key is set", "v1")
	client.Set(t.Context(), key, "v2", time.Minute)
	check("configuration changed", "v2")
	versions.Learn("")
	check("a later bundle without a key", "v2")
}

func TestVersionsWithoutRedis(t *testing.T) {
	client := redis.NewClient(&redis.Options{Addr: "127.0.0.1:1", DialTimeout: 100 * time.Millisecond, MaxRetries: -1, DialerRetries: 1})
	defer func() { _ = client.Close() }()
	for _, versions := range []*Versions{NewVersions(nil), NewVersions(client)} {
		versions.Learn("key")
		if got := versions.Current(t.Context()); got != "" {
			t.Errorf("version = %q", got)
		}
		started := time.Now()
		for range 20 {
			versions.Current(t.Context())
		}
		if elapsed := time.Since(started); elapsed > versionTimeout {
			t.Errorf("20 reads took %v", elapsed)
		}
	}
}
