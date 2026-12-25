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
	ApplicationID   string    `json:"application_id"`
	LoadedAt        time.Time `json:"loaded_at"`
	CacheVersionKey string    `json:"cache_version_key"`
	CacheVersion    string    `json:"cache_version"`
	// Có phần tử nào thì request của app này phải chuyển sang FastAPI.
	Unsupported []string `json:"unsupported"`
	SafetyRules struct {
		SHA256 string `json:"patterns_sha256"`
	} `json:"safety_rules"`
	PolicyVersion       string `json:"policy_version"`
	AllowExternalEgress bool   `json:"allow_external_egress"`
	Limits              struct {
		MaxInputTokens   int64           `json:"max_input_tokens"`
		RequestTimeoutMS int64           `json:"request_timeout_ms"`
		AttemptTimeoutMS int64           `json:"attempt_timeout_ms"`
		MaxCostUSD       decimal.Decimal `json:"max_cost_usd"`
	} `json:"limits"`
	Objective Objective `json:"objective"`
	// Loại lỗi được phép chuyển sang model dự phòng.
	FallbackOn []string `json:"fallback_on"`
	// "block" thì từ chối request nghi có prompt injection. Chỉ dùng khi app chưa gắn guardrail nào.
	InjectionAction   string             `json:"injection_action"`
	ResponsePIIFilter string             `json:"response_pii_filter"`
	Guardrails        []safety.Guardrail `json:"guardrails"`
	Models            []Model            `json:"models"`
}

// Objective là cách policy muốn chọn model. Danh sách model hoặc provider rỗng nghĩa là không giới hạn.
type Objective struct {
	Strategy                string           `json:"strategy"`
	AllowedModelIDs         []string         `json:"allowed_model_ids"`
	AllowedProviderIDs      []string         `json:"allowed_provider_ids"`
	MaxEstimatedCostUSD     *decimal.Decimal `json:"max_estimated_cost_usd"`
	MinSelectionProbability *float64         `json:"min_selection_probability"`
	ExplicitFallbackModels  []string         `json:"explicit_fallback_models"`
}

// Model là một model đang bật trong catalog.
type Model struct {
	ID         string `json:"id"`
	Name       string `json:"model_name"` // tên trong API của hãng
	ProviderID string `json:"provider_id"`
	External   bool   `json:"external"`
	// Rỗng nghĩa là app này không gọi được model.
	Vendor string `json:"vendor"`
	// Tên biến môi trường hoặc mã của key do Admin lưu. Rỗng khi Vendor rỗng.
	SecretRef        string       `json:"secret_ref"`
	ContextLimit     *int64       `json:"context_limit"`
	OutputTokenLimit *int64       `json:"output_token_limit"`
	Capabilities     Capabilities `json:"capabilities"`
	Prices           []Price      `json:"prices"` // xếp theo thời điểm hiệu lực
}

// Capabilities là khả năng đã kiểm chứng của model. Tool và đầu ra có cấu trúc chưa biết thì coi như không có.
type Capabilities struct {
	Text             *bool  `json:"text"`
	FunctionCalling  bool   `json:"function_calling"`
	StructuredOutput bool   `json:"structured_output"`
	ContextWindow    *int64 `json:"context_window"`
}

// Price là giá USD cho một triệu token, có hiệu lực từ EffectiveFrom. Thiếu một trong hai giá thì chưa dùng được.
type Price struct {
	ID            *int64           `json:"id"`
	In            *decimal.Decimal `json:"price_in"`
	Out           *decimal.Decimal `json:"price_out"`
	EffectiveFrom time.Time        `json:"effective_from"`
}
