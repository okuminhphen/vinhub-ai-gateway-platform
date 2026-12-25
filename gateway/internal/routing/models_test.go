package routing

import (
	"strings"
	"testing"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

var now = time.Date(2026, 12, 24, 10, 0, 0, 0, time.UTC)

func price(in, out string, from time.Duration) runtimeconfig.Price {
	price := runtimeconfig.Price{EffectiveFrom: now.Add(from)}
	for text, target := range map[string]**decimal.Decimal{"in " + in: &price.In, "out " + out: &price.Out} {
		if _, value, _ := strings.Cut(text, " "); value != "" {
			parsed := decimal.RequireFromString(value)
			*target = &parsed
		}
	}
	return price
}

func model(id string, prices ...runtimeconfig.Price) runtimeconfig.Model {
	limit := int64(4096)
	if prices == nil {
		prices = []runtimeconfig.Price{price("1", "2", -time.Hour)}
	}
	return runtimeconfig.Model{ID: id, ProviderID: "p-" + id, External: true, Vendor: "openai", OutputTokenLimit: &limit, Prices: prices}
}

func TestAvailableModels(t *testing.T) {
	guard := func(external bool, blocked ...string) safety.Guardrail {
		var guardrail safety.Guardrail
		guardrail.Egress.AllowExternalProviders, guardrail.Egress.BlockedModelIDs = external, blocked
		return guardrail
	}
	for name, test := range map[string]struct {
		change func(*runtimeconfig.Config)
		want   string
	}{
		"all, sorted":              {func(*runtimeconfig.Config) {}, "a b c"},
		"allowed models":           {func(c *runtimeconfig.Config) { c.Objective.AllowedModelIDs = []string{"c", "a", "x"} }, "a c"},
		"allowed providers":        {func(c *runtimeconfig.Config) { c.Objective.AllowedProviderIDs = []string{"p-b"} }, "b"},
		"not callable":             {func(c *runtimeconfig.Config) { c.Models[0].Vendor = "" }, "a b"},
		"no egress":                {func(c *runtimeconfig.Config) { c.AllowExternalEgress = false }, ""},
		"no egress, own model":     {func(c *runtimeconfig.Config) { c.AllowExternalEgress, c.Models[1].External = false, false }, "a"},
		"guardrail stops egress":   {func(c *runtimeconfig.Config) { c.Guardrails = []safety.Guardrail{guard(true), guard(false)} }, ""},
		"guardrails block a model": {func(c *runtimeconfig.Config) { c.Guardrails = []safety.Guardrail{guard(true, "a"), guard(true, "c")} }, "b"},
		"no price":                 {func(c *runtimeconfig.Config) { c.Models[2].Prices = nil }, "a c"},
	} {
		config := &runtimeconfig.Config{AllowExternalEgress: true, Models: []runtimeconfig.Model{model("c"), model("a"), model("b")}}
		config.Limits.MaxCostUSD, config.Limits.RequestTimeoutMS = decimal.RequireFromString("0.1"), 60_000
		test.change(config)
		if got := strings.Join(AvailableModels(config, now), " "); got != test.want {
			t.Errorf("%s: %q; want %q", name, got, test.want)
		}
	}
}

// Giá trị mong đợi tính bằng _token_plan của Python.
func TestOutputBudget(t *testing.T) {
	roomy, tight := int64(1000), int64(64)
	for name, test := range map[string]struct {
		model runtimeconfig.Model
		cost  string
		want  int64
	}{
		"model limit":              {model("m"), "0.1", 4096},
		"cost limit":               {model("m", price("0.05", "0.40", -time.Hour)), "0.0005", 1242},
		"exactly the input":        {model("m", price("1", "2", -time.Hour)), "0.000064", 0},
		"one token left":           {model("m", price("1", "2", -time.Hour)), "0.000066", 1},
		"input costs too much":     {model("m", price("1", "2", -time.Hour)), "0.00006", 0},
		"free output":              {model("m", price("1", "0", -time.Hour)), "0.000064", 4096},
		"no price yet":             {model("m", price("1", "2", time.Millisecond)), "0.1", 0},
		"price starts now":         {model("m", price("1", "2", 0)), "0.1", 4096},
		"latest price counts":      {model("m", price("9", "9", -2*time.Hour), price("1", "2", -time.Hour)), "0.0005", 218},
		"price rises meanwhile":    {model("m", price("1", "2", -time.Hour), price("1", "4", time.Minute)), "0.0005", 109},
		"price drops meanwhile":    {model("m", price("1", "4", -time.Hour), price("1", "2", time.Minute)), "0.0005", 109},
		"price rises later":        {model("m", price("1", "2", -time.Hour), price("1", "4", time.Minute+1)), "0.0005", 218},
		"incomplete price":         {model("m", price("1", "", -time.Hour)), "0.1", 0},
		"incomplete price is next": {model("m", price("1", "2", -time.Hour), price("", "2", time.Second)), "0.1", 0},
		"context limit":            {func() runtimeconfig.Model { m := model("m"); m.ContextLimit = &roomy; return m }(), "0.1", 936},
		"no context left":          {func() runtimeconfig.Model { m := model("m"); m.ContextLimit = &tight; return m }(), "0.1", 0},
		"no output limit":          {func() runtimeconfig.Model { m := model("m"); m.OutputTokenLimit = nil; return m }(), "0.1", 0},
	} {
		if got := outputBudget(&test.model, chat.InputTokenBound(nil, chat.Options{}), decimal.RequireFromString(test.cost), now, now.Add(time.Minute)); got != test.want {
			t.Errorf("%s: %d; want %d", name, got, test.want)
		}
	}
}
