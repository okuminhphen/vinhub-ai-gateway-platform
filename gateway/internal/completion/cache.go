package completion

import (
	"context"
	"strings"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/cache"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

// cacheBypass xét bản gốc ở mọi role, kể cả đối số và khai báo tool.
// A/B và giả lập lỗi do FastAPI xử lý. Preview chỉ có ở Playground.
func (s *Service) cacheBypass(ctx context.Context, cfg *runtimeconfig.Config, req *Request, masked int) string {
	if cfg.ResponseCache == nil {
		return "disabled"
	}
	if allow, _ := safety.Egress(cfg.Guardrails); !cfg.AllowExternalEgress || !allow {
		return "egress_denied"
	}
	if req.BypassCache {
		return "client"
	}
	texts := make([]string, 0, len(req.Messages))
	for _, m := range req.Messages {
		texts = append(texts, m.Content)
		for _, call := range m.ToolCalls {
			texts = append(texts, call.Arguments)
		}
	}
	if body := req.Options.JSON(); body != "" {
		texts = append(texts, body)
	}
	for _, text := range texts {
		clean, _, err := s.Rules.Redact(ctx, text)
		if err != nil {
			return "safety_check"
		}
		if clean != text {
			return "pii"
		}
	}
	flags, err := s.Rules.DetectInjection(ctx, texts)
	if err != nil {
		return "safety_check"
	}
	if len(flags) > 0 {
		return "safety"
	}
	if s.Cache == nil || cfg.ActivationID == "" {
		return "store_unavailable"
	}
	if masked > 0 {
		return "pii"
	}
	return ""
}

func (s *Service) hit(ctx context.Context, record *recorder, entry *cache.Response) (*Response, error) {
	record.Cache = trace.Cache{Status: "hit", SourceRequestID: &entry.SourceRequestID}
	record.Status, record.Routing, record.Classification = "success", &entry.Routing, entry.Classification
	record.EstimatedCostUSD = &decimal.Decimal{}
	record.PIIMaskedCount = nil
	record.LatencyMS = time.Since(record.CreatedAt).Milliseconds()
	if s.Traces.Save(ctx, &record.Record) != nil {
		return nil, errTraceUnavailable
	}
	return &Response{Content: entry.Answer, FinishReason: "stop", Trace: &record.Record}, nil
}

func (r *Response) cacheable(primary string) bool {
	t := r.Trace
	return t.Status == "success" && r.FinishReason == "stop" && !r.filtered && strings.TrimFunc(r.Content, pyjson.IsSpace) != "" &&
		(t.PIIMaskedCount == nil || *t.PIIMaskedCount == 0) && !t.FallbackUsed && len(t.Attempts) == 1 &&
		t.Routing != nil && t.Routing.ActualModel != nil && *t.Routing.ActualModel == primary
}
