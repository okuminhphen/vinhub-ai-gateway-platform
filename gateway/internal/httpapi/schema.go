package httpapi

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

// Schema phải nhận và từ chối đúng những request mà CompletionRequest trong src/api/gateway.py nhận và từ chối.
// testdata/golden/completions.json, sinh từ chính route Python, kiểm tra điều này.

var (
	errBrokenJSON = errors.New("body is not JSON")
	errSchema     = errors.New("body does not match the schema")
)

const (
	maxModelLength      = 128
	maxTools            = 128
	maxToolCallIDLength = 32_768
	// Chuỗi demo trong src/services/live_demo.py. Gateway bỏ nó đi trước khi xét nội dung.
	faultTag = "[simulate-timeout]"
)

var (
	toolName   = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
	toolCallID = regexp.MustCompile(`^[A-Za-z0-9_.:+/=-]+$`)
)

// completionRequest là phần của body mà Gateway cần sau khi kiểm tra schema.
type completionRequest struct {
	stream      bool
	messages    []chatMessage
	tools       []string // tên các tool
	toolChoice  string   // "none", "auto", "required", hoặc rỗng khi không nêu hay nêu tên hàm
	chosenTool  string   // tên hàm trong tool_choice
	unsupported string   // tham số cấp trên cùng mà Gateway chưa hỗ trợ
}

type chatMessage struct {
	role        string
	content     string
	toolCalls   []string // ID các tool call
	toolCallID  string
	unsupported string // trường mà Gateway chưa hỗ trợ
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
	model := utf8.RuneCountInString(r.text(fields["model"]))
	r.check(model >= 1 && model <= maxModelLength)
	r.temperature(fields["temperature"])
	r.positive(fields["max_tokens"])
	r.positive(fields["max_completion_tokens"])
	if given(fields["parallel_tool_calls"]) {
		r.boolean(fields["parallel_tool_calls"])
	}
	r.responseFormat(fields["response_format"])

	request := completionRequest{}
	if stream := fields["stream"]; stream != nil {
		request.stream = r.boolean(stream)
	}
	messages := r.list(fields["messages"])
	r.check(len(messages) >= 1)
	for _, message := range messages {
		request.messages = append(request.messages, r.message(message))
	}
	if given(fields["tools"]) {
		tools := r.list(fields["tools"])
		r.check(len(tools) <= maxTools)
		for _, tool := range tools {
			request.tools = append(request.tools, r.tool(tool))
		}
	}
	request.toolChoice, request.chosenTool = r.toolChoice(fields["tool_choice"])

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

func (r *reader) message(raw json.RawMessage) chatMessage {
	fields := r.object(raw, "role", "content", "tool_calls", "function_call", "tool_call_id", "name")
	message := chatMessage{role: r.text(fields["role"])}
	r.check(slices.Contains([]string{"system", "user", "assistant", "tool", "function"}, message.role))
	if given(fields["name"]) {
		r.text(fields["name"])
	}
	content := fields["content"]
	switch {
	case !given(content):
	case kind(content) == '[':
		r.list(content)
	default:
		message.content = r.text(content)
	}
	if given(fields["tool_calls"]) {
		for _, call := range r.list(fields["tool_calls"]) {
			message.toolCalls = append(message.toolCalls, r.toolCall(call))
		}
	}
	hasFunctionCall := given(fields["function_call"])
	if hasFunctionCall {
		r.object(fields["function_call"])
	}
	hasID := given(fields["tool_call_id"])
	if hasID {
		message.toolCallID = r.toolCallID(fields["tool_call_id"])
	}

	hasCall := len(message.toolCalls) > 0 || hasFunctionCall
	r.check(!hasCall || message.role == "assistant")
	r.check(hasID == (message.role == "tool"))
	r.check(given(content) || hasCall)

	switch {
	case message.role == "function":
		message.unsupported = "role"
	case hasFunctionCall:
		message.unsupported = "function_call"
	case given(fields["name"]) && message.role != "tool":
		message.unsupported = "name"
	case kind(content) == '[':
		message.unsupported = "content"
	}
	return message
}

func (r *reader) toolCall(raw json.RawMessage) (id string) {
	fields := r.object(raw, "id", "type", "function")
	if fields["type"] != nil {
		r.check(r.text(fields["type"]) == "function")
	}
	function := r.object(fields["function"], "name", "arguments")
	r.toolName(function["name"])
	r.text(function["arguments"])
	return r.toolCallID(fields["id"])
}

func (r *reader) tool(raw json.RawMessage) (name string) {
	fields := r.object(raw, "type", "function")
	r.check(r.text(fields["type"]) == "function")
	return r.function(fields["function"], "parameters")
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

func (r *reader) responseFormat(raw json.RawMessage) {
	if !given(raw) {
		return
	}
	fields := r.object(raw, "type", "json_schema")
	format := r.text(fields["type"])
	r.check(slices.Contains([]string{"text", "json_object", "json_schema"}, format))
	r.check(given(fields["json_schema"]) == (format == "json_schema"))
	if given(fields["json_schema"]) {
		r.function(fields["json_schema"], "schema")
	}
}

// function đọc phần chung của một tool và một định dạng json_schema. schema là tên trường chứa JSON Schema.
func (r *reader) function(raw json.RawMessage, schema string) (name string) {
	fields := r.object(raw, "name", "description", "strict", schema)
	if given(fields["description"]) {
		r.text(fields["description"])
	}
	if given(fields["strict"]) {
		r.check(isBooleanLike(fields["strict"]))
	}
	if given(fields[schema]) {
		r.object(fields[schema])
	}
	return r.toolName(fields["name"])
}

func (r *reader) toolName(raw json.RawMessage) string {
	name := r.text(raw)
	r.check(toolName.MatchString(name))
	return name
}

func (r *reader) toolCallID(raw json.RawMessage) string {
	id := r.text(raw)
	r.check(len(id) <= maxToolCallIDLength && toolCallID.MatchString(id))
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

func (r *reader) temperature(raw json.RawMessage) {
	if given(raw) {
		value, err := strconv.ParseFloat(string(raw), 64)
		r.check(err == nil && value >= 0 && value <= 2)
	}
}

// positive nhận số nguyên từ 1 trở lên. Python coi 1.0 và 1e2 là số thực nên cũng không nhận.
func (r *reader) positive(raw json.RawMessage) {
	if given(raw) {
		r.check(isNumber(raw) && !bytes.ContainsAny(raw, "-.eE") && string(raw) != "0")
	}
}

// isBooleanLike theo cách pydantic hiểu giá trị đúng sai khi không ở chế độ chặt.
func isBooleanLike(raw json.RawMessage) bool {
	switch kind(raw) {
	case 't', 'f':
		return true
	case '"':
		var text string
		_ = json.Unmarshal(raw, &text)
		return slices.Contains([]string{"0", "off", "f", "false", "n", "no", "1", "on", "t", "true", "y", "yes"}, strings.ToLower(text))
	}
	value, err := strconv.ParseFloat(string(raw), 64)
	return isNumber(raw) && err == nil && (value == 0 || value == 1)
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
	if param := request.unsupportedParameter(); param != "" {
		failure := badRequest("UNSUPPORTED_PARAMETER", fmt.Sprintf("'%s' is not supported by this gateway", param))
		failure.Param = param
		return failure
	}
	if message := request.toolError(); message != "" {
		return badRequest("VALIDATION_ERROR", message)
	}
	for _, message := range request.messages {
		if message.role == "user" && strip(strings.ReplaceAll(message.content, faultTag, "")) != "" {
			return nil
		}
	}
	return badRequest("VALIDATION_ERROR", "At least one non-empty user message is required")
}

func badRequest(code, message string) *Error {
	return &Error{Status: 400, Code: code, Message: message}
}

func (request completionRequest) unsupportedParameter() string {
	if request.unsupported != "" {
		return request.unsupported
	}
	for i, message := range request.messages {
		if message.unsupported != "" {
			return fmt.Sprintf("messages[%d].%s", i, message.unsupported)
		}
	}
	return ""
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
		if message.role == "tool" {
			if !pending[message.toolCallID] {
				return fmt.Sprintf("messages[%d] does not answer a tool call of the preceding assistant message", i)
			}
			delete(pending, message.toolCallID)
			continue
		}
		if len(pending) > 0 {
			return fmt.Sprintf("messages[%d] comes before every preceding tool call has a tool message", i)
		}
		if hasDuplicate(message.toolCalls) {
			return fmt.Sprintf("messages[%d] repeats a tool call id", i)
		}
		for _, id := range message.toolCalls {
			pending[id] = true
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

// strip bỏ khoảng trắng hai đầu như str.strip của Python, gồm cả các ký tự phân cách U+001C đến U+001F.
func strip(text string) string {
	return strings.TrimFunc(text, func(char rune) bool { return unicode.IsSpace(char) || char >= 0x1C && char <= 0x1F })
}
