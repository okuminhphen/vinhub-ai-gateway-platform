package provider

import (
	"encoding/json"
	"errors"
	"regexp"
	"slices"
	"strings"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

type geminiRequest struct {
	Contents          []geminiContent   `json:"contents"`
	SystemInstruction *geminiContent    `json:"system_instruction,omitempty"`
	Tools             []geminiTools     `json:"tools,omitempty"`
	ToolConfig        *geminiToolConfig `json:"toolConfig,omitempty"`
	GenerationConfig  geminiGeneration  `json:"generationConfig"`
}

type geminiContent struct {
	Role  string       `json:"role,omitempty"` // user hoặc model
	Parts []geminiPart `json:"parts"`
}

type geminiPart struct {
	Text             *string         `json:"text,omitempty"`
	FunctionCall     *geminiCall     `json:"function_call,omitempty"`
	FunctionResponse *geminiResponse `json:"function_response,omitempty"`
	ThoughtSignature string          `json:"thoughtSignature,omitempty"`
}

type geminiCall struct {
	ID   string          `json:"id,omitempty"`
	Name string          `json:"name"`
	Args json.RawMessage `json:"args"`
}

type geminiResponse struct {
	ID       string          `json:"id,omitempty"`
	Name     string          `json:"name"`
	Response json.RawMessage `json:"response"`
}

type geminiTools struct {
	Declarations []geminiDeclaration `json:"function_declarations"`
}

type geminiToolConfig struct {
	Calling struct {
		Mode    string   `json:"mode"`
		Allowed []string `json:"allowed_function_names,omitempty"`
	} `json:"functionCallingConfig"`
}

type geminiGeneration struct {
	MaxOutputTokens    int64           `json:"max_output_tokens"`
	Temperature        *float64        `json:"temperature,omitempty"`
	ResponseMIMEType   string          `json:"response_mime_type,omitempty"`
	ResponseJSONSchema json.RawMessage `json:"response_json_schema,omitempty"`
	Thinking           *geminiThinking `json:"thinkingConfig,omitempty"`
}

type geminiThinking struct {
	Level           string `json:"thinkingLevel"`
	IncludeThoughts bool   `json:"includeThoughts"`
}

func geminiBody(request *Request) (*geminiRequest, error) {
	body := &geminiRequest{GenerationConfig: geminiGeneration{
		MaxOutputTokens: request.MaxOutputTokens, Temperature: request.Temperature, Thinking: geminiEffort(request.Model),
	}}
	instruction, err := body.GenerationConfig.format(request)
	if err != nil {
		return nil, err
	}
	if request.Options.UsesTools() {
		declarations, err := geminiDeclarations(request.Options.Tools)
		if err != nil {
			return nil, err
		}
		body.Tools = []geminiTools{{Declarations: declarations}}
		if body.ToolConfig, err = geminiToolChoice(request.Options.ToolChoice); err != nil {
			return nil, err
		}
	}

	messages := request.Messages
	if usesTools(request) {
		messages = shortIDs(messages, true)
	}
	if instruction != "" {
		messages = slices.Concat([]chat.Message{{Role: "system", Content: instruction}}, messages)
	}
	return body, body.converse(messages, !olderGemini.MatchString(request.Model))
}

// format đặt định dạng câu trả lời và trả câu hướng dẫn cần thêm vào hội thoại.
func (g *geminiGeneration) format(request *Request) (instruction string, err error) {
	format, instruction, err := responseFormat(request)
	if err != nil || format == nil {
		return "", err
	}
	var asked struct {
		Type       string `json:"type"`
		JSONSchema struct {
			Schema json.RawMessage `json:"schema"`
		} `json:"json_schema"`
	}
	if err := json.Unmarshal(format, &asked); err != nil {
		return "", err
	}
	schema := asked.JSONSchema.Schema
	if asked.Type == "json_schema" && (len(schema) == 0 || string(schema) == "{}" || string(schema) == "null") {
		return instruction, nil
	}
	g.ResponseMIMEType = "application/json"
	g.ResponseJSONSchema = schema
	return instruction, nil
}

func geminiToolChoice(choice json.RawMessage) (*geminiToolConfig, error) {
	if len(choice) == 0 {
		return nil, nil
	}
	config := &geminiToolConfig{}
	switch string(choice) {
	case `"none"`:
		config.Calling.Mode = "NONE"
	case `"auto"`:
		config.Calling.Mode = "AUTO"
	case `"required"`:
		config.Calling.Mode = "ANY"
	default:
		var named namedTool
		if err := json.Unmarshal(choice, &named); err != nil {
			return nil, err
		}
		config.Calling.Mode = "ANY"
		config.Calling.Allowed = []string{named.Function.Name}
	}
	return config, nil
}

// Gemini trước 3 trả 400 khi tool call có trường id và không cần chữ ký suy luận.
var olderGemini = regexp.MustCompile(`^gemini-[12](?:\.\d+)?(?:-|$)`)

// geminiEffort đặt mức suy nghĩ thấp nhất mà model nhận. Gemini 3 và 4 mặc định suy nghĩ lâu hơn thời gian chờ mỗi lượt.
func geminiEffort(model string) *geminiThinking {
	if !strings.HasPrefix(model, "gemini-3") && !strings.HasPrefix(model, "gemini-4") {
		return nil
	}
	if strings.Contains(model, "flash") {
		return &geminiThinking{Level: "minimal", IncludeThoughts: true}
	}
	return &geminiThinking{Level: "low", IncludeThoughts: true}
}

// Chữ ký thay thế do Google quy định cho tool call sinh từ model khác, base64 của "skip_thought_signature_validator".
const missingSignature = "c2tpcF90aG91Z2h0X3NpZ25hdHVyZV92YWxpZGF0b3I="

var errOrphanToolResult = errors.New("a tool result does not follow its tool call")

// converse đổi hội thoại sang dạng của Gemini: lời nhắc hệ thống tách riêng, các lượt liền nhau cùng vai trò gộp làm một.
// signed là true khi model đòi ID và chữ ký suy luận ở tool call.
func (r *geminiRequest) converse(messages []chat.Message, signed bool) error {
	var system []geminiPart
	var called map[string]string // tên tool theo ID của lượt gọi gần nhất
	previous := ""
	for i := range messages {
		message := &messages[i]
		text := geminiPart{Text: &message.Content}
		var parts []geminiPart
		role := "user"
		switch message.Role {
		case "system":
			system = append(system, text)
			continue
		case "assistant":
			role = "model"
			if message.Content != "" || len(message.ToolCalls) == 0 {
				parts = append(parts, text)
			}
			if len(message.ToolCalls) > 0 {
				calls, err := geminiCalls(message.ToolCalls, signed)
				if err != nil {
					return err
				}
				parts = append(parts, calls...)
				called = map[string]string{}
				for _, call := range message.ToolCalls {
					called[call.ID] = call.Name
				}
			}
		case "tool":
			name, ok := called[message.ToolCallID]
			if !ok {
				return errOrphanToolResult
			}
			result := &geminiResponse{Name: name, Response: toolResult(message.Content)}
			if signed {
				result.ID, _, _ = strings.Cut(message.ToolCallID, signatureMark)
			}
			parts = append(parts, geminiPart{FunctionResponse: result})
		default:
			parts = append(parts, text)
		}
		if previous == message.Role {
			last := &r.Contents[len(r.Contents)-1]
			last.Parts = append(last.Parts, parts...)
			continue
		}
		previous = message.Role
		r.Contents = append(r.Contents, geminiContent{Role: role, Parts: parts})
	}
	if len(system) > 0 {
		r.SystemInstruction = &geminiContent{Parts: system}
	}
	return nil
}

func geminiCalls(calls []chat.ToolCall, signed bool) ([]geminiPart, error) {
	parts := make([]geminiPart, len(calls))
	for i, call := range calls {
		arguments := json.RawMessage(call.Arguments)
		if len(arguments) == 0 {
			arguments = json.RawMessage("{}")
		}
		if !json.Valid(arguments) {
			return nil, errMalformedArguments
		}
		id, signature, _ := strings.Cut(call.ID, signatureMark)
		// Gemini chỉ ký tool call đầu tiên của một lượt.
		if signature == "" && signed && i == 0 {
			signature = missingSignature
		}
		if !signed {
			id = ""
		}
		parts[i] = geminiPart{
			FunctionCall: &geminiCall{ID: id, Name: call.Name, Args: arguments}, ThoughtSignature: signature,
		}
	}
	return parts, nil
}

var errMalformedArguments = errors.New("tool call arguments are not JSON")

// toolResult trả kết quả tool dưới dạng object như Gemini đòi. Gemini hiểu {"$ref": "…"} là trỏ tới một phần khác của
// request, nên kết quả có $ref được gửi như văn bản thường.
func toolResult(content string) json.RawMessage {
	text := strings.TrimSpace(content)
	if strings.HasPrefix(text, "{") && json.Valid([]byte(text)) {
		if value, err := pyjson.Read(text); err == nil && !hasReference(value) {
			return json.RawMessage(text)
		}
	}
	return json.RawMessage(`{"content": ` + pyjson.Quote(content) + `}`)
}

func hasReference(value any) bool {
	switch value := value.(type) {
	case []any:
		return slices.ContainsFunc(value, hasReference)
	case *pyjson.Object:
		for key, item := range value.All() {
			if text, _ := item.(string); key == "$ref" && text != "" || hasReference(item) {
				return true
			}
		}
	}
	return false
}

// geminiAnswer đọc câu trả lời của Gemini.
func geminiAnswer(body []byte, request *Request) (*Completion, error) {
	var answer struct {
		Candidates []struct {
			FinishReason string `json:"finishReason"`
			Content      struct {
				Parts []geminiReplied `json:"parts"`
			} `json:"content"`
		} `json:"candidates"`
		PromptFeedback *struct {
			BlockReason string `json:"blockReason"`
		} `json:"promptFeedback"`
		Usage *geminiUsage `json:"usageMetadata"`
	}
	if err := json.Unmarshal(body, &answer); err != nil {
		return nil, err
	}
	if answer.Candidates == nil && answer.PromptFeedback == nil && answer.Usage == nil {
		return nil, errMalformedAnswer
	}
	completion := &Completion{FinishReason: "stop", Usage: answer.Usage.read()}
	blocked := answer.PromptFeedback != nil && answer.PromptFeedback.BlockReason != ""
	if blocked || len(answer.Candidates) == 0 {
		return completion, nil
	}
	candidate := answer.Candidates[0]
	if completion.FinishReason, blocked = geminiFinish(candidate.FinishReason); blocked {
		return completion, nil // hãng đã chặn thì phần chữ còn lại không được dùng
	}
	for _, part := range candidate.Content.Parts {
		if !part.Thought {
			completion.Content += part.Text
		}
		if part.FunctionCall == nil || !request.Options.UsesTools() {
			continue
		}
		call, err := part.call()
		if err != nil {
			return nil, err
		}
		completion.ToolCalls = append(completion.ToolCalls, call)
	}
	if len(request.Options.ResponseFormat) > 0 && len(completion.ToolCalls) == 0 {
		completion.Content = stripFence(completion.Content)
	}
	return completion, nil
}

type geminiReplied struct {
	Text             string      `json:"text"`
	Thought          bool        `json:"thought"`
	FunctionCall     *geminiCall `json:"functionCall"`
	ThoughtSignature string      `json:"thoughtSignature"`
}

// call giữ chữ ký suy luận trong ID, vì hợp đồng của OpenAI không có chỗ nào khác để ứng dụng gửi lại chữ ký.
func (p *geminiReplied) call() (chat.ToolCall, error) {
	call := chat.ToolCall{ID: p.FunctionCall.ID, Name: p.FunctionCall.Name, Arguments: "{}"}
	if call.ID == "" {
		call.ID = newToolCallID()
	}
	if p.ThoughtSignature != "" {
		call.ID += signatureMark + p.ThoughtSignature
	}
	if len(p.FunctionCall.Args) == 0 { // tool không có tham số
		return call, nil
	}
	arguments, err := pyjson.Format(string(p.FunctionCall.Args))
	if err != nil {
		return call, err
	}
	call.Arguments = arguments
	return call, nil
}

type geminiUsage struct {
	Prompt     int64 `json:"promptTokenCount"`
	Candidates int64 `json:"candidatesTokenCount"`
	Thoughts   int64 `json:"thoughtsTokenCount"`
	ToolUse    int64 `json:"toolUsePromptTokenCount"`
	Total      int64 `json:"totalTokenCount"`
}

func (u *geminiUsage) read() *Usage {
	if u == nil {
		return nil
	}
	usage := &Usage{PromptTokens: u.Prompt + u.ToolUse, CompletionTokens: u.Candidates}
	if usage.PromptTokens+usage.CompletionTokens != u.Total { // tổng cho biết token suy nghĩ đã nằm trong candidates chưa
		usage.CompletionTokens += u.Thoughts
	}
	return usage
}

// geminiFinish đổi lý do dừng sang tên của OpenAI. blocked là true khi hãng chặn câu trả lời.
func geminiFinish(reason string) (finish string, blocked bool) {
	switch reason {
	case "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT":
		return "content_filter", true
	case "MAX_TOKENS", "CONTINUATION":
		return "length", false
	case "LANGUAGE", "OTHER", "NO_IMAGE", "IMAGE_RECITATION", "IMAGE_OTHER", "ESCALATION":
		return "content_filter", false
	}
	return "stop", false
}

// geminiRefused nhận ra lỗi do chính sách nội dung.
func geminiRefused(body []byte) bool {
	text := string(body)
	return strings.Contains(text, "The response was blocked.") ||
		strings.Contains(text, "Output blocked by content filtering policy")
}
