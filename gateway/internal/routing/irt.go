package routing

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"slices"
	"strconv"
	"sync/atomic"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

const (
	deadlineHeader       = "X-IRT-Deadline-Unix-Ms"
	maxRouterAnswerBytes = 4 << 20
)

// routerFailure là lý do router không dùng được cho một request. Lý do này được ghi vào trace.
type routerFailure string

func (f routerFailure) Error() string { return string(f) }

const (
	failedDeadline     routerFailure = "IRT_DEADLINE_EXCEEDED"
	failedOverloaded   routerFailure = "IRT_OVERLOADED"
	failedConnection   routerFailure = "ConnectError"
	failedJSON         routerFailure = "invalid_json"
	failedRequest      routerFailure = "invalid_request"
	failedUnknownModel routerFailure = "router_picked_unknown_model"
	failedNoCandidate  routerFailure = "no_eligible_model_known_to_router"
)

// endpoint là một đường dẫn của router. invalid là lý do ghi lại khi câu trả lời là JSON nhưng sai dạng.
type endpoint struct {
	method, path string
	invalid      routerFailure
}

var (
	healthEndpoint = endpoint{http.MethodGet, "health", "invalid_health"}
	modelsEndpoint = endpoint{http.MethodGet, "models", "invalid_models"}
	routeEndpoint  = endpoint{http.MethodPost, "route", "invalid_route_response"}
)

// RouterOptions là cấu hình để gọi router IRT.
type RouterOptions struct {
	URL    *url.URL
	Signer *auth.TokenSigner
	// Timeout tính chung cho việc đọc danh sách model và hỏi router.
	Timeout    time.Duration
	CatalogTTL time.Duration
	// Mode rỗng thì chế độ lấy theo chiến lược của policy.
	Mode string
	// DefaultModel là ID hoặc tên API của model dùng khi router lỗi.
	DefaultModel string
	Rules        *safety.Rules
	Logger       *slog.Logger
}

// Router hỏi router IRT để chọn model cho request "auto" (thư mục router/).
type Router struct {
	RouterOptions
	client     *http.Client
	catalog    atomic.Pointer[routerCatalog]
	refreshing chan struct{} // có phần tử khi một request đang đọc lại danh sách model
	reporting  chan struct{} // mỗi phần tử là một request đang được báo độ trễ
}

// NewRouter tạo router. Chưa có kết nối nào được mở.
func NewRouter(options RouterOptions) *Router {
	return &Router{
		RouterOptions: options, client: auth.NewInternalClient(auth.Router, options.Signer),
		refreshing: make(chan struct{}, 1), reporting: make(chan struct{}, maxPendingReports),
	}
}

// routerCatalog là danh sách model mà router chọn được. Tên của router có thể khác tên trong API của hãng.
type routerCatalog struct {
	names    []string // rẻ trước, đắt sau
	apiNames map[string]string
	readAt   time.Time
}

// models trả danh sách model của router. Danh sách hết hạn được một request đọc lại, các request khác dùng tiếp bản cũ.
func (r *Router) models(ctx context.Context) (*routerCatalog, error) {
	held := r.catalog.Load()
	if held != nil && time.Since(held.readAt) < r.CatalogTTL {
		return held, nil
	}
	select {
	case r.refreshing <- struct{}{}:
	default:
		if held != nil {
			return held, nil
		}
		select {
		case r.refreshing <- struct{}{}:
		case <-ctx.Done():
			return nil, failedDeadline
		}
	}
	defer func() { <-r.refreshing }()
	if latest := r.catalog.Load(); latest != held {
		return latest, nil // vừa có request khác đọc xong trong lúc chờ
	}
	fresh, err := r.readModels(ctx)
	if err != nil {
		if held != nil {
			return held, nil // router tạm lỗi, request sau sẽ thử lại
		}
		return nil, err
	}
	r.catalog.Store(fresh)
	return fresh, nil
}

func (r *Router) readModels(ctx context.Context) (*routerCatalog, error) {
	var health struct {
		Order    []string `json:"order_cheap_to_expensive"`
		Disabled []string `json:"disabled_models"`
	}
	if err := r.call(ctx, healthEndpoint, nil, &health); err != nil {
		return nil, err
	}
	if health.Order == nil {
		return nil, healthEndpoint.invalid
	}
	var registry struct {
		Models []struct {
			Name    string `json:"name"`
			APIName string `json:"api_model"`
			Enabled *bool  `json:"enabled"`
		} `json:"models"`
	}
	if err := r.call(ctx, modelsEndpoint, nil, &registry); err != nil {
		return nil, err
	}
	if registry.Models == nil {
		return nil, modelsEndpoint.invalid
	}
	catalog := &routerCatalog{apiNames: map[string]string{}, readAt: time.Now()}
	for _, model := range registry.Models {
		if model.Name != "" && model.APIName != "" && (model.Enabled == nil || *model.Enabled) {
			catalog.apiNames[model.Name] = model.APIName
		}
	}
	for _, name := range health.Order {
		if catalog.apiNames[name] != "" && !slices.Contains(health.Disabled, name) {
			catalog.names = append(catalog.names, name)
		}
	}
	return catalog, nil
}

type routeRequest struct {
	Model          string             `json:"model"`
	Messages       []chat.WireMessage `json:"messages"`
	Candidates     []string           `json:"candidates"`
	Tools          json.RawMessage    `json:"tools,omitempty"`
	ToolChoice     json.RawMessage    `json:"tool_choice,omitempty"`
	ResponseFormat json.RawMessage    `json:"response_format,omitempty"`
	Mode           string             `json:"mode"`
	Tau            *float64           `json:"tau,omitempty"`
	Metadata       routeMetadata      `json:"metadata"`
}

type routeMetadata struct {
	MaxCostUSD   json.Number `json:"max_cost_usd,omitempty"`
	MaxLatencyMS int64       `json:"max_latency_ms"`
}

type routeAnswer struct {
	Model         string             `json:"model"`
	FallbackChain []string           `json:"fallback_chain"`
	Probabilities map[string]float64 `json:"P"`
	Mode          string             `json:"mode"`
	Tau           *float64           `json:"tau"`
	Reason        string             `json:"reason"`
}

func (r *Router) route(ctx context.Context, request *routeRequest) (*routeAnswer, error) {
	answer := &routeAnswer{}
	if err := r.call(ctx, routeEndpoint, request, answer); err != nil {
		return nil, err
	}
	if answer.Model == "" || answer.Probabilities == nil {
		return nil, routeEndpoint.invalid
	}
	return answer, nil
}

// redacted che PII và bí mật trong hội thoại, vì router có thể chạy ở máy khác.
func (r *Router) redacted(ctx context.Context, request *Request) (messages []chat.WireMessage, options chat.Options, err error) {
	for _, message := range request.Messages {
		if message.Content, _, err = r.Rules.Redact(ctx, message.Content); err != nil {
			return nil, options, err
		}
		message.ToolCalls = slices.Clone(message.ToolCalls)
		for i := range message.ToolCalls {
			arguments := &message.ToolCalls[i].Arguments
			if *arguments, err = r.Rules.RedactArguments(ctx, *arguments); err != nil {
				return nil, options, err
			}
		}
		messages = append(messages, message.Wire())
	}
	options = request.Options
	for _, field := range []*json.RawMessage{&options.Tools, &options.ResponseFormat} {
		if len(*field) == 0 {
			continue
		}
		text, err := r.Rules.RedactJSON(ctx, string(*field))
		if err != nil {
			return nil, options, err
		}
		*field = json.RawMessage(text)
	}
	return messages, options, nil
}

// call gọi một đường dẫn của router. Mọi lỗi trả về đều là routerFailure và không chứa nội dung của request.
func (r *Router) call(ctx context.Context, to endpoint, body, answer any) error {
	var payload io.Reader = http.NoBody
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return failedRequest
		}
		payload = bytes.NewReader(data)
	}
	target := r.URL.JoinPath(to.path).String() //nolint:gosec // đường dẫn là hằng số trong file này
	request, err := http.NewRequestWithContext(ctx, to.method, target, payload)
	if err != nil {
		return failedRequest
	}
	if body != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	if deadline, ok := ctx.Deadline(); ok {
		request.Header.Set(deadlineHeader, strconv.FormatInt(deadline.UnixMilli(), 10))
	}
	response, err := r.client.Do(request)
	if err != nil {
		return connectionFailure(ctx)
	}
	defer func() { _ = response.Body.Close() }()
	data, err := io.ReadAll(io.LimitReader(response.Body, maxRouterAnswerBytes))
	if err != nil {
		return connectionFailure(ctx)
	}
	if response.StatusCode != http.StatusOK {
		return refusal(response.StatusCode, data)
	}
	if !json.Valid(data) {
		return failedJSON
	}
	if json.Unmarshal(data, answer) != nil {
		return to.invalid
	}
	return nil
}

func connectionFailure(ctx context.Context) error {
	if errors.Is(ctx.Err(), context.DeadlineExceeded) {
		return failedDeadline
	}
	return failedConnection
}

// refusal đọc mã lỗi mà router trả khi quá tải hoặc hết giờ.
func refusal(status int, body []byte) error {
	var answer struct {
		Detail struct {
			Code routerFailure `json:"code"`
		} `json:"detail"`
	}
	if status == http.StatusServiceUnavailable && json.Unmarshal(body, &answer) == nil {
		if code := answer.Detail.Code; code == failedOverloaded || code == failedDeadline {
			return code
		}
	}
	return routerFailure("HTTP " + strconv.Itoa(status))
}
