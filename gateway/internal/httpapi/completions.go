package httpapi

import (
	"bytes"
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/completion"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

const gatewayCacheHeader = "X-Gateway-Cache"

// Answerer trả lời một request chat đã được phép đi tiếp.
type Answerer interface {
	Complete(ctx context.Context, config *runtimeconfig.Config, request *completion.Request) (*completion.Response, error)
}

// Nginx đã chặn body lớn hơn 1 MB. Mức này bảo vệ bộ nhớ khi Gateway được gọi thẳng, và lớn hơn mọi trần input.
const maxBodyBytes = 8 << 20

// completions kiểm tra theo đúng thứ tự của FR-013-02, rồi tự trả lời hoặc chuyển request cho FastAPI.
func completions(options Options, forward gin.HandlerFunc) gin.HandlerFunc {
	return func(c *gin.Context) {
		body, err := io.ReadAll(http.MaxBytesReader(c.Writer, c.Request.Body, maxBodyBytes))
		var tooLarge *http.MaxBytesError
		if err != nil && !errors.As(err, &tooLarge) {
			c.AbortWithStatus(statusClientClosed)
			return
		}

		request, schemaError := completionRequest{}, errSchema
		if tooLarge == nil && len(body) > 0 && isJSON(c.GetHeader("Content-Type")) {
			request, schemaError = parseCompletion(body)
		}
		if errors.Is(schemaError, errBrokenJSON) {
			writeError(c, invalidSchema())
			return
		}
		caller, ok := authenticate(c, options.Keys)
		if !ok {
			return
		}
		switch {
		case tooLarge != nil:
			writeError(c, badRequest("INPUT_TOO_LARGE", "Request body is larger than "+strconv.Itoa(maxBodyBytes)+" bytes"))
			return
		case schemaError != nil:
			writeError(c, invalidSchema())
			return
		}

		received, failure := time.Now(), request.refusal()
		var config *runtimeconfig.Config
		if failure == nil {
			if options.Answers != nil {
				if config, err = loadConfig(c.Request.Context(), options.Configs, caller); err != nil && !errors.As(err, &failure) {
					c.AbortWithStatus(statusClientClosed)
					return
				}
			}
			if failure == nil && (config == nil || len(config.Unsupported) > 0) {
				// FastAPI phục vụ request này và trừ hạn mức, nên ở đây không trừ.
				replay(c.Request, body)
				forward(c)
				return
			}
		}
		retryAfter, err := options.Limits.Take(c.Request.Context(), caller.AppID)
		if err != nil {
			c.AbortWithStatus(statusClientClosed)
			return
		}
		if retryAfter > 0 {
			c.Header("Retry-After", strconv.Itoa(retryAfter))
			failure = &Error{
				Status: http.StatusTooManyRequests, Code: "RATE_LIMIT_EXCEEDED",
				Message: "Too many requests for this application; retry later",
			}
		}
		if failure != nil {
			writeError(c, failure)
			return
		}
		answer(c, options, config, &completion.Request{
			ID: newRequestID(), ReceivedAt: received, Model: request.model, Messages: request.messages, Options: request.options,
			Temperature: request.temperature, MaxOutputTokens: request.maxOutputTokens, CacheLimit: request.cacheLimit,
			BypassCache: strings.EqualFold(strings.TrimSpace(c.GetHeader(gatewayCacheHeader)), "bypass"),
		})
	}
}

func answer(c *gin.Context, options Options, config *runtimeconfig.Config, request *completion.Request) {
	response, err := options.Answers.Complete(c.Request.Context(), config, request)
	var refusal *completion.Refusal
	switch {
	case err == nil:
		record := response.Trace
		c.Header(requestIDHeader, request.ID)
		c.Header("X-Routed-Model", *record.Routing.ActualModel)
		c.Header(gatewayCacheHeader, record.Cache.Status)
		c.Header("X-Fallback-Used", strconv.FormatBool(record.FallbackUsed))
		writeJSON(c, http.StatusOK, newCompletionBody(response))
	case errors.As(err, &refusal):
		failure := &Error{
			Status: refusal.Status, Code: refusal.Code, Message: refusal.Message, Details: refusal.Details, RequestID: request.ID,
		}
		if refusal.Trace != nil && refusal.Trace.Cache.Status != "" {
			failure.Cache = &refusal.Trace.Cache
		}
		writeError(c, failure)
	case c.Request.Context().Err() != nil:
		c.AbortWithStatus(statusClientClosed)
	default:
		options.Logger.ErrorContext(c.Request.Context(), "request failed", slog.String("request_id", request.ID),
			slog.String("error", err.Error()))
		writeError(c, &Error{Status: http.StatusInternalServerError, Code: "INTERNAL_ERROR", Message: "Internal error", RequestID: request.ID})
	}
}

type completionBody struct {
	ID       string             `json:"id"`
	Object   string             `json:"object"`
	Created  int64              `json:"created"`
	Model    string             `json:"model"`
	Choices  []completionChoice `json:"choices"`
	Usage    *trace.Usage       `json:"usage"`
	Metadata completionMetadata `json:"gateway_metadata"`
}

type completionChoice struct {
	Index        int           `json:"index"`
	Message      answerMessage `json:"message"`
	FinishReason string        `json:"finish_reason"`
}

// answerMessage luôn có content, và content là null khi model chỉ gọi tool.
type answerMessage struct {
	Role      string              `json:"role"`
	Content   *string             `json:"content"`
	ToolCalls []chat.WireToolCall `json:"tool_calls,omitempty"`
}

type completionMetadata struct {
	RequestID string `json:"request_id"`
	// Ba trường này chỉ có ở policy đời cũ, do FastAPI phục vụ. Giữ lại để câu trả lời có cùng dạng.
	TaskType         *string  `json:"task_type"`
	Difficulty       *string  `json:"difficulty"`
	Confidence       *float64 `json:"classification_confidence"`
	SelectedModel    string   `json:"selected_model"`
	ActualModel      *string  `json:"actual_model"`
	PolicyVersion    string   `json:"policy_version"`
	RoutingReason    string   `json:"routing_reason"`
	FallbackUsed     bool     `json:"fallback_used"`
	LatencyMS        int64    `json:"latency_ms"`
	EstimatedCostUSD *string  `json:"estimated_cost_usd"`
	SafetyFlags      []string `json:"safety_flags"`
	trace.Cache
}

func newCompletionBody(response *completion.Response) *completionBody {
	record := response.Trace
	message := chat.Message{Role: "assistant", Content: response.Content, ToolCalls: response.ToolCalls}
	wire := message.Wire()
	body := &completionBody{
		ID: "chatcmpl_" + record.ID, Object: "chat.completion", Created: record.CreatedAt.Unix(), Model: *record.Routing.ActualModel,
		Choices: []completionChoice{{
			Message: answerMessage{Role: wire.Role, Content: wire.Content, ToolCalls: wire.ToolCalls}, FinishReason: response.FinishReason,
		}},
		Usage: record.Usage,
		Metadata: completionMetadata{
			RequestID: record.ID, SelectedModel: record.Routing.SelectedModel, ActualModel: record.Routing.ActualModel,
			PolicyVersion: record.Routing.PolicyVersion, RoutingReason: record.Routing.Reason, FallbackUsed: record.FallbackUsed,
			LatencyMS: record.LatencyMS, SafetyFlags: append([]string{}, record.SafetyFlags...), Cache: record.Cache,
		},
	}
	if classification := record.Classification; classification != nil {
		body.Metadata.TaskType, body.Metadata.Difficulty, body.Metadata.Confidence = &classification.TaskType, &classification.Difficulty, classification.Confidence
	}
	if record.EstimatedCostUSD != nil {
		cost := record.EstimatedCostUSD.String()
		body.Metadata.EstimatedCostUSD = &cost
	}
	return body
}

func invalidSchema() *Error {
	return &Error{Status: http.StatusUnprocessableEntity, Code: "SCHEMA_VALIDATION_ERROR", Message: "Request schema is invalid"}
}

// replay đặt lại body đã đọc để chuyển request đi.
func replay(request *http.Request, body []byte) {
	request.GetBody = func() (io.ReadCloser, error) { return io.NopCloser(bytes.NewReader(body)), nil }
	request.Body, _ = request.GetBody()
	request.ContentLength, request.TransferEncoding = int64(len(body)), nil
}
