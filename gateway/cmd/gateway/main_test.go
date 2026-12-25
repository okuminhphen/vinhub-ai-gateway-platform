package main

import (
	"bufio"
	"context"
	"encoding/json"
	"io"
	"strings"
	"testing"
)

// environ là cấu hình nhỏ nhất, PostgreSQL trỏ tới cổng không có ai nghe.
func environ(pairs ...string) map[string]string {
	values := map[string]string{"DATABASE_URL": "postgresql://gateway:db-secret@127.0.0.1:1/p135"}
	for i := 0; i < len(pairs); i += 2 {
		values[pairs[i]] = pairs[i+1]
	}
	return values
}

func TestRunServesUntilItIsStopped(t *testing.T) {
	t.Run("without Redis", func(t *testing.T) { serveAndStop(t) })
	// Có Redis thì Gateway tự trả lời chat. Redis chưa chạy không cản Gateway khởi động.
	t.Run("with Redis", func(t *testing.T) {
		serveAndStop(t, "REDIS_URL", "redis://127.0.0.1:1", "GATEWAY_TRACE_DIR", t.TempDir())
	})
}

func serveAndStop(t *testing.T, settings ...string) {
	t.Helper()
	ctx, stop := context.WithCancel(t.Context())
	logs, output := io.Pipe()
	done := make(chan error, 1)
	go func() {
		done <- run(ctx, nil, environ(append(settings, "GATEWAY_ADDRESS", "127.0.0.1:0")...), output)
		_ = output.Close()
	}()
	reader := bufio.NewReader(logs)
	first, err := reader.ReadBytes('\n')
	if err != nil {
		t.Fatal(err)
	}
	var line struct {
		Address     string
		SafetyRules string `json:"safety_rules"`
	}
	if err := json.Unmarshal(first, &line); err != nil || !strings.HasPrefix(line.SafetyRules, "safety-") {
		t.Fatalf("first log line %s: %v", first, err)
	}
	go func() { _, _ = io.Copy(io.Discard, reader) }()

	if err := run(t.Context(), []string{"health"}, environ("GATEWAY_ADDRESS", line.Address), io.Discard); err != nil {
		t.Errorf("health command: %v", err)
	}
	stop()
	if err := <-done; err != nil {
		t.Errorf("run = %v", err)
	}
	if err := run(t.Context(), []string{"health"}, environ("GATEWAY_ADDRESS", line.Address), io.Discard); err == nil {
		t.Error("health command succeeded after the server stopped")
	}
}

func TestRunRejectsBadStarts(t *testing.T) {
	for name, test := range map[string]struct {
		args    []string
		environ map[string]string
	}{
		"configuration": {nil, environ("APP_ENV", "prod")},
		"command":       {[]string{"serve"}, environ()},
		"address":       {nil, environ("GATEWAY_ADDRESS", "127.0.0.1:notaport")},
		"database":      {nil, environ("DATABASE_URL", "postgresql://gateway:db-secret@127.0.0.1:port/p135")},
		"redis":         {nil, environ("REDIS_URL", "http://:db-secret@127.0.0.1")},
		"signing key":   {nil, environ("INTERNAL_AUTH_SIGNING_KEY", "gateway:db-secret")},
		"sealing key": {nil, environ("REDIS_URL", "redis://127.0.0.1:1", "GATEWAY_TRACE_DIR", t.TempDir(),
			"PROVIDER_CREDENTIAL_ENCRYPTION_KEY", "db-secret")},
		"trace folder":  {nil, environ("REDIS_URL", "redis://127.0.0.1:1", "GATEWAY_TRACE_DIR", "main.go/traces")},
		"health target": {[]string{"health"}, environ("GATEWAY_ADDRESS", "8100")},
	} {
		if err := run(t.Context(), test.args, test.environ, io.Discard); err == nil || strings.Contains(err.Error(), "db-secret") {
			t.Errorf("%s: run = %v", name, err)
		}
	}
}
