// Package chat giữ hội thoại và tham số của một request sau khi đã kiểm tra schema.
package chat

import (
	"encoding/json"
	"regexp"
	"strings"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

const maxToolCallIDLength = 32_768

var (
	toolName   = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
	toolCallID = regexp.MustCompile(`^[A-Za-z0-9_.:+/=-]+$`)
)

// Message là một lượt trong hội thoại.
type Message struct {
	Role       string // system, user, assistant hoặc tool
	Content    string
	ToolCalls  []ToolCall
	ToolCallID string // chỉ có ở role tool
}

// ToolCall là một lần model gọi tool. Arguments là chuỗi model viết ra nên có thể không phải JSON.
type ToolCall struct {
	ID        string
	Name      string
	Arguments string
}

// Options là tham số tool và định dạng câu trả lời. Mỗi trường là JSON đã kiểm tra, viết theo cách của Python để đếm byte
// giống nhau. Rỗng nghĩa là người gọi không dùng.
type Options struct {
	Tools             json.RawMessage
	ToolChoice        json.RawMessage
	ParallelToolCalls json.RawMessage
	ResponseFormat    json.RawMessage
}

// UsesTools cho biết request có khai báo tool.
func (o Options) UsesTools() bool { return len(o.Tools) > 0 }

// JSON gộp các tham số thành một object. Không có tham số nào thì trả chuỗi rỗng.
func (o Options) JSON() string {
	var out strings.Builder
	for _, field := range []struct {
		name  string
		value json.RawMessage
	}{
		{"tools", o.Tools}, {"tool_choice", o.ToolChoice},
		{"parallel_tool_calls", o.ParallelToolCalls}, {"response_format", o.ResponseFormat},
	} {
		if len(field.value) == 0 {
			continue
		}
		if out.Len() > 0 {
			out.WriteString(", ")
		}
		out.WriteString(`"` + field.name + `": `)
		out.Write(field.value)
	}
	if out.Len() == 0 {
		return ""
	}
	return "{" + out.String() + "}"
}

// ValidToolName theo luật mà các hãng cùng chấp nhận.
func ValidToolName(name string) bool { return toolName.MatchString(name) }

// ValidToolCallID nhận cả ID dài vì Gemini gắn chữ ký suy luận vào ID.
func ValidToolCallID(id string) bool {
	return len(id) <= maxToolCallIDLength && toolCallID.MatchString(id)
}

const (
	envelopeTokens    = 64  // phần đóng gói của một request chưa có message nào
	messageTokens     = 32  // phần đóng gói của mỗi message
	instructionTokens = 384 // câu hướng dẫn Gateway tự thêm khi hãng không có tham số tương ứng
)

// InputTokenBound là số token đầu vào không thể vượt qua: mỗi token dài ít nhất một byte UTF-8.
func InputTokenBound(messages []Message, options Options) int64 {
	total := envelopeTokens
	for i := range messages {
		total += messageTokens + messages[i].Bytes()
	}
	if body := options.JSON(); body != "" {
		total += instructionTokens + len(body)
	}
	return int64(total)
}

// Bytes là độ dài UTF-8 của phần nội dung mà model đọc.
func (m *Message) Bytes() int {
	size := len(m.Content) + len(m.ToolCallID)
	if len(m.ToolCalls) == 0 {
		return size
	}
	size += len("[]") + len(", ")*(len(m.ToolCalls)-1)
	for _, call := range m.ToolCalls {
		size += len(`{"id": , "type": "function", "function": {"name": , "arguments": }}`) +
			len(pyjson.Quote(call.ID)) + len(pyjson.Quote(call.Name)) + len(pyjson.Quote(call.Arguments))
	}
	return size
}
