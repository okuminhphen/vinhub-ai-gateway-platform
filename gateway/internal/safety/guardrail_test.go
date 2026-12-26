package safety

import (
	"encoding/json"
	"errors"
	"reflect"
	"slices"
	"strings"
	"testing"

	"golang.org/x/text/unicode/norm"
)

func pick(policies []Guardrail, indexes []int) []Guardrail {
	chosen := make([]Guardrail, 0, len(indexes))
	for _, index := range indexes {
		chosen = append(chosen, policies[index])
	}
	return chosen
}

func TestGuardrailInputMatchesPython(t *testing.T) {
	rules, policies := loadRules(t), golden[Guardrail](t, "guardrail/policies.json")
	for _, want := range golden[struct {
		Guardrails    []int
		Messages      []Message
		Code, Message string
		Injection     bool
		Masked        int
		Contents      []string
	}](t, "guardrail/input.json") {
		got, err := rules.CheckInput(t.Context(), pick(policies, want.Guardrails), want.Messages)
		if want.Code != "" {
			got.Contents = nil // Nội dung của request bị chặn không được dùng tới.
		}
		expected := InputResult{want.Code, want.Message, want.Injection, want.Contents, want.Masked}
		if err != nil || !reflect.DeepEqual(got, expected) {
			t.Errorf("guardrails %v, messages %q:\n got %+v, %v\nwant %+v", want.Guardrails, want.Messages, got, err, expected)
		}
	}
}

func TestGuardrailOutputMatchesPython(t *testing.T) {
	rules, policies := loadRules(t), golden[Guardrail](t, "guardrail/policies.json")
	for _, want := range golden[struct {
		Guardrails []int
		Text       string
		Result     OutputResult
	}](t, "guardrail/output.json") {
		got, err := rules.CheckOutput(t.Context(), pick(policies, want.Guardrails), want.Text)
		if err != nil || got != want.Result {
			t.Errorf("guardrails %v, text %q:\n got %+v, %v\nwant %+v", want.Guardrails, want.Text, got, err, want.Result)
		}
	}
}

func TestGuardrailToolCallsMatchPython(t *testing.T) {
	rules, policies := loadRules(t), golden[Guardrail](t, "guardrail/policies.json")
	for _, want := range golden[struct {
		Guardrails         []int
		Arguments, Cleaned []string
		Blocked            *OutputResult
	}](t, "guardrail/tool_calls.json") {
		cleaned, blocked, err := rules.CheckToolCalls(t.Context(), pick(policies, want.Guardrails), want.Arguments)
		if err != nil || !slices.Equal(cleaned, want.Cleaned) || !reflect.DeepEqual(blocked, want.Blocked) {
			t.Errorf("guardrails %v, arguments %q:\n got %q, %+v, %v\nwant %q, %+v",
				want.Guardrails, want.Arguments, cleaned, blocked, err, want.Cleaned, want.Blocked)
		}
	}
}

func TestEgressIsTheStrictestOfAllGuardrails(t *testing.T) {
	guardrail := func(external bool, blocked ...string) Guardrail {
		var g Guardrail
		g.Egress.AllowExternalProviders, g.Egress.BlockedModelIDs = external, blocked
		return g
	}
	for _, test := range []struct {
		guardrails []Guardrail
		external   bool
		blocked    map[string]bool
	}{
		{nil, true, map[string]bool{}},
		{[]Guardrail{guardrail(true, "a"), guardrail(true, "a", "b")}, true, map[string]bool{"a": true, "b": true}},
		{[]Guardrail{guardrail(true), guardrail(false, "a")}, false, map[string]bool{"a": true}},
	} {
		if external, blocked := Egress(test.guardrails); external != test.external || !reflect.DeepEqual(blocked, test.blocked) {
			t.Errorf("Egress = %v, %v; want %v, %v", external, blocked, test.external, test.blocked)
		}
	}
}

func TestGuardrailDeniedTopicsNFD(t *testing.T) {
	rules := loadRules(t)
	var g Guardrail
	g.ContentFilter.Enabled, g.ContentFilter.Action = true, ActionBlock
	g.ContentFilter.DeniedTopics = []string{"internal_pricing", norm.NFD.String("du_lịch")}
	for _, text := range []string{norm.NFD.String("GIÁ VỐN NỘI BỘ"), "Du lịch"} {
		got, err := rules.CheckInput(t.Context(), []Guardrail{g}, []Message{{"user", text}})
		if err != nil || got.Code != CodeGuardrailBlocked {
			t.Errorf("CheckInput(%q) = %+v, %v", text, got, err)
		}
	}
}

func TestGuardrailPromptLeakageNFD(t *testing.T) {
	rules := loadRules(t)
	var g Guardrail
	g.OutputGuard.Enabled, g.OutputGuard.BlockPromptLeakage = true, true
	leak := norm.NFD.String("Lời nhắc hệ thống của tôi là")
	if got, err := rules.CheckOutput(t.Context(), []Guardrail{g}, leak); err != nil || !got.Blocked {
		t.Errorf("CheckOutput(%q) = %+v, %v", leak, got, err)
	}
	safe := norm.NFD.String("Đã nhận lời nhắc.")
	if got, err := rules.CheckOutput(t.Context(), []Guardrail{g}, safe); err != nil || got.Content != safe {
		t.Errorf("CheckOutput(%q) = %+v, %v", safe, got, err)
	}
}

func TestCustomRegexIsNeverIgnored(t *testing.T) {
	var g Guardrail
	if err := json.Unmarshal([]byte(`{"content_filter": {"enabled": true, "blocked_regexes": ["ACC-\\d+"]}}`), &g); err != nil {
		t.Fatal(err)
	}
	if _, err := loadRules(t).CheckInput(t.Context(), []Guardrail{g}, []Message{{"user", "hello"}}); !errors.Is(err, ErrCustomRegex) {
		t.Errorf("err = %v; want ErrCustomRegex", err)
	}
}

func TestGuardrailStopsWhenARuleFails(t *testing.T) {
	rules, policies := loadRules(t), golden[Guardrail](t, "guardrail/policies.json")
	broken := slowPattern()
	rules.pii[0].pattern, rules.leakage[0], rules.injection[0] = broken, broken, broken
	text := strings.Repeat("a", 60) + "!"
	for _, guardrails := range [][]Guardrail{policies[:1], policies[:2]} {
		if got, err := rules.CheckInput(t.Context(), guardrails, []Message{{"user", text}}); err == nil || got.Contents != nil {
			t.Errorf("CheckInput = %+v, %v; want an error and no content", got, err)
		}
		if got, err := rules.CheckOutput(t.Context(), guardrails, text); err == nil || got.Content != "" {
			t.Errorf("CheckOutput = %+v, %v; want an error and no content", got, err)
		}
		if got, _, err := rules.CheckToolCalls(t.Context(), guardrails, []string{text}); err == nil || got != nil {
			t.Errorf("CheckToolCalls = %q, %v; want an error and no arguments", got, err)
		}
	}
}
