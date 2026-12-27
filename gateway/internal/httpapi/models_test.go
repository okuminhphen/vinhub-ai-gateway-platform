package httpapi

import (
	"context"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
)

const testBundle = `{"loaded_at":"%s","unsupported":[%s],"safety_rules":{"patterns_sha256":"rules"},"allow_external_egress":true,
"limits":{"request_timeout_ms":60000,"max_cost_usd":"0.10"},"objective":{"allowed_model_ids":[],"allowed_provider_ids":[]},"guardrails":[],
"models":[{"id":"model-b","provider_id":"p","external":true,"vendor":"openai","output_token_limit":4096,
"prices":[{"price_in":"1","price_out":"2","effective_from":"2026-01-01T00:00:00Z"}]},
{"id":"model-a","provider_id":"p","external":true,"vendor":null,"output_token_limit":4096,"prices":[]}]}`

// aiService là FastAPI giả: phát gói cấu hình và trả lời các request được chuyển tới.
type aiService struct {
	server      *httptest.Server
	unsupported string
	noPolicy    bool
	configs     atomic.Int32
	forwarded   atomic.Int32
}

func newAIService(t *testing.T) (*aiService, func(*Options)) {
	t.Helper()
	service := &aiService{}
	service.server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case !strings.HasPrefix(r.URL.Path, "/internal/"):
			service.forwarded.Add(1)
			w.WriteHeader(http.StatusTeapot)
		case service.noPolicy:
			service.configs.Add(1)
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"error":{"code":"NO_ROUTE"}}`))
		default:
			service.configs.Add(1)
			bundle := strings.Replace(testBundle, "%s", time.Now().Format(time.RFC3339Nano), 1)
			_, _ = w.Write([]byte(strings.Replace(bundle, "%s", service.unsupported, 1)))
		}
	}))
	t.Cleanup(service.server.Close)
	target, err := url.Parse(service.server.URL)
	if err != nil {
		t.Fatal(err)
	}
	return service, func(o *Options) {
		o.AIService = target
		// ttl rất ngắn: mỗi request đều hỏi lại FastAPI, nhưng gói cũ vẫn dùng được trong một giây.
		o.Configs = runtimeconfig.NewStore(runtimeconfig.NewFetcher(target, nil, false), runtimeconfig.NewVersions(nil),
			time.Nanosecond, time.Second, "rules", slog.New(slog.DiscardHandler))
	}
}

func listModels(handler http.Handler) *httptest.ResponseRecorder {
	return callOverNetwork(handler, httptest.NewRequest("GET", "/v1/models", nil))
}

func TestModelsAreAnsweredFromTheBundle(t *testing.T) {
	service, connect := newAIService(t)
	handler, _ := newTestServer(t, connect)

	response := listModels(handler)

	var body struct {
		Object string           `json:"object"`
		Data   []map[string]any `json:"data"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil || response.Code != http.StatusOK {
		t.Fatalf("answer = %d %s", response.Code, response.Body)
	}
	if body.Object != "list" || len(body.Data) != 2 || body.Data[0]["id"] != "auto" || body.Data[1]["id"] != "model-b" {
		t.Errorf("body = %s", response.Body)
	}
	for _, row := range body.Data {
		created, _ := row["created"].(float64)
		if len(row) != 4 || row["object"] != "model" || row["owned_by"] != "gateway" || time.Since(time.Unix(int64(created), 0)) > time.Minute {
			t.Errorf("row = %v", row)
		}
	}
	if response.Header().Get("Content-Type") != "application/json" || !strings.HasPrefix(response.Header().Get(requestIDHeader), "req_") {
		t.Errorf("headers = %v", response.Header())
	}
	if service.forwarded.Load() != 0 {
		t.Error("the request was forwarded")
	}
}

func TestModelsWithoutPython(t *testing.T) {
	service, connect := newAIService(t)
	handler, _ := newTestServer(t, connect)
	if response := listModels(handler); response.Code != http.StatusOK {
		t.Fatalf("answer = %d %s", response.Code, response.Body)
	}
	service.server.Close()

	if response := listModels(handler); response.Code != http.StatusOK {
		t.Errorf("inside the limit: %d %s", response.Code, response.Body)
	}
	time.Sleep(1100 * time.Millisecond)
	want := `{"error":{"code":"SERVICE_UNAVAILABLE","message":"The gateway is temporarily unavailable","type":"server_error"}}`
	if response := listModels(handler); response.Code != http.StatusServiceUnavailable || response.Body.String() != want {
		t.Errorf("over the limit: %d %s", response.Code, response.Body)
	}
}

func TestModelsThatGoCannotServe(t *testing.T) {
	service, connect := newAIService(t)
	handler, _ := newTestServer(t, connect)

	service.unsupported = `"legacy_policy"`
	if response := listModels(handler); response.Code != http.StatusTeapot || service.forwarded.Load() != 1 {
		t.Errorf("unsupported application: %d %s", response.Code, response.Body)
	}
	service.noPolicy = true
	want := `{"error":{"code":"NO_ROUTE","message":"No active routing policy for this application","type":"server_error"}}`
	if response := listModels(handler); response.Code != http.StatusServiceUnavailable || response.Body.String() != want {
		t.Errorf("no policy: %d %s", response.Code, response.Body)
	}
}

type leavingConfigs struct{}

func (leavingConfigs) For(context.Context, string, string) (*runtimeconfig.Config, error) {
	return nil, context.Canceled
}

func TestCallerLeavingBeforeTheBundle(t *testing.T) {
	handler, _ := newTestServer(t, func(o *Options) { o.Configs = leavingConfigs{} })
	if response := listModels(handler); response.Code != statusClientClosed {
		t.Errorf("answer = %d", response.Code)
	}
}
