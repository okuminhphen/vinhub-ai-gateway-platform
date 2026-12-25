package completion

import (
	"encoding/json"
	"fmt"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/provider"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/routing"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

// Lý do chọn model. RoutingMetadata trong src/models/observability.py chỉ nhận các câu có sẵn trong danh sách của nó.
const (
	reasonExplicit = "Model specified by caller"
	reasonRouter   = "IRT router v3"
	reasonToolLoop = "Tool loop; same model"
	reasonSingle   = "Single eligible model (IRT bypassed)"
	reasonDefault  = "IRT router unavailable; default model"
)

var reasons = map[routing.Source]string{
	routing.SourceRouter:   reasonRouter,
	routing.SourceToolLoop: reasonToolLoop,
	routing.SourceSingle:   reasonSingle,
	routing.SourceFallback: reasonDefault,
}

// recorder dựng trace của một request.
type recorder struct {
	trace.Record
	policyVersion string
}

func newRecord(config *runtimeconfig.Config, request *Request) *recorder {
	// App bật cache được FastAPI đánh dấu "response_cache" và chạy trên Python.
	disabled := "disabled"
	return &recorder{policyVersion: config.PolicyVersion, Record: trace.Record{
		// PostgreSQL lưu tới micro giây. Giữ nhiều hơn thì bản gửi lại bị coi là khác bản đã lưu.
		ID: request.ID, ApplicationID: config.ApplicationID, CreatedAt: request.ReceivedAt.UTC().Truncate(time.Microsecond),
		Cache: trace.Cache{Status: "bypass", BypassReason: &disabled},
	}}
}

func (r *recorder) setDecision(decision *routing.Decision) error {
	data, err := json.Marshal(decision)
	if err != nil {
		return fmt.Errorf("write the routing decision: %w", err)
	}
	r.RoutingDecision = data
	return nil
}

// finish ghi các lượt gọi model và chi phí. guardrailMasked là số mục đã bị guardrail che trước đó.
func (r *recorder) finish(outcome *routing.Outcome, reason string, guardrailMasked int) {
	masked := outcome.MaskedPII + guardrailMasked
	r.PIIMaskedCount = &masked
	r.LatencyMS = time.Since(r.CreatedAt).Milliseconds()
	r.FallbackUsed = len(outcome.Attempts) > 1
	switch outcome.Failure {
	case "":
		r.Status = "success"
	case routing.Cancelled:
		r.Status = "cancelled"
	default:
		r.Status = "error"
	}

	total, known := decimal.Decimal{}, len(outcome.Attempts) > 0
	for i := range outcome.Attempts {
		attempt := &outcome.Attempts[i]
		cost, priceID := attempt.Cost()
		if cost == nil {
			known = false
		} else {
			total = total.Add(*cost)
		}
		r.Attempts = append(r.Attempts, trace.Attempt{
			ModelID: attempt.Model.ID, Number: i + 1, DispatchedAt: attempt.StartedAt.UTC().Truncate(time.Microsecond),
			Status: string(attempt.Status), LatencyMS: attempt.Latency.Milliseconds(), Usage: usageOf(attempt.Usage),
			EstimatedCostUSD: cost, ErrorCode: attemptCodes[attempt.Failure], PriceID: priceID,
		})
	}
	if known {
		r.EstimatedCostUSD = &total
	}
	if len(r.Attempts) == 0 {
		return
	}
	r.Routing = &trace.Routing{
		SelectedModel: r.Attempts[0].ModelID, PolicyVersion: r.policyVersion, Reason: reason, FallbackModels: []string{},
	}
	for _, attempt := range r.Attempts[1:] {
		r.Routing.FallbackModels = append(r.Routing.FallbackModels, attempt.ModelID)
	}
	if last := &r.Attempts[len(r.Attempts)-1]; r.Status == "success" {
		r.Routing.ActualModel, r.Usage = &last.ModelID, last.Usage
	}
}

func usageOf(usage *provider.Usage) *trace.Usage {
	if usage == nil {
		return nil
	}
	return &trace.Usage{
		PromptTokens: usage.PromptTokens, CompletionTokens: usage.CompletionTokens,
		TotalTokens: usage.PromptTokens + usage.CompletionTokens,
	}
}

// attemptCodes theo _ATTEMPT_ERRORS trong src/models/routing.py.
var attemptCodes = map[provider.Kind]string{
	provider.Timeout:          "ATTEMPT_TIMEOUT",
	provider.RateLimited:      "PROVIDER_RATE_LIMITED",
	provider.ServerError:      "PROVIDER_SERVER_ERROR",
	provider.Connection:       "PROVIDER_CONNECTION_ERROR",
	provider.BadRequest:       "PROVIDER_BAD_REQUEST",
	provider.Auth:             "PROVIDER_AUTH_ERROR",
	provider.Content:          "PROVIDER_CONTENT_REJECTED",
	provider.Unknown:          "PROVIDER_ERROR",
	provider.OutputTokenLimit: "OUTPUT_TOKEN_LIMIT",
	provider.EmptyCompletion:  "EMPTY_COMPLETION",
}
