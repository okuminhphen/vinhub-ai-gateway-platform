// Package routing chọn model cho một request và tính trần token, trần chi phí của từng lượt gọi.
package routing

import (
	"slices"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// Số token đầu ra dùng để ước tính chi phí. Đây không phải trần khi gọi model.
const expectedOutputTokens = 512

// Request là một request đã qua kiểm tra schema và guardrail đầu vào.
type Request struct {
	ID              string
	Messages        []chat.Message
	Options         chat.Options
	MaxOutputTokens *int64
}

// Candidates là các model của một app, xét cho một request.
type Candidates struct {
	config        *runtimeconfig.Config
	at            time.Time
	plans         map[string]callPlan // chỉ có những model gọi được
	providers     map[string]bool     // provider của những model đó
	allowExternal bool
	blocked       map[string]bool
}

// FindCandidates tìm các model gọi được với độ dài đầu vào và số token đầu ra mà người gọi yêu cầu.
func FindCandidates(config *runtimeconfig.Config, inputBound int64, requested *int64, at time.Time) *Candidates {
	allowExternal, blocked := safety.Egress(config.Guardrails)
	found := &Candidates{
		config: config, at: at, plans: map[string]callPlan{}, providers: map[string]bool{},
		allowExternal: allowExternal && config.AllowExternalEgress, blocked: blocked,
	}
	deadline := at.Add(time.Duration(config.Limits.RequestTimeoutMS) * time.Millisecond)
	for i := range config.Models {
		model := &config.Models[i]
		if model.Vendor == "" {
			continue
		}
		if plan, ok := planCall(model, inputBound, requested, config.Limits.MaxCostUSD, at, deadline); ok {
			found.plans[model.ID], found.providers[model.ProviderID] = plan, true
		}
	}
	return found
}

// AvailableModels trả ID các model mà app gọi được lúc này, theo thứ tự chữ cái.
func AvailableModels(config *runtimeconfig.Config, at time.Time) []string {
	return FindCandidates(config, chat.InputTokenBound(nil, chat.Options{}), nil, at).Available()
}

// Available trả ID các model được phép gọi khi người gọi nêu đích danh, theo thứ tự chữ cái.
func (c *Candidates) Available() []string {
	ids := []string{}
	for i := range c.config.Models {
		model := &c.config.Models[i]
		if _, callable := c.plans[model.ID]; callable && !c.blocked[model.ID] && (c.allowExternal || !model.External) &&
			permitted(c.config.Objective.AllowedModelIDs, model.ID) &&
			permitted(c.config.Objective.AllowedProviderIDs, model.ProviderID) {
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

// needs là những gì một request đòi hỏi ở model.
type needs struct {
	inputTokens, outputTokens int64
	tools, structuredOutput   bool
}

func needsOf(request *Request) (needs, error) {
	need := needs{
		outputTokens: expectedOutputTokens, tools: request.Options.UsesTools(),
		structuredOutput: len(request.Options.ResponseFormat) > 0,
	}
	if request.MaxOutputTokens != nil {
		need.outputTokens = min(need.outputTokens, *request.MaxOutputTokens)
	}
	for _, message := range request.Messages {
		need.inputTokens += 4 + estimateTokens(message.Content)
		for _, call := range message.ToolCalls {
			need.inputTokens += estimateTokens(call.Arguments)
			need.tools = true // lịch sử có tool call thì model cũng phải hiểu tool
		}
	}
	if request.Options.UsesTools() {
		tools, err := pyjson.Read(string(request.Options.Tools))
		if err != nil {
			return needs{}, err
		}
		for _, tool := range tools.([]any) {
			need.inputTokens += estimateTokens(pyjson.Repr(tool))
		}
	}
	return need, nil
}

// estimateTokens ước lượng nhanh số token, khoảng bốn ký tự một token và không ít hơn số từ.
func estimateTokens(text string) int64 {
	text = strings.TrimFunc(text, pyjson.IsSpace)
	characters, words := utf8.RuneCountInString(text), len(strings.FieldsFunc(text, pyjson.IsSpace))
	return int64(max((characters+3)/4, words))
}

// exclusion trả lý do model không dùng được cho request, hoặc chuỗi rỗng.
func (c *Candidates) exclusion(model *runtimeconfig.Model, need needs, circuitOpen map[string]bool) string {
	objective, can := &c.config.Objective, &model.Capabilities
	_, callable := c.plans[model.ID]
	switch {
	case c.blocked[model.ID]:
		return "blocked_by_guardrail_policy"
	case circuitOpen[model.ProviderID]:
		return "provider_circuit_open"
	case !c.providers[model.ProviderID]:
		return "provider_not_bound"
	case !callable:
		return "model_not_bound"
	case !c.allowExternal && model.External:
		return "external_egress_denied"
	case !permitted(objective.AllowedModelIDs, model.ID):
		return "not_in_allowed_models"
	case !permitted(objective.AllowedProviderIDs, model.ProviderID):
		return "not_in_allowed_providers"
	case can.Text != nil && !*can.Text:
		return "text_not_supported"
	case need.tools && !can.FunctionCalling:
		return "function_calling_not_supported"
	case need.structuredOutput && !can.StructuredOutput:
		return "structured_output_not_supported"
	case can.ContextWindow != nil && need.inputTokens+need.outputTokens > *can.ContextWindow:
		return "context_window_exceeded"
	case objective.MaxEstimatedCostUSD != nil && c.estimatedCost(model, need).GreaterThan(*objective.MaxEstimatedCostUSD):
		return "estimated_cost_exceeds_budget"
	}
	return ""
}

// estimatedCost ước tính chi phí theo giá lúc này. Chỉ dùng với model gọi được, vì model đó chắc chắn có giá.
func (c *Candidates) estimatedCost(model *runtimeconfig.Model, need needs) decimal.Decimal {
	price := &model.Prices[currentPrice(model.Prices, c.at)]
	cost := price.In.Mul(decimal.NewFromInt(need.inputTokens)).Add(price.Out.Mul(decimal.NewFromInt(need.outputTokens)))
	return cost.Shift(-6).RoundBank(8)
}

// cheapestFirst xếp model theo chi phí ước tính. Python chấm điểm theo chiến lược của policy, nhưng ngoài giá ra các
// model đều có điểm như nhau nên thứ tự luôn là rẻ trước.
func (c *Candidates) cheapestFirst(models []*runtimeconfig.Model, need needs) []*runtimeconfig.Model {
	return slices.SortedStableFunc(slices.Values(models), func(a, b *runtimeconfig.Model) int {
		if order := c.estimatedCost(a, need).Cmp(c.estimatedCost(b, need)); order != 0 {
			return order
		}
		return strings.Compare(a.ID, b.ID)
	})
}
