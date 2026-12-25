package routing

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"reflect"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
)

// newTestRouter mở một router giả và trả Router đang trỏ tới nó.
func newTestRouter(t *testing.T, change func(*RouterOptions), handle http.HandlerFunc) *Router {
	t.Helper()
	server := httptest.NewServer(handle)
	t.Cleanup(server.Close)
	address, err := url.Parse(server.URL)
	if err != nil {
		t.Fatal(err)
	}
	options := RouterOptions{
		URL: address, Timeout: 5 * time.Second, CatalogTTL: time.Minute, Rules: loadRules(t), Logger: slog.New(slog.DiscardHandler),
	}
	if change != nil {
		change(&options)
	}
	return NewRouter(options)
}

func TestDecisionMatchesPython(t *testing.T) {
	configs := readGolden[runtimeconfig.Config](t, "routing/configs")
	for i, want := range readGolden[struct {
		Config          int
		Messages        []json.RawMessage
		Options         map[string]json.RawMessage
		MaxOutputTokens *int64   `json:"max_output_tokens"`
		CircuitOpen     []string `json:"circuit_open"`
		Mode            string
		DefaultModel    string `json:"default_model"`
		Router          map[string][2]any
		Sent            any
		Available       []string
		Decision        map[string]any
		Error           string
		Excluded        map[string]int `json:"excluded_reasons"`
	}](t, "routing/decisions") {
		t.Run(fmt.Sprint(i), func(t *testing.T) {
			t.Parallel()
			var sent any
			router := newTestRouter(t, func(options *RouterOptions) {
				options.Mode, options.DefaultModel = want.Mode, want.DefaultModel
			}, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/route" {
					if err := json.NewDecoder(r.Body).Decode(&sent); err != nil {
						t.Error(err)
					}
				}
				reply, ok := want.Router[r.URL.Path]
				if !ok {
					t.Errorf("Python did not call %s", r.URL.Path)
					return
				}
				w.WriteHeader(int(reply[0].(float64)))
				_, _ = io.WriteString(w, reply[1].(string))
			})
			request := &Request{ID: "request", Options: readOptions(t, want.Options), MaxOutputTokens: want.MaxOutputTokens}
			sanitized := []string{}
			for _, raw := range want.Messages {
				request.Messages = append(request.Messages, readMessage(t, raw))
				sanitized = append(sanitized, request.Messages[len(request.Messages)-1].Content)
			}
			bound, err := InputBound(t.Context(), router.Rules, request.Messages, sanitized, request.Options)
			if err != nil {
				t.Fatal(err)
			}
			candidates := FindCandidates(&configs[want.Config], bound, want.MaxOutputTokens, now)
			if got := candidates.Available(); !reflect.DeepEqual(got, want.Available) {
				t.Errorf("available %v; want %v", got, want.Available)
			}
			open := map[string]bool{}
			for _, provider := range want.CircuitOpen {
				open[provider] = true
			}

			decision, err := router.Decide(t.Context(), candidates, request, open)
			if !reflect.DeepEqual(sent, want.Sent) {
				t.Errorf("sent %v\nwant %v", sent, want.Sent)
			}
			var none *NoModelError
			if errors.As(err, &none) {
				if none.Error() != want.Error || !reflect.DeepEqual(none.Counts(), want.Excluded) {
					t.Errorf("got %q; want %q", none, want.Error)
				}
				return
			}
			if err != nil || want.Decision == nil {
				t.Fatalf("got %+v, %v; want error %q", decision, err, want.Error)
			}
			if got := asMap(t, decision); !reflect.DeepEqual(got, want.Decision) {
				t.Errorf("got  %v\nwant %v", got, want.Decision)
			}
		})
	}
}

// asMap là quyết định ở dạng JSON, bỏ thời gian đo và các trường không có giá trị.
func asMap(t *testing.T, decision *Decision) map[string]any {
	t.Helper()
	data, err := json.Marshal(decision)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]any
	if err := json.Unmarshal(data, &fields); err != nil {
		t.Fatal(err)
	}
	delete(fields, "routing_latency_ms")
	if detail := fields["decision"].(map[string]any); detail["selection_probability"] == nil {
		delete(detail, "selection_probability")
	}
	return fields
}

// routerApp là một app có hai model mà router biết.
func routerApp() *Candidates {
	config := &runtimeconfig.Config{ApplicationID: "app", AllowExternalEgress: true}
	config.Limits.MaxCostUSD, config.Limits.RequestTimeoutMS = price("1", "1", 0).In.Shift(0), 60_000
	for _, name := range []string{"cheap", "dear"} {
		cost := map[string]string{"cheap": "1", "dear": "9"}[name]
		one := model(name, price(cost, cost, -time.Hour))
		one.Name, one.ProviderID = name, "irt_openai"
		config.Models = append(config.Models, one)
	}
	return FindCandidates(config, 100, nil, now)
}

func hello() *Request {
	return &Request{ID: "request", Messages: []chat.Message{{Role: "user", Content: "Xin chào"}}}
}

func answerRouter(w http.ResponseWriter, r *http.Request) {
	_, _ = io.WriteString(w, map[string]string{
		"/health": `{"order_cheap_to_expensive": ["cheap", "dear"]}`,
		"/models": `{"models": [{"name": "cheap", "api_model": "cheap"}, {"name": "dear", "api_model": "dear"}]}`,
		"/route":  `{"model": "dear", "P": {"dear": 0.9}, "fallback_chain": ["cheap"]}`,
	}[r.URL.Path])
}

func TestSlowRouterFallsBackInTime(t *testing.T) {
	for _, slow := range []string{"/health", "/route"} {
		release := make(chan struct{})
		var deadline atomic.Value
		router := newTestRouter(t, func(options *RouterOptions) {
			options.Timeout, options.DefaultModel = 200*time.Millisecond, "dear"
		}, func(w http.ResponseWriter, r *http.Request) {
			deadline.Store(r.Header.Get(deadlineHeader))
			if r.URL.Path == slow {
				<-release
			}
			answerRouter(w, r)
		})
		t.Cleanup(func() { close(release) })
		decision, err := router.Decide(t.Context(), routerApp(), hello(), nil)
		if err != nil || decision.SelectedModel != "dear" || decision.Status != "fallback" ||
			!strings.Contains(strings.Join(decision.Reasons, "|"), "IRT router unavailable (IRT_DEADLINE_EXCEEDED)") {
			t.Errorf("%s: got %+v, %v", slow, decision, err)
		}
		if deadline.Load() == "" {
			t.Errorf("%s: the router was not told when to give up", slow)
		}
	}
}

// Hết giờ ngay khi còn đang che PII thì trace phải ghi là hết giờ, không phải request sai.
func TestDeadlineWhileMaskingIsReportedAsDeadline(t *testing.T) {
	router := newTestRouter(t, func(options *RouterOptions) {
		options.Timeout, options.DefaultModel = 50*time.Millisecond, "dear"
	}, answerRouter)
	request := hello()
	for range 20 {
		request.Messages = append(request.Messages, chat.Message{Role: "user", Content: strings.Repeat("1234 5678 9012 3456 ", 1600)})
	}
	decision, err := router.Decide(t.Context(), routerApp(), request, nil)
	if err != nil || !strings.Contains(strings.Join(decision.Reasons, "|"), "IRT router unavailable (IRT_DEADLINE_EXCEEDED)") {
		t.Errorf("got %+v, %v", decision, err)
	}
}

func TestRouterDown(t *testing.T) {
	router := newTestRouter(t, func(options *RouterOptions) { options.URL = &url.URL{Scheme: "http", Host: "127.0.0.1:1"} }, answerRouter)
	decision, err := router.Decide(t.Context(), routerApp(), hello(), nil)
	if err != nil || decision.SelectedModel != "cheap" || !strings.Contains(decision.Reasons[1], "ConnectError") {
		t.Errorf("got %+v, %v", decision, err)
	}
}

func TestCallerLeavesWhileAsking(t *testing.T) {
	ctx, leave := context.WithCancel(t.Context())
	router := newTestRouter(t, nil, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/route" {
			_, _ = io.Copy(io.Discard, r.Body) // chưa đọc hết body thì server không biết người gọi đã đi
			leave()
			<-r.Context().Done()
			return
		}
		answerRouter(w, r)
	})
	if decision, err := router.Decide(ctx, routerApp(), hello(), nil); !errors.Is(err, context.Canceled) {
		t.Errorf("got %+v, %v", decision, err)
	}
}

func TestRouterModelList(t *testing.T) {
	var reads atomic.Int32
	var failing atomic.Bool
	router := newTestRouter(t, nil, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/health" {
			reads.Add(1)
			if failing.Load() {
				w.WriteHeader(http.StatusBadGateway)
				return
			}
		}
		answerRouter(w, r)
	})
	decide := func(when string, want int32) {
		t.Helper()
		decision, err := router.Decide(t.Context(), routerApp(), hello(), nil)
		if err != nil || decision.Detail.Source != SourceRouter || reads.Load() != want {
			t.Errorf("%s: %+v, %v after %d reads; want %d", when, decision, err, reads.Load(), want)
		}
	}
	decide("first request", 1)
	decide("within the lifetime", 1)
	router.CatalogTTL = 0
	decide("expired", 2)
	failing.Store(true)
	decide("health fails, the old list still works", 3)
	router.refreshing <- struct{}{}
	decide("another request is reading the list", 3)
}
