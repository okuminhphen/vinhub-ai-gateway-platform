package httpapi

import (
	"bytes"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

const secretPrompt = `{"model":"auto","messages":[{"role":"user","content":"prompt-secret"}]}`

// newForwardingServer chạy Gateway thật trước một FastAPI giả.
func newForwardingServer(t *testing.T, backend http.HandlerFunc) (gateway *httptest.Server, python *httptest.Server, log *bytes.Buffer) {
	t.Helper()
	python = httptest.NewServer(backend)
	t.Cleanup(python.Close)
	target, err := url.Parse(python.URL)
	if err != nil {
		t.Fatal(err)
	}
	log = &bytes.Buffer{}
	gateway = httptest.NewServer(NewHandler(Options{
		Logger: slog.New(slog.NewJSONHandler(log, nil)), AIService: target, Keys: fakeKeys{}, Limits: &fakeLimits{},
	}))
	t.Cleanup(gateway.Close)
	return gateway, python, log
}

func TestForwardKeepsTheRequestAndTheAnswer(t *testing.T) {
	var got *http.Request
	var body string
	gateway, _, log := newForwardingServer(t, func(w http.ResponseWriter, r *http.Request) {
		data, _ := io.ReadAll(r.Body)
		got, body = r, string(data)
		w.Header().Set("X-Request-Id", "req_from_python")
		w.Header().Set(noSniffHeader, "nosniff")
		w.Header().Set("X-Routed-Model", "model")
		w.WriteHeader(http.StatusTeapot)
		_, _ = io.WriteString(w, "answer-secret")
	})
	request, _ := http.NewRequest("POST", gateway.URL+"/v1/chat/completions?token=query-secret", strings.NewReader(secretPrompt))
	request.Header.Set("Authorization", testKey)
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("X-Gateway-Cache", "bypass")

	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = response.Body.Close() }()
	answer, _ := io.ReadAll(response.Body)

	if got.Method != "POST" || got.URL.RequestURI() != "/v1/chat/completions?token=query-secret" || body != secretPrompt ||
		got.Header.Get("Authorization") != testKey || got.Header.Get("X-Gateway-Cache") != "bypass" {
		t.Errorf("FastAPI received %s %s %q %v", got.Method, got.URL, body, got.Header)
	}
	if response.StatusCode != http.StatusTeapot || string(answer) != "answer-secret" ||
		response.Header.Get("X-Request-Id") != "req_from_python" || response.Header.Get("X-Routed-Model") != "model" {
		t.Errorf("caller received %d %s %v", response.StatusCode, answer, response.Header)
	}
	if values := response.Header.Values(noSniffHeader); len(values) != 1 || values[0] != "nosniff" {
		t.Errorf("%s = %q", noSniffHeader, values)
	}
	gateway.Close()
	if text := log.String(); strings.Contains(text, "secret") || !strings.Contains(text, `"request_id":"req_from_python","forwarded":true`) {
		t.Errorf("log = %s", text)
	}
}

func TestEveryOtherV1RequestIsForwarded(t *testing.T) {
	var seen []string
	gateway, _, _ := newForwardingServer(t, func(_ http.ResponseWriter, r *http.Request) { seen = append(seen, r.Method+" "+r.URL.Path) })
	for _, target := range []string{"HEAD /v1/models", "OPTIONS /v1/chat/completions", "GET /v1/unknown", "GET /internal/v1/gateway-config/app"} {
		method, path, _ := strings.Cut(target, " ")
		request, _ := http.NewRequest(method, gateway.URL+path, nil)
		request.Header.Set("Authorization", testKey)
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		_ = response.Body.Close()
	}
	if got := strings.Join(seen, ", "); got != "HEAD /v1/models, OPTIONS /v1/chat/completions, GET /v1/unknown" {
		t.Errorf("forwarded %s", got)
	}
}

func TestCallerLeavingCancelsTheForwardedCall(t *testing.T) {
	started, cancelled := make(chan struct{}), make(chan struct{})
	gateway, _, _ := newForwardingServer(t, func(_ http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		close(started)
		<-r.Context().Done()
		close(cancelled)
	})
	ctx, leave := context.WithCancel(t.Context())
	request, _ := http.NewRequestWithContext(ctx, "POST", gateway.URL+"/v1/chat/completions", strings.NewReader(secretPrompt))
	request.Header.Set("Authorization", testKey)
	request.Header.Set("Content-Type", "application/json")
	go func() {
		<-started
		leave()
	}()
	if _, err := http.DefaultClient.Do(request); err == nil {
		t.Fatal("the call should have been cancelled")
	}
	select {
	case <-cancelled:
	case <-time.After(5 * time.Second):
		t.Error("FastAPI kept working for a caller that left")
	}
}

func TestForwardWithoutFastAPI(t *testing.T) {
	gateway, python, log := newForwardingServer(t, func(http.ResponseWriter, *http.Request) {})
	python.Close()

	request, _ := http.NewRequest("POST", gateway.URL+"/v1/chat/completions", strings.NewReader(secretPrompt))
	request.Header.Set("Authorization", testKey)
	request.Header.Set("Content-Type", "application/json")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = response.Body.Close() }()
	body, _ := io.ReadAll(response.Body)

	want := `{"error":{"code":"SERVICE_UNAVAILABLE","message":"The gateway is temporarily unavailable","type":"server_error"}}`
	if response.StatusCode != http.StatusServiceUnavailable || string(body) != want ||
		response.Header.Get("Content-Type") != "application/json" || response.Header.Get("X-Request-Id") == "" {
		t.Errorf("answer = %d %s %v", response.StatusCode, body, response.Header)
	}
	gateway.Close()
	if strings.Contains(log.String(), "prompt-secret") {
		t.Errorf("log = %s", log)
	}
}
