package routing

import (
	"context"
	"log/slog"
	"net/http"
	"time"
)

// Số request được báo độ trễ cùng lúc. Router chậm thì bỏ bớt số đo thay vì giữ thêm bộ nhớ.
const maxPendingReports = 100

var latencyEndpoint = endpoint{http.MethodPost, "latency", "invalid_latency_response"}

type latencyReport struct {
	Model       string  `json:"model"`
	Seconds     float64 `json:"latency_s"`
	TimedOut    bool    `json:"timed_out"`
	OutTokens   *int64  `json:"out_tokens"`
	AnswerChars *int    `json:"answer_chars"`
}

// ReportLatency báo router thời gian thật của từng lượt gọi model, để router biết model nào đang chậm. Hàm trả về ngay, và
// lỗi khi báo chỉ được ghi log.
func (r *Router) ReportLatency(ctx context.Context, attempts []Attempt, answerChars int) {
	var reports []latencyReport
	for i := range attempts {
		attempt := &attempts[i]
		if !routerProviders[attempt.Model.ProviderID] {
			continue
		}
		report := latencyReport{Model: attempt.Model.Name, Seconds: max(attempt.Latency, time.Millisecond).Seconds()}
		switch {
		case attempt.Status == StatusTimeout:
			report.TimedOut = true
		case attempt.Status == StatusSuccess && attempt.Usage != nil:
			report.OutTokens, report.AnswerChars = &attempt.Usage.CompletionTokens, &answerChars
		default:
			continue
		}
		reports = append(reports, report)
	}
	if len(reports) == 0 {
		return
	}
	select {
	case r.reporting <- struct{}{}:
	default:
		return
	}
	ctx = context.WithoutCancel(ctx) // request đã trả lời xong không làm mất số đo
	go func() {
		defer func() { <-r.reporting }()
		for _, report := range reports {
			r.report(ctx, report)
		}
	}()
}

func (r *Router) report(ctx context.Context, report latencyReport) {
	ctx, cancel := context.WithTimeout(ctx, r.Timeout)
	defer cancel()
	var ignored any
	if err := r.call(ctx, latencyEndpoint, report, &ignored); err != nil {
		r.Logger.WarnContext(ctx, "latency report failed", slog.String("model", report.Model), slog.String("reason", err.Error()))
	}
}
