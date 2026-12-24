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

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/config"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/httpapi"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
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
	listener, err := (&net.ListenConfig{}).Listen(ctx, "tcp", cfg.Address)
	if err != nil {
		return fmt.Errorf("listen on %s: %w", cfg.Address, err)
	}
	logger.Info("listening", slog.String("address", listener.Addr().String()),
		slog.String("env", string(cfg.Environment)), slog.String("safety_rules", rules.Version))
	handler := httpapi.NewHandler(httpapi.Options{Logger: logger, AIService: &cfg.AIServiceURL})
	return httpapi.Serve(ctx, listener, handler, logger, cfg.ShutdownTimeout)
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
