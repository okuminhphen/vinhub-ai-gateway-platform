package routing

import (
	"context"
	"errors"
	"log/slog"
	"slices"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/provider"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// Status là kết quả của một lượt gọi model, cùng tên với trace của FastAPI.
type Status string

// Các kết quả của một lượt gọi.
const (
	StatusSuccess   Status = "success"
	StatusTimeout   Status = "timeout"
	StatusError     Status = "error"
	StatusCancelled Status = "cancelled"
)

// Attempt là một lượt gọi model đã kết thúc.
type Attempt struct {
	Model     *runtimeconfig.Model
	StartedAt time.Time
	Latency   time.Duration
	Status    Status
	Failure   provider.Kind   // rỗng khi thành công hoặc bị hủy
	Usage     *provider.Usage // nil khi không biết hãng đã tính bao nhiêu token
}

// Failure là lý do cuối cùng khiến request không có câu trả lời.
type Failure string

// Các lý do mà Gateway trả cho người gọi.
const (
	NoRoute          Failure = "no_route"
	RequestDeadline  Failure = "request_deadline"
	ProviderFailed   Failure = "provider_error"
	OutputTokenLimit Failure = "output_token_limit"
	EmptyCompletion  Failure = "empty_completion"
	// Cancelled nghĩa là người gọi đã bỏ đi.
	Cancelled Failure = "cancelled"
)

// Answer là câu trả lời đã lọc, được phép trả cho người gọi.
type Answer struct {
	Content      string
	FinishReason string
	ToolCalls    []chat.ToolCall
	Filtered     bool // bộ lọc đã sửa câu trả lời của model
}

// Outcome là kết quả của cả chuỗi gọi model.
type Outcome struct {
	Attempts  []Attempt
	MaskedPII int
	Answer    *Answer // nil khi thất bại
	Failure   Failure
}

// Caller gọi một model. provider.Client là bản dùng thật.
type Caller interface {
	Complete(ctx context.Context, request *provider.Request) (*provider.Completion, error)
}

// Keys trả key của hãng dùng cho một model.
type Keys interface {
	Key(ctx context.Context, model *runtimeconfig.Model) (string, error)
}

// Runner gọi lần lượt các model cho tới khi có câu trả lời.
type Runner struct {
	Models  Caller
	Keys    Keys
	Breaker *Breaker
	Rules   *safety.Rules
	Logger  *slog.Logger
}

// Plan là thứ tự model cho một request.
type Plan struct {
	Route       []string
	Explicit    bool // người gọi nêu đích danh model, nên không có model dự phòng
	Temperature *float64
}

// Run gọi model theo thứ tự trong plan. Thời gian của request tính từ lúc tìm ứng viên, và chi phí giữ chỗ của mỗi lượt bị
// trừ ngay khi gọi, kể cả khi lượt đó thất bại.
func (r *Runner) Run(ctx context.Context, candidates *Candidates, request *Request, plan Plan) *Outcome {
	config := candidates.config
	deadline := candidates.at.Add(time.Duration(config.Limits.RequestTimeoutMS) * time.Millisecond)
	attemptLimit := time.Duration(config.Limits.AttemptTimeoutMS) * time.Millisecond
	budget := config.Limits.MaxCostUSD.Shift(9).IntPart()
	outcome := &Outcome{}
	fail := func(failure Failure) *Outcome {
		if ctx.Err() != nil {
			failure = Cancelled
		}
		outcome.Failure = failure
		return outcome
	}

	limited, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	pii := r.Rules.NewRequestPII()
	ready, masked, err := prepare(limited, r.Rules, pii, request)
	outcome.MaskedPII = masked
	route := plan.Route
	if err != nil {
		r.Logger.WarnContext(ctx, "the request was not sent to any vendor", slog.String("request_id", request.ID),
			slog.String("reason", err.Error()))
		route = nil
	}
	outOfTime := false
	for _, id := range route {
		model, cost := candidates.model(id), candidates.plans[id].cost
		if time.Until(deadline) < attemptLimit {
			outOfTime = outOfTime || len(outcome.Attempts) > 0
			continue
		}
		if cost > budget {
			continue
		}
		key, err := r.Keys.Key(limited, model)
		if err != nil {
			r.Logger.ErrorContext(ctx, "vendor key is unavailable", slog.String("provider_id", model.ProviderID),
				slog.String("error", err.Error()))
			continue
		}
		generation, ok := r.Breaker.acquire(model.ProviderID)
		if !ok {
			continue
		}
		budget -= cost
		answer, attempt := r.call(limited, attemptLimit, &provider.Request{
			Vendor: provider.Vendor(model.Vendor), Model: model.Name, Key: key, Messages: ready.messages, Options: ready.options,
			Temperature: plan.Temperature, MaxOutputTokens: candidates.plans[id].outputTokens,
		})
		attempt.Model = model
		outcome.Attempts = append(outcome.Attempts, attempt)
		r.Breaker.finish(model.ProviderID, generation, &attempt)

		expired := !time.Now().Before(deadline)
		switch {
		case attempt.Status == StatusCancelled:
			return fail(Cancelled)
		case attempt.Status == StatusSuccess:
			published, err := publish(limited, pii, answer, safety.ResponseFilter(config.ResponsePIIFilter))
			if !time.Now().Before(deadline) {
				return fail(RequestDeadline)
			}
			if err != nil {
				r.Logger.WarnContext(ctx, "the answer was withheld", slog.String("request_id", request.ID),
					slog.String("reason", err.Error()))
				return fail(ProviderFailed)
			}
			outcome.Answer = published
			return outcome
		// Câu trả lời rỗng là lỗi của model, không phải của request, nên luôn được thử model tiếp theo.
		case !attempt.empty() && !slices.Contains(config.FallbackOn, string(attempt.Failure)):
			return fail(attempt.asFailure())
		case expired:
			return fail(RequestDeadline)
		}
	}

	if !time.Now().Before(deadline) {
		return fail(RequestDeadline)
	}
	if len(outcome.Attempts) == 0 {
		return fail(NoRoute)
	}
	last := &outcome.Attempts[len(outcome.Attempts)-1]
	switch {
	case last.empty(), plan.Explicit:
		return fail(last.asFailure())
	case outOfTime:
		// Các model còn lại bị bỏ vì không đủ thời gian, nên đây là hết giờ chứ không phải hết model.
		return fail(RequestDeadline)
	}
	return fail(NoRoute)
}

func (c *Candidates) model(id string) *runtimeconfig.Model {
	return &c.config.Models[slices.IndexFunc(c.config.Models, func(model runtimeconfig.Model) bool { return model.ID == id })]
}

// call gọi một model và chờ tối đa limit, không quá hạn của ctx.
func (r *Runner) call(ctx context.Context, limit time.Duration, request *provider.Request) (*provider.Completion, Attempt) {
	attempt := Attempt{StartedAt: time.Now(), Status: StatusSuccess}
	ctx, cancel := context.WithTimeout(ctx, limit)
	defer cancel()
	answer, err := r.Models.Complete(ctx, request)
	attempt.Latency = time.Since(attempt.StartedAt)
	if err == nil {
		attempt.Usage = answer.Usage
		return answer, attempt
	}
	if errors.Is(err, context.Canceled) {
		attempt.Status = StatusCancelled
		return nil, attempt
	}
	attempt.Status, attempt.Failure = StatusError, provider.Unknown
	status := 0
	var failure *provider.Error
	if errors.As(err, &failure) {
		attempt.Failure, attempt.Usage, status = failure.Kind, failure.Usage, failure.Status
	}
	if attempt.Failure == provider.Timeout {
		attempt.Status = StatusTimeout
	}
	r.Logger.WarnContext(ctx, "model call failed", slog.String("model", request.Model),
		slog.String("kind", string(attempt.Failure)), slog.Int("status", status))
	return nil, attempt
}

// empty là true khi model trả lời nhưng không có nội dung.
func (a *Attempt) empty() bool {
	return a.Failure == provider.OutputTokenLimit || a.Failure == provider.EmptyCompletion
}

// asFailure là lý do trả cho người gọi khi request dừng ở lượt này.
func (a *Attempt) asFailure() Failure {
	switch {
	case a.empty():
		return Failure(a.Failure)
	case a.Status == StatusTimeout:
		return RequestDeadline
	}
	return ProviderFailed
}

// publish đổi mã của request về giá trị gốc và lọc phần do model tự viết.
func publish(
	ctx context.Context, pii *safety.RequestPII, answer *provider.Completion, filter safety.ResponseFilter,
) (*Answer, error) {
	published := &Answer{FinishReason: answer.FinishReason, ToolCalls: slices.Clone(answer.ToolCalls)}
	var err error
	if published.Content, err = pii.Publish(ctx, answer.Content, filter); err != nil {
		return nil, err
	}
	for i := range published.ToolCalls {
		arguments := &published.ToolCalls[i].Arguments
		if *arguments, err = pii.PublishArguments(ctx, *arguments, filter); err != nil {
			return nil, err
		}
	}
	published.Filtered = published.Content != answer.Content || !slices.Equal(published.ToolCalls, answer.ToolCalls)
	return published, nil
}
