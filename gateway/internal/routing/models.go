// Package routing chọn model cho một request từ gói cấu hình của app.
package routing

import (
	"slices"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// envelopeTokens là phần đóng gói của một request chưa có message nào, giống input_token_bound của Python.
const envelopeTokens = 64

var priceScale = decimal.New(1, 6) // giá tính cho một triệu token

// AvailableModels trả ID các model mà app gọi được lúc này, theo thứ tự chữ cái.
func AvailableModels(config *runtimeconfig.Config, at time.Time) []string {
	allowExternal, blocked := safety.Egress(config.Guardrails)
	allowExternal = allowExternal && config.AllowExternalEgress
	deadline := at.Add(time.Duration(config.Limits.RequestTimeoutMS) * time.Millisecond)
	ids := []string{}
	for i := range config.Models {
		model := &config.Models[i]
		if model.Vendor != "" && permitted(config.Objective.AllowedModelIDs, model.ID) &&
			permitted(config.Objective.AllowedProviderIDs, model.ProviderID) && !blocked[model.ID] &&
			(allowExternal || !model.External) &&
			outputBudget(model, envelopeTokens, config.Limits.MaxCostUSD, at, deadline) > 0 {
			ids = append(ids, model.ID)
		}
	}
	slices.Sort(ids)
	return ids
}

// permitted coi danh sách rỗng là không giới hạn.
func permitted(allowed []string, id string) bool {
	return len(allowed) == 0 || slices.Contains(allowed, id)
}

// outputBudget là số token đầu ra lớn nhất mà model được trả, tính theo giá cao nhất trong khoảng at tới deadline.
// 0 nghĩa là không gọi được model: chưa có giá, hết ngữ cảnh hoặc riêng đầu vào đã vượt trần chi phí.
func outputBudget(model *runtimeconfig.Model, input int64, costLimit decimal.Decimal, at, deadline time.Time) int64 {
	if model.OutputTokenLimit == nil {
		return 0
	}
	current := -1
	for i := range model.Prices {
		if !model.Prices[i].EffectiveFrom.After(at) {
			current = i
		}
	}
	if current < 0 {
		return 0
	}
	var priceIn, priceOut decimal.Decimal
	for i := range model.Prices {
		price := &model.Prices[i]
		if i != current && (!price.EffectiveFrom.After(at) || price.EffectiveFrom.After(deadline)) {
			continue
		}
		if price.In == nil || price.Out == nil {
			return 0
		}
		priceIn, priceOut = decimal.Max(priceIn, *price.In), decimal.Max(priceOut, *price.Out)
	}
	tokens := *model.OutputTokenLimit
	if model.ContextLimit != nil {
		tokens = min(tokens, *model.ContextLimit-input)
	}
	remaining := costLimit.Mul(priceScale).Sub(priceIn.Mul(decimal.NewFromInt(input)))
	if remaining.IsNegative() {
		return 0
	}
	if priceOut.IsPositive() {
		affordable, _ := remaining.QuoRem(priceOut, 0)
		tokens = decimal.Min(decimal.NewFromInt(tokens), affordable).IntPart()
	}
	return max(tokens, 0)
}
