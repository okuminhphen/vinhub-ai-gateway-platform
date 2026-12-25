package routing

import (
	"strings"
	"testing"
	"time"

	"github.com/shopspring/decimal"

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
