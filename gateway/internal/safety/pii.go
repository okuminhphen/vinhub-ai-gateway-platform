package safety

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

// ErrUnsafeContent báo câu trả lời còn dữ liệu nhạy cảm nên không được trả cho người dùng.
var ErrUnsafeContent = errors.New("content still holds sensitive data")

// ResponseFilter là cách xử lý PII do model tự sinh ra trong câu trả lời.
type ResponseFilter string

// Mỗi app chọn một trong các cách xử lý này.
const (
	FilterOff   ResponseFilter = "off"
	FilterMask  ResponseFilter = "mask"
	FilterBlock ResponseFilter = "block"
)

const secretKind = "SECRET"

type piiRule struct {
	pattern
	kind string
	// Kiểm tra thêm bằng code sau khi regex đã khớp; nil nghĩa là không cần.
	valid func(value []rune) bool
}

var piiKinds = map[string]struct {
	kind  string
	valid func([]rune) bool
}{
	"secret":           {kind: secretKind},
	"email":            {kind: "EMAIL"},
	"bank_account":     {kind: "BANK_ACCOUNT"},
	"health_insurance": {kind: "INSURANCE_ID"},
	"social_insurance": {kind: "INSURANCE_ID"},
	"passport":         {kind: "PASSPORT"},
	"tax_id":           {kind: "TAX_ID"},
	"legacy_id":        {kind: "ID_NUMBER"},
	"plate":            {kind: "PLATE"},
	"date_of_birth":    {kind: "DOB", valid: validDate},
	"card":             {kind: "CARD", valid: validCard},
	"citizen_id":       {kind: "ID_NUMBER", valid: validCitizenID},
	"phone":            {kind: "PHONE", valid: validPhone},
}

func piiRules(patterns []pattern) ([]piiRule, error) {
	rules := make([]piiRule, 0, len(patterns))
	for _, item := range patterns {
		known, ok := piiKinds[item.name]
		if !ok {
			return nil, fmt.Errorf("safety rule %s has no Go implementation", item.name)
		}
		rules = append(rules, piiRule{pattern: item, kind: known.kind, valid: known.valid})
	}
	// Bí mật phải được che đầu tiên, trước khi luật khác cắt nhỏ nó.
	if len(rules) != len(piiKinds) || rules[0].kind != secretKind {
		return nil, fmt.Errorf("safety rules hold %d PII patterns starting with %s", len(rules), rules[0].name)
	}
	return rules, nil
}

// Redact thay PII và bí mật bằng nhãn cố định, trả kèm số mục đã che.
func (r *Rules) Redact(ctx context.Context, text string) (string, int, error) {
	return r.mask(ctx, text, func(kind string, _ []rune) string { return "[" + kind + "]" })
}

func (r *Rules) mask(ctx context.Context, text string, marker func(kind string, value []rune) string) (string, int, error) {
	runes, total := []rune(text), 0
	for _, rule := range r.pii {
		masked, count, err := rule.replace(ctx, runes, func(value []rune) (string, bool) {
			if rule.valid != nil && !rule.valid(value) {
				return "", false
			}
			return marker(rule.kind, value), true
		})
		if err != nil {
			return "", 0, err
		}
		runes = masked
		total += count
	}
	if total == 0 {
		return text, 0, nil
	}
	return string(runes), total, nil
}

// RequestPII giữ bảng đổi giữa giá trị thật và mã che của một request. Không dùng chung giữa các request
// và không giữ bí mật, vì bí mật không bao giờ được khôi phục.
type RequestPII struct {
	rules  *Rules
	nonce  string
	counts map[string]int
	tokens map[[2]string]string
	values map[string]string
}

// NewRequestPII tạo bảng đổi mới với mã ngẫu nhiên, để người dùng không đoán được mã của request khác.
func (r *Rules) NewRequestPII() *RequestPII {
	var random [16]byte
	_, _ = rand.Read(random[:]) // từ Go 1.24 hàm này không trả lỗi
	for i, value := range random {
		// Chỉ dùng chữ a–p để mã không bị nhận nhầm là một dãy số nhạy cảm.
		random[i] = 'a' + value%16
	}
	return r.requestPII(string(random[:]))
}

func (r *Rules) requestPII(nonce string) *RequestPII {
	return &RequestPII{
		rules: r, nonce: nonce, counts: map[string]int{}, tokens: map[[2]string]string{}, values: map[string]string{},
	}
}

// Mask che một đoạn văn bản. Cùng một giá trị luôn nhận cùng một mã trong request.
func (p *RequestPII) Mask(ctx context.Context, text string) (string, int, error) {
	return p.rules.mask(ctx, text, p.token)
}

func (p *RequestPII) token(kind string, value []rune) string {
	if kind == secretKind {
		return "[" + secretKind + "]"
	}
	key := [2]string{kind, string(value)}
	token, ok := p.tokens[key]
	if !ok {
		p.counts[kind]++
		token = fmt.Sprintf("[%s_%d_%s]", kind, p.counts[kind], p.nonce)
		p.tokens[key] = token
		p.values[token] = key[1]
	}
	return token
}

// Publish trả lại giá trị gốc cho mã của chính request này. Phần còn lại là nội dung do model sinh nên phải lọc.
func (p *RequestPII) Publish(ctx context.Context, text string, filter ResponseFilter) (string, error) {
	var result strings.Builder
	runes, copied := []rune(text), 0
	addGenerated := func(end int) error {
		part, err := p.rules.filterGenerated(ctx, string(runes[copied:end]), filter)
		result.WriteString(part)
		return err
	}
	spans, err := p.rules.requestToken.spans(ctx, runes)
	if err != nil {
		return "", err
	}
	for _, span := range spans {
		original, ok := p.values[string(runes[span[0]:span[1]])]
		if !ok {
			continue
		}
		if err := addGenerated(span[0]); err != nil {
			return "", err
		}
		result.WriteString(original)
		copied = span[1]
	}
	if err := addGenerated(len(runes)); err != nil {
		return "", err
	}
	return result.String(), nil
}

// PublishArguments giống Publish, dùng cho đối số của tool call mà model viết ra.
func (p *RequestPII) PublishArguments(ctx context.Context, arguments string, filter ResponseFilter) (string, error) {
	return changeArguments(arguments, func(text string) (string, error) { return p.Publish(ctx, text, filter) })
}

func (r *Rules) filterGenerated(ctx context.Context, text string, filter ResponseFilter) (string, error) {
	if text == "" {
		return "", nil
	}
	runes, count, err := r.secret.replace(ctx, []rune(text), func([]rune) (string, bool) { return "[" + secretKind + "]", true })
	if err != nil {
		return "", err
	}
	if count > 0 {
		text = string(runes)
	}
	if filter == FilterOff {
		return text, nil
	}
	cleaned, found, err := r.Redact(ctx, text)
	if err != nil {
		return "", err
	}
	if found == 0 {
		return cleaned, nil
	}
	if filter == FilterBlock {
		return "", ErrUnsafeContent
	}
	if _, left, err := r.Redact(ctx, cleaned); err != nil {
		return "", err
	} else if left > 0 {
		return "", ErrUnsafeContent
	}
	return cleaned, nil
}

func validDate(value []rune) bool {
	text := strings.ReplaceAll(string(value), "/", "-")
	layout := "2-1-2006"
	if strings.IndexByte(text, '-') == 4 {
		layout = "2006-1-2"
	}
	day, err := time.Parse(layout, text)
	return err == nil && day.Year() >= 1
}

func validCard(value []rune) bool {
	digits := digitsIn(value)
	if len(digits) < 13 || len(digits) > 19 {
		return false
	}
	total := 0
	for i := range digits {
		digit := digitValue(digits[len(digits)-1-i])
		if i%2 == 1 {
			if digit *= 2; digit > 9 {
				digit -= 9
			}
		}
		total += digit
	}
	return total%10 == 0
}

// validCitizenID kiểm tra mã tỉnh 001–096 ở đầu số CCCD.
func validCitizenID(value []rune) bool {
	province := digitValue(value[0])*100 + digitValue(value[1])*10 + digitValue(value[2])
	return 1 <= province && province <= 96
}

func validPhone(value []rune) bool {
	digits := digitsIn(value)
	national := digits[1:]
	if strings.HasPrefix(strings.TrimLeft(string(value), "+"), "84") {
		national = digits[2:]
	}
	switch len(national) {
	case 9:
		return strings.ContainsRune("35789", national[0])
	case 10:
		return national[0] == '2'
	}
	return false
}

// digitsIn lấy mọi chữ số, kể cả chữ số không phải ASCII mà `\d` cũng nhận.
func digitsIn(text []rune) []rune {
	digits := make([]rune, 0, len(text))
	for _, char := range text {
		if unicode.IsDigit(char) {
			digits = append(digits, char)
		}
	}
	return digits
}

// digitValue dựa vào việc mỗi hệ chữ số trong Unicode là một dãy mười ký tự liền nhau, bắt đầu từ số 0.
func digitValue(char rune) int {
	zero := char
	for unicode.IsDigit(zero - 1) {
		zero--
	}
	return int(char-zero) % 10
}

// MaskArguments che đối số của tool call mà vẫn giữ JSON hợp lệ.
func (p *RequestPII) MaskArguments(ctx context.Context, arguments string) (string, int, error) {
	total := 0
	masked, err := changeArguments(arguments, p.counting(ctx, &total))
	return masked, total, err
}

// MaskJSON che các chuỗi trong mô tả tool hoặc schema. Số giữ nguyên vì chúng là giới hạn của schema.
func (p *RequestPII) MaskJSON(ctx context.Context, value string) (string, int, error) {
	total := 0
	masked, err := pyjson.MapStrings(value, false, p.counting(ctx, &total))
	return masked, total, err
}

// RedactArguments và RedactJSON giống MaskArguments và MaskJSON nhưng thay bằng nhãn cố định, không nhận lại được.
func (r *Rules) RedactArguments(ctx context.Context, arguments string) (string, error) {
	return changeArguments(arguments, r.redacting(ctx))
}

// RedactJSON che các chuỗi trong một giá trị JSON.
func (r *Rules) RedactJSON(ctx context.Context, value string) (string, error) {
	return pyjson.MapStrings(value, false, r.redacting(ctx))
}

func (r *Rules) redacting(ctx context.Context) func(text string) (string, error) {
	return func(text string) (string, error) {
		redacted, _, err := r.Redact(ctx, text)
		return redacted, err
	}
}

func (p *RequestPII) counting(ctx context.Context, total *int) func(text string) (string, error) {
	return func(text string) (string, error) {
		masked, count, err := p.Mask(ctx, text)
		*total += count
		return masked, err
	}
}

// changeArguments sửa từng giá trị trong đối số tool để chuỗi vẫn là JSON hợp lệ, gồm cả số vì số điện thoại
// có thể nằm ở đó. Chuỗi không phải JSON thì sửa như văn bản thường.
func changeArguments(arguments string, change func(text string) (string, error)) (string, error) {
	if !json.Valid([]byte(arguments)) {
		return change(arguments)
	}
	return pyjson.MapStrings(arguments, true, change)
}
