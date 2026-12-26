package chat

// WireMessage là một message ở dạng JSON kiểu OpenAI.
type WireMessage struct {
	Role       string         `json:"role"`
	Content    *string        `json:"content,omitempty"` // không gửi khi message chỉ có tool call
	ToolCalls  []WireToolCall `json:"tool_calls,omitempty"`
	ToolCallID string         `json:"tool_call_id,omitempty"`
}

// WireToolCall là một tool call ở dạng JSON kiểu OpenAI.
type WireToolCall struct {
	ID       string       `json:"id"`
	Type     string       `json:"type"`
	Function wireFunction `json:"function"`
}

type wireFunction struct {
	Name      string `json:"name"`
	Arguments string `json:"arguments"`
}

// Wire viết message theo kiểu OpenAI.
func (m *Message) Wire() WireMessage {
	wire := WireMessage{Role: m.Role, Content: &m.Content, ToolCallID: m.ToolCallID}
	for _, call := range m.ToolCalls {
		wire.ToolCalls = append(wire.ToolCalls, WireToolCall{
			ID: call.ID, Type: "function", Function: wireFunction{Name: call.Name, Arguments: call.Arguments},
		})
	}
	if len(wire.ToolCalls) > 0 && m.Content == "" {
		wire.Content = nil
	}
	return wire
}
