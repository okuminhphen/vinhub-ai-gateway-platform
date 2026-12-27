package runtimeconfig

import (
	"encoding/base64"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
)

// bundle rút gọn từ câu trả lời thật của FastAPI. Trường lạ như policy_version phải được bỏ qua.
const bundle = `{"application_id":"app/1","loaded_at":"2026-12-24T10:00:00.5Z","cache_version_key":"vinhub:f03:x","cache_version":null,
"unsupported":["response_cache"],"policy_version":"policy_v1","safety_rules":{"version":"1","patterns_sha256":"abc"},
"allow_external_egress":true,"limits":{"max_input_tokens":32768,"request_timeout_ms":60000,"attempt_timeout_ms":25000,"max_cost_usd":"0.10"},
"objective":null,"guardrails":[{"egress":{"allow_external_providers":false,"blocked_model_ids":["m"]}}],
"models":[{"id":"m","provider_id":"p","external":true,"vendor":null,"context_limit":null,"output_token_limit":4096,
"prices":[{"id":1,"price_in":"0.05","price_out":null,"effective_from":"2026-01-01T00:00:00Z"}]}]}`

func TestFetch(t *testing.T) {
	var got *http.Request
	status, body := http.StatusOK, bundle
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got = r
		w.Header().Set("Location", "/elsewhere")
		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}))
	defer server.Close()
	service, _ := url.Parse(server.URL)
	signer, err := auth.NewTokenSigner("gateway:" + base64.RawURLEncoding.EncodeToString(make([]byte, 32)))
	if err != nil {
		t.Fatal(err)
	}
	fetch := NewFetcher(service, signer, true)

	config, err := fetch(t.Context(), "app/1")
	if err != nil {
		t.Fatal(err)
	}
	if got.URL.EscapedPath() != "/internal/v1/gateway-config/app%2F1" || strings.Count(got.Header.Get("X-Internal-Token"), ".") != 2 {
		t.Errorf("request = %s %v", got.URL, got.Header)
	}
	model := config.Models[0]
	if config.CacheVersion != "" || config.CacheVersionKey != "vinhub:f03:x" || config.LoadedAt.Year() != 2026 ||
		config.Limits.MaxCostUSD.String() != "0.1" || len(config.Unsupported) != 1 || !config.AllowExternalEgress ||
		config.Guardrails[0].Egress.BlockedModelIDs[0] != "m" || model.Vendor != "" || model.ContextLimit != nil ||
		*model.OutputTokenLimit != 4096 || model.Prices[0].In.String() != "0.05" || model.Prices[0].Out != nil {
		t.Errorf("config = %+v", config)
	}

	for name, test := range map[string]struct {
		status int
		body   string
		want   error // nil là lỗi khác hai lỗi kia
	}{
		"no policy":         {404, `{"error":{"code":"NO_ROUTE","message":"","details":null},"request_id":"req_1"}`, ErrNoPolicy},
		"no endpoint":       {404, `{"error":{"code":"NOT_FOUND"}}`, nil},
		"token refused":     {401, `{}`, nil},
		"redirect":          {302, ``, nil},
		"not JSON":          {200, `<html>`, nil},
		"another JSON":      {200, `{"status":"ok"}`, nil},
		"gateway not ready": {503, `{"error":{"code":"NO_ROUTE"}}`, nil},
	} {
		status, body = test.status, test.body
		config, err := fetch(t.Context(), "app")
		if err == nil || config != nil || errors.Is(err, ErrNoPolicy) != (test.want != nil) || errors.Is(err, errUnreachable) {
			t.Errorf("%s: %v, %v", name, config, err)
		}
		if got.URL.Path == "/elsewhere" {
			t.Errorf("%s: the token followed a redirect", name)
		}
	}
	server.Close()
	if _, err := fetch(t.Context(), "app"); !errors.Is(err, errUnreachable) {
		t.Errorf("closed server: %v", err)
	}
}

func TestFetchWithoutASigningKey(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if _, sent := r.Header["X-Internal-Token"]; sent {
			t.Error("a token was sent without a key")
		}
		_, _ = io.WriteString(w, bundle)
	}))
	defer server.Close()
	service, _ := url.Parse(server.URL)
	if _, err := NewFetcher(service, nil, false)(t.Context(), "app"); err != nil {
		t.Error(err)
	}
}
