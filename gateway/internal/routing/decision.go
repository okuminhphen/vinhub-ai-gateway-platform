package routing

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/shopspring/decimal"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
)

// Source cho biết model được chọn bằng cách nào.
type Source string

// Các cách chọn model cho request "auto".
const (
	SourceRouter   Source = "irt_router"
	SourceToolLoop Source = "tool_loop"
	SourceSingle   Source = "single_candidate"
	SourceFallback Source = "deterministic_fallback"
)

const strategyPrefix = "irt_router_v3:"

// Mỗi hãng một provider (migration 027). Router chỉ chọn model của các provider này.
var routerProviders = map[string]bool{
	"irt_openai": true, "irt_google": true, "irt_anthropic": true, "irt_deepseek": true, "irt_alibaba": true,
}

// Decision là model được chọn cho một request, kèm lý do. Tên trường theo FinalRoutingDecision trong
// src/services/smart_routing/contracts.py, vì dashboard đọc trực tiếp từ trace.
type Decision struct {
	RequestID        string      `json:"request_id"`
	ApplicationID    string      `json:"application_id"`
	Strategy         string      `json:"strategy"`
	SelectedModel    string      `json:"selected_model"`
	SelectedProvider string      `json:"selected_provider"`
	FallbackModels   []string    `json:"fallback_models"`
	Detail           Detail      `json:"decision"`
	Reasons          []string    `json:"decision_reasons"`
	Excluded         []Exclusion `json:"excluded_models"`
	RoutingLatencyMS int64       `json:"routing_latency_ms"`
	Status           string      `json:"status"`
}

// Detail là số liệu đứng sau một quyết định.
type Detail struct {
	Source                 Source             `json:"source"`
	SelectionProbability   *float64           `json:"selection_probability"`
	CandidateProbabilities map[string]float64 `json:"candidate_probabilities"`
	CandidateCount         int                `json:"candidate_count"`
	EligibleModels         []string           `json:"eligible_models"`
	PolicyVersion          string             `json:"policy_version"`
	EstimatedCostUSD       decimal.Decimal    `json:"estimated_cost_usd"`
}

// Exclusion là một model bị loại và mã lý do.
type Exclusion struct {
	ModelID string `json:"model_id"`
	Reason  string `json:"reason"`
}

// NoModelError báo rằng mọi model đều bị loại.
type NoModelError struct{ Excluded []Exclusion }

// Error đếm model theo lý do, không nêu tên model.
func (e *NoModelError) Error() string {
	counts, parts := e.Counts(), []string{}
	for _, excluded := range e.Excluded {
		if count, ok := counts[excluded.Reason]; ok {
			parts = append(parts, fmt.Sprintf("%d excluded by %s", count, excluded.Reason))
			delete(counts, excluded.Reason)
		}
	}
	if len(parts) == 0 {
		return "No eligible model: no registered model satisfies the request and application policy"
	}
	return "No eligible model: " + strings.Join(parts, ", ")
}

// Counts là số model bị loại theo từng lý do.
func (e *NoModelError) Counts() map[string]int {
	counts := map[string]int{}
	for _, excluded := range e.Excluded {
		counts[excluded.Reason]++
	}
	return counts
}

// draft là dữ liệu dùng chung khi lập quyết định cho một request.
type draft struct {
	*Candidates
	request  *Request
	need     needs
	eligible []*runtimeconfig.Model
	excluded []Exclusion
}

// Decide chọn model cho request "auto". circuitOpen là các provider đang bị ngắt mạch. Router lỗi thì vẫn có quyết định.
// Lỗi trả về là *NoModelError, hoặc lỗi của ctx khi người gọi đã bỏ đi.
func (r *Router) Decide(
	ctx context.Context, candidates *Candidates, request *Request, circuitOpen map[string]bool,
) (*Decision, error) {
	need, err := needsOf(request)
	if err != nil {
		return nil, err
	}
	d := &draft{Candidates: candidates, request: request, need: need}
	d.filter(circuitOpen)
	switch {
	case len(d.eligible) == 0:
		return nil, &NoModelError{Excluded: d.excluded}
	case d.toolLoopModel() != nil:
		return d.keepModel(d.toolLoopModel()), nil
	case len(d.eligible) == 1:
		return d.onlyModel(d.eligible[0]), nil
	}

	asking, cancel := context.WithTimeout(ctx, r.Timeout)
	defer cancel()
	decision, err := r.ask(asking, d)
	if err == nil {
		return decision, nil
	}
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	r.Logger.WarnContext(ctx, "IRT router unavailable, using the default model", slog.String("request_id", request.ID),
		slog.String("application_id", d.config.ApplicationID), slog.String("reason", err.Error()))
	return d.withoutRouter(r.DefaultModel, err), nil
}

// filter tách model hợp lệ khỏi model bị loại. Model ngoài danh sách provider của router được ghi sau cùng.
func (d *draft) filter(circuitOpen map[string]bool) {
	var outside []Exclusion
	for i := range d.config.Models {
		model := &d.config.Models[i]
		if reason := d.exclusion(model, d.need, circuitOpen); reason != "" {
			d.excluded = append(d.excluded, Exclusion{model.ID, reason})
		} else if !routerProviders[model.ProviderID] {
			outside = append(outside, Exclusion{model.ID, "not_in_router_model_list"})
		} else {
			d.eligible = append(d.eligible, model)
		}
	}
	d.excluded = append(d.excluded, outside...)
}

// ask hỏi router. Lỗi trả về là lý do ghi vào trace.
func (r *Router) ask(ctx context.Context, d *draft) (*Decision, error) {
	catalog, err := r.models(ctx)
	if err != nil {
		return nil, err
	}
	byAPIName := map[string]*runtimeconfig.Model{}
	for _, model := range d.eligible {
		if byAPIName[model.Name] == nil {
			byAPIName[model.Name] = model
		}
	}
	known, apiNames := map[string]*runtimeconfig.Model{}, []string{}
	var names []string // tên theo sổ của router, rẻ trước
	for _, name := range catalog.names {
		if model := byAPIName[catalog.apiNames[name]]; model != nil {
			known[name] = model
			names, apiNames = append(names, name), append(apiNames, model.Name)
		}
	}
	for _, model := range d.eligible {
		if !slices.Contains(apiNames, model.Name) {
			d.excluded = append(d.excluded, Exclusion{model.ID, "unknown_to_router"})
		}
	}
	switch len(names) {
	case 0:
		return nil, failedNoCandidate
	case 1:
		return d.onlyModel(known[names[0]]), nil
	}

	messages, options, err := r.redacted(ctx, d.request)
	if errors.Is(err, context.DeadlineExceeded) {
		return nil, failedDeadline
	}
	if err != nil {
		return nil, failedRequest
	}
	objective, limits := &d.config.Objective, &d.config.Limits
	body := &routeRequest{
		Model: "auto", Messages: messages, Candidates: apiNames, Mode: r.modeFor(objective.Strategy),
		Tools: options.Tools, ToolChoice: options.ToolChoice, ResponseFormat: options.ResponseFormat,
		Tau: objective.MinSelectionProbability, Metadata: routeMetadata{MaxLatencyMS: limits.AttemptTimeoutMS},
	}
	if limit := objective.MaxEstimatedCostUSD; limit != nil {
		body.Metadata.MaxCostUSD = json.Number(limit.String())
	}
	started := time.Now()
	answer, err := r.route(ctx, body)
	if err != nil {
		return nil, err
	}
	latency := time.Since(started)
	if known[answer.Model] == nil {
		return nil, failedUnknownModel
	}

	// Model hợp lệ mà router không đưa vào chuỗi, ví dụ vì vượt trần giá, vẫn được thử sau cùng.
	var others []string
	for _, name := range slices.Concat(answer.FallbackChain, names) {
		if model := known[name]; name != answer.Model && model != nil && !slices.Contains(others, model.ID) {
			others = append(others, model.ID)
		}
	}
	mode := body.Mode
	if answer.Mode != "" {
		mode = answer.Mode
	}
	strategy := mode
	if body.Tau != nil && answer.Tau != nil {
		strategy += ":tau=" + strconv.FormatFloat(*answer.Tau, 'g', 6, 64)
	}
	decision := d.choose(SourceRouter, strategy, known[answer.Model], others)
	decision.RoutingLatencyMS = latency.Milliseconds()
	decision.Detail.CandidateCount = len(names)
	for _, name := range names {
		if probability, ok := answer.Probabilities[name]; ok {
			decision.Detail.CandidateProbabilities[known[name].ID] = round6(probability)
		}
	}
	if probability, ok := answer.Probabilities[answer.Model]; ok {
		probability = round6(min(max(probability, 0), 1))
		decision.Detail.SelectionProbability = &probability
	}
	reason, onError := firstCharacters(answer.Reason, 300), "On error: next model in the router's fallback chain"
	if reason == "" {
		reason = "Router decision"
	}
	if fallbacks := decision.FallbackModels; len(fallbacks) > 0 && slices.Contains(objective.ExplicitFallbackModels, fallbacks[0]) {
		onError = "On error: prefer the policy’s eligible fallback models"
	}
	decision.Reasons = []string{
		d.eligibleReason(),
		fmt.Sprintf("IRT router v3 scored %d models, mode=%s", len(names), mode),
		fmt.Sprintf("Provider attempt time limit: %d ms", limits.AttemptTimeoutMS),
		reason, onError,
	}
	return decision, nil
}

// modeFor là chế độ của router: cấu hình ROUTER_MODE được ưu tiên hơn chiến lược của policy.
func (r *Router) modeFor(strategy string) string {
	switch {
	case r.Mode != "":
		return r.Mode
	case strategy == "cost_optimized":
		return "tiet_kiem"
	case strategy == "quality_optimized":
		return "dam_bao"
	}
	return "can_bang"
}

// onlyModel dùng khi chỉ còn một model, không cần hỏi router.
func (d *draft) onlyModel(model *runtimeconfig.Model) *Decision {
	decision := d.choose(SourceSingle, "single_candidate", model, nil)
	decision.Detail.EligibleModels = []string{model.ID}
	decision.Reasons = []string{"Only one model satisfied the routing constraints"}
	return decision
}

// keepModel giữ model đã gọi tool khi ứng dụng gửi kết quả tool về.
func (d *draft) keepModel(model *runtimeconfig.Model) *Decision {
	decision := d.choose(SourceToolLoop, "tool_loop", model, modelIDs(d.cheapestFirst(d.eligible, d.need)))
	decision.Reasons = []string{"Tool results continue an unfinished task; kept the model that made the call"}
	return decision
}

// withoutRouter dùng model mặc định rồi tới các model còn lại, rẻ trước.
func (d *draft) withoutRouter(defaultModel string, cause error) *Decision {
	ranked := d.cheapestFirst(d.eligible, d.need)
	selected, reason := ranked[0], "Default model not eligible; used cost/latency ranking"
	for _, model := range d.eligible {
		if defaultModel != "" && (model.ID == defaultModel || model.Name == defaultModel) {
			selected, reason = model, "Used ROUTER_DEFAULT_MODEL "+model.ID
			break
		}
	}
	decision := d.choose(SourceFallback, "router_unavailable", selected, modelIDs(ranked))
	decision.Status = "fallback"
	decision.Detail.CandidateCount = len(d.eligible)
	decision.Reasons = []string{d.eligibleReason(), fmt.Sprintf("IRT router unavailable (%s)", cause), reason}
	return decision
}

func (d *draft) eligibleReason() string {
	return fmt.Sprintf("%d eligible models of the router's list after hard filters", len(d.eligible))
}

// choose lập quyết định dùng selected, sau đó tới others. Model dự phòng mà policy nêu tên được đưa lên trước.
func (d *draft) choose(source Source, strategy string, selected *runtimeconfig.Model, others []string) *Decision {
	fallbacks := []string{}
	for _, id := range slices.Concat(d.config.Objective.ExplicitFallbackModels, others) {
		if id != selected.ID && slices.Contains(others, id) && !slices.Contains(fallbacks, id) {
			fallbacks = append(fallbacks, id)
		}
	}
	return &Decision{
		RequestID: d.request.ID, ApplicationID: d.config.ApplicationID, Strategy: strategyPrefix + strategy,
		SelectedModel: selected.ID, SelectedProvider: selected.ProviderID, FallbackModels: fallbacks,
		Detail: Detail{
			Source: source, CandidateProbabilities: map[string]float64{}, CandidateCount: 1,
			EligibleModels: modelIDs(d.eligible), PolicyVersion: d.config.PolicyVersion,
			EstimatedCostUSD: d.estimatedCost(selected, d.need),
		},
		Excluded: append([]Exclusion{}, d.excluded...), Status: "success",
	}
}

func modelIDs(models []*runtimeconfig.Model) []string {
	ids := make([]string, len(models))
	for i, model := range models {
		ids[i] = model.ID
	}
	return ids
}

var toolLoopID = regexp.MustCompile(`^gw_([0-9a-f]{12})_`)

// toolLoopModel là model đã gọi tool mà request đang gửi kết quả về, hoặc nil. Dấu của model nằm trong ID tool call nên
// Gateway không phải lưu gì giữa hai request.
func (d *draft) toolLoopModel() *runtimeconfig.Model {
	last := d.request.Messages[len(d.request.Messages)-1]
	found := toolLoopID.FindStringSubmatch(last.ToolCallID)
	if last.Role != "tool" || found == nil {
		return nil
	}
	for _, model := range d.eligible {
		if modelTag(model.ID) == found[1] {
			return model
		}
	}
	return nil
}

// TagToolCalls gắn dấu của model vào ID tool call. Dấu là mã băm nên không lộ tên model.
func TagToolCalls(calls []chat.ToolCall, modelID string) []chat.ToolCall {
	tagged := slices.Clone(calls)
	for i := range tagged {
		tagged[i].ID = "gw_" + modelTag(modelID) + "_" + tagged[i].ID
	}
	return tagged
}

func modelTag(modelID string) string {
	sum := sha256.Sum256([]byte(modelID))
	return hex.EncodeToString(sum[:])[:12]
}

// round6 làm tròn như round(value, 6) của Python.
func round6(value float64) float64 {
	rounded, _ := strconv.ParseFloat(strconv.FormatFloat(value, 'f', 6, 64), 64) // đọc lại số vừa viết nên không lỗi
	return rounded
}

func firstCharacters(text string, count int) string {
	characters := []rune(text)
	return string(characters[:min(count, len(characters))])
}
