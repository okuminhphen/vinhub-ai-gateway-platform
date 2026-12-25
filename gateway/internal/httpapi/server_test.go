package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/prometheus/client_golang/prometheus"
)

func newTestServer(t *testing.T, changes ...func(*Options)) (http.Handler, *bytes.Buffer) {
	t.Helper()
	log := &bytes.Buffer{}
	logger := slog.New(slog.NewJSONHandler(log, &slog.HandlerOptions{Level: slog.LevelDebug}))
	options := Options{Logger: logger, AIService: &url.URL{Scheme: "http", Host: "127.0.0.1:1"}, Keys: fakeKeys{}, Limits: &fakeLimits{}}
	for _, change := range changes {
		change(&options)
	}
	return NewHandler(options), log
}

func call(handler http.Handler, method, target string, body string) *httptest.ResponseRecorder {
	response := httptest.NewRecorder()
	request := httptest.NewRequest(method, target, strings.NewReader(body))
	request.Header.Set("Authorization", testKey)
	handler.ServeHTTP(response, request)
	return response
}

func TestHealth(t *testing.T) {
	handler, _ := newTestServer(t)
	if got := call(handler, "GET", "/health", ""); got.Code != http.StatusOK || got.Body.String() != `{"status":"ok"}` {
		t.Errorf("GET /health = %d %s", got.Code, got.Body)
	}
}

func TestErrorsUseTheSharedEnvelope(t *testing.T) {
	handler, _ := newTestServer(t)
	for _, test := range []struct {
		method, path, code string
		status             int
	}{
		{"GET", "/missing", "NOT_FOUND", http.StatusNotFound},
		{"POST", "/health", "METHOD_NOT_ALLOWED", http.StatusMethodNotAllowed},
	} {
		response := call(handler, test.method, test.path, "")
		var body struct {
			Error struct {
				Code, Message string
				Details       any
			}
			RequestID string `json:"request_id"`
		}
		if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
			t.Fatal(err)
		}
		if response.Code != test.status || body.Error.Code != test.code || body.Error.Message == "" {
			t.Errorf("%s %s = %d %+v", test.method, test.path, response.Code, body)
		}
		if id := response.Header().Get("x-request-id"); id != body.RequestID || !regexp.MustCompile(`^req_[0-9a-f]{32}$`).MatchString(id) {
			t.Errorf("request ID header %q, body %q", id, body.RequestID)
		}
	}
}

// Không phần nào của request được vào log hoặc số đo, kể cả URL lạ.
func TestLogsAndMetricsHoldNoRequestData(t *testing.T) {
	handler, log := newTestServer(t)
	call(handler, "POST", "/private-path?token=query-secret", `{"messages":"prompt-secret"}`)
	call(handler, "SECRETVERB", "/health?token=query-secret", "")
	metrics := call(handler, "GET", "/metrics", "").Body.String()

	for _, secret := range []string{"private-path", "query-secret", "prompt-secret", "gw_secret-key", "SECRETVERB"} {
		if strings.Contains(log.String(), secret) || strings.Contains(metrics, secret) {
			t.Errorf("%s reached the log or the metrics", secret)
		}
	}
	for _, want := range []string{`method="POST",route="unmatched",status="404"`, `method="OTHER"`, `forwarded="false"`, "go_goroutines", "process_"} {
		if !strings.Contains(metrics, want) {
			t.Errorf("metrics lack %s", want)
		}
	}
	var line struct {
		Msg, Route, Method string
		Status             int
		RequestID          string `json:"request_id"`
	}
	if err := json.Unmarshal([]byte(strings.SplitN(log.String(), "\n", 2)[0]), &line); err != nil {
		t.Fatal(err)
	}
	if line.Msg != "request" || line.Route != "unmatched" || line.Method != "POST" || line.Status != 404 || line.RequestID == "" {
		t.Errorf("log line = %+v", line)
	}
}

func TestPanicBecomesAnErrorWithoutItsMessage(t *testing.T) {
	log := &bytes.Buffer{}
	logger := slog.New(slog.NewJSONHandler(log, nil))
	engine := gin.New()
	engine.Use(observe(logger, prometheus.NewRegistry()), recoverPanic(logger))
	engine.GET("/broken", func(*gin.Context) { panic(errors.New("prompt-secret")) })

	response := call(engine, "GET", "/broken", "")

	if response.Code != http.StatusInternalServerError || !strings.Contains(response.Body.String(), "INTERNAL_ERROR") {
		t.Errorf("response = %d %s", response.Code, response.Body)
	}
	if text := log.String() + response.Body.String(); strings.Contains(text, "prompt-secret") || !strings.Contains(text, "server_test.go") {
		t.Errorf("log should name the place but not the message: %s", text)
	}
}

func startSlowServer(t *testing.T, shutdownTimeout time.Duration) (stop func(), answer chan string, served chan error) {
	t.Helper()
	started, release := make(chan struct{}), make(chan struct{})
	handler := http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		close(started)
		<-release
		_, _ = io.WriteString(w, "finished")
	})
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(t.Context())
	answer, served = make(chan string, 1), make(chan error, 1)
	go func() { served <- Serve(ctx, listener, handler, slog.New(slog.DiscardHandler), shutdownTimeout) }()
	go func() {
		response, err := http.Get("http://" + listener.Addr().String())
		if err != nil {
			answer <- "failed"
			return
		}
		defer func() { _ = response.Body.Close() }()
		body, _ := io.ReadAll(response.Body)
		answer <- string(body)
	}()
	<-started
	cancel()
	return func() { close(release) }, answer, served
}

func TestShutdownWaitsForRunningRequests(t *testing.T) {
	release, answer, served := startSlowServer(t, 10*time.Second)
	select {
	case err := <-served:
		t.Fatalf("server stopped before the request finished: %v", err)
	case <-time.After(50 * time.Millisecond):
	}
	release()
	if got := <-answer; got != "finished" {
		t.Errorf("answer = %q", got)
	}
	if err := <-served; err != nil {
		t.Errorf("Serve = %v", err)
	}
}

func TestShutdownGivesUpAfterTheTimeout(t *testing.T) {
	release, answer, served := startSlowServer(t, 20*time.Millisecond)
	defer release()
	if err := <-served; !errors.Is(err, context.DeadlineExceeded) {
		t.Errorf("Serve = %v; want a deadline error", err)
	}
	if got := <-answer; got != "failed" {
		t.Errorf("answer = %q; the connection should be closed", got)
	}
}
