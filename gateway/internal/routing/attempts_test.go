package routing

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"slices"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/provider"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
)

// reply là một câu trả lời đã soạn sẵn của hãng model.
type reply struct {
	after  time.Duration
	kind   provider.Kind // rỗng là thành công
	answer provider.Completion
}

// vendors là các hãng giả. Model hết câu soạn sẵn thì trả lời "ok".
type vendors struct {
	replies map[string][]reply
	calls   []*provider.Request
}

func (v *vendors) Complete(ctx context.Context, request *provider.Request) (*provider.Completion, error) {
	v.calls = append(v.calls, request)
	next := reply{answer: provider.Completion{Content: "ok", FinishReason: "stop", Usage: &provider.Usage{CompletionTokens: 7}}}
	if waiting := v.replies[request.Model]; len(waiting) > 0 {
		next, v.replies[request.Model] = waiting[0], waiting[1:]
	}
	select {
	case <-time.After(next.after):
	case <-ctx.Done():
		if errors.Is(ctx.Err(), context.Canceled) {
			return nil, ctx.Err()
		}
		return nil, &provider.Error{Kind: provider.Timeout}
	}
	if next.kind != "" {
		return nil, &provider.Error{Kind: next.kind}
	}
	return &next.answer, nil
}

func (v *vendors) called() string {
	var names []string
	for _, call := range v.calls {
		names = append(names, call.Model)
	}
	return strings.Join(names, " ")
}

type testKeys map[string]string

func (k testKeys) Key(_ context.Context, model *runtimeconfig.Model) (string, error) {
	if key := k[model.ID]; key != "" {
		return key, nil
	}
	return "", errors.New("no key")
}

type scenario struct {
	replies    map[string][]reply
	route      string // mặc định "a b c"
	explicit   bool
	fallbackOn []string // nil là mọi loại lỗi
	config     func(*runtimeconfig.Config)
	keys       testKeys
	request    *Request
}

func newRunner(t *testing.T, models *vendors, keys testKeys) *Runner {
	t.Helper()
	if keys == nil {
		keys = testKeys{"a": "key-a", "b": "key-b", "c": "key-c"}
	}
	return &Runner{
		Models: models, Keys: keys, Breaker: NewBreaker(5, 30*time.Second), Rules: loadRules(t), Logger: slog.New(slog.DiscardHandler),
	}
}

func (s *scenario) run(ctx context.Context, runner *Runner) *Outcome {
	config := &runtimeconfig.Config{AllowExternalEgress: true, FallbackOn: s.fallbackOn, ResponsePIIFilter: "mask"}
	if s.fallbackOn == nil {
		config.FallbackOn = []string{"timeout", "rate_limited", "server_error", "connection", "auth"}
	}
	config.Limits.MaxCostUSD = *price("1", "1", 0).In
	config.Limits.RequestTimeoutMS, config.Limits.AttemptTimeoutMS = 60_000, 25_000
	for _, id := range []string{"a", "b", "c"} {
		one := model(id)
		one.Name = id
		one.Prices[0].EffectiveFrom = time.Time{}
		config.Models = append(config.Models, one)
	}
	if s.config != nil {
		s.config(config)
	}
	request := s.request
	if request == nil {
		request = hello()
	}
	route := s.route
	if route == "" {
		route = "a b c"
	}
	return runner.Run(ctx, FindCandidates(config, 100, nil, time.Now()), request, Plan{Route: strings.Fields(route), Explicit: s.explicit})
}

func TestFallbackChain(t *testing.T) {
	fails := func(kind provider.Kind) []reply { return []reply{{kind: kind}} }
	for name, test := range map[string]struct {
		scenario
		called string
		want   Failure // rỗng là thành công
	}{
		"the first model answers": {called: "a"},
		"allowed failures move on": {scenario{replies: map[string][]reply{
			"a": fails(provider.RateLimited), "b": fails(provider.Auth),
		}}, "a b c", ""},
		"other failures end the request": {scenario{
			replies: map[string][]reply{"a": fails(provider.ServerError)}, fallbackOn: []string{"timeout"},
		}, "a", ProviderFailed},
		"a timeout that may not move on": {scenario{
			replies: map[string][]reply{"a": fails(provider.Timeout)}, fallbackOn: []string{"auth"},
		}, "a", RequestDeadline},
		"bad requests never move on":     {scenario{replies: map[string][]reply{"a": fails(provider.BadRequest)}}, "a", ProviderFailed},
		"refused content never moves on": {scenario{replies: map[string][]reply{"a": fails(provider.Content)}}, "a", ProviderFailed},
		"unknown errors never move on":   {scenario{replies: map[string][]reply{"a": fails(provider.Unknown)}}, "a", ProviderFailed},
		"empty answers always move on": {scenario{
			replies: map[string][]reply{"a": fails(provider.EmptyCompletion), "b": fails(provider.OutputTokenLimit)}, fallbackOn: []string{},
		}, "a b c", ""},
		"the last answer is empty": {scenario{
			replies: map[string][]reply{"a": fails(provider.ServerError), "b": fails(provider.OutputTokenLimit)}, route: "a b",
		}, "a b", OutputTokenLimit},
		"every model failed": {scenario{
			replies: map[string][]reply{"a": fails(provider.ServerError), "b": fails(provider.Timeout)}, route: "a b",
		}, "a b", NoRoute},
		"a named model reports its own failure": {scenario{
			replies: map[string][]reply{"a": fails(provider.ServerError)}, route: "a", explicit: true,
		}, "a", ProviderFailed},
		"a named model runs out of time": {scenario{
			replies: map[string][]reply{"a": fails(provider.Timeout)}, route: "a", explicit: true,
		}, "a", RequestDeadline},
		"a named model answers nothing": {scenario{
			replies: map[string][]reply{"a": fails(provider.EmptyCompletion)}, route: "a", explicit: true,
		}, "a", EmptyCompletion},
		"models without a key are skipped": {scenario{keys: testKeys{"b": "key-b"}}, "b", ""},
		"no model has a key":               {scenario{keys: testKeys{"d": "key-d"}}, "", NoRoute},
	} {
		models := &vendors{replies: test.replies}
		outcome := test.run(t.Context(), newRunner(t, models, test.keys))
		if models.called() != test.called || outcome.Failure != test.want || (outcome.Answer != nil) != (test.want == "") {
			t.Errorf("%s: called %q, failure %q, answer %+v; want %q, %q",
				name, models.called(), outcome.Failure, outcome.Answer, test.called, test.want)
		}
		if len(outcome.Attempts) != len(models.calls) {
			t.Errorf("%s: %d attempts recorded for %d calls", name, len(outcome.Attempts), len(models.calls))
		}
		for i, attempt := range outcome.Attempts {
			if attempt.Model.ID != models.calls[i].Model || models.calls[i].Key != "key-"+attempt.Model.ID {
				t.Errorf("%s: attempt %d was recorded for %q but called %q", name, i, attempt.Model.ID, models.calls[i].Model)
			}
		}
	}
}

// Thời gian trong các test dưới đây là thời gian giả của synctest, nên chờ 60 giây không tốn 60 giây thật.

func TestTimeLimits(t *testing.T) {
	slow := []reply{{after: time.Hour}}
	for name, test := range map[string]struct {
		scenario
		called  string
		want    Failure
		elapsed time.Duration
	}{
		"each attempt has its own limit": {scenario{replies: map[string][]reply{"a": slow}}, "a b", "", 25 * time.Second},
		"no time left for a third attempt": {scenario{
			replies: map[string][]reply{"a": slow, "b": slow},
		}, "a b", RequestDeadline, 50 * time.Second},
		"a failure leaves too little time": {scenario{
			replies: map[string][]reply{"a": {{after: 24 * time.Second, kind: provider.ServerError}}},
			config:  func(config *runtimeconfig.Config) { config.Limits.RequestTimeoutMS = 35_000 },
		}, "a", RequestDeadline, 24 * time.Second},
		"the request ends with the attempt": {scenario{
			replies: map[string][]reply{"a": slow},
			config:  func(config *runtimeconfig.Config) { config.Limits.RequestTimeoutMS = 25_000 },
		}, "a", RequestDeadline, 25 * time.Second},
		"a request shorter than one attempt": {scenario{
			config: func(config *runtimeconfig.Config) { config.Limits.RequestTimeoutMS = 24_999 },
		}, "", NoRoute, 0},
	} {
		synctest.Test(t, func(t *testing.T) {
			models := &vendors{replies: test.replies}
			started := time.Now()
			outcome := test.run(t.Context(), newRunner(t, models, nil))
			if elapsed := time.Since(started); models.called() != test.called || outcome.Failure != test.want || elapsed != test.elapsed {
				t.Errorf("%s: called %q, failure %q after %s; want %q, %q after %s",
					name, models.called(), outcome.Failure, elapsed, test.called, test.want, test.elapsed)
			}
		})
	}
}

func TestCostIsReservedForEveryAttempt(t *testing.T) {
	failing := map[string][]reply{"a": {{kind: provider.ServerError}}, "b": {{kind: provider.ServerError}}}
	models := &vendors{replies: failing}
	test := scenario{replies: failing, config: func(config *runtimeconfig.Config) {
		// Mỗi lượt giữ chỗ 100 token vào và 4.096 token ra với giá 1 và 2 USD, tức 0,008292 USD.
		config.Limits.MaxCostUSD = *price("0.0166", "1", 0).In
	}}
	outcome := test.run(t.Context(), newRunner(t, models, nil))
	if models.called() != "a b" || outcome.Failure != NoRoute {
		t.Errorf("called %q, failure %q; want two attempts and no route", models.called(), outcome.Failure)
	}
}

func TestCallerLeaves(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		models := &vendors{replies: map[string][]reply{"a": {{after: time.Hour}}}}
		runner := newRunner(t, models, nil)
		ctx, leave := context.WithCancel(t.Context())
		time.AfterFunc(3*time.Second, leave)
		outcome := (&scenario{}).run(ctx, runner)
		if outcome.Failure != Cancelled || models.called() != "a" || len(outcome.Attempts) != 1 ||
			outcome.Attempts[0].Status != StatusCancelled || outcome.Attempts[0].Latency != 3*time.Second {
			t.Errorf("called %q, got %+v; want one cancelled attempt", models.called(), outcome)
		}
		if state := runner.Breaker.circuits["p-a"]; state.failures != 0 || state.probing {
			t.Errorf("a caller that left counted as a vendor failure: %+v", state)
		}
	})
}

func TestBreaker(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		models := &vendors{replies: map[string][]reply{}}
		runner := newRunner(t, models, nil)
		ask := func(when, called string, first provider.Kind) {
			t.Helper()
			models.calls, models.replies["a"] = nil, nil
			if first != "" {
				models.replies["a"] = []reply{{kind: first}}
			}
			if (&scenario{}).run(t.Context(), runner); models.called() != called {
				t.Errorf("%s: called %q, want %q", when, models.called(), called)
			}
		}
		for range 4 {
			ask("fewer failures than the limit", "a b", provider.ServerError)
		}
		ask("a success resets the count", "a", "")
		for _, kind := range []provider.Kind{provider.Timeout, provider.Connection, provider.ServerError, provider.Timeout} {
			ask("counting again", "a b", kind)
		}
		ask("another kind of failure resets the count", "a b", provider.RateLimited)
		for range 5 {
			ask("counting again", "a b", provider.ServerError)
		}
		ask("open", "b", "")
		if open := runner.Breaker.Open(); len(open) != 1 || !open["p-a"] {
			t.Errorf("open providers = %v, want p-a", open)
		}
		time.Sleep(30 * time.Second)
		if open := runner.Breaker.Open(); len(open) != 0 {
			t.Errorf("open providers = %v after the pause, want none", open)
		}
		ask("the trial call fails", "a b", provider.ServerError)
		ask("open again", "b", "")
		time.Sleep(30 * time.Second)
		ask("the trial call is refused for another reason", "a b", provider.Auth)
		ask("the next trial call works", "a", "")
		ask("closed", "a b", provider.ServerError)
	})
}

func TestBreakerAllowsOneTrialCall(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		breaker := NewBreaker(1, time.Second)
		failed, worked := &Attempt{Status: StatusError, Failure: provider.ServerError}, &Attempt{Status: StatusSuccess}
		late, _ := breaker.acquire("p")
		first, _ := breaker.acquire("p")
		breaker.finish("p", first, failed)
		time.Sleep(time.Second)
		trial, ok := breaker.acquire("p")
		if !ok {
			t.Fatal("no trial call was allowed after the pause")
		}
		breaker.finish("p", late, worked) // kết quả của lượt gọi trước khi mạch mở
		if _, ok := breaker.acquire("p"); ok {
			t.Error("a second call was allowed while the trial call was running")
		}
		breaker.finish("p", trial, &Attempt{Status: StatusCancelled})
		if trial, ok = breaker.acquire("p"); !ok {
			t.Fatal("a cancelled trial call blocked the next one")
		}
		breaker.finish("p", trial, worked)
		for range 2 {
			if _, ok := breaker.acquire("p"); !ok {
				t.Error("the circuit did not close after a good trial call")
			}
		}
	})
}

func TestSensitiveDataNeverLeaves(t *testing.T) {
	const email, other = "lan.nguyen@example.com", "someone@example.org"
	request := &Request{ID: "request", Messages: []chat.Message{
		{Role: "user", Content: "Gửi cho " + email},
		{Role: "assistant", ToolCalls: []chat.ToolCall{{ID: "1", Name: "send", Arguments: `{"to": "` + email + `"}`}}},
		{Role: "tool", ToolCallID: "1", Content: "sent to " + email},
	}, Options: chat.Options{Tools: []byte(`[{"type": "function", "function": {"name": "send", "description": "Ask ` + email + `"}}]`)}}
	models := &vendors{}
	runner := newRunner(t, models, nil)
	if outcome := (&scenario{request: request}).run(t.Context(), runner); outcome.MaskedPII != 4 {
		t.Errorf("%d values were masked, want 4", outcome.MaskedPII)
	}
	sent := models.calls[0]
	token := strings.TrimPrefix(sent.Messages[0].Content, "Gửi cho ")
	if !strings.HasPrefix(token, "[EMAIL_1_") || sent.Messages[1].ToolCalls[0].Arguments != `{"to": "`+token+`"}` ||
		sent.Messages[2].Content != "sent to "+token || !strings.Contains(string(sent.Options.Tools), "Ask "+token) {
		t.Errorf("the vendor received %+v", sent)
	}
	if request.Messages[1].ToolCalls[0].Arguments != `{"to": "`+email+`"}` {
		t.Error("masking changed the original request")
	}

	// Mã của request được đổi lại, còn email do model tự viết thì bị che.
	answering := &echo{text: "Đã gửi cho %s, " + other}
	runner.Models = answering
	outcome := (&scenario{request: request}).run(t.Context(), runner)
	if outcome.Answer == nil || outcome.Answer.Content != "Đã gửi cho "+email+", [EMAIL]" || !outcome.Answer.Filtered ||
		outcome.Answer.ToolCalls[0].Arguments != `{"to": "`+email+`"}` {
		t.Errorf("answer = %+v, failure %q", outcome.Answer, outcome.Failure)
	}
	withheld := scenario{request: request, config: func(config *runtimeconfig.Config) { config.ResponsePIIFilter = "block" }}
	if outcome := withheld.run(t.Context(), runner); outcome.Answer != nil || outcome.Failure != ProviderFailed || len(outcome.Attempts) != 1 {
		t.Errorf("answer = %+v, failure %q; want the answer to be withheld", outcome.Answer, outcome.Failure)
	}
}

// echo nhắc lại mã mà nó nhận được trong tin nhắn đầu.
type echo struct{ text string }

func (e *echo) Complete(_ context.Context, request *provider.Request) (*provider.Completion, error) {
	token := strings.TrimPrefix(request.Messages[0].Content, "Gửi cho ")
	return &provider.Completion{
		Content: strings.ReplaceAll(e.text, "%s", token), FinishReason: "tool_calls",
		ToolCalls: []chat.ToolCall{{ID: "2", Name: "send", Arguments: `{"to": "` + token + `"}`}},
	}, nil
}

func TestLatencyReports(t *testing.T) {
	received := make(chan string, 10)
	status := http.StatusOK
	router := newTestRouter(t, nil, func(w http.ResponseWriter, r *http.Request) {
		body := make([]byte, r.ContentLength)
		_, _ = r.Body.Read(body)
		received <- r.Method + " " + r.URL.Path + " " + string(body)
		w.WriteHeader(status)
		_, _ = w.Write([]byte(`{"ok": true}`))
	})
	known := &runtimeconfig.Model{Name: "gpt", ProviderID: "irt_openai"}
	attempts := []Attempt{
		{Model: known, Status: StatusTimeout, Latency: 25 * time.Second, Failure: provider.Timeout},
		{Model: known, Status: StatusError, Latency: time.Second, Failure: provider.ServerError},
		{Model: &runtimeconfig.Model{Name: "other", ProviderID: "elsewhere"}, Status: StatusSuccess, Usage: &provider.Usage{}},
		{Model: known, Status: StatusSuccess, Latency: 1500 * time.Millisecond, Usage: &provider.Usage{CompletionTokens: 40}},
		{Model: known, Status: StatusSuccess, Latency: time.Second},
	}
	ctx, answered := context.WithCancel(t.Context())
	router.ReportLatency(ctx, attempts, 12)
	answered()
	got := []string{<-received, <-received}
	want := []string{
		`POST /latency {"model":"gpt","latency_s":25,"timed_out":true,"out_tokens":null,"answer_chars":null}`,
		`POST /latency {"model":"gpt","latency_s":1.5,"timed_out":false,"out_tokens":40,"answer_chars":12}`,
	}
	if !slices.Equal(got, want) {
		t.Errorf("the router received\n%s\nwant\n%s", strings.Join(got, "\n"), strings.Join(want, "\n"))
	}

	for range maxPendingReports {
		router.reporting <- struct{}{}
	}
	router.ReportLatency(t.Context(), attempts, 12) // router quá chậm: bỏ số đo, không chờ
	if len(received) != 0 {
		t.Error("a report was sent while too many were pending")
	}
}
