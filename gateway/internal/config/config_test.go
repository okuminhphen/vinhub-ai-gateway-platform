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
		RateLimitPerMinute: 60, PolicyStaleMax: 60, ResponseCacheTimeoutMS: 50,
		Router:          Router{URL: url.URL{Scheme: "http", Host: "127.0.0.1:8090"}, TimeoutMS: 2000, CatalogTTL: 60},
		CircuitFailures: 5, CircuitOpenSeconds: 30,
	}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestEnvironmentOverridesDefaults(t *testing.T) {
	cfg, err := Load(map[string]string{
		"APP_ENV": "production", "GATEWAY_ADDRESS": ":9000", "GATEWAY_LOG_LEVEL": "debug", "GATEWAY_SHUTDOWN_TIMEOUT": "5s",
		"AI_SERVICE_URL": "https://backend.test", "DATABASE_URL": database, "GATEWAY_DATABASE_POOL_MAX_SIZE": "4",
		"INTERNAL_AUTH_SIGNING_KEY": "gateway:key",
		"REDIS_URL":                 "redis://redis:6379/0", "GATEWAY_RATE_LIMIT_PER_MINUTE": "0", "POLICY_CACHE_TTL_S": "5", "POLICY_STALE_MAX_S": "30",
		"ROUTER_URL": "https://router.test/irt", "ROUTER_MODE": "dam_bao", "ROUTER_TIMEOUT_MS": "500",
		"ROUTER_DEFAULT_MODEL": "gemini-4-hydrogen", "ROUTER_CATALOG_TTL_S": "0.5",
		"F01_CIRCUIT_FAILURES": "2", "F01_CIRCUIT_OPEN_SECONDS": "9", "PROVIDER_CREDENTIAL_ENCRYPTION_KEY": "seal",
		"GATEWAY_TRACE_DIR":      "/var/lib/gateway/traces",
		"F01_RESPONSE_CACHE_KEY": "fake", "F01_RESPONSE_CACHE_REDIS_URL": "redis://cache/2", "F01_RESPONSE_CACHE_TIMEOUT_MS": "90",
		"OPENAI_API_KEY": "o", "GEMINI_API_KEY": "g", "ANTHROPIC_API_KEY": "a", "DEEPSEEK_API_KEY": "d", "DASHSCOPE_API_KEY": "q",
	})
	want := Config{
		Environment: Production, Address: ":9000", LogLevel: slog.LevelDebug, ShutdownTimeout: 5 * time.Second,
		AIServiceURL: url.URL{Scheme: "https", Host: "backend.test"}, DatabaseURL: database, DatabasePoolSize: 4,
		InternalAuthSigningKey: "gateway:key", RedisURL: "redis://redis:6379/0", PolicyCacheTTL: 5, PolicyStaleMax: 30,
		Router: Router{
			URL: url.URL{Scheme: "https", Host: "router.test", Path: "/irt"}, Mode: "dam_bao", TimeoutMS: 500,
			DefaultModel: "gemini-4-hydrogen", CatalogTTL: 0.5,
		},
		CircuitFailures: 2, CircuitOpenSeconds: 9, KeyEncryptionKeys: "seal", TraceFolder: "/var/lib/gateway/traces",
		ResponseCacheKey: "fake", ResponseCacheURL: "redis://cache/2", ResponseCacheTimeoutMS: 90,
		VendorKeys: VendorKeys{OpenAI: "o", Gemini: "g", Anthropic: "a", DeepSeek: "d", DashScope: "q"},
	}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestBadValuesStopTheStart(t *testing.T) {
	for _, bad := range [][2]string{
		{"APP_ENV", "prod"}, {"GATEWAY_LOG_LEVEL", "loud"}, {"GATEWAY_SHUTDOWN_TIMEOUT", "0s"},
		{"AI_SERVICE_URL", "backend:8000"}, {"AI_SERVICE_URL", "http://"}, {"AI_SERVICE_URL", "http://backend/v1"},
		{"DATABASE_URL", ""}, {"GATEWAY_DATABASE_POOL_MAX_SIZE", "0"}, {"GATEWAY_RATE_LIMIT_PER_MINUTE", "-1"},
		{"POLICY_CACHE_TTL_S", "-1"}, {"POLICY_STALE_MAX_S", "-1"},
		{"ROUTER_URL", "router:8090"}, {"ROUTER_TIMEOUT_MS", "99"}, {"ROUTER_TIMEOUT_MS", "30001"},
		{"ROUTER_CATALOG_TTL_S", "-1"}, {"ROUTER_CATALOG_TTL_S", "NaN"},
		{"F01_CIRCUIT_FAILURES", "0"}, {"F01_CIRCUIT_OPEN_SECONDS", "0"},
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

func TestProductionNeedsEveryDependency(t *testing.T) {
	complete := map[string]string{
		"APP_ENV": "production", "DATABASE_URL": database, "REDIS_URL": "redis://redis", "INTERNAL_AUTH_SIGNING_KEY": "gateway:key",
		"GATEWAY_TRACE_DIR": "/traces",
	}
	if _, err := Load(complete); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"REDIS_URL", "INTERNAL_AUTH_SIGNING_KEY", "GATEWAY_TRACE_DIR"} {
		environ := maps.Clone(complete)
		delete(environ, name)
		if _, err := Load(environ); err == nil || !strings.Contains(err.Error(), name) {
			t.Errorf("without %s: %v", name, err)
		}
	}
}

// Ai đổi được địa chỉ hãng ở production thì nhận được key và nội dung của mọi request.
func TestProviderServerOnlyChangesInTests(t *testing.T) {
	for environment, want := range map[string]string{"test": "http://127.0.0.1:9", "development": "", "production": ""} {
		cfg, err := Load(map[string]string{
			"APP_ENV": environment, "GATEWAY_TEST_PROVIDER_URL": "http://127.0.0.1:9", "DATABASE_URL": database,
			"REDIS_URL": "redis://redis", "INTERNAL_AUTH_SIGNING_KEY": "gateway:key", "GATEWAY_TRACE_DIR": "/traces",
		})
		if err != nil {
			t.Fatal(err)
		}
		got := ""
		if server := cfg.TestProviderServer(); server != nil {
			got = server.String()
		}
		if got != want {
			t.Errorf("APP_ENV=%s calls %q, want %q", environment, got, want)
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
