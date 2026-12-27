// Package trace ghi metadata của từng request để FastAPI lưu vào PostgreSQL. Trace không chứa prompt, câu trả lời hay key.
package trace

import (
	"encoding/json"
	"time"

	"github.com/shopspring/decimal"
)

// Record là trace của một request. Tên trường và giá trị cho phép theo RequestTrace trong src/models/observability.py.
type Record struct {
	ID               string           `json:"id"`
	ApplicationID    string           `json:"application_id"`
	CreatedAt        time.Time        `json:"created_at"`
	Status           string           `json:"status"` // success, error hoặc cancelled
	ErrorCode        string           `json:"error_code,omitempty"`
	Routing          *Routing         `json:"routing"` // nil khi chưa gọi model nào
	Classification   *Classification  `json:"classification,omitempty"`
	Attempts         []Attempt        `json:"attempts,omitempty"`
	Usage            *Usage           `json:"usage"`
	EstimatedCostUSD *decimal.Decimal `json:"estimated_cost_usd"` // nil khi có lượt gọi chưa biết chi phí
	LatencyMS        int64            `json:"latency_ms"`
	FallbackUsed     bool             `json:"fallback_used"`
	PIIMaskedCount   *int             `json:"pii_masked_count"`
	SafetyFlags      []string         `json:"safety_flags,omitempty"`
	RoutingDecision  json.RawMessage  `json:"routing_decision,omitempty"`
	Cache
}

// Cache cho biết request có dùng cache phản hồi không, và vì sao không.
type Cache struct {
	Status          string  `json:"cache,omitempty"`
	BypassReason    *string `json:"cache_bypass_reason"`
	SourceRequestID *string `json:"cache_source_request_id"`
}

// Classification giữ kết quả phân loại của trace nguồn nếu cache có lưu.
type Classification struct {
	TaskType   string   `json:"task_type"`
	Difficulty string   `json:"difficulty"`
	Confidence *float64 `json:"confidence"`
}

// Routing là model được chọn và lý do.
type Routing struct {
	SelectedModel    string   `json:"selected_model"`
	ActualModel      *string  `json:"actual_model"` // nil khi request thất bại
	PolicyVersion    string   `json:"policy_version"`
	Reason           string   `json:"reason"`
	FallbackModels   []string `json:"fallback_models"`
	DifficultySource *string  `json:"difficulty_source"`
}

// Attempt là một lượt gọi model.
type Attempt struct {
	ModelID          string           `json:"model_id"`
	Number           int              `json:"attempt_number"` // từ 1
	DispatchedAt     time.Time        `json:"dispatched_at"`
	Status           string           `json:"status"`
	LatencyMS        int64            `json:"latency_ms"`
	Usage            *Usage           `json:"usage"`
	EstimatedCostUSD *decimal.Decimal `json:"estimated_cost_usd"`
	ErrorCode        string           `json:"error_code,omitempty"`
	PriceID          *int64           `json:"model_price_id"`
}

// Usage là số token hãng tính tiền.
type Usage struct {
	PromptTokens     int64 `json:"prompt_tokens"`
	CompletionTokens int64 `json:"completion_tokens"`
	TotalTokens      int64 `json:"total_tokens"`
}
