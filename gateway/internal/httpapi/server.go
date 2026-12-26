// Package httpapi là lớp HTTP của Gateway. Chỉ gói này biết tới Gin.
package httpapi

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"net/url"
	"runtime/debug"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
)

const (
	readHeaderTimeout = 5 * time.Second
	readTimeout       = 30 * time.Second
	// Dài hơn thời gian Nginx giữ kết nối (60 giây) để Nginx không gửi request vào kết nối vừa đóng.
	idleTimeout    = 75 * time.Second
	maxHeaderBytes = 64 << 10

	noSniffHeader = "X-Content-Type-Options"
)

// Options là những phần mà các route cần.
type Options struct {
	Logger *slog.Logger
	// AIService là địa chỉ FastAPI, nơi nhận request mà Gateway Go chưa phục vụ được.
	AIService *url.URL
	Keys      Authenticator
	Limits    Limiter
	Configs   Configs
	// Answers là nil thì mọi request chat được chuyển cho FastAPI.
	Answers Answerer
}

// Authenticator tìm ứng dụng theo header Authorization.
type Authenticator interface {
	Authenticate(ctx context.Context, authorization string) (auth.Caller, error)
}

// Limiter ghi nhận một request của ứng dụng, trả số giây phải chờ khi đã đủ hạn mức.
type Limiter interface {
	Take(ctx context.Context, appID string) (retryAfter int, err error)
}

// NewHandler dựng các route của Gateway.
func NewHandler(options Options) http.Handler {
	logger := options.Logger
	gin.SetMode(gin.ReleaseMode)
	registry := prometheus.NewRegistry()
	registry.MustRegister(collectors.NewGoCollector(), collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}))

	engine := gin.New()
	engine.HandleMethodNotAllowed = true
	engine.Use(observe(logger, registry), recoverPanic(logger), func(c *gin.Context) { c.Header(noSniffHeader, "nosniff") })
	engine.GET("/health", func(c *gin.Context) { writeJSON(c, http.StatusOK, gin.H{"status": "ok"}) })
	engine.GET("/metrics", gin.WrapH(promhttp.HandlerFor(registry, promhttp.HandlerOpts{})))

	forward := newForwarder(options.AIService, logger)
	engine.GET("/v1/models", models(options, forward))
	engine.POST("/v1/chat/completions", completions(options, forward))
	// Phần còn lại của /v1, ví dụ OPTIONS của trình duyệt, vẫn do FastAPI trả lời.
	otherwise := func(failure *Error) gin.HandlerFunc {
		return func(c *gin.Context) {
			if strings.HasPrefix(c.Request.URL.Path, "/v1/") {
				forward(c)
				return
			}
			writeError(c, failure)
		}
	}
	engine.NoRoute(otherwise(&Error{Status: http.StatusNotFound, Code: "NOT_FOUND", Message: "Resource not found"}))
	engine.NoMethod(otherwise(&Error{Status: http.StatusMethodNotAllowed, Code: "METHOD_NOT_ALLOWED", Message: "Method not allowed"}))
	return engine
}

// authenticate trả lỗi cho người gọi khi key không dùng được.
func authenticate(c *gin.Context, keys Authenticator) (auth.Caller, bool) {
	caller, err := keys.Authenticate(c.Request.Context(), c.GetHeader("Authorization"))
	switch {
	case err == nil:
		return caller, true
	case errors.Is(err, auth.ErrInvalidKey):
		writeError(c, &Error{Status: http.StatusUnauthorized, Code: "UNAUTHORIZED", Message: "Authentication required or invalid credentials"})
	case errors.Is(err, auth.ErrAppDisabled):
		writeError(c, &Error{Status: http.StatusForbidden, Code: "FORBIDDEN", Message: "Operation not permitted"})
	case errors.Is(err, auth.ErrUnavailable):
		writeError(c, &Error{Status: http.StatusServiceUnavailable, Code: "SERVICE_UNAVAILABLE", Message: "The database is unavailable"})
	default:
		c.AbortWithStatus(statusClientClosed)
	}
	return auth.Caller{}, false
}

// observe ghi một dòng log và số đo cho mỗi request. Chỉ dùng mẫu route, không dùng URL thật, vì URL và query
// string có thể chứa dữ liệu của người gọi.
func observe(logger *slog.Logger, registry *prometheus.Registry) gin.HandlerFunc {
	duration := prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name:    "gateway_http_request_duration_seconds",
		Help:    "Time to answer an HTTP request.",
		Buckets: []float64{.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 25, 60},
	}, []string{"method", "route", "status", "forwarded"})
	registry.MustRegister(duration)
	return func(c *gin.Context) {
		started := time.Now()
		c.Next()
		elapsed, route, status := time.Since(started), c.FullPath(), c.Writer.Status()
		if route == "" {
			route = "unmatched"
		}
		method, forwarded := knownMethod(c.Request.Method), c.GetBool(forwardedKey)
		duration.WithLabelValues(method, route, strconv.Itoa(status), strconv.FormatBool(forwarded)).Observe(elapsed.Seconds())
		level := slog.LevelInfo
		if route == "/health" || route == "/metrics" {
			level = slog.LevelDebug
		}
		logger.LogAttrs(c.Request.Context(), level, "request",
			slog.String("method", method), slog.String("route", route), slog.Int("status", status),
			slog.Float64("duration_ms", float64(elapsed.Microseconds())/1000),
			slog.String("request_id", c.Writer.Header().Get(requestIDHeader)), slog.Bool("forwarded", forwarded),
		)
	}
}

// knownMethod gộp phương thức lạ lại, để người gọi không tạo được vô số nhãn số đo.
func knownMethod(method string) string {
	switch method {
	case http.MethodGet, http.MethodHead, http.MethodPost, http.MethodPut, http.MethodPatch, http.MethodDelete, http.MethodOptions:
		return method
	}
	return "OTHER"
}

// recoverPanic trả lỗi chung khi code hỏng. Log chỉ có kiểu lỗi và vị trí, vì nội dung lỗi có thể chứa prompt.
func recoverPanic(logger *slog.Logger) gin.HandlerFunc {
	return func(c *gin.Context) {
		defer func() {
			failure := recover()
			if failure == nil {
				return
			}
			if err, ok := failure.(error); ok && errors.Is(err, http.ErrAbortHandler) {
				panic(failure)
			}
			logger.ErrorContext(c.Request.Context(), "panic", slog.String("type", fmt.Sprintf("%T", failure)),
				slog.String("stack", string(debug.Stack())))
			if !c.Writer.Written() {
				writeError(c, &Error{Status: http.StatusInternalServerError, Code: "INTERNAL_ERROR", Message: "Internal error"})
			}
		}()
		c.Next()
	}
}

// Serve chạy tới khi ctx bị hủy, rồi ngừng nhận kết nối mới và chờ request đang chạy xong.
func Serve(ctx context.Context, listener net.Listener, handler http.Handler, logger *slog.Logger, shutdownTimeout time.Duration) error {
	server := &http.Server{
		Handler: handler, ReadHeaderTimeout: readHeaderTimeout, ReadTimeout: readTimeout, IdleTimeout: idleTimeout,
		MaxHeaderBytes: maxHeaderBytes, ErrorLog: slog.NewLogLogger(logger.Handler(), slog.LevelWarn),
	}
	failed := make(chan error, 1)
	go func() { failed <- server.Serve(listener) }()
	select {
	case err := <-failed:
		return fmt.Errorf("serve HTTP: %w", err)
	case <-ctx.Done():
	}
	logger.Info("shutting down")
	stopping, cancel := context.WithTimeout(context.WithoutCancel(ctx), shutdownTimeout)
	defer cancel()
	if err := server.Shutdown(stopping); err != nil {
		return errors.Join(fmt.Errorf("requests were still running at shutdown: %w", err), server.Close())
	}
	return nil
}
