// Package safety che PII, nhận diện prompt injection và áp guardrail giống hệt Gateway Python.
//
// Regex nằm trong rules.json, sinh bằng scripts/export_safety_golden.py. Mọi hàm trả lỗi khi không
// kiểm tra được trọn vẹn nội dung; khi có lỗi thì bên gọi phải chặn request, không gửi bản gốc.
package safety

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"runtime"
	"time"

	"github.com/dlclark/regexp2/v2"
)

// DefaultMatchTimeout là thời gian tối đa cho mỗi lần tìm của một regex.
const DefaultMatchTimeout = 500 * time.Millisecond

//go:embed rules.json
var exported []byte

// Rules là bộ luật đã biên dịch, dùng chung được cho nhiều request cùng lúc.
type Rules struct {
	Version string
	// SHA256 phải khớp mã trong gói cấu hình của FastAPI thì Gateway mới được chạy.
	SHA256 string

	secret        pattern
	pii           []piiRule
	requestToken  pattern
	injection     []pattern
	injectionHigh []pattern
	entities      []entityRule
	leakage       []pattern
	topics        map[string][]string
}

// entityRule che một loại dữ liệu mà Admin chọn trong Guardrail Policy.
type entityRule struct {
	pattern
	marker string
}

type pattern struct {
	name string
	re   *regexp2.Regexp
	// Số thứ tự của nhóm "value" và "before_label"; rỗng nghĩa là che cả đoạn khớp.
	values []int
	// Mỗi phần tử là một lần tìm đang chạy. Mọi mẫu của cùng bộ luật dùng chung.
	running chan struct{}
}

type ruleFile struct {
	Version             string        `json:"version"`
	SHA256              string        `json:"patterns_sha256"`
	PII                 []rulePattern `json:"pii"`
	RequestToken        []rulePattern `json:"request_token"`
	PromptInjection     []rulePattern `json:"prompt_injection"`
	PromptInjectionHigh []rulePattern `json:"prompt_injection_high"`
	GuardrailPII        []rulePattern `json:"guardrail_pii"`
	PromptLeakage       []rulePattern `json:"prompt_leakage"`

	GuardrailPIIMarkers map[string]string   `json:"guardrail_pii_markers"`
	GuardrailTopics     map[string][]string `json:"guardrail_topics"`
}

type rulePattern struct {
	Name    string `json:"name"`
	Pattern string `json:"pattern"`
}

// Load biên dịch bộ luật đi kèm chương trình.
func Load(matchTimeout time.Duration) (*Rules, error) {
	return parse(exported, matchTimeout)
}

func parse(data []byte, matchTimeout time.Duration) (*Rules, error) {
	var file ruleFile
	if err := json.Unmarshal(data, &file); err != nil {
		return nil, fmt.Errorf("read safety rules: %w", err)
	}
	rules := &Rules{Version: file.Version, SHA256: file.SHA256, topics: file.GuardrailTopics}
	compile := compiler(matchTimeout)
	pii, err := compile(file.PII)
	if err != nil {
		return nil, err
	}
	if rules.pii, err = piiRules(pii); err != nil {
		return nil, err
	}
	rules.secret = rules.pii[0].pattern
	tokens, err := compile(file.RequestToken)
	if err != nil {
		return nil, err
	}
	if len(tokens) != 1 {
		return nil, fmt.Errorf("safety rules need one request token pattern, got %d", len(tokens))
	}
	rules.requestToken = tokens[0]
	if rules.injection, err = compile(file.PromptInjection); err != nil {
		return nil, err
	}
	if rules.injectionHigh, err = compile(file.PromptInjectionHigh); err != nil {
		return nil, err
	}
	if rules.leakage, err = compile(file.PromptLeakage); err != nil {
		return nil, err
	}
	entities, err := compile(file.GuardrailPII)
	if err != nil {
		return nil, err
	}
	for _, item := range entities {
		marker := file.GuardrailPIIMarkers[item.name]
		if marker == "" {
			return nil, fmt.Errorf("safety rule %s has no marker", item.name)
		}
		rules.entities = append(rules.entities, entityRule{pattern: item, marker: marker})
	}
	return rules, nil
}

// compiler biên dịch các mẫu của một bộ luật. Số lần tìm chạy cùng lúc bằng số CPU: MatchTimeout tính theo giờ thực, còn Go
// đổi goroutine sau mỗi 10 ms, nên để hàng trăm request cùng tìm thì một lần tìm bị ngắt sẽ quá hạn vì chờ CPU.
func compiler(matchTimeout time.Duration) func([]rulePattern) ([]pattern, error) {
	running := make(chan struct{}, runtime.GOMAXPROCS(0))
	return func(sources []rulePattern) ([]pattern, error) {
		if len(sources) == 0 {
			return nil, errors.New("safety rules have an empty pattern group")
		}
		compiled := make([]pattern, 0, len(sources))
		for _, source := range sources {
			re, err := regexp2.Compile(source.Pattern)
			if err != nil {
				return nil, fmt.Errorf("compile safety rule %s: %w", source.Name, err)
			}
			re.MatchTimeout = matchTimeout
			item := pattern{name: source.Name, re: re, running: running}
			for _, group := range []string{"value", "before_label"} {
				if number := re.GroupNumberFromName(group); number >= 0 {
					item.values = append(item.values, number)
				}
			}
			compiled = append(compiled, item)
		}
		return compiled, nil
	}
}

// search chờ tới lượt rồi chạy một lần tìm. find không được gọi mẫu khác, vì mẫu đó cũng phải chờ lượt.
func (p pattern) search(ctx context.Context, find func() error) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	select {
	case p.running <- struct{}{}:
	case <-ctx.Done():
		return ctx.Err()
	}
	defer func() { <-p.running }()
	if err := find(); err != nil {
		return fmt.Errorf("safety rule %s: %w", p.name, err)
	}
	return nil
}

// matches cho biết mẫu có xuất hiện trong văn bản không.
func (p pattern) matches(ctx context.Context, text []rune) (found bool, err error) {
	err = p.search(ctx, func() (err error) {
		found, err = p.re.MatchRunes(text)
		return err
	})
	return found && err == nil, err
}

// replace thay phần giá trị của từng đoạn khớp. change trả false thì giữ nguyên đoạn đó.
func (p pattern) replace(ctx context.Context, text []rune, change func(value []rune) (string, bool)) ([]rune, int, error) {
	var result []rune
	copied, count := 0, 0
	err := p.search(ctx, func() error {
		return p.re.FindRunesMatches(text, 0, func(match regexp2.MatchView) bool {
			start, length, _ := match.GroupRange(0)
			for _, group := range p.values {
				if valueStart, valueLength, ok := match.GroupRange(group); ok {
					start, length = valueStart, valueLength
					break
				}
			}
			if replacement, ok := change(text[start : start+length]); ok {
				result = append(append(result, text[copied:start]...), []rune(replacement)...)
				copied = start + length
				count++
			}
			return true
		})
	})
	if err != nil {
		return nil, 0, err
	}
	if count == 0 {
		return text, 0, nil
	}
	return append(result, text[copied:]...), count, nil
}

// spans trả vị trí của từng đoạn khớp.
func (p pattern) spans(ctx context.Context, text []rune) ([][2]int, error) {
	var found [][2]int
	err := p.search(ctx, func() error {
		return p.re.FindRunesMatches(text, 0, func(match regexp2.MatchView) bool {
			start, length, _ := match.GroupRange(0)
			found = append(found, [2]int{start, start + length})
			return true
		})
	})
	if err != nil {
		return nil, err
	}
	return found, nil
}
