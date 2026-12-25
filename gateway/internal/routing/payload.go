package routing

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

var errUnsafePayload = errors.New("the request still holds sensitive data after masking")

// payload là nội dung được phép gửi cho hãng model.
type payload struct {
	messages []chat.Message
	options  chat.Options
}

// prepare che PII bằng mã của request, che tiếp những gì còn nhận diện được, rồi kiểm tra lại. Có lỗi ở bất kỳ bước nào
// thì không được gửi request ra ngoài. masked là số mục đã thay bằng mã.
func prepare(ctx context.Context, rules *safety.Rules, pii *safety.RequestPII, request *Request) (ready payload, masked int, err error) {
	messages := make([]chat.Message, len(request.Messages))
	for i, message := range request.Messages {
		safe, count, err := maskMessage(ctx, pii, message)
		if err != nil {
			return payload{}, masked, err
		}
		messages[i], masked = safe, masked+count
	}
	options, count, err := maskOptions(ctx, pii, request.Options)
	if err != nil {
		return payload{}, masked, err
	}
	masked += count

	for i := range messages {
		message := &messages[i]
		if message.Content, err = verified(ctx, rules, message.Content); err != nil {
			return payload{}, masked, err
		}
		for j := range message.ToolCalls {
			arguments := &message.ToolCalls[j].Arguments
			if *arguments, err = rules.RedactArguments(ctx, *arguments); err != nil {
				return payload{}, masked, err
			}
			if *arguments, err = verifiedJSON(ctx, rules, *arguments); err != nil {
				return payload{}, masked, err
			}
		}
	}
	if options, err = safeOptions(ctx, rules, options); err != nil {
		return payload{}, masked, err
	}
	return payload{messages: messages, options: options}, masked, nil
}

// verified che bằng nhãn cố định rồi quét lại lần nữa.
func verified(ctx context.Context, rules *safety.Rules, text string) (string, error) {
	redacted, found, err := rules.Redact(ctx, text)
	if err != nil || found == 0 {
		return text, err
	}
	if _, left, err := rules.Redact(ctx, redacted); err != nil {
		return "", err
	} else if left > 0 {
		return "", errUnsafePayload
	}
	return redacted, nil
}

// verifiedJSON giống verified, và từ chối nếu việc che làm hỏng JSON.
func verifiedJSON(ctx context.Context, rules *safety.Rules, text string) (string, error) {
	safe, err := verified(ctx, rules, text)
	if err == nil && safe != text && json.Valid([]byte(text)) && !json.Valid([]byte(safe)) {
		return "", errUnsafePayload
	}
	return safe, err
}

func safeOptions(ctx context.Context, rules *safety.Rules, options chat.Options) (chat.Options, error) {
	text := options.JSON()
	if text == "" {
		return options, nil
	}
	redacted, err := rules.RedactJSON(ctx, text)
	if err != nil {
		return chat.Options{}, err
	}
	if redacted, err = verifiedJSON(ctx, rules, redacted); err != nil || redacted == text {
		return options, err
	}
	var fields struct {
		Tools             json.RawMessage `json:"tools"`
		ToolChoice        json.RawMessage `json:"tool_choice"`
		ParallelToolCalls json.RawMessage `json:"parallel_tool_calls"`
		ResponseFormat    json.RawMessage `json:"response_format"`
	}
	if err := json.Unmarshal([]byte(redacted), &fields); err != nil {
		return chat.Options{}, fmt.Errorf("read masked options: %w", err)
	}
	return chat.Options(fields), nil
}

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
