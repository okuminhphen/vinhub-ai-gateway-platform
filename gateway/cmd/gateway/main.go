// Gateway nhận request /v1 theo chuẩn OpenAI (specs/013-go-gateway).
package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/caarlos0/env/v11"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"
	"github.com/redis/go-redis/v9/logging"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
	responsecache "github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/cache"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/completion"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/config"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/httpapi"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/provider"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/routing"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/store"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, os.Args[1:], env.ToMap(os.Environ()), os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, "gateway:", err)
		os.Exit(1) //nolint:gocritic // tiến trình kết thúc nên không cần stop
	}
}

func run(ctx context.Context, args []string, environ map[string]string, output io.Writer) error {
	cfg, err := config.Load(environ)
	if err != nil {
		return err
	}
	if len(args) == 1 && args[0] == "health" {
		return checkHealth(ctx, cfg.Address)
	}
	if len(args) > 0 {
		return errors.New(`the only command is "health"`)
	}
	logger := slog.New(slog.NewJSONHandler(output, &slog.HandlerOptions{Level: cfg.LogLevel}))
	rules, err := safety.Load(safety.DefaultMatchTimeout)
	if err != nil {
		return err
	}
	database, err := openDatabase(ctx, cfg)
	if err != nil {
		return err
	}
	defer database.Close()
	cache, err := openRedis(cfg.RedisURL, 250*time.Millisecond)
	if err != nil {
		return err
	}
	if cache != nil {
		defer func() { _ = cache.Close() }()
	}
	var signer *auth.TokenSigner
	if cfg.InternalAuthSigningKey != "" {
		if signer, err = auth.NewTokenSigner(cfg.InternalAuthSigningKey); err != nil {
			return err
		}
	}
	versions, queries := runtimeconfig.NewVersions(cache), store.New(database)
	var service *completion.Service
	if cache != nil {
		if service, err = newService(cfg, queries, cache, signer, rules, logger); err != nil {
			return err
		}
	}
	// Cache phản hồi có thể dùng Redis khác, với timeout ngắn hơn trace và hạn mức.
	if address := cfg.ResponseCacheURL; address != "" || cfg.ResponseCacheKey != "" {
		var responses *responsecache.Cache
		if cfg.ResponseCacheKey != "" && (strings.HasPrefix(address, "redis://") || strings.HasPrefix(address, "rediss://")) &&
			cfg.ResponseCacheTimeoutMS >= 5 && cfg.ResponseCacheTimeoutMS <= 500 {
			timeout := time.Duration(cfg.ResponseCacheTimeoutMS) * time.Millisecond
			if client, openErr := openRedis(address, timeout); openErr == nil {
				responses = responsecache.New(client, cfg.ResponseCacheKey, string(cfg.Environment), timeout)
				if responses != nil && service != nil {
					defer func() { _ = client.Close() }()
					service.Cache = responses
				} else {
					_ = client.Close()
				}
			}
		}
		if responses == nil {
			logger.Warn("f01 response_cache_config_invalid")
		}
	}
	listener, err := (&net.ListenConfig{}).Listen(ctx, "tcp", cfg.Address)
	if err != nil {
		return fmt.Errorf("listen on %s: %w", cfg.Address, err)
	}
	logger.Info("listening", slog.String("address", listener.Addr().String()),
		slog.String("env", string(cfg.Environment)), slog.String("safety_rules", rules.Version))
	options := httpapi.Options{
		Logger: logger, AIService: &cfg.AIServiceURL,
		Keys:   auth.NewKeys(queries, versions, cfg.PolicyLease(), logger),
		Limits: auth.NewLimiter(cache, cfg.RateLimitPerMinute, string(cfg.Environment), logger),
		Configs: runtimeconfig.NewStore(runtimeconfig.NewFetcher(&cfg.AIServiceURL, signer, service != nil && service.Cache != nil), versions,
			time.Duration(cfg.PolicyCacheTTL)*time.Second, cfg.PolicyLease(), rules.SHA256, logger),
	}
	if service == nil {
		// Trace đi qua Redis, nên không có Redis thì FastAPI phục vụ mọi request chat.
		logger.Warn("chat requests are forwarded to the AI service", slog.String("reason", "REDIS_URL is empty"))
		return httpapi.Serve(ctx, listener, httpapi.NewHandler(options), logger, cfg.ShutdownTimeout)
	}

	options.Answers = service
	resending, stop := context.WithCancel(context.WithoutCancel(ctx))
	var background sync.WaitGroup
	background.Go(func() { service.Traces.Resend(resending) })
	defer background.Wait()
	defer stop()
	return httpapi.Serve(ctx, listener, httpapi.NewHandler(options), logger, cfg.ShutdownTimeout)
}

// newService dựng phần tự trả lời request chat.
func newService(
	cfg config.Config, queries *store.Queries, cache redis.UniversalClient, signer *auth.TokenSigner, rules *safety.Rules, logger *slog.Logger,
) (*completion.Service, error) {
	keys, err := provider.NewKeys(cfg.VendorKeys.ByReference(), queries, cfg.KeyEncryptionKeys)
	if err != nil {
		return nil, err
	}
	folder := cfg.TraceFolder
	if folder == "" {
		folder = filepath.Join(os.TempDir(), "vinhub-gateway-traces")
	}
	traces, err := trace.NewWriter(cache, folder, logger)
	if err != nil {
		return nil, err
	}
	endpoints := provider.Endpoints()
	if server := cfg.TestProviderServer(); server != nil {
		endpoints = provider.TestEndpoints(server)
	}
	return &completion.Service{
		Rules: rules, Traces: traces, Logger: logger,
		Router: routing.NewRouter(routing.RouterOptions{
			URL: &cfg.Router.URL, Signer: signer, Timeout: time.Duration(cfg.Router.TimeoutMS) * time.Millisecond,
			CatalogTTL: time.Duration(cfg.Router.CatalogTTL * float64(time.Second)), Mode: cfg.Router.Mode,
			DefaultModel: cfg.Router.DefaultModel, Rules: rules, Logger: logger,
		}),
		Runner: &routing.Runner{
			Models: provider.NewClient(endpoints, cfg.ReasoningEffort), Keys: keys, Rules: rules, Logger: logger,
			Breaker: routing.NewBreaker(cfg.CircuitFailures, time.Duration(cfg.CircuitOpenSeconds)*time.Second),
		},
	}, nil
}

// openDatabase không mở kết nối ngay, nên Gateway khởi động được cả khi PostgreSQL chưa sẵn sàng.
func openDatabase(ctx context.Context, cfg config.Config) (*pgxpool.Pool, error) {
	options, err := pgxpool.ParseConfig(cfg.DatabaseURL)
	if err != nil {
		return nil, errors.New("DATABASE_URL is not a PostgreSQL URL") // lỗi gốc có thể chứa địa chỉ và tên đăng nhập
	}
	options.MaxConns = cfg.DatabasePoolSize
	options.ConnConfig.ConnectTimeout = 5 * time.Second
	pool, err := pgxpool.NewWithConfig(ctx, options)
	if err != nil {
		return nil, fmt.Errorf("open the database pool: %w", err)
	}
	return pool, nil
}

// openRedis trả nil khi không cấu hình Redis. Redis chậm hoặc lỗi thì bỏ qua lượt đó, không thử lại.
func openRedis(address string, timeout time.Duration) (redis.UniversalClient, error) {
	if address == "" {
		return nil, nil //nolint:nilnil // không có Redis là một cấu hình hợp lệ
	}
	options, err := redis.ParseURL(address)
	if err != nil {
		return nil, errors.New("REDIS_URL is not a Redis URL")
	}
	options.DialTimeout, options.ReadTimeout, options.WriteTimeout = timeout, timeout, timeout
	options.MaxRetries, options.DialerRetries = -1, 1
	options.ContextTimeoutEnabled, options.DisableIdentity = true, true
	logging.Disable() // log của thư viện có địa chỉ Redis và không theo dạng JSON
	return redis.NewClient(options), nil
}

// checkHealth phục vụ HEALTHCHECK của Docker, vì image không có shell hoặc curl.
func checkHealth(ctx context.Context, address string) error {
	_, port, err := net.SplitHostPort(address)
	if err != nil {
		return fmt.Errorf("read GATEWAY_ADDRESS: %w", err)
	}
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://127.0.0.1:"+port+"/health", http.NoBody)
	if err != nil {
		return err
	}
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		return err
	}
	defer func() { _ = response.Body.Close() }()
	if response.StatusCode != http.StatusOK {
		return fmt.Errorf("health check answered %d", response.StatusCode)
	}
	return nil
}
