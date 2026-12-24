package runtimeconfig

import (
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/safety"
)

// UnsafeRules là lý do Go tự thêm khi luật an toàn trong gói khác với luật mà Go đang chạy.
const UnsafeRules = "safety_rules"

// Config là gói cấu hình của một app. Tên trường theo GatewayConfig trong src/models/internal_gateway.py; trường nào
// Gateway chưa dùng thì chưa khai báo. Nhiều request dùng chung một gói nên không được sửa sau khi đọc.
type Config struct {
	LoadedAt        time.Time `json:"loaded_at"`
	CacheVersionKey string    `json:"cache_version_key"`
	CacheVersion    string    `json:"cache_version"`
	// Có phần tử nào thì request của app này phải chuyển sang FastAPI.
	Unsupported []string `json:"unsupported"`
	SafetyRules struct {
		SHA256 string `json:"patterns_sha256"`
	} `json:"safety_rules"`
	AllowExternalEgress bool `json:"allow_external_egress"`
	Limits              struct {
		RequestTimeoutMS int64           `json:"request_timeout_ms"`
		MaxCostUSD       decimal.Decimal `json:"max_cost_usd"`
	} `json:"limits"`
	Objective struct {
		AllowedModelIDs    []string `json:"allowed_model_ids"`
		AllowedProviderIDs []string `json:"allowed_provider_ids"`
	} `json:"objective"`
	Guardrails []safety.Guardrail `json:"guardrails"`
	Models     []Model            `json:"models"`
}

// Model là một model đang bật trong catalog.
type Model struct {
	ID         string `json:"id"`
	ProviderID string `json:"provider_id"`
	External   bool   `json:"external"`
	// Rỗng nghĩa là app này không gọi được model.
	Vendor           string  `json:"vendor"`
	ContextLimit     *int64  `json:"context_limit"`
	OutputTokenLimit *int64  `json:"output_token_limit"`
	Prices           []Price `json:"prices"` // xếp theo thời điểm hiệu lực
}

// Price là giá USD cho một triệu token, có hiệu lực từ EffectiveFrom. Thiếu một trong hai giá thì chưa dùng được.
type Price struct {
	In            *decimal.Decimal `json:"price_in"`
	Out           *decimal.Decimal `json:"price_out"`
	EffectiveFrom time.Time        `json:"effective_from"`
}
