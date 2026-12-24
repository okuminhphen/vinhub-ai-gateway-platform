package config

import (
	"log/slog"
	"maps"
	"net/url"
	"strings"
	"testing"
	"time"
)

const database = "postgresql://gateway:db-secret@127.0.0.1:5432/p135"

func TestDefaultsAreSafeForADeveloperMachine(t *testing.T) {
	cfg, err := Load(map[string]string{"DATABASE_URL": database})
	want := Config{
		Environment: Development, Address: "127.0.0.1:8100", LogLevel: slog.LevelInfo, ShutdownTimeout: 70 * time.Second,
		AIServiceURL: url.URL{Scheme: "http", Host: "127.0.0.1:8000"}, DatabaseURL: database, DatabasePoolSize: 10,
		RateLimitPerMinute: 60, PolicyStaleMax: 60,
	}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestEnvironmentOverridesDefaults(t *testing.T) {
	cfg, err := Load(map[string]string{
		"APP_ENV": "production", "GATEWAY_ADDRESS": ":9000", "GATEWAY_LOG_LEVEL": "debug", "GATEWAY_SHUTDOWN_TIMEOUT": "5s",
		"AI_SERVICE_URL": "https://backend.test", "DATABASE_URL": database, "GATEWAY_DATABASE_POOL_MAX_SIZE": "4",
		"REDIS_URL": "redis://redis:6379/0", "GATEWAY_RATE_LIMIT_PER_MINUTE": "0", "POLICY_CACHE_TTL_S": "5", "POLICY_STALE_MAX_S": "30",
	})
	want := Config{
		Environment: Production, Address: ":9000", LogLevel: slog.LevelDebug, ShutdownTimeout: 5 * time.Second,
		AIServiceURL: url.URL{Scheme: "https", Host: "backend.test"}, DatabaseURL: database, DatabasePoolSize: 4,
		RedisURL: "redis://redis:6379/0", PolicyCacheTTL: 5, PolicyStaleMax: 30,
	}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestBadValuesStopTheStart(t *testing.T) {
	for _, bad := range [][2]string{
		{"APP_ENV", "prod"}, {"APP_ENV", "production"}, {"GATEWAY_LOG_LEVEL", "loud"}, {"GATEWAY_SHUTDOWN_TIMEOUT", "0s"},
		{"AI_SERVICE_URL", "backend:8000"}, {"AI_SERVICE_URL", "http://"}, {"AI_SERVICE_URL", "http://backend/v1"},
		{"DATABASE_URL", ""}, {"GATEWAY_DATABASE_POOL_MAX_SIZE", "0"}, {"GATEWAY_RATE_LIMIT_PER_MINUTE", "-1"},
		{"POLICY_CACHE_TTL_S", "-1"}, {"POLICY_STALE_MAX_S", "-1"},
	} {
		environ := map[string]string{"DATABASE_URL": database}
		maps.Copy(environ, map[string]string{bad[0]: bad[1]})
		cfg, err := Load(environ)
		if err == nil || cfg != (Config{}) {
			t.Errorf("%s=%s was accepted: %+v", bad[0], bad[1], cfg)
		} else if strings.Contains(err.Error(), "db-secret") {
			t.Errorf("the error shows the database password: %v", err)
		}
	}
}

func TestPolicyLease(t *testing.T) {
	for _, test := range []struct{ ttl, stale, seconds int }{{0, 60, 0}, {5, 60, 60}, {5, 0, 5}} {
		if got := (Config{PolicyCacheTTL: test.ttl, PolicyStaleMax: test.stale}).PolicyLease(); got != time.Duration(test.seconds)*time.Second {
			t.Errorf("lease with TTL %d and stale limit %d = %v", test.ttl, test.stale, got)
		}
	}
}
