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
	"syscall"
	"time"

	"github.com/caarlos0/env/v11"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"
	"github.com/redis/go-redis/v9/logging"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/config"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/httpapi"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/store"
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
	cache, err := openRedis(cfg.RedisURL)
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
	listener, err := (&net.ListenConfig{}).Listen(ctx, "tcp", cfg.Address)
	if err != nil {
		return fmt.Errorf("listen on %s: %w", cfg.Address, err)
	}
	logger.Info("listening", slog.String("address", listener.Addr().String()),
		slog.String("env", string(cfg.Environment)), slog.String("safety_rules", rules.Version))
	versions := runtimeconfig.NewVersions(cache)
	handler := httpapi.NewHandler(httpapi.Options{
		Logger: logger, AIService: &cfg.AIServiceURL,
		Keys:   auth.NewKeys(store.New(database), versions, cfg.PolicyLease(), logger),
		Limits: auth.NewLimiter(cache, cfg.RateLimitPerMinute, string(cfg.Environment), logger),
		Configs: runtimeconfig.NewStore(runtimeconfig.NewFetcher(&cfg.AIServiceURL, signer), versions,
			time.Duration(cfg.PolicyCacheTTL)*time.Second, cfg.PolicyLease(), rules.SHA256, logger),
	})
	return httpapi.Serve(ctx, listener, handler, logger, cfg.ShutdownTimeout)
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
func openRedis(address string) (redis.UniversalClient, error) {
	if address == "" {
		return nil, nil //nolint:nilnil // không có Redis là một cấu hình hợp lệ
	}
	options, err := redis.ParseURL(address)
	if err != nil {
		return nil, errors.New("REDIS_URL is not a Redis URL")
	}
	const timeout = 250 * time.Millisecond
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
