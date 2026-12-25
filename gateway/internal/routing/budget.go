package routing

import (
	"context"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// callPlan là mức được phép dùng cho một lượt gọi model.
type callPlan struct {
	outputTokens int64
	cost         int64 // phần tỷ USD làm tròn lên, để cộng và so sánh không sai số
}

// planCall tính số token đầu ra lớn nhất mà model được trả, theo giá cao nhất trong khoảng at tới deadline. ok là false khi
// không gọi được model: chưa có giá, hết ngữ cảnh hoặc riêng đầu vào đã vượt trần chi phí.
func planCall(
	model *runtimeconfig.Model, input int64, requested *int64, costLimit decimal.Decimal, at, deadline time.Time,
) (plan callPlan, ok bool) {
	priceIn, priceOut, ok := highestPrice(model.Prices, at, deadline)
	if !ok || model.OutputTokenLimit == nil {
		return callPlan{}, false
	}
	tokens := *model.OutputTokenLimit
	if requested != nil {
		tokens = min(tokens, *requested)
	}
	if model.ContextLimit != nil {
		tokens = min(tokens, *model.ContextLimit-input)
	}
	// Giá tính cho một triệu token, nên giá nhân số token ra phần triệu USD.
	inputCost := priceIn.Mul(decimal.NewFromInt(input))
	remaining := costLimit.Shift(6).Sub(inputCost)
	if remaining.IsNegative() {
		return callPlan{}, false
	}
	if priceOut.IsPositive() {
		affordable, _ := remaining.QuoRem(priceOut, 0)
		tokens = decimal.Min(decimal.NewFromInt(tokens), affordable).IntPart()
	}
	if tokens <= 0 {
		return callPlan{}, false
	}
	cost := inputCost.Add(priceOut.Mul(decimal.NewFromInt(tokens)))
	return callPlan{outputTokens: tokens, cost: cost.Shift(3).Ceil().IntPart()}, true
}

// highestPrice là giá cao nhất trong các giá có hiệu lực ở một lúc nào đó từ at tới deadline. Một giá chưa nhập đủ thì
// không biết model tốn bao nhiêu, nên coi như chưa có giá.
func highestPrice(prices []runtimeconfig.Price, at, deadline time.Time) (in, out decimal.Decimal, ok bool) {
	current := currentPrice(prices, at)
	if current < 0 {
		return in, out, false
	}
	for i := range prices {
		price := &prices[i]
		if i != current && (!price.EffectiveFrom.After(at) || price.EffectiveFrom.After(deadline)) {
			continue
		}
		if price.In == nil || price.Out == nil {
			return in, out, false
		}
		in, out = decimal.Max(in, *price.In), decimal.Max(out, *price.Out)
	}
	return in, out, true
}

// currentPrice là vị trí của giá có hiệu lực gần nhất tính tới at, hoặc -1.
func currentPrice(prices []runtimeconfig.Price, at time.Time) int {
	for i := len(prices) - 1; i >= 0; i-- {
		if !prices[i].EffectiveFrom.After(at) {
			return i
		}
	}
	return -1
}

// Cost là chi phí của một lượt gọi theo giá lúc gọi, kèm mã của giá đó. nil nghĩa là không biết.
func (a *Attempt) Cost() (cost *decimal.Decimal, priceID *int64) {
	index := currentPrice(a.Model.Prices, a.StartedAt)
	if index < 0 {
		return nil, nil
	}
	price := &a.Model.Prices[index]
	if price.In == nil || price.Out == nil {
		return nil, nil
	}
	if a.Usage != nil {
		sum := price.In.Mul(decimal.NewFromInt(a.Usage.PromptTokens)).Add(price.Out.Mul(decimal.NewFromInt(a.Usage.CompletionTokens)))
		sum = sum.Shift(-6) // giá tính cho một triệu token
		cost = &sum
	}
	return cost, price.ID
}

// InputBound là số token đầu vào không thể vượt qua, dù request được gửi ở dạng nào. sanitized là nội dung từng message
// sau guardrail. Mã thay cho PII có thể dài hơn giá trị thật, nên mỗi message lấy bản dài nhất trong bốn bản: gốc, sau
// guardrail và hai bản đó sau khi thay PII.
func InputBound(
	ctx context.Context, rules *safety.Rules, messages []chat.Message, sanitized []string, options chat.Options,
) (int64, error) {
	fromRaw, fromSanitized := rules.NewRequestPII(), rules.NewRequestPII()
	longest := make([]chat.Message, len(messages))
	for i, raw := range messages {
		guarded := raw
		guarded.Content = sanitized[i]
		maskedRaw, _, err := maskMessage(ctx, fromRaw, raw)
		if err != nil {
			return 0, err
		}
		maskedGuarded, _, err := maskMessage(ctx, fromSanitized, guarded)
		if err != nil {
			return 0, err
		}
		longest[i] = raw
		for _, other := range []chat.Message{maskedRaw, guarded, maskedGuarded} {
			if other.Bytes() > longest[i].Bytes() {
				longest[i] = other
			}
		}
	}
	masked, _, err := maskOptions(ctx, fromRaw, options)
	if err != nil {
		return 0, err
	}
	if len(masked.JSON()) > len(options.JSON()) {
		options = masked
	}
	return chat.InputTokenBound(longest, options), nil
}
