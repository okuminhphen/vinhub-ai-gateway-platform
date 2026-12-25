package httpapi

import (
	"context"
	"errors"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/routing"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
)

// Configs trả gói cấu hình của một app.
type Configs interface {
	For(ctx context.Context, appID, version string) (*runtimeconfig.Config, error)
}

type modelRow struct {
	ID      string `json:"id"`
	Object  string `json:"object"`
	Created int64  `json:"created"`
	OwnedBy string `json:"owned_by"`
}

// models liệt kê "auto" và các model mà ứng dụng gọi được lúc này.
func models(options Options, forward gin.HandlerFunc) gin.HandlerFunc {
	return func(c *gin.Context) {
		caller, ok := authenticate(c, options.Keys)
		if !ok {
			return
		}
		config, ok := loadConfig(c, options.Configs, caller)
		if !ok {
			return
		}
		if len(config.Unsupported) > 0 {
			forward(c)
			return
		}
		now := time.Now()
		rows := []modelRow{}
		for _, id := range append([]string{"auto"}, routing.AvailableModels(config, now)...) {
			rows = append(rows, modelRow{ID: id, Object: "model", Created: now.Unix(), OwnedBy: "gateway"})
		}
		c.Header(requestIDHeader, newRequestID())
		writeJSON(c, http.StatusOK, gin.H{"object": "list", "data": rows})
	}
}

// loadConfig trả lỗi cho người gọi khi không có cấu hình để dùng.
func loadConfig(c *gin.Context, configs Configs, caller auth.Caller) (*runtimeconfig.Config, bool) {
	config, err := configs.For(c.Request.Context(), caller.AppID, caller.ConfigVersion)
	switch {
	case err == nil:
		return config, true
	case errors.Is(err, runtimeconfig.ErrNoPolicy):
		writeError(c, &Error{
			Status: http.StatusServiceUnavailable, Code: "NO_ROUTE", Message: "No active routing policy for this application",
		})
	case errors.Is(err, runtimeconfig.ErrUnavailable):
		writeError(c, &Error{
			Status: http.StatusServiceUnavailable, Code: "SERVICE_UNAVAILABLE", Message: "The gateway is temporarily unavailable",
		})
	default:
		c.AbortWithStatus(statusClientClosed)
	}
	return nil, false
}
