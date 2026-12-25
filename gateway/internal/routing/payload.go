package routing

import (
	"context"
	"encoding/json"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// maskMessage thay PII trong nội dung và đối số tool call bằng mã của request, trả kèm số mục đã thay.
func maskMessage(ctx context.Context, pii *safety.RequestPII, message chat.Message) (chat.Message, int, error) {
	content, total, err := pii.Mask(ctx, message.Content)
	if err != nil {
		return chat.Message{}, 0, err
	}
	message.Content = content
	calls := make([]chat.ToolCall, len(message.ToolCalls))
	for i, call := range message.ToolCalls {
		arguments, count, err := pii.MaskArguments(ctx, call.Arguments)
		if err != nil {
			return chat.Message{}, 0, err
		}
		call.Arguments = arguments
		calls[i] = call
		total += count
	}
	message.ToolCalls = calls
	return message, total, nil
}

// maskOptions thay PII trong mô tả tool và schema.
func maskOptions(ctx context.Context, pii *safety.RequestPII, options chat.Options) (chat.Options, int, error) {
	total := 0
	for _, field := range []*json.RawMessage{&options.Tools, &options.ResponseFormat} {
		if len(*field) == 0 {
			continue
		}
		masked, count, err := pii.MaskJSON(ctx, string(*field))
		if err != nil {
			return chat.Options{}, 0, err
		}
		*field = json.RawMessage(masked)
		total += count
	}
	return options, total, nil
}
