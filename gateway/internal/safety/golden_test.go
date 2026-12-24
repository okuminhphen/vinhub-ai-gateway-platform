package safety

import (
	"cmp"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

const goldenNonce = "abcdefghijklmnop"

// golden đọc mẫu do Python sinh ra. Đặt SAFETY_GOLDEN để so với một tập lớn hơn ở thư mục khác.
func golden[T any](t *testing.T, name string) []T {
	t.Helper()
	root := cmp.Or(os.Getenv("SAFETY_GOLDEN"), "../..")
	data, err := os.ReadFile(filepath.Join(root, "testdata/golden", name))
	if err != nil {
		t.Fatal(err)
	}
	var cases []T
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) == 0 {
		t.Fatalf("%s holds no cases", name)
	}
	return cases
}

func loadRules(t testing.TB) *Rules {
	t.Helper()
	rules, err := Load(DefaultMatchTimeout)
	if err != nil {
		t.Fatal(err)
	}
	return rules
}

func TestMaskingMatchesPython(t *testing.T) {
	rules := loadRules(t)
	for _, want := range golden[struct {
		Text, Masked, Tokens string
		Count                int
	}](t, "safety/pii.json") {
		masked, count, err := rules.Redact(t.Context(), want.Text)
		if err != nil || masked != want.Masked || count != want.Count {
			t.Errorf("Redact(%q) = %q, %d, %v; want %q, %d", want.Text, masked, count, err, want.Masked, want.Count)
		}
		tokens, count, err := rules.requestPII(goldenNonce).Mask(t.Context(), want.Text)
		if err != nil || tokens != want.Tokens || count != want.Count {
			t.Errorf("Mask(%q) = %q, %d, %v; want %q, %d", want.Text, tokens, count, err, want.Tokens, want.Count)
		}
	}
}

func TestPublishingMatchesPython(t *testing.T) {
	rules := loadRules(t)
	for _, want := range golden[struct {
		Texts, Tokens []string
		Answer        string
		Published     map[ResponseFilter]*string
	}](t, "safety/conversation.json") {
		pii := rules.requestPII(goldenNonce)
		for i, text := range want.Texts {
			if tokens, _, err := pii.Mask(t.Context(), text); err != nil || tokens != want.Tokens[i] {
				t.Errorf("Mask(%q) = %q, %v; want %q", text, tokens, err, want.Tokens[i])
			}
		}
		for filter, published := range want.Published {
			got, err := pii.Publish(t.Context(), want.Answer, filter)
			if published == nil {
				if !errors.Is(err, ErrUnsafeContent) || got != "" {
					t.Errorf("Publish(%q, %s) = %q, %v; want it to be refused", want.Answer, filter, got, err)
				}
			} else if err != nil || got != *published {
				t.Errorf("Publish(%q, %s) = %q, %v; want %q", want.Answer, filter, got, err, *published)
			}
		}
	}
}

func TestToolArgumentsMatchPython(t *testing.T) {
	rules := loadRules(t)
	for _, want := range golden[struct {
		Arguments, Masked string
		Count             int
	}](t, "safety/arguments.json") {
		masked, count, err := rules.requestPII(goldenNonce).MaskArguments(t.Context(), want.Arguments)
		if err != nil || masked != want.Masked || count != want.Count {
			t.Errorf("MaskArguments(%q) = %q, %d, %v; want %q, %d", want.Arguments, masked, count, err, want.Masked, want.Count)
		}
	}
}

func TestInjectionFlagsMatchPython(t *testing.T) {
	rules := loadRules(t)
	for _, want := range golden[struct{ Texts, Flags []string }](t, "safety/injection.json") {
		flags, err := rules.DetectInjection(t.Context(), want.Texts)
		if err != nil || !slices.Equal(flags, want.Flags) {
			t.Errorf("DetectInjection(%q) = %q, %v; want %q", want.Texts, flags, err, want.Flags)
		}
	}
}
