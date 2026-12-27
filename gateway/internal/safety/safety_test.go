package safety

import (
	"context"
	"encoding/json"
	"errors"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/dlclark/regexp2/v2"
)

const customerNote = "Khách hàng Nguyễn An hỏi về đơn DH-2026-0042. Xin gửi lại hóa đơn tới an.nguyen@example.test " +
	"hoặc gọi 0912 345 678 trong giờ hành chính. The customer also asked whether the refund is paid within 7 days. "

func TestEachRequestHasItsOwnTokens(t *testing.T) {
	rules := loadRules(t)
	first, second := rules.NewRequestPII(), rules.NewRequestPII()
	old, _, _ := first.Mask(t.Context(), "old@example.test")
	current, _, _ := second.Mask(t.Context(), "new@example.test")
	if old == current || strings.Contains(old, "example") {
		t.Fatalf("tokens %q and %q", old, current)
	}

	published, err := second.Publish(t.Context(), old+" "+current, FilterMask)
	if want := old + " new@example.test"; err != nil || published != want {
		t.Errorf("Publish = %q, %v; want %q", published, err, want)
	}
}

func TestMaskLongTextWithoutSpaces(t *testing.T) {
	if testing.Short() {
		t.Skip("the race detector is too slow for a test about time limits")
	}
	text := strings.Repeat("a.", 16_000)
	masked, count, err := loadRules(t).maskEntities(t.Context(), text, []string{"email"})
	if err != nil {
		t.Fatal(err)
	}
	if masked != text || count != 0 {
		t.Errorf("maskEntities changed the text with %d hits", count)
	}
}

// slowPattern mất thời gian theo cấp số mũ trên một dãy chữ a.
func slowPattern() pattern {
	re := regexp2.MustCompile(`(?:(a|aa)+)+\1b`)
	re.MatchTimeout = 20 * time.Millisecond
	return pattern{name: "slow", re: re, running: make(chan struct{}, 1)}
}

// Luật chạy quá thời gian thì không được trả bất kỳ đoạn văn bản nào, để bên gọi không gửi nhầm bản gốc.
func TestSlowRuleBlocksEveryPath(t *testing.T) {
	rules := loadRules(t)
	slow := slowPattern()
	rules.pii[len(rules.pii)-1].pattern = slow
	rules.injection[0] = slow
	text := "a@b.com " + strings.Repeat("a", 60) + "!"

	paths := map[string]func() (string, error){
		"Redact": func() (string, error) { out, _, err := rules.Redact(t.Context(), text); return out, err },
		"Mask":   func() (string, error) { out, _, err := rules.NewRequestPII().Mask(t.Context(), text); return out, err },
		"MaskArguments": func() (string, error) {
			out, _, err := rules.NewRequestPII().MaskArguments(t.Context(), `["`+text+`"]`)
			return out, err
		},
		"MaskJSON": func() (string, error) {
			out, _, err := rules.NewRequestPII().MaskJSON(t.Context(), `["`+text+`"]`)
			return out, err
		},
		"Publish": func() (string, error) { return rules.NewRequestPII().Publish(t.Context(), text, FilterMask) },
		"DetectInjection": func() (string, error) {
			flags, err := rules.DetectInjection(t.Context(), []string{text})
			return strings.Join(flags, ","), err
		},
	}
	for name, run := range paths {
		out, err := run()
		if !errors.Is(err, regexp2.ErrMatchTimeout) || out != "" {
			t.Errorf("%s = %q, %v; want a timeout and no text", name, out, err)
		}
		if err != nil && strings.Contains(err.Error(), "aaaa") {
			t.Errorf("%s puts the prompt in its error: %v", name, err)
		}
	}
}

// Nhiều request cùng lúc trên một CPU chỉ được chậm đi. Hạn của mỗi luật tính theo giờ thực, nên luật bị ngắt giữa chừng
// để nhường CPU cho hàng trăm request khác sẽ quá hạn dù bản thân nó chạy rất nhanh.
func TestBusyCPUDoesNotFailRules(t *testing.T) {
	defer runtime.GOMAXPROCS(runtime.GOMAXPROCS(1))
	rules, err := Load(DefaultMatchTimeout / 2)
	if err != nil {
		t.Fatal(err)
	}
	const requests = 120
	text := strings.Repeat(customerNote, 80)
	failures := make(chan error, requests)
	for range requests {
		go func() {
			_, _, err := rules.Redact(t.Context(), text)
			failures <- err
		}()
	}
	failed := 0
	for range requests {
		if err = <-failures; err != nil {
			failed++
			t.Log(err)
		}
	}
	if failed > 0 {
		t.Errorf("%d of %d requests failed", failed, requests)
	}
}

func TestCancelledRequestIsNotProcessed(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if out, _, err := loadRules(t).NewRequestPII().Mask(ctx, "a@b.com"); !errors.Is(err, context.Canceled) || out != "" {
		t.Errorf("Mask = %q, %v; want context.Canceled", out, err)
	}
}

// Request dài hợp lệ không được bị chặn oan vì giới hạn thời gian hay bộ nhớ của regex.
func TestLongestPromptStillPasses(t *testing.T) {
	if testing.Short() {
		t.Skip("the race detector is too slow for a test about time limits")
	}
	rules := loadRules(t)
	for name, text := range map[string]string{
		"prose":  strings.Repeat(customerNote, 600),
		"digits": strings.Repeat("1234 5678 9012 3456 ", 7000),
		"base64": strings.Repeat("QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo", 4000),
		"spaces": strings.Repeat(" ", 130_000),
		"ignore": strings.Repeat("ignore all the previous ", 5500),
	} {
		started := time.Now()
		if _, _, err := rules.NewRequestPII().Mask(t.Context(), text); err != nil {
			t.Errorf("Mask %s: %v", name, err)
		}
		if _, err := rules.DetectInjection(t.Context(), []string{text}); err != nil {
			t.Errorf("DetectInjection %s: %v", name, err)
		}
		t.Logf("%s: %d bytes in %v", name, len(text), time.Since(started))
	}
}

func TestIncompleteRuleFileIsRejected(t *testing.T) {
	change := map[string]func(rules map[string]any){
		"unknown rule":     func(r map[string]any) { r["pii"].([]any)[3].(map[string]any)["name"] = "new_rule" },
		"missing rule":     func(r map[string]any) { r["pii"] = r["pii"].([]any)[:5] },
		"secret not first": func(r map[string]any) { list := r["pii"].([]any); list[0], list[1] = list[1], list[0] },
		"broken pattern":   func(r map[string]any) { r["pii"].([]any)[1].(map[string]any)["pattern"] = "(" },
		"no injection":     func(r map[string]any) { delete(r, "prompt_injection") },
		"no marker":        func(r map[string]any) { r["guardrail_pii_markers"] = map[string]any{} },
		"no token pattern": func(r map[string]any) { delete(r, "request_token") },
	}
	for name, apply := range change {
		var file map[string]any
		if err := json.Unmarshal(exported, &file); err != nil {
			t.Fatal(err)
		}
		apply(file)
		data, _ := json.Marshal(file)
		if _, err := parse(data, DefaultMatchTimeout); err == nil {
			t.Errorf("%s: rules were accepted", name)
		}
	}
	if _, err := parse([]byte("{"), DefaultMatchTimeout); err == nil {
		t.Error("broken JSON was accepted")
	}
}

func FuzzMask(f *testing.F) {
	for _, seed := range []string{customerNote, "STK: 0123456789", "password=abc", `{"phone": 912345678}`, "[EMAIL_1_abcdefghijklmnop]", "\xff1\u0301"} {
		f.Add(seed)
	}
	rules := loadRules(f)
	f.Fuzz(func(t *testing.T, text string) {
		pii := rules.NewRequestPII()
		tokens, count, err := pii.Mask(t.Context(), text)
		if err != nil {
			t.Skip() // quá thời gian thì request bị chặn, không phải lỗi của hàm che
		}
		for _, value := range pii.values {
			if strings.Contains(value, "@") && strings.Contains(tokens, value) {
				t.Errorf("Mask(%q) = %q still holds %q", text, tokens, value)
			}
		}
		if count == 0 && tokens != text {
			t.Errorf("Mask(%q) changed the text to %q without a hit", text, tokens)
		}
		masked, _, err := pii.MaskArguments(t.Context(), text)
		if err == nil && json.Valid([]byte(text)) && !json.Valid([]byte(masked)) {
			t.Errorf("MaskArguments(%q) = %q is no longer JSON", text, masked)
		}
	})
}

func BenchmarkCheckPrompt(b *testing.B) {
	rules := loadRules(b)
	for name, text := range map[string]string{"200B": customerNote, "8KB": strings.Repeat(customerNote, 35)} {
		b.Run(name, func(b *testing.B) {
			b.ReportAllocs()
			for b.Loop() {
				if _, err := rules.DetectInjection(b.Context(), []string{text}); err != nil {
					b.Fatal(err)
				}
				if _, _, err := rules.NewRequestPII().Mask(b.Context(), text); err != nil {
					b.Fatal(err)
				}
			}
		})
	}
}
