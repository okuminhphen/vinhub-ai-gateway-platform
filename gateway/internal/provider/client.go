// Package provider gọi thẳng API của từng hãng model.
package provider

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
)

// Vendor là hãng cung cấp model, cùng tên với gói cấu hình của FastAPI.
type Vendor string

// Các hãng mà Gateway Go gọi được.
const (
	OpenAI    Vendor = "openai"
	Anthropic Vendor = "anthropic"
	DeepSeek  Vendor = "deepseek"
	Alibaba   Vendor = "alibaba"
	Gemini    Vendor = "gemini"
)

// Endpoints là địa chỉ chính thức của từng hãng.
func Endpoints() map[Vendor]string {
	return map[Vendor]string{
		OpenAI:    "https://api.openai.com/v1",
		Anthropic: "https://api.anthropic.com/v1",
		DeepSeek:  "https://api.deepseek.com/v1",
		Alibaba:   "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
		Gemini:    "https://generativelanguage.googleapis.com/v1beta",
	}
}

// TestEndpoints trỏ mọi hãng về một máy chủ giả, mỗi hãng một đường dẫn mang tên hãng.
func TestEndpoints(server *url.URL) map[Vendor]string {
	endpoints := Endpoints()
	for vendor := range endpoints {
		endpoints[vendor] = server.JoinPath(url.PathEscape(string(vendor))).String()
	}
	return endpoints
}

// Request là một lượt gọi model. Nội dung phải được che PII trước khi tới đây.
type Request struct {
	Vendor          Vendor
	Model           string
	Key             string
	Messages        []chat.Message
	Options         chat.Options
	Temperature     *float64
	MaxOutputTokens int64
}

// Completion là câu trả lời dùng được của model.
type Completion struct {
	Content      string
	FinishReason string // stop, length, content_filter hoặc tool_calls
	ToolCalls    []chat.ToolCall
	Usage        *Usage // nil khi hãng không báo
}

// Usage là số token hãng tính tiền.
type Usage struct {
	PromptTokens     int64
	CompletionTokens int64
}

// Câu trả lời dài nhất của model chỉ vài trăm KB. Mức này để một câu trả lời hỏng không chiếm hết bộ nhớ.
const maxAnswerBytes = 16 << 20

var errMalformedAnswer = errors.New("the answer does not follow the vendor's format")

// Client gọi model. Một Client dùng chung cho mọi request.
type Client struct {
	http      *http.Client
	endpoints map[Vendor]string
	// Mức suy luận cho model suy luận của OpenAI. Rỗng thì theo mặc định của từng dòng model.
	reasoningEffort string
}

// NewClient tạo Client gọi tới endpoints.
func NewClient(endpoints map[Vendor]string, reasoningEffort string) *Client {
	return &Client{
		http: &http.Client{
			Transport: &http.Transport{
				Proxy:               http.ProxyFromEnvironment,
				DialContext:         (&net.Dialer{Timeout: 5 * time.Second, KeepAlive: 30 * time.Second}).DialContext,
				TLSHandshakeTimeout: 5 * time.Second,
				ForceAttemptHTTP2:   true,
				MaxIdleConns:        512,
				MaxIdleConnsPerHost: 128,
				IdleConnTimeout:     60 * time.Second,
			},
			// API của các hãng không chuyển hướng. Đi theo có thể gửi key và nội dung tới nơi khác.
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		endpoints: endpoints, reasoningEffort: reasoningEffort,
	}
}

// Complete gửi một lượt gọi và chờ câu trả lời tới hạn của ctx. Lỗi trả về là *Error, hoặc context.Canceled khi người
// gọi hủy request.
func (c *Client) Complete(ctx context.Context, request *Request) (*Completion, error) {
	endpoint, ok := c.endpoints[request.Vendor]
	if !ok {
		return nil, &Error{Kind: Unknown}
	}
	if request.Vendor == Gemini {
		return c.completeGemini(ctx, endpoint, request)
	}
	body, err := openAIBody(request, c.reasoningEffort)
	if err != nil {
		return nil, &Error{Kind: Unknown}
	}
	header := http.Header{"Authorization": {"Bearer " + request.Key}}
	answer, err := c.post(ctx, endpoint+"/chat/completions", header, body, openAIRefused)
	if err != nil {
		return nil, err
	}
	return finish(openAIAnswer(answer, request))
}

func (c *Client) completeGemini(ctx context.Context, endpoint string, request *Request) (*Completion, error) {
	body, err := geminiBody(request)
	if err != nil {
		return nil, &Error{Kind: Unknown}
	}
	target := endpoint + "/models/" + url.PathEscape(request.Model) + ":generateContent"
	answer, err := c.post(ctx, target, http.Header{"X-Goog-Api-Key": {request.Key}}, body, geminiRefused)
	if err != nil {
		return nil, err
	}
	return finish(geminiAnswer(answer, request))
}

// post gửi JSON và trả nội dung câu trả lời 2xx.
func (c *Client) post(
	ctx context.Context, target string, header http.Header, body any, refused func(body []byte) bool,
) ([]byte, error) {
	data, err := json.Marshal(body)
	if err != nil {
		return nil, &Error{Kind: Unknown}
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, target, bytes.NewReader(data))
	if err != nil {
		return nil, &Error{Kind: Unknown}
	}
	request.Header = header
	request.Header.Set("Content-Type", "application/json")
	response, err := c.http.Do(request)
	if err != nil {
		return nil, transportError(ctx, err)
	}
	defer func() { _ = response.Body.Close() }()
	answer, err := io.ReadAll(io.LimitReader(response.Body, maxAnswerBytes))
	if err != nil {
		return nil, transportError(ctx, err)
	}
	if response.StatusCode < 200 || response.StatusCode > 299 {
		return nil, statusError(response.StatusCode, refused(answer))
	}
	return answer, nil
}

// finish áp các luật chung cho câu trả lời đã đọc, bất kể hãng nào.
func finish(answer *Completion, err error) (*Completion, error) {
	if err != nil {
		return nil, &Error{Kind: Unknown}
	}
	if len(answer.ToolCalls) > 0 {
		for i := range answer.ToolCalls {
			call := &answer.ToolCalls[i]
			if !chat.ValidToolName(call.Name) || !chat.ValidToolCallID(call.ID) {
				return nil, &Error{Kind: Unknown}
			}
			// Hết token giữa chừng để lại đối số dở dang, không được đưa cho ứng dụng chạy.
			if answer.FinishReason == "length" && !json.Valid([]byte(call.Arguments)) {
				return nil, &Error{Kind: OutputTokenLimit, Usage: answer.Usage}
			}
		}
		answer.FinishReason = "tool_calls"
		return answer, nil
	}
	if strings.TrimSpace(answer.Content) == "" {
		if answer.FinishReason == "length" {
			return nil, &Error{Kind: OutputTokenLimit, Usage: answer.Usage}
		}
		return nil, &Error{Kind: EmptyCompletion, Usage: answer.Usage}
	}
	switch answer.FinishReason {
	case "stop", "length", "content_filter":
		return answer, nil
	}
	return nil, &Error{Kind: Unknown}
}

// newToolCallID đặt mã cho tool call mà hãng không gửi mã. Mã dài bằng mã của LiteLLM, vì lượt sau ứng dụng gửi lại nó và
// độ dài được tính vào ước lượng đầu vào.
func newToolCallID() string {
	id := make([]byte, 14)
	_, _ = rand.Read(id) // crypto/rand không trả lỗi từ Go 1.24
	return "call_" + hex.EncodeToString(id)
}
