// Package completion phục vụ trọn một request chat: kiểm tra an toàn, chọn model, gọi model và ghi trace.
package completion

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"slices"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/cache"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/routing"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

// Auto là tên model nghĩa là "để Gateway chọn".
const Auto = "auto"

// Service phục vụ request chat. Một Service dùng chung cho mọi request.
type Service struct {
	Cache  *cache.Cache
	Rules  *safety.Rules
	Router *routing.Router
	Runner *routing.Runner
	Traces *trace.Writer
	Logger *slog.Logger
}

// Request là một request đã qua xác thực, hạn mức và kiểm tra schema.
type Request struct {
	ID              string
	ReceivedAt      time.Time
	Model           string
	Messages        []chat.Message
	Options         chat.Options
	Temperature     *float64
	MaxOutputTokens *int64
	CacheLimit      json.Number
	BypassCache     bool
}

// Response là câu trả lời đã được phép gửi cho người gọi.
type Response struct {
	filtered     bool
	Content      string
	FinishReason string
	ToolCalls    []chat.ToolCall
	Trace        *trace.Record
}

// Refusal là lỗi trả cho người gọi. Message không chứa nội dung request hay lỗi gốc của hãng.
type Refusal struct {
	Status  int
	Code    string
	Message string
	Details map[string]any
	Trace   *trace.Record // nil khi request bị từ chối trước lúc cần ghi trace
}

func (r *Refusal) Error() string { return r.Code }

var (
	errTraceUnavailable = &Refusal{
		Status: http.StatusServiceUnavailable, Code: "SERVICE_UNAVAILABLE", Message: "Request trace is unavailable",
	}
	// Cùng mã và cùng câu với FastAPI (_ERRORS trong src/services/gateway.py, PUBLIC_ERROR_MESSAGES trong src/models/routing.py).
	refusals = map[routing.Failure]Refusal{
		routing.NoRoute:         {Status: http.StatusServiceUnavailable, Code: "NO_ROUTE", Message: "Không còn model phù hợp để xử lý yêu cầu."},
		routing.RequestDeadline: {Status: http.StatusGatewayTimeout, Code: "GATEWAY_TIMEOUT", Message: "Yêu cầu đã hết thời gian chờ."},
		routing.ProviderFailed:  {Status: http.StatusBadGateway, Code: "PROVIDER_ERROR", Message: "Không thể hoàn tất yêu cầu."},
		routing.OutputTokenLimit: {
			Status: http.StatusBadGateway, Code: "OUTPUT_TOKEN_LIMIT", Message: "Model đã dùng hết giới hạn token mà chưa có nội dung trả lời.",
		},
		routing.EmptyCompletion: {Status: http.StatusBadGateway, Code: "EMPTY_COMPLETION", Message: "Model không trả nội dung."},
	}
)

// Complete trả lời một request. Lỗi trả về là *Refusal, lỗi của ctx khi người gọi đã bỏ đi, hoặc lỗi nội bộ.
func (s *Service) Complete(ctx context.Context, config *runtimeconfig.Config, request *Request) (*Response, error) {
	checked, err := s.checkInput(ctx, config, request)
	if err != nil {
		return nil, err
	}
	candidates := routing.FindCandidates(config, checked.inputBound, request.MaxOutputTokens, request.ReceivedAt)
	available := candidates.Available()
	if request.Model != Auto && !slices.Contains(available, request.Model) {
		return nil, &Refusal{Status: http.StatusForbidden, Code: "FORBIDDEN", Message: "Model is not allowed for this application"}
	}
	record := newRecord(config, request)
	if reason := s.cacheBypass(ctx, config, request, checked.masked); reason != "" {
		record.Cache = trace.Cache{Status: "bypass", BypassReason: &reason}
	}
	if checked.injection {
		record.SafetyFlags = []string{safety.InjectionFlag}
	}
	if len(config.Guardrails) > 0 {
		record.PIIMaskedCount = &checked.masked
	}
	if checked.refusal != nil {
		record.Status, record.ErrorCode, record.EstimatedCostUSD = "error", checked.refusal.Code, &decimal.Decimal{}
		return nil, s.refuse(ctx, record, *checked.refusal)
	}

	var lookup *cache.Lookup
	if record.Cache.Status == "" {
		key := s.Cache.Key(config, request.Model, request.Temperature, checked.messages, request.CacheLimit, request.Options)
		var cacheErr error
		lookup, cacheErr = s.Cache.Lookup(ctx, config.ApplicationID, key, config.ResponseCache.TTLSeconds, available)
		if cacheErr != nil {
			reason := "store_unavailable"
			record.Cache = trace.Cache{Status: "bypass", BypassReason: &reason}
		} else if entry := lookup.Response; entry != nil && entry.SourceRequestID != request.ID {
			return s.hit(ctx, record, entry)
		} else {
			record.Cache.Status = "miss"
		}
	}

	routed := &routing.Request{
		ID: request.ID, Messages: checked.messages, Options: request.Options, MaxOutputTokens: request.MaxOutputTokens,
	}
	plan := routing.Plan{Route: []string{request.Model}, Explicit: true, Temperature: request.Temperature}
	reason := reasonExplicit
	if request.Model == Auto {
		decision, err := s.Router.Decide(ctx, candidates, routed, s.Runner.Breaker.Open())
		var none *routing.NoModelError
		if errors.As(err, &none) {
			return nil, &Refusal{
				Status: http.StatusServiceUnavailable, Code: "NO_ROUTE", Message: none.Error(),
				Details: map[string]any{"reason": "NO_ELIGIBLE_MODEL", "excluded_reasons": none.Counts()},
			}
		}
		if err != nil {
			return nil, err
		}
		plan.Route, plan.Explicit = append([]string{decision.SelectedModel}, decision.FallbackModels...), false
		reason = reasons[decision.Detail.Source]
		if err := record.setDecision(decision); err != nil {
			return nil, err
		}
	}

	outcome := s.Runner.Run(ctx, candidates, routed, plan)
	record.finish(outcome, reason, checked.masked)
	if outcome.Failure == routing.Cancelled {
		_ = s.Traces.Save(ctx, &record.Record) // lỗi đã được ghi log, và không còn ai chờ câu trả lời
		return nil, context.Cause(ctx)
	}
	if outcome.Failure != "" {
		refusal := refusals[outcome.Failure]
		record.ErrorCode = refusal.Code
		err = s.refuse(ctx, record, refusal)
	} else if s.Traces.Save(ctx, &record.Record) != nil {
		err = errTraceUnavailable
	}
	if !errors.Is(err, errTraceUnavailable) {
		s.Router.ReportLatency(ctx, outcome.Attempts, answerLength(outcome.Answer))
	}
	if err != nil {
		return nil, err
	}
	response, err := s.respond(ctx, config, record, outcome.Answer, plan.Explicit)
	if err == nil && lookup != nil && response.cacheable(plan.Route[0]) {
		if _, count, checkErr := s.Rules.Redact(ctx, response.Content); checkErr == nil && count == 0 {
			s.Cache.Write(ctx, lookup, cache.Response{Answer: response.Content, SourceRequestID: request.ID, Routing: *record.Routing})
		}
	}
	return response, err
}

// refuse ghi trace rồi trả lỗi cho người gọi. Không ghi được trace thì lỗi đó được báo trước.
func (s *Service) refuse(ctx context.Context, record *recorder, refusal Refusal) error {
	record.LatencyMS = time.Since(record.CreatedAt).Milliseconds()
	if s.Traces.Save(ctx, &record.Record) != nil {
		return errTraceUnavailable
	}
	refusal.Trace = &record.Record
	return &refusal
}

// checkedInput là request sau khi kiểm tra an toàn.
type checkedInput struct {
	messages   []chat.Message
	inputBound int64
	injection  bool
	masked     int      // số mục mà guardrail đã che
	refusal    *Refusal // guardrail hoặc policy chặn request
}

func (s *Service) checkInput(ctx context.Context, config *runtimeconfig.Config, request *Request) (*checkedInput, error) {
	// Che PII chỉ làm con số này tăng lên. Xét trước để một body vài MB không bắt Gateway chạy mọi regex rồi mới bị từ chối.
	limit := config.Limits.MaxInputTokens
	if bound := chat.InputTokenBound(request.Messages, request.Options); bound > limit {
		return nil, tooLarge(bound, limit)
	}
	checked := &checkedInput{messages: slices.Clone(request.Messages)}
	contents := make([]string, len(request.Messages))
	for i := range request.Messages {
		contents[i] = request.Messages[i].Content
	}
	if len(config.Guardrails) > 0 {
		if err := s.applyGuardrails(ctx, config, request, checked, contents); err != nil {
			return nil, err
		}
	}
	bound, err := routing.InputBound(ctx, s.Rules, request.Messages, contents, request.Options)
	if err != nil {
		return nil, internalError(ctx, "measure the input", err)
	}
	checked.inputBound = bound
	if bound > limit {
		return nil, tooLarge(bound, limit)
	}
	if len(config.Guardrails) == 0 {
		if err := s.detectInjection(ctx, config, request, checked); err != nil {
			return nil, err
		}
	}
	return checked, nil
}

func tooLarge(bound, limit int64) *Refusal {
	return &Refusal{Status: http.StatusBadRequest, Code: "INPUT_TOO_LARGE", Message: fmt.Sprintf(
		"The input is estimated at %d bytes including framing, exceeding the application's limit of %d bytes. "+
			"This is a conservative byte-based estimate.", bound, limit)}
}

// applyGuardrails ghi nội dung đã che vào contents và checked.messages.
func (s *Service) applyGuardrails(
	ctx context.Context, config *runtimeconfig.Config, request *Request, checked *checkedInput, contents []string,
) error {
	messages := make([]safety.Message, len(request.Messages))
	for i, message := range request.Messages {
		messages[i] = safety.Message{Role: message.Role, Content: message.Content}
	}
	result, err := s.Rules.CheckInput(ctx, config.Guardrails, messages)
	if err != nil {
		return internalError(ctx, "check the input", err)
	}
	checked.injection, checked.masked = result.Injection, result.MaskedCount
	for i, content := range result.Contents {
		contents[i], checked.messages[i].Content = content, content
	}
	if result.Code != "" {
		message := result.BlockMessage
		if message == "" {
			message = "Request blocked by guardrail policy"
		}
		checked.refusal = &Refusal{Status: http.StatusBadRequest, Code: result.Code, Message: message}
	}
	return nil
}

// detectInjection là mức bảo vệ của app chưa gắn guardrail nào.
func (s *Service) detectInjection(ctx context.Context, config *runtimeconfig.Config, request *Request, checked *checkedInput) error {
	var untrusted []string
	for _, message := range request.Messages {
		if message.Role == "user" || message.Role == "tool" {
			untrusted = append(untrusted, message.Content)
		}
	}
	patterns, err := s.Rules.DetectInjection(ctx, untrusted)
	if err != nil {
		return internalError(ctx, "look for prompt injection", err)
	}
	if len(patterns) == 0 {
		return nil
	}
	s.Logger.WarnContext(ctx, "prompt injection suspected", slog.String("request_id", request.ID),
		slog.String("application_id", config.ApplicationID), slog.String("patterns", strings.Join(patterns, ",")))
	checked.injection = true
	if config.InjectionAction == "block" {
		checked.refusal = &Refusal{
			Status: http.StatusBadRequest, Code: safety.CodeSafetyBlocked, Message: "Request blocked by prompt injection safety policy",
		}
	}
	return nil
}

// respond xét câu trả lời theo guardrail đầu ra rồi đóng gói cho người gọi.
func (s *Service) respond(
	ctx context.Context, config *runtimeconfig.Config, record *recorder, answer *routing.Answer, explicit bool,
) (*Response, error) {
	response := &Response{
		filtered: answer.Filtered,
		Content:  answer.Content, FinishReason: answer.FinishReason, ToolCalls: answer.ToolCalls, Trace: &record.Record,
	}
	if len(config.Guardrails) > 0 && response.Content != "" {
		result, err := s.Rules.CheckOutput(ctx, config.Guardrails, response.Content)
		if err != nil {
			return nil, internalError(ctx, "check the answer", err)
		}
		response.Content = result.Content
		response.filtered = response.filtered || result.Filtered || result.Blocked
		if result.Blocked {
			response.ToolCalls, response.FinishReason = nil, "stop"
		}
	}
	if len(config.Guardrails) > 0 && len(response.ToolCalls) > 0 {
		arguments := make([]string, len(response.ToolCalls))
		for i, call := range response.ToolCalls {
			arguments[i] = call.Arguments
		}
		cleaned, blocked, err := s.Rules.CheckToolCalls(ctx, config.Guardrails, arguments)
		switch {
		case err != nil:
			return nil, internalError(ctx, "check the tool calls", err)
		case blocked != nil:
			response.filtered = true
			response.Content, response.ToolCalls, response.FinishReason = blocked.Content, nil, "stop"
		default:
			for i, text := range cleaned {
				response.ToolCalls[i].Arguments = text
			}
		}
	}
	if !explicit {
		// Request gửi kết quả tool sẽ quay lại đúng model vừa chạy, kể cả model dự phòng.
		response.ToolCalls = routing.TagToolCalls(response.ToolCalls, *record.Routing.ActualModel)
	}
	return response, nil
}

func answerLength(answer *routing.Answer) int {
	if answer == nil {
		return 0
	}
	length := utf8.RuneCountInString(answer.Content)
	for _, call := range answer.ToolCalls {
		length += utf8.RuneCountInString(call.Name) + utf8.RuneCountInString(call.Arguments)
	}
	return length
}

func internalError(ctx context.Context, action string, err error) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	return fmt.Errorf("%s: %w", action, err)
}
