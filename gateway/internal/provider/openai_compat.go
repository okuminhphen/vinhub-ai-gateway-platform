package provider

import (
	"encoding/json"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

// Bốn hãng nhận request kiểu OpenAI nhưng khác nhau ở vài tham số. testdata/golden/providers, sinh từ chính Gateway
// Python, giữ các khác biệt này.

type openAIRequest struct {
	Model               string          `json:"model"`
	Messages            []openAIMessage `json:"messages"`
	MaxTokens           int64           `json:"max_tokens,omitempty"`
	MaxCompletionTokens int64           `json:"max_completion_tokens,omitempty"`
	ReasoningEffort     string          `json:"reasoning_effort,omitempty"`
	Thinking            *thinking       `json:"thinking,omitempty"`
	Temperature         *float64        `json:"temperature,omitempty"`
	Tools               json.RawMessage `json:"tools,omitempty"`
	ToolChoice          json.RawMessage `json:"tool_choice,omitempty"`
	ParallelToolCalls   json.RawMessage `json:"parallel_tool_calls,omitempty"`
	ResponseFormat      json.RawMessage `json:"response_format,omitempty"`
}

type thinking struct {
	Type string `json:"type"`
}

type openAIMessage struct {
	Role       string           `json:"role"`
	Content    *string          `json:"content,omitempty"` // không gửi khi message chỉ có tool call
	ToolCalls  []openAIToolCall `json:"tool_calls,omitempty"`
	ToolCallID string           `json:"tool_call_id,omitempty"`
}

type openAIToolCall struct {
	ID       string         `json:"id"`
	Type     string         `json:"type"`
	Function openAIFunction `json:"function"`
}

type openAIFunction struct {
	Name      string `json:"name"`
	Arguments string `json:"arguments"`
}

func openAIBody(request *Request, reasoningEffort string) (*openAIRequest, error) {
	choice, toolInstruction, err := toolChoice(request)
	if err != nil {
		return nil, err
	}
	format, formatInstruction, err := responseFormat(request)
	if err != nil {
		return nil, err
	}
	body := &openAIRequest{
		Model: request.Model, Tools: request.Options.Tools, ToolChoice: choice,
		ParallelToolCalls: request.Options.ParallelToolCalls, ResponseFormat: format,
	}
	withTools := usesTools(request)
	messages := request.Messages
	if withTools {
		messages = shortIDs(messages, false)
	}
	if instruction := strings.TrimSpace(toolInstruction + " " + formatInstruction); instruction != "" {
		messages = slices.Concat([]chat.Message{{Role: "system", Content: instruction}}, messages)
	}
	for i := range messages {
		body.Messages = append(body.Messages, wireMessage(&messages[i]))
	}
	if request.Temperature != nil && !rejectsTemperature(request.Vendor, request.Model) {
		body.Temperature = request.Temperature
	}

	if request.Vendor == OpenAI {
		body.MaxCompletionTokens = request.MaxOutputTokens
		body.ReasoningEffort = openAIEffort(request.Model, reasoningEffort, withTools)
		return body, nil
	}
	body.MaxTokens = request.MaxOutputTokens
	switch {
	case request.Vendor == Anthropic:
		body.Thinking = claudeThinking(request.Model)
	case request.Vendor == DeepSeek && withTools:
		// Khi suy nghĩ, DeepSeek đòi gửi lại phần suy nghĩ ở mọi lượt sau và không cho ép gọi tool.
		body.Thinking = &thinking{Type: "disabled"}
	}
	return body, nil
}

func wireMessage(message *chat.Message) openAIMessage {
	wire := openAIMessage{Role: message.Role, Content: &message.Content, ToolCallID: message.ToolCallID}
	for _, call := range message.ToolCalls {
		wire.ToolCalls = append(wire.ToolCalls, openAIToolCall{
			ID: call.ID, Type: "function", Function: openAIFunction{Name: call.Name, Arguments: call.Arguments},
		})
	}
	if len(wire.ToolCalls) > 0 && message.Content == "" {
		wire.Content = nil
	}
	return wire
}

func usesTools(request *Request) bool {
	return request.Options.UsesTools() ||
		slices.ContainsFunc(request.Messages, func(message chat.Message) bool { return len(message.ToolCalls) > 0 })
}

// signatureMark ngăn cách ID của tool call với chữ ký suy luận mà Gemini đòi nhận lại ở lượt sau.
const signatureMark = "__thought__"

// shortIDs đặt lại ID tool call trong từng request. Một hội thoại có thể qua nhiều hãng: ID của Gemini mang chữ ký dài mà
// hãng khác từ chối, và ID do client gửi lên không cần rời Gateway. Chỉ Gemini cần lại chữ ký của chính nó.
func shortIDs(messages []chat.Message, keepSignature bool) []chat.Message {
	count := 0
	var current map[string]string
	renamed := slices.Clone(messages)
	for i := range renamed {
		message := &renamed[i]
		if len(message.ToolCalls) == 0 {
			if id, ok := current[message.ToolCallID]; ok {
				message.ToolCallID = id
			}
			continue
		}
		current = map[string]string{}
		message.ToolCalls = slices.Clone(message.ToolCalls)
		for j := range message.ToolCalls {
			call := &message.ToolCalls[j]
			count++
			id := "call_" + strconv.Itoa(count)
			if _, signature, _ := strings.Cut(call.ID, signatureMark); keepSignature && signature != "" {
				id += signatureMark + signature
			}
			current[call.ID] = id
			call.ID = id
		}
	}
	return renamed
}

type namedTool struct {
	Type     string `json:"type"`
	Function struct {
		Name string `json:"name"`
	} `json:"function"`
}

// toolChoice trả tool_choice mà hãng chấp nhận, kèm câu hướng dẫn thay cho kiểu ép gọi mà hãng từ chối.
func toolChoice(request *Request) (choice json.RawMessage, instruction string, err error) {
	choice = request.Options.ToolChoice
	if len(choice) == 0 {
		return nil, "", nil
	}
	required := string(choice) == `"required"`
	forced := ""
	switch {
	case choice[0] == '{':
		var named namedTool
		if err := json.Unmarshal(choice, &named); err != nil {
			return nil, "", err
		}
		forced = named.Function.Name
	case required:
		var tools []namedTool
		if err := json.Unmarshal(request.Options.Tools, &tools); err != nil {
			return nil, "", err
		}
		if len(tools) == 1 {
			forced = tools[0].Function.Name
		}
	default:
		return choice, "", nil
	}

	const anyTool = "You must call at least one tool now."
	auto := json.RawMessage(`"auto"`)
	switch {
	// Claude Opus và Sonnet 5.5 trả 400 khi bị ép gọi tool.
	case request.Vendor == Anthropic && !strings.Contains(request.Model, "haiku"):
		if forced != "" {
			return auto, "You must call the tool " + forced + " now.", nil
		}
		return auto, anyTool, nil
	// Qwen không có "required".
	case request.Vendor == Alibaba && required && forced != "":
		return json.RawMessage(`{"type": "function", "function": {"name": ` + pyjson.Quote(forced) + `}}`), "", nil
	case request.Vendor == Alibaba && required:
		return auto, anyTool, nil
	}
	return choice, "", nil
}

const jsonOnly = "Your final answer must be one JSON object only, without Markdown"

// responseFormat trả response_format mà hãng chấp nhận, kèm câu hướng dẫn khi hãng không nhận schema hoặc json_object.
func responseFormat(request *Request) (format json.RawMessage, instruction string, err error) {
	format = request.Options.ResponseFormat
	if len(format) == 0 {
		return nil, "", nil
	}
	var asked struct {
		Type       string `json:"type"`
		JSONSchema struct {
			Schema json.RawMessage `json:"schema"`
			Strict bool            `json:"strict"`
		} `json:"json_schema"`
	}
	if err := json.Unmarshal(format, &asked); err != nil {
		return nil, "", err
	}
	if asked.Type == "json_schema" {
		if request.Vendor == OpenAI || request.Vendor == Gemini || request.Vendor == Anthropic && asked.JSONSchema.Strict {
			return format, "", nil
		}
		schema := string(asked.JSONSchema.Schema)
		if schema == "" {
			schema = "{}"
		}
		instruction = jsonOnly + ", that follows this JSON schema: " + schema
	} else {
		// OpenAI, DeepSeek và Qwen đòi có chữ "json" trong hội thoại khi bật json_object.
		mentioned := slices.ContainsFunc(request.Messages, func(message chat.Message) bool {
			return strings.Contains(strings.ToLower(message.Content), "json")
		})
		if mentioned && request.Vendor != Anthropic {
			return format, "", nil
		}
		instruction = jsonOnly + "."
	}
	if request.Vendor == Anthropic {
		return nil, instruction, nil
	}
	return json.RawMessage(`{"type": "json_object"}`), instruction, nil
}

const lunaModel = "gpt-6-luna"

var (
	gpt5Minor      = regexp.MustCompile(`^gpt-5\.\d`)    // từ chối mức "minimal"
	gpt5AcceptNone = regexp.MustCompile(`^gpt-5\.[1-9]`) // nhận mức "none"
	gpt5NoneTools  = regexp.MustCompile(`^gpt-5\.[4-9]`) // chỉ nhận tool khi tắt suy luận
	olderClaude    = regexp.MustCompile(`^claude-(?:[a-z]+-)?(?:3|4-[0-6](?:\D|$))`)
)

func openAIReasons(model string) bool {
	return model == lunaModel || strings.HasPrefix(model, "gpt-5") || strings.HasPrefix(model, "o")
}

// defaultEffort là mức suy luận thấp nhất mà dòng model chấp nhận, để câu trả lời kịp thời gian chờ.
func defaultEffort(model string) string {
	if gpt5Minor.MatchString(model) {
		return "low"
	}
	return "minimal"
}

func openAIEffort(model, configured string, withTools bool) string {
	switch {
	case !openAIReasons(model):
		return ""
	case model == lunaModel:
		return "none"
	case withTools && gpt5NoneTools.MatchString(model):
		return "none"
	case configured == "" || configured == "none" && !gpt5AcceptNone.MatchString(model):
		return defaultEffort(model)
	}
	return configured
}

// claudeThinking là cách giảm suy nghĩ mà từng model Claude chấp nhận. Gửi sai kiểu thì API trả 400. Không giảm thì token
// suy nghĩ chiếm hết max_tokens và câu trả lời rỗng.
func claudeThinking(model string) *thinking {
	switch {
	case strings.HasPrefix(model, "claude-sonnet-5-5"):
		return &thinking{Type: "between_tools"}
	case strings.HasPrefix(model, "claude-opus-5-5"):
		return nil // không cho tắt
	}
	return &thinking{Type: "disabled"}
}

// rejectsTemperature: GPT 5, 6 chỉ nhận temperature bằng 1, Claude từ 4.7 trả 400 với temperature dưới 1.
func rejectsTemperature(vendor Vendor, model string) bool {
	switch vendor {
	case OpenAI:
		return openAIReasons(model) || strings.HasPrefix(model, "gpt-6")
	case Anthropic:
		return !olderClaude.MatchString(model)
	default:
		return false
	}
}

// openAIAnswer đọc câu trả lời kiểu OpenAI.
func openAIAnswer(body []byte, request *Request) (*Completion, error) {
	var answer struct {
		Error   json.RawMessage `json:"error"`
		Choices *[]struct {
			FinishReason *string        `json:"finish_reason"`
			Message      *openAIReplied `json:"message"`
		} `json:"choices"`
		Usage *struct {
			PromptTokens     *int64 `json:"prompt_tokens"`
			CompletionTokens *int64 `json:"completion_tokens"`
		} `json:"usage"`
	}
	if err := json.Unmarshal(body, &answer); err != nil {
		return nil, err
	}
	if answer.Choices == nil || reportsError(answer.Error) {
		return nil, errMalformedAnswer
	}
	completion := &Completion{FinishReason: "stop"}
	if usage := answer.Usage; usage != nil && usage.PromptTokens != nil && usage.CompletionTokens != nil {
		completion.Usage = &Usage{PromptTokens: *usage.PromptTokens, CompletionTokens: *usage.CompletionTokens}
	}
	if len(*answer.Choices) == 0 {
		return completion, nil
	}
	choice := (*answer.Choices)[0]
	if choice.Message == nil {
		return nil, errMalformedAnswer
	}
	if choice.FinishReason != nil {
		completion.FinishReason = finishReason(*choice.FinishReason)
	}
	completion.Content = choice.Message.text()
	if request.Options.UsesTools() {
		for _, call := range choice.Message.ToolCalls {
			read, err := call.read()
			if err != nil {
				return nil, err
			}
			completion.ToolCalls = append(completion.ToolCalls, read)
		}
	}
	if len(request.Options.ResponseFormat) > 0 && len(completion.ToolCalls) == 0 {
		completion.Content = stripFence(completion.Content)
	}
	return completion, nil
}

type openAIReplied struct {
	Content          *string           `json:"content"`
	ReasoningContent json.RawMessage   `json:"reasoning_content"`
	Reasoning        json.RawMessage   `json:"reasoning"`
	ToolCalls        []openAIReplyCall `json:"tool_calls"`
}

type openAIReplyCall struct {
	ID       *string `json:"id"`
	Function struct {
		Name      string          `json:"name"`
		Arguments json.RawMessage `json:"arguments"`
	} `json:"function"`
}

var thinkingTags = regexp.MustCompile(
	`(?s)^<(?:think|thinking|budget:thinking)>.*?</(?:think|thinking|budget:thinking)>(.*)`)

// text bỏ phần suy nghĩ nằm đầu câu trả lời khi hãng không để nó ở trường riêng.
func (m *openAIReplied) text() string {
	if m.Content == nil {
		return ""
	}
	if m.ReasoningContent == nil && m.Reasoning == nil {
		if match := thinkingTags.FindStringSubmatch(*m.Content); match != nil {
			return match[1]
		}
	}
	return *m.Content
}

func (c *openAIReplyCall) read() (chat.ToolCall, error) {
	call := chat.ToolCall{Name: c.Function.Name, Arguments: "{}"}
	if c.ID != nil {
		call.ID = *c.ID
	}
	if call.ID == "" {
		call.ID = newToolCallID()
	}
	raw := c.Function.Arguments
	switch {
	case len(raw) == 0 || string(raw) == "null" || string(raw) == `""`:
	case raw[0] == '"':
		if err := json.Unmarshal(raw, &call.Arguments); err != nil {
			return call, err
		}
	default: // vài hãng trả object thay vì chuỗi
		text, err := pyjson.Format(string(raw))
		if err != nil {
			return call, err
		}
		call.Arguments = text
	}
	return call, nil
}

// reportsError nhận ra câu trả lời 200 nhưng bên trong là lỗi. Object lỗi rỗng vẫn được coi là không có lỗi.
func reportsError(raw json.RawMessage) bool {
	if len(raw) == 0 || string(raw) == "null" || string(raw) == `""` {
		return false
	}
	var failure struct {
		Message any `json:"message"`
		Code    any `json:"code"`
	}
	if json.Unmarshal(raw, &failure) != nil {
		return true
	}
	return failure.Code != nil || failure.Message != nil && failure.Message != ""
}

// finishReason đổi lý do dừng riêng của từng hãng về tên của OpenAI. Tên lạ được coi là dừng bình thường.
func finishReason(reason string) string {
	switch reason {
	case "stop", "length", "tool_calls", "function_call", "content_filter":
		return reason
	case "max_tokens", "model_context_window_exceeded":
		return "length"
	case "tool_use":
		return "tool_calls"
	case "refusal", "sensitive", "content_filtered":
		return "content_filter"
	}
	return "stop"
}

var fence = regexp.MustCompile("(?is)^\\s*```(?:json)?\\s*\\n(.*?)\\n?\\s*```\\s*$")

// stripFence bỏ dấu khối code quanh JSON. Phần bên trong không phải JSON thì giữ nguyên câu trả lời.
func stripFence(text string) string {
	if match := fence.FindStringSubmatch(text); match != nil && json.Valid([]byte(match[1])) {
		return match[1]
	}
	return text
}
