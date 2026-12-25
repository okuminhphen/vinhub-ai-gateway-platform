package provider

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"strings"
)

// Kind là loại lỗi của một lượt gọi model, cùng tên với trace của FastAPI.
type Kind string

// Năm loại đầu có thể được policy cho phép chuyển sang model dự phòng.
const (
	Timeout     Kind = "timeout"
	RateLimited Kind = "rate_limited"
	ServerError Kind = "server_error"
	Connection  Kind = "connection"
	Auth        Kind = "auth"
	BadRequest  Kind = "bad_request"
	Content     Kind = "content" // hãng từ chối nội dung của request
	Unknown     Kind = "unknown"

	// Hãng trả lời nhưng không có nội dung dùng được.
	OutputTokenLimit Kind = "output_token_limit"
	EmptyCompletion  Kind = "empty_completion"
)

// Error là một lượt gọi không cho câu trả lời dùng được. Nó không giữ nội dung lỗi của hãng, vì nội dung đó có thể chứa
// key hoặc dữ liệu của request.
type Error struct {
	Kind   Kind
	Status int    // mã HTTP của hãng, 0 khi không có
	Usage  *Usage // nil khi không biết hãng đã tính bao nhiêu token
}

func (e *Error) Error() string {
	return fmt.Sprintf("model call failed: %s (status %d)", e.Kind, e.Status)
}

// EmptyAnswer là true khi hãng đã trả lời nhưng câu trả lời rỗng. Trường hợp này luôn được thử model tiếp theo.
func (e *Error) EmptyAnswer() bool { return e.Kind == OutputTokenLimit || e.Kind == EmptyCompletion }

// transportError phân loại lỗi trước khi nhận đủ câu trả lời. Người gọi hủy request thì trả nguyên context.Canceled.
func transportError(ctx context.Context, err error) error {
	if errors.Is(ctx.Err(), context.Canceled) {
		return ctx.Err()
	}
	var network net.Error
	if ctx.Err() != nil || errors.As(err, &network) && network.Timeout() {
		return &Error{Kind: Timeout}
	}
	return &Error{Kind: Connection}
}

// statusError phân loại câu trả lời có mã HTTP lỗi. refused là true khi nội dung lỗi nói hãng từ chối nội dung request.
func statusError(status int, refused bool) *Error {
	failure := &Error{Kind: Unknown, Status: status}
	switch {
	case status == http.StatusRequestTimeout || status == http.StatusGatewayTimeout:
		return &Error{Kind: Timeout}
	case refused:
		return &Error{Kind: Content, Status: http.StatusBadRequest}
	case status == http.StatusPaymentRequired || status == http.StatusTooManyRequests:
		// 402 là tài khoản hết số dư (DeepSeek), coi như hết hạn mức.
		failure.Kind = RateLimited
	case status >= 500 && status < 600:
		failure.Kind = ServerError
	case status == http.StatusUnauthorized || status == http.StatusForbidden:
		failure.Kind = Auth
	case status >= 400 && status < 500:
		failure.Kind = BadRequest
	}
	if failure.Kind == RateLimited || status == http.StatusServiceUnavailable {
		failure.Usage = &Usage{} // hãng từ chối trước khi sinh nội dung nên chắc chắn không tính tiền
	}
	return failure
}

// openAIRefused nhận ra lỗi do chính sách nội dung trong câu trả lời lỗi kiểu OpenAI.
func openAIRefused(body []byte) bool {
	var failure struct {
		Error struct {
			Code    any    `json:"code"`
			Message string `json:"message"`
		} `json:"error"`
	}
	_ = json.Unmarshal(body, &failure) // không đọc được thì phân loại theo mã HTTP
	message := failure.Error.Message
	return failure.Error.Code == "cyber_policy" ||
		strings.Contains(message, "Invalid prompt") && strings.Contains(message, "violating our usage policy") ||
		strings.Contains(strings.ToLower(message), "request was rejected as a result of the safety system")
}
