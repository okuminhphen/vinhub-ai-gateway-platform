package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"testing"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/completion"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

// answers trả lời mọi request bằng một hàm và giữ lại các request đã nhận.
type answers struct {
	reply    func(*completion.Request) (*completion.Response, error)
	received []*completion.Request
}

func (a *answers) Complete(_ context.Context, _ *runtimeconfig.Config, request *completion.Request) (*completion.Response, error) {
	a.received = append(a.received, request)
	return a.reply(request)
}

func recordFor(request *completion.Request) *trace.Record {
	model, disabled := "model-b", "disabled"
	return &trace.Record{
		ID: request.ID, CreatedAt: request.ReceivedAt, Status: "success", Cache: trace.Cache{Status: "bypass", BypassReason: &disabled},
		Routing: &trace.Routing{SelectedModel: "model-b", ActualModel: &model, PolicyVersion: "v1", Reason: "Model specified by caller"},
	}
}

const question = `{"model":"model-b","messages":[{"role":"user","content":"x"}]}`

func TestAnswerBody(t *testing.T) {
	service, connect := newAIService(t)
	limits, model := &fakeLimits{}, &answers{reply: func(request *completion.Request) (*completion.Response, error) {
		return &completion.Response{
			ToolCalls: []chat.ToolCall{{ID: "call_1", Name: "lookup", Arguments: "{}"}}, FinishReason: "tool_calls", Trace: recordFor(request),
		}, nil
	}}
	handler, _ := newTestServer(t, connect, func(o *Options) { o.Answers, o.Limits = model, limits })

	response := complete(handler, question)

	id := response.Header().Get("X-Request-Id")
	if response.Code != http.StatusOK || len(model.received) != 1 || model.received[0].ID != id {
		t.Fatalf("answer = %d %s for request %q", response.Code, response.Body, id)
	}
	for name, want := range map[string]string{"X-Routed-Model": "model-b", "X-Gateway-Cache": "bypass", "X-Fallback-Used": "false"} {
		if got := response.Header().Get(name); got != want {
			t.Errorf("%s = %q", name, got)
		}
	}
	var body struct {
		ID      string
		Usage   any
		Choices []struct {
			Message map[string]any
		}
		Metadata map[string]any `json:"gateway_metadata"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil || body.ID != "chatcmpl_"+id || body.Usage != nil {
		t.Errorf("body = %s (%v)", response.Body, err)
	}
	// Client OpenAI phân biệt content là null với content bị thiếu.
	if content, ok := body.Choices[0].Message["content"]; !ok || content != nil || body.Choices[0].Message["tool_calls"] == nil {
		t.Errorf("message = %v", body.Choices[0].Message)
	}
	if cost, ok := body.Metadata["estimated_cost_usd"]; !ok || cost != nil || body.Metadata["cache"] != "bypass" {
		t.Errorf("gateway_metadata = %v", body.Metadata)
	}
	if len(limits.taken) != 1 || service.forwarded.Load() != 0 {
		t.Errorf("the limit was used %d times, %d requests were forwarded", len(limits.taken), service.forwarded.Load())
	}
}

func TestWhoAnswers(t *testing.T) {
	for name, test := range map[string]struct {
		change  func(*aiService)
		limits  fakeLimits
		status  int
		code    string
		taken   int
		answers int
	}{
		"Go":                           {func(*aiService) {}, fakeLimits{}, 200, "", 1, 1},
		"Python, which uses the limit": {func(s *aiService) { s.unsupported = `"response_cache"` }, fakeLimits{retryAfter: 9}, 418, "", 0, 0},
		"nobody, over the limit":       {func(*aiService) {}, fakeLimits{retryAfter: 9}, 429, "RATE_LIMIT_EXCEEDED", 1, 0},
		"nobody, no policy":            {func(s *aiService) { s.noPolicy = true }, fakeLimits{}, 503, "NO_ROUTE", 1, 0},
		"nobody, FastAPI is down":      {func(s *aiService) { s.server.Close() }, fakeLimits{}, 503, "SERVICE_UNAVAILABLE", 1, 0},
	} {
		t.Run(name, func(t *testing.T) {
			service, connect := newAIService(t)
			test.change(service)
			model := &answers{reply: func(request *completion.Request) (*completion.Response, error) {
				return &completion.Response{Content: "hi", FinishReason: "stop", Trace: recordFor(request)}, nil
			}}
			handler, _ := newTestServer(t, connect, func(o *Options) { o.Answers, o.Limits = model, &test.limits })

			response := complete(handler, question)

			if response.Code != test.status || !strings.Contains(response.Body.String(), test.code) {
				t.Errorf("answer = %d %s", response.Code, response.Body)
			}
			if len(test.limits.taken) != test.taken || len(model.received) != test.answers {
				t.Errorf("the limit was used %d times, Go answered %d times", len(test.limits.taken), len(model.received))
			}
		})
	}
}

func TestRefusals(t *testing.T) {
	traced := func(request *completion.Request) (*completion.Response, error) {
		return nil, &completion.Refusal{Status: 502, Code: "PROVIDER_ERROR", Message: "failed", Trace: recordFor(request)}
	}
	untraced := func(*completion.Request) (*completion.Response, error) {
		return nil, &completion.Refusal{Status: 503, Code: "NO_ROUTE", Message: "none", Details: map[string]any{"reason": "NO_ELIGIBLE_MODEL"}}
	}
	internal := func(*completion.Request) (*completion.Response, error) { return nil, errors.New("rule 7 timed out") }
	for name, test := range map[string]struct {
		reply  func(*completion.Request) (*completion.Response, error)
		status int
		body   string
		cache  string
	}{
		"with a trace": {traced, 502, `{"error":{"code":"PROVIDER_ERROR","message":"failed","type":"server_error"},` +
			`"gateway_metadata":{"cache":"bypass","cache_bypass_reason":"disabled","cache_source_request_id":null}}`, "bypass"},
		"with details": {untraced, 503, `{"error":{"code":"NO_ROUTE","details":{"reason":"NO_ELIGIBLE_MODEL"},"message":"none",` +
			`"type":"server_error"}}`, ""},
		"internal": {internal, 500, `{"error":{"code":"INTERNAL_ERROR","message":"Internal error","type":"server_error"}}`, ""},
	} {
		_, connect := newAIService(t)
		model := &answers{reply: test.reply}
		handler, log := newTestServer(t, connect, func(o *Options) { o.Answers = model })

		response := complete(handler, question)

		if response.Code != test.status || response.Body.String() != test.body || response.Header().Get("X-Gateway-Cache") != test.cache {
			t.Errorf("%s: %d %s, cache %q", name, response.Code, response.Body, response.Header().Get("X-Gateway-Cache"))
		}
		if id := response.Header().Get("X-Request-Id"); id != model.received[0].ID {
			t.Errorf("%s: the caller got request ID %q, the trace has %q", name, id, model.received[0].ID)
		}
		if test.status == 500 && !strings.Contains(log.String(), "rule 7 timed out") {
			t.Errorf("%s: the cause was not logged: %s", name, log)
		}
	}
}
