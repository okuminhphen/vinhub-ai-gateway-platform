package routing

import (
	"encoding/json"
	"os"
	"slices"
	"testing"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

func readGolden[T any](t *testing.T, name string) []T {
	t.Helper()
	data, err := os.ReadFile("../../testdata/golden/" + name + ".json")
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

func loadRules(t *testing.T) *safety.Rules {
	t.Helper()
	rules, err := safety.Load(time.Second)
	if err != nil {
		t.Fatal(err)
	}
	return rules
}

func TestCallPlanMatchesPython(t *testing.T) {
	for _, want := range readGolden[struct {
		Case             string
		Input            int64
		CostLimit        decimal.Decimal `json:"cost_limit"`
		MaxOutputTokens  *int64          `json:"max_output_tokens"`
		ContextLimit     *int64          `json:"context_limit"`
		OutputTokenLimit *int64          `json:"output_token_limit"`
		Prices           [][3]any
		Plan             *[2]int64
	}](t, "budget/plans") {
		model := runtimeconfig.Model{ContextLimit: want.ContextLimit, OutputTokenLimit: want.OutputTokenLimit}
		for _, item := range want.Prices {
			price := runtimeconfig.Price{EffectiveFrom: now.Add(time.Duration(item[2].(float64)) * time.Millisecond)}
			for i, target := range []**decimal.Decimal{&price.In, &price.Out} {
				if text, ok := item[i].(string); ok {
					amount := decimal.RequireFromString(text)
					*target = &amount
				}
			}
			model.Prices = append(model.Prices, price)
		}
		got, ok := planCall(&model, want.Input, want.MaxOutputTokens, want.CostLimit, now, now.Add(time.Minute))
		if ok != (want.Plan != nil) || ok && [2]int64{got.outputTokens, got.cost} != *want.Plan {
			t.Errorf("%s: got %+v, %v; want %v", want.Case, got, ok, want.Plan)
		}
	}
}

func TestInputBoundMatchesPython(t *testing.T) {
	rules := loadRules(t)
	for i, want := range readGolden[struct {
		Messages  []json.RawMessage
		Sanitized []string
		Options   map[string]json.RawMessage
		Bound     int64
		Needs     []any // số token vào ước tính, có tool, cần đầu ra có cấu trúc
	}](t, "budget/inputs") {
		messages := make([]chat.Message, len(want.Messages))
		for j, raw := range want.Messages {
			messages[j] = readMessage(t, raw)
		}
		options := readOptions(t, want.Options)
		got, err := InputBound(t.Context(), rules, messages, want.Sanitized, options)
		if err != nil || got != want.Bound {
			t.Errorf("case %d: got %d, %v; want %d", i, got, err, want.Bound)
		}
		need, err := needsOf(&Request{Messages: messages, Options: options})
		if got := []any{float64(need.inputTokens), need.tools, need.structuredOutput}; err != nil || !slices.Equal(got, want.Needs) {
			t.Errorf("case %d: needs %v, %v; want %v", i, got, err, want.Needs)
		}
	}
}

func readMessage(t *testing.T, raw json.RawMessage) chat.Message {
	t.Helper()
	var wire struct {
		Role       string
		Content    string
		ToolCallID string `json:"tool_call_id"`
		ToolCalls  []struct {
			ID       string
			Function struct{ Name, Arguments string }
		} `json:"tool_calls"`
	}
	if err := json.Unmarshal(raw, &wire); err != nil {
		t.Fatal(err)
	}
	message := chat.Message{Role: wire.Role, Content: wire.Content, ToolCallID: wire.ToolCallID}
	for _, call := range wire.ToolCalls {
		message.ToolCalls = append(message.ToolCalls, chat.ToolCall{ID: call.ID, Name: call.Function.Name, Arguments: call.Function.Arguments})
	}
	return message
}

// readOptions viết lại tham số theo cách của Python, như tầng HTTP làm với request thật.
func readOptions(t *testing.T, fields map[string]json.RawMessage) chat.Options {
	t.Helper()
	field := func(name string) json.RawMessage {
		if fields[name] == nil {
			return nil
		}
		text, err := pyjson.Format(string(fields[name]))
		if err != nil {
			t.Fatal(err)
		}
		return json.RawMessage(text)
	}
	return chat.Options{
		Tools: field("tools"), ToolChoice: field("tool_choice"),
		ParallelToolCalls: field("parallel_tool_calls"), ResponseFormat: field("response_format"),
	}
}
