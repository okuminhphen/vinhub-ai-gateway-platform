// Package routing chọn model cho một request từ gói cấu hình của app.
package routing

import (
	"slices"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// AvailableModels trả ID các model mà app gọi được lúc này, theo thứ tự chữ cái.
func AvailableModels(config *runtimeconfig.Config, at time.Time) []string {
	allowExternal, blocked := safety.Egress(config.Guardrails)
	allowExternal = allowExternal && config.AllowExternalEgress
	deadline := at.Add(time.Duration(config.Limits.RequestTimeoutMS) * time.Millisecond)
	emptyInput := chat.InputTokenBound(nil, chat.Options{})
	ids := []string{}
	for i := range config.Models {
		model := &config.Models[i]
		_, affordable := planCall(model, emptyInput, nil, config.Limits.MaxCostUSD, at, deadline)
		if affordable && model.Vendor != "" && permitted(config.Objective.AllowedModelIDs, model.ID) &&
			permitted(config.Objective.AllowedProviderIDs, model.ProviderID) && !blocked[model.ID] &&
			(allowExternal || !model.External) {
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
