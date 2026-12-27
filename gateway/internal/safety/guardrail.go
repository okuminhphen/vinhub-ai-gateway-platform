package safety

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/cases"
	"golang.org/x/text/language"
	"golang.org/x/text/unicode/norm"
)

// GuardrailAction là cách phản ứng khi một luật khớp.
type GuardrailAction string

// Mỗi luật chọn một trong các cách phản ứng này.
const (
	ActionOff   GuardrailAction = "off"
	ActionFlag  GuardrailAction = "flag"
	ActionMask  GuardrailAction = "mask"
	ActionBlock GuardrailAction = "block"
)

// Mã lỗi trả cho người gọi khi guardrail chặn request.
const (
	CodeGuardrailBlocked = "GUARDRAIL_BLOCKED"
	CodeSafetyBlocked    = "SAFETY_BLOCKED"
)

// ErrCustomRegex báo guardrail có regex tự viết theo cú pháp Python. Request phải do Gateway Python xử lý.
var ErrCustomRegex = errors.New("custom guardrail regex needs the Python gateway")

const filteredResponse = "The generated response was filtered by enterprise safety guardrails."

// Guardrail là một phiên bản Guardrail Policy trong gói cấu hình. Tên trường theo JSON của FastAPI.
type Guardrail struct {
	Version    string `json:"version"`
	ConfigHash string `json:"config_hash"`
	PII        struct {
		Enabled      bool            `json:"enabled"`
		InputAction  GuardrailAction `json:"input_action"`
		OutputAction GuardrailAction `json:"output_action"`
		Entities     []string        `json:"entities"`
	} `json:"pii"`
	PromptInjection struct {
		Enabled      bool            `json:"enabled"`
		Action       GuardrailAction `json:"action"`
		Sensitivity  string          `json:"sensitivity"`
		BlockMessage string          `json:"block_message"`
	} `json:"prompt_injection"`
	Egress struct {
		AllowExternalProviders bool     `json:"allow_external_providers"`
		BlockedModelIDs        []string `json:"blocked_model_ids"`
		MaxInputChars          *int     `json:"max_input_chars"`
	} `json:"egress"`
	ContentFilter struct {
		Enabled         bool            `json:"enabled"`
		Action          GuardrailAction `json:"action"`
		DeniedTopics    []string        `json:"denied_topics"`
		BlockedKeywords []string        `json:"blocked_keywords"`
		// App dùng regex tự viết được FastAPI đánh dấu "custom_regex" và chạy trên Python.
		BlockedRegexes []string `json:"blocked_regexes"`
	} `json:"content_filter"`
	OutputGuard struct {
		Enabled            bool     `json:"enabled"`
		BlockPromptLeakage bool     `json:"block_prompt_leakage"`
		BlockedKeywords    []string `json:"blocked_keywords"`
		FallbackResponse   string   `json:"fallback_response"`
	} `json:"output_guard"`
}

// Message là phần của một message mà guardrail cần xét.
type Message struct {
	Role    string
	Content string
}

// InputResult là kết quả xét request. Code khác rỗng nghĩa là request bị chặn.
type InputResult struct {
	Code         string
	BlockMessage string
	// Injection báo nghi có prompt injection, ghi vào trace kể cả khi không chặn.
	Injection bool
	// Contents là nội dung sau khi che, cùng thứ tự với message đầu vào.
	Contents    []string
	MaskedCount int
}

// OutputResult là kết quả xét câu trả lời. Filtered báo có luật khớp, kể cả khi chỉ che.
type OutputResult struct {
	Content  string
	Blocked  bool
	Filtered bool
}

// CheckInput xét message theo mọi guardrail của app. Một guardrail chặn là request bị chặn; các luật che được gộp lại.
func (r *Rules) CheckInput(ctx context.Context, guardrails []Guardrail, messages []Message) (InputResult, error) {
	var result InputResult
	injection := false
	for i := range guardrails {
		checked, err := r.checkInput(ctx, &guardrails[i], messages)
		if err != nil {
			return InputResult{}, err
		}
		injection = injection || checked.Injection
		if result.Code == "" {
			result = checked
		}
	}
	result.Injection = injection
	if result.Code != "" || len(guardrails) == 1 {
		return result, nil
	}
	contents, count, err := r.maskMessages(ctx, messages, maskedEntities(guardrails, false))
	if err != nil {
		return InputResult{}, err
	}
	result.Contents, result.MaskedCount = contents, count
	return result, nil
}

func (r *Rules) checkInput(ctx context.Context, guardrail *Guardrail, messages []Message) (InputResult, error) {
	var texts []string
	for _, message := range messages {
		if untrusted(message.Role) {
			texts = append(texts, message.Content)
		}
	}
	joined := strings.Join(texts, "\n")
	var result InputResult
	block := func(code, message string) {
		if result.Code == "" {
			result.Code, result.BlockMessage = code, message
		}
	}

	if limit := guardrail.Egress.MaxInputChars; limit != nil && utf8.RuneCountInString(joined) > *limit {
		block(CodeGuardrailBlocked, fmt.Sprintf("Request exceeds maximum input length (%d characters).", *limit))
	}
	if guardrail.PromptInjection.Enabled {
		found, err := r.injectionFor(ctx, guardrail.PromptInjection.Sensitivity, texts, joined)
		if err != nil {
			return InputResult{}, err
		}
		result.Injection = found
		if found && guardrail.PromptInjection.Action == ActionBlock {
			block(CodeSafetyBlocked, guardrail.PromptInjection.BlockMessage)
		}
	}

	var entities []string
	if guardrail.PII.Enabled && guardrail.PII.InputAction != ActionOff {
		entities = guardrail.PII.Entities
	}
	contents, count, err := r.maskMessages(ctx, messages, entities)
	if err != nil {
		return InputResult{}, err
	}
	if count > 0 && guardrail.PII.InputAction == ActionBlock {
		block(CodeGuardrailBlocked, "Request blocked because it contains restricted PII.")
	} else {
		result.Contents, result.MaskedCount = contents, count
	}

	if !guardrail.ContentFilter.Enabled {
		return result, nil
	}
	if len(guardrail.ContentFilter.BlockedRegexes) > 0 {
		return InputResult{}, ErrCustomRegex
	}
	if guardrail.ContentFilter.Action == ActionBlock {
		text := folded(joined)
		if containsAny(text, guardrail.ContentFilter.BlockedKeywords) {
			block(CodeGuardrailBlocked, "Request blocked by enterprise content filter.")
		}
		for _, topic := range guardrail.ContentFilter.DeniedTopics {
			if containsAny(text, r.topicTerms(topic)) {
				block(CodeGuardrailBlocked, "Request blocked: topic '"+topic+"' is restricted by policy.")
			}
		}
	}
	return result, nil
}

// CheckOutput xét câu trả lời của model theo mọi guardrail của app.
func (r *Rules) CheckOutput(ctx context.Context, guardrails []Guardrail, content string) (OutputResult, error) {
	result := OutputResult{Content: content}
	for i := range guardrails {
		checked, err := r.checkOutput(ctx, &guardrails[i], content)
		if err != nil {
			return OutputResult{}, err
		}
		if len(guardrails) == 1 {
			return checked, nil
		}
		if checked.Blocked && !result.Blocked {
			result.Blocked, result.Content = true, checked.Content
		}
		result.Filtered = result.Filtered || checked.Filtered
	}
	if result.Blocked {
		// Câu trả lời thay thế của guardrail này có thể vi phạm guardrail khác.
		for i := range guardrails {
			checked, err := r.checkOutput(ctx, &guardrails[i], result.Content)
			if err != nil {
				return OutputResult{}, err
			}
			if checked.Blocked {
				result.Content = filteredResponse
				break
			}
		}
	}
	masked, _, err := r.maskEntities(ctx, result.Content, maskedEntities(guardrails, true))
	if err != nil {
		return OutputResult{}, err
	}
	result.Content = masked
	return result, nil
}

func (r *Rules) checkOutput(ctx context.Context, guardrail *Guardrail, content string) (OutputResult, error) {
	result := OutputResult{Content: content}
	if guardrail.PII.Enabled && guardrail.PII.OutputAction != ActionOff {
		masked, count, err := r.maskEntities(ctx, content, guardrail.PII.Entities)
		if err != nil {
			return OutputResult{}, err
		}
		result.Filtered = count > 0
		result.Blocked = count > 0 && guardrail.PII.OutputAction == ActionBlock
		result.Content = masked
	}
	if guardrail.OutputGuard.Enabled {
		if guardrail.OutputGuard.BlockPromptLeakage {
			leaks, err := matchingNames(ctx, r.leakage, []rune(norm.NFC.String(content)))
			if err != nil {
				return OutputResult{}, err
			}
			result.Blocked = result.Blocked || len(leaks) > 0
		}
		result.Blocked = result.Blocked || containsAny(folded(content), guardrail.OutputGuard.BlockedKeywords)
	}
	if result.Blocked {
		result.Filtered = true
		result.Content = guardrail.OutputGuard.FallbackResponse
	}
	return result, nil
}

// CheckToolCalls xét đối số của từng tool call như câu trả lời. Có một call vi phạm thì bỏ mọi call và trả câu thay thế.
func (r *Rules) CheckToolCalls(ctx context.Context, guardrails []Guardrail, arguments []string) ([]string, *OutputResult, error) {
	for _, text := range arguments {
		result, err := r.CheckOutput(ctx, guardrails, text)
		if err != nil {
			return nil, nil, err
		}
		if result.Blocked {
			return nil, &result, nil
		}
	}
	cleaned := make([]string, 0, len(arguments))
	for _, text := range arguments {
		changed, err := changeArguments(text, func(value string) (string, error) {
			result, err := r.CheckOutput(ctx, guardrails, value)
			return result.Content, err
		})
		if err != nil {
			return nil, nil, err
		}
		cleaned = append(cleaned, changed)
	}
	return cleaned, nil, nil
}

// Egress gộp giới hạn của mọi guardrail: có được gọi hãng ngoài không và những model bị cấm.
func Egress(guardrails []Guardrail) (allowExternal bool, blockedModels map[string]bool) {
	allowExternal, blockedModels = true, map[string]bool{}
	for i := range guardrails {
		allowExternal = allowExternal && guardrails[i].Egress.AllowExternalProviders
		for _, id := range guardrails[i].Egress.BlockedModelIDs {
			blockedModels[id] = true
		}
	}
	return allowExternal, blockedModels
}

// untrusted gồm cả kết quả tool, vì đó là dữ liệu từ bên ngoài đưa vào.
func untrusted(role string) bool {
	return role == "user" || role == "tool"
}

func (r *Rules) injectionFor(ctx context.Context, sensitivity string, texts []string, joined string) (bool, error) {
	names, err := r.DetectInjection(ctx, texts)
	if err != nil {
		return false, err
	}
	if sensitivity == "low" {
		return slices.ContainsFunc(names, func(name string) bool {
			return containsAny(name, []string{"override", "ignore", "reveal", "exfiltration"})
		}), nil
	}
	if len(names) == 0 && sensitivity == "high" {
		names, err = matchingNames(ctx, r.injectionHigh, []rune(joined))
	}
	return len(names) > 0, err
}

func (r *Rules) maskMessages(ctx context.Context, messages []Message, entities []string) ([]string, int, error) {
	contents, total := make([]string, 0, len(messages)), 0
	for _, message := range messages {
		content := message.Content
		if untrusted(message.Role) {
			masked, count, err := r.maskEntities(ctx, content, entities)
			if err != nil {
				return nil, 0, err
			}
			content = masked
			total += count
		}
		contents = append(contents, content)
	}
	return contents, total, nil
}

// maskEntities che các loại dữ liệu được chọn, rồi chạy thêm bộ luật PII chung nếu có loại nào ngoài địa chỉ IP.
func (r *Rules) maskEntities(ctx context.Context, text string, entities []string) (string, int, error) {
	if len(entities) == 0 {
		return text, 0, nil
	}
	runes, total, common := []rune(text), 0, false
	for _, entity := range r.entities {
		if !slices.Contains(entities, entity.name) {
			continue
		}
		common = common || entity.name != "ip_address"
		masked, count, err := entity.replace(ctx, runes, func([]rune) (string, bool) { return entity.marker, true })
		if err != nil {
			return "", 0, err
		}
		runes = masked
		total += count
	}
	if total > 0 {
		text = string(runes)
	}
	if !common {
		return text, total, nil
	}
	masked, count, err := r.Redact(ctx, text)
	return masked, total + count, err
}

func maskedEntities(guardrails []Guardrail, output bool) []string {
	var entities []string
	for i := range guardrails {
		pii := &guardrails[i].PII
		action := pii.InputAction
		if output {
			action = pii.OutputAction
		}
		if pii.Enabled && action == ActionMask {
			entities = append(entities, pii.Entities...)
		}
	}
	return entities
}

func (r *Rules) topicTerms(topic string) []string {
	if terms, ok := r.topics[lower(topic)]; ok {
		return terms
	}
	return []string{strings.ReplaceAll(topic, "_", " ")}
}

// containsAny cho biết văn bản đã qua folded có chứa từ khóa nào không.
func containsAny(text string, words []string) bool {
	return slices.ContainsFunc(words, func(word string) bool { return strings.Contains(text, folded(word)) })
}

// folded đưa văn bản về một dạng Unicode và chữ thường, để chữ có dấu viết kiểu tổ hợp không lách được từ khóa.
func folded(text string) string {
	return lower(norm.NFC.String(text))
}

// lower viết thường theo đủ quy tắc Unicode như str.lower của Python, ví dụ chữ sigma ở cuối từ.
func lower(text string) string {
	return cases.Lower(language.Und).String(text)
}
