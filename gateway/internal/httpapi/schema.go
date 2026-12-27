package httpapi

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

// Schema phải nhận và từ chối đúng những request mà CompletionRequest trong src/api/gateway.py nhận và từ chối.
// testdata/golden/completions.json, sinh từ chính route Python, kiểm tra điều này.

var (
	errBrokenJSON = errors.New("body is not JSON")
	errSchema     = errors.New("body does not match the schema")
)

const (
	maxModelLength = 128
	maxTools       = 128
	// Chuỗi demo trong src/services/live_demo.py. Gateway bỏ nó đi trước khi xét nội dung.
	faultTag = "[simulate-timeout]"
)

// completionRequest là một body đúng schema.
type completionRequest struct {
	model           string
	messages        []chat.Message
	temperature     *float64
	maxOutputTokens *int64
	cacheLimit      json.Number
	options         chat.Options

	stream      bool
	unsupported string   // tham số đầu tiên mà Gateway chưa hỗ trợ
	tools       []string // tên các tool
	toolChoice  string   // "none", "auto", "required", hoặc rỗng khi không nêu hay nêu tên hàm
	chosenTool  string   // tên hàm trong tool_choice
}

// isJSON đọc Content-Type như FastAPI. Loại khác thì body bị coi là sai schema, dù nội dung có là JSON.
func isJSON(contentType string) bool {
	kind, _, _ := strings.Cut(contentType, ";")
	main, sub, ok := strings.Cut(strings.ToLower(strings.TrimSpace(kind)), "/")
	return ok && main == "application" && !strings.Contains(sub, "/") && (sub == "json" || strings.HasSuffix(sub, "+json"))
}

// parseCompletion trả errBrokenJSON hoặc errSchema khi body không dùng được. Hai lỗi có cùng câu trả lời nhưng
// errBrokenJSON được báo trước cả lỗi key.
func parseCompletion(body []byte) (completionRequest, error) {
	body = bytes.TrimPrefix(body, []byte("\xef\xbb\xbf"))
	if !json.Valid(body) || !utf8.Valid(body) || hasLoneSurrogate(body) {
		return completionRequest{}, errBrokenJSON
	}
	r := &reader{}
	request := r.completion(bytes.TrimSpace(body))
	if r.invalid {
		return completionRequest{}, errSchema
	}
	return request, nil
}

// hasLoneSurrogate tìm mã \ud800–\udfff không thành cặp trong một JSON hợp lệ. Go sẽ lặng lẽ thay nó bằng U+FFFD.
func hasLoneSurrogate(body []byte) bool {
	unit := func(at int) (uint64, bool) {
		if at+6 > len(body) || body[at] != '\\' || body[at+1] != 'u' {
			return 0, false
		}
		code, err := strconv.ParseUint(string(body[at+2:at+6]), 16, 16)
		return code, err == nil
	}
	for i := 0; i < len(body); {
		next := bytes.IndexByte(body[i:], '\\')
		if next < 0 {
			return false
		}
		i += next
		code, ok := unit(i)
		switch {
		case !ok:
			i += 2
		case code >= 0xDC00 && code <= 0xDFFF:
			return true
		case code >= 0xD800 && code < 0xDC00:
			if low, ok := unit(i + 6); !ok || low < 0xDC00 || low > 0xDFFF {
				return true
			}
			i += 12
		default:
			i += 6
		}
	}
	return false
}

// reader đọc từng trường và nhớ lại khi có trường sai, để code đọc không phải kiểm tra lỗi sau mỗi dòng.
// Giá trị nil nghĩa là trường không có trong body.
type reader struct{ invalid bool }

func (r *reader) check(ok bool) { r.invalid = r.invalid || !ok }

func (r *reader) completion(raw json.RawMessage) completionRequest {
	fields := r.object(raw, "model", "messages", "temperature", "stream", "max_tokens", "max_completion_tokens",
		"tools", "tool_choice", "parallel_tool_calls", "response_format", "functions", "function_call")
	request := completionRequest{
		model: r.text(fields["model"]), temperature: r.temperature(fields["temperature"]),
	}
	request.maxOutputTokens, request.cacheLimit = r.outputLimit(fields["max_tokens"], fields["max_completion_tokens"])
	length := utf8.RuneCountInString(request.model)
	r.check(length >= 1 && length <= maxModelLength)
	if stream := fields["stream"]; stream != nil {
		request.stream = r.boolean(stream)
	}
	r.toolOptions(fields, &request)
	request.options.ResponseFormat = r.responseFormat(fields["response_format"])

	messages := r.list(fields["messages"])
	r.check(len(messages) >= 1)
	for i, raw := range messages {
		message, unsupported := r.message(raw)
		request.messages = append(request.messages, message)
		if unsupported != "" && request.unsupported == "" {
			request.unsupported = fmt.Sprintf("messages[%d].%s", i, unsupported)
		}
	}
	if given(fields["function_call"]) {
		request.unsupported = "function_call"
		if kind(fields["function_call"]) == '"' {
			r.check(slices.Contains([]string{"none", "auto"}, r.text(fields["function_call"])))
		} else {
			r.object(fields["function_call"])
		}
	}
	if given(fields["functions"]) {
		request.unsupported = "functions"
		for _, function := range r.list(fields["functions"]) {
			r.object(function)
		}
	}
	return request
}

// toolOptions đọc tool và cách dùng tool. Không có tool thì hai trường còn lại không có nghĩa nên bị bỏ qua.
func (r *reader) toolOptions(fields map[string]json.RawMessage, request *completionRequest) {
	parallel := false
	if given(fields["parallel_tool_calls"]) {
		parallel = r.boolean(fields["parallel_tool_calls"])
	}
	request.toolChoice, request.chosenTool = r.toolChoice(fields["tool_choice"])
	if !given(fields["tools"]) {
		return
	}
	tools := r.list(fields["tools"])
	r.check(len(tools) <= maxTools)
	texts := make([]string, len(tools))
	for i, raw := range tools {
		tool := r.object(raw, "type", "function")
		r.check(r.text(tool["type"]) == "function")
		name, text := r.function(tool["function"], "parameters")
		request.tools, texts[i] = append(request.tools, name), `{"type": "function", "function": `+text+`}`
	}
	if len(tools) == 0 {
		return
	}
	request.options.Tools = json.RawMessage("[" + strings.Join(texts, ", ") + "]")
	switch {
	case request.toolChoice != "":
		request.options.ToolChoice = json.RawMessage(pyjson.Quote(request.toolChoice))
	case request.chosenTool != "":
		request.options.ToolChoice = json.RawMessage(
			`{"type": "function", "function": {"name": ` + pyjson.Quote(request.chosenTool) + `}}`)
	}
	if given(fields["parallel_tool_calls"]) {
		request.options.ParallelToolCalls = json.RawMessage(strconv.FormatBool(parallel))
	}
}

// message trả thêm tên trường mà Gateway chưa hỗ trợ.
func (r *reader) message(raw json.RawMessage) (message chat.Message, unsupported string) {
	fields := r.object(raw, "role", "content", "tool_calls", "function_call", "tool_call_id", "name")
	message.Role = r.text(fields["role"])
	r.check(slices.Contains([]string{"system", "user", "assistant", "tool", "function"}, message.Role))
	if given(fields["name"]) {
		r.text(fields["name"])
	}
	content := fields["content"]
	switch {
	case !given(content):
	case kind(content) == '[':
		r.list(content)
	default:
		message.Content = withoutFaultTag(r.text(content))
	}
	if given(fields["tool_calls"]) {
		for _, call := range r.list(fields["tool_calls"]) {
			message.ToolCalls = append(message.ToolCalls, r.toolCall(call))
		}
	}
	hasFunctionCall := given(fields["function_call"])
	if hasFunctionCall {
		r.object(fields["function_call"])
	}
	hasID := given(fields["tool_call_id"])
	if hasID {
		message.ToolCallID = r.toolCallID(fields["tool_call_id"])
	}

	hasCall := len(message.ToolCalls) > 0 || hasFunctionCall
	r.check(!hasCall || message.Role == "assistant")
	r.check(hasID == (message.Role == "tool"))
	r.check(given(content) || hasCall)

	switch {
	case message.Role == "function":
		unsupported = "role"
	case hasFunctionCall:
		unsupported = "function_call"
	case given(fields["name"]) && message.Role != "tool":
		unsupported = "name"
	case kind(content) == '[':
		unsupported = "content"
	}
	return message, unsupported
}

func withoutFaultTag(content string) string {
	if !strings.Contains(content, faultTag) {
		return content
	}
	return strip(strings.ReplaceAll(content, faultTag, ""))
}

func (r *reader) toolCall(raw json.RawMessage) chat.ToolCall {
	fields := r.object(raw, "id", "type", "function")
	if fields["type"] != nil {
		r.check(r.text(fields["type"]) == "function")
	}
	function := r.object(fields["function"], "name", "arguments")
	return chat.ToolCall{
		ID: r.toolCallID(fields["id"]), Name: r.toolName(function["name"]), Arguments: r.text(function["arguments"]),
	}
}

func (r *reader) toolChoice(raw json.RawMessage) (choice, name string) {
	switch {
	case !given(raw):
		return "", ""
	case kind(raw) == '"':
		choice = r.text(raw)
		r.check(slices.Contains([]string{"none", "auto", "required"}, choice))
		return choice, ""
	}
	fields := r.object(raw, "type", "function")
	r.check(r.text(fields["type"]) == "function")
	return "", r.toolName(r.object(fields["function"], "name")["name"])
}

// responseFormat trả nil khi câu trả lời là văn bản thường.
func (r *reader) responseFormat(raw json.RawMessage) json.RawMessage {
	if !given(raw) {
		return nil
	}
	fields := r.object(raw, "type", "json_schema")
	format := r.text(fields["type"])
	r.check(slices.Contains([]string{"text", "json_object", "json_schema"}, format))
	r.check(given(fields["json_schema"]) == (format == "json_schema"))
	if given(fields["json_schema"]) {
		_, text := r.function(fields["json_schema"], "schema")
		return json.RawMessage(`{"type": "json_schema", "json_schema": ` + text + `}`)
	}
	if format == "text" {
		return nil
	}
	return json.RawMessage(`{"type": ` + pyjson.Quote(format) + `}`)
}

// function đọc phần chung của một tool và một định dạng json_schema, rồi viết lại như Python: bỏ trường null, giữ đúng thứ
// tự. schema là tên trường chứa JSON Schema.
func (r *reader) function(raw json.RawMessage, schema string) (name, text string) {
	fields := r.object(raw, "name", "description", "strict", schema)
	name = r.toolName(fields["name"])
	text = `{"name": ` + pyjson.Quote(name)
	if given(fields["description"]) {
		text += `, "description": ` + pyjson.Quote(r.text(fields["description"]))
	}
	if given(fields[schema]) {
		r.object(fields[schema])
		body, err := pyjson.Format(string(fields[schema]))
		r.check(err == nil)
		text += `, "` + schema + `": ` + body
	}
	if given(fields["strict"]) {
		text += `, "strict": ` + strconv.FormatBool(r.booleanLike(fields["strict"]))
	}
	return name, text + "}"
}

func (r *reader) toolName(raw json.RawMessage) string {
	name := r.text(raw)
	r.check(chat.ValidToolName(name))
	return name
}

func (r *reader) toolCallID(raw json.RawMessage) string {
	id := r.text(raw)
	r.check(chat.ValidToolCallID(id))
	return id
}

// object đọc một object. Có nêu allowed thì khóa ngoài danh sách là sai. Khóa lặp lại thì nhận giá trị sau.
func (r *reader) object(raw json.RawMessage, allowed ...string) map[string]json.RawMessage {
	if kind(raw) != '{' {
		r.invalid = true
		return nil
	}
	var fields map[string]json.RawMessage
	r.check(json.Unmarshal(raw, &fields) == nil)
	if len(allowed) > 0 {
		for name := range fields {
			r.check(slices.Contains(allowed, name))
		}
	}
	return fields
}

func (r *reader) list(raw json.RawMessage) []json.RawMessage {
	if kind(raw) != '[' {
		r.invalid = true
		return nil
	}
	var items []json.RawMessage
	r.check(json.Unmarshal(raw, &items) == nil)
	return items
}

func (r *reader) text(raw json.RawMessage) string {
	if kind(raw) != '"' {
		r.invalid = true
		return ""
	}
	var text string
	r.check(json.Unmarshal(raw, &text) == nil)
	return text
}

func (r *reader) boolean(raw json.RawMessage) bool {
	value := string(raw)
	r.check(value == "true" || value == "false")
	return value == "true"
}

func (r *reader) temperature(raw json.RawMessage) *float64 {
	if !given(raw) {
		return nil
	}
	// json.loads đọc -0 thành số nguyên 0.
	if string(raw) == "-0" {
		raw = json.RawMessage("0")
	}
	value, err := strconv.ParseFloat(string(raw), 64)
	r.check(err == nil && value >= 0 && value <= 2)
	return &value
}

// outputLimit giữ đúng số nhỏ hơn cho HMAC. Chỉ trần gửi model mới giới hạn ở int64.
func (r *reader) outputLimit(values ...json.RawMessage) (*int64, json.Number) {
	var limit string
	for _, raw := range values {
		if !given(raw) {
			continue
		}
		r.check(isNumber(raw) && !bytes.ContainsAny(raw, "-.eE") && string(raw) != "0")
		if limit == "" || len(raw) < len(limit) || len(raw) == len(limit) && string(raw) < limit {
			limit = string(raw)
		}
	}
	if limit == "" {
		return nil, ""
	}
	n, _ := strconv.ParseInt(limit, 10, 64)
	return &n, json.Number(limit)
}

// booleanLike theo cách pydantic hiểu giá trị đúng sai khi không ở chế độ chặt.
func (r *reader) booleanLike(raw json.RawMessage) bool {
	switch kind(raw) {
	case 't', 'f':
		return kind(raw) == 't'
	case '"':
		text := strings.ToLower(r.text(raw))
		yes := slices.Contains([]string{"1", "on", "t", "true", "y", "yes"}, text)
		r.check(yes || slices.Contains([]string{"0", "off", "f", "false", "n", "no"}, text))
		return yes
	}
	value, err := strconv.ParseFloat(string(raw), 64)
	r.check(isNumber(raw) && err == nil && (value == 0 || value == 1))
	return value == 1
}

// kind là ký tự đầu của giá trị, đủ để biết kiểu vì body đã là JSON hợp lệ. Trường không có thì trả 0.
func kind(raw json.RawMessage) byte {
	if len(raw) == 0 {
		return 0
	}
	return raw[0]
}

func given(raw json.RawMessage) bool { return kind(raw) != 0 && kind(raw) != 'n' }

func isNumber(raw json.RawMessage) bool {
	first := kind(raw)
	return first == '-' || first >= '0' && first <= '9'
}

// refusal trả lỗi của request đúng schema nhưng Gateway không phục vụ, theo thứ tự của FR-013-02. nil là được đi tiếp.
func (request completionRequest) refusal() *Error {
	if request.stream {
		return badRequest("STREAM_NOT_SUPPORTED", "Streaming is not supported")
	}
	if param := request.unsupported; param != "" {
		failure := badRequest("UNSUPPORTED_PARAMETER", fmt.Sprintf("'%s' is not supported by this gateway", param))
		failure.Param = param
		return failure
	}
	if message := request.toolError(); message != "" {
		return badRequest("VALIDATION_ERROR", message)
	}
	for _, message := range request.messages {
		if message.Role == "user" && strip(message.Content) != "" {
			return nil
		}
	}
	return badRequest("VALIDATION_ERROR", "At least one non-empty user message is required")
}

func badRequest(code, message string) *Error {
	return &Error{Status: 400, Code: code, Message: message}
}

// toolError là các luật mà hãng nào cũng từ chối, giống PlaygroundRequest.tool_error.
func (request completionRequest) toolError() string {
	switch {
	case hasDuplicate(request.tools):
		return "Tool names must be unique"
	case request.chosenTool != "" && !slices.Contains(request.tools, request.chosenTool):
		return "tool_choice names a function that is not in tools"
	case request.toolChoice == "required" && len(request.tools) == 0:
		return "tool_choice 'required' needs at least one tool"
	}
	pending := map[string]bool{}
	for i, message := range request.messages {
		if message.Role == "tool" {
			if !pending[message.ToolCallID] {
				return fmt.Sprintf("messages[%d] does not answer a tool call of the preceding assistant message", i)
			}
			delete(pending, message.ToolCallID)
			continue
		}
		if len(pending) > 0 {
			return fmt.Sprintf("messages[%d] comes before every preceding tool call has a tool message", i)
		}
		for _, call := range message.ToolCalls {
			if pending[call.ID] {
				return fmt.Sprintf("messages[%d] repeats a tool call id", i)
			}
			pending[call.ID] = true
		}
	}
	if len(pending) > 0 {
		return "Every tool call needs a tool message with its result"
	}
	return ""
}

func hasDuplicate(names []string) bool {
	seen := map[string]bool{}
	for _, name := range names {
		if seen[name] {
			return true
		}
		seen[name] = true
	}
	return false
}

// strip bỏ khoảng trắng hai đầu như str.strip của Python.
func strip(text string) string { return strings.TrimFunc(text, pyjson.IsSpace) }
