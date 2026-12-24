package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"time"

	"github.com/gin-gonic/gin"
)

const (
	// Dài hơn hạn lớn nhất của một request ở FastAPI (120 giây) và ngắn hơn thời gian chờ của Nginx (130 giây).
	forwardTimeout = 125 * time.Second
	// Mã Nginx dùng khi người gọi ngắt kết nối trước khi có câu trả lời. Chỉ hiện trong log và số đo.
	statusClientClosed = 499
	forwardedKey       = "forwarded"
)

// newForwarder chuyển nguyên request sang FastAPI. Người gọi ngắt kết nối thì lời gọi phía sau cũng bị hủy.
func newForwarder(target *url.URL, logger *slog.Logger) gin.HandlerFunc {
	proxy := &httputil.ReverseProxy{
		Rewrite: func(r *httputil.ProxyRequest) { r.SetURL(target) },
		Transport: &http.Transport{
			// Đây là lời gọi nội bộ, không đi qua proxy của máy.
			Proxy:               nil,
			DialContext:         (&net.Dialer{Timeout: 5 * time.Second, KeepAlive: 30 * time.Second}).DialContext,
			MaxIdleConnsPerHost: 256,
			// uvicorn đóng kết nối rảnh sau 5 giây. Đóng trước để không gửi request vào kết nối vừa bị đóng.
			IdleConnTimeout:       3 * time.Second,
			ResponseHeaderTimeout: forwardTimeout,
			// Trả nguyên nội dung như FastAPI gửi, không tự nén hoặc giải nén.
			DisableCompression: true,
		},
		ModifyResponse: func(response *http.Response) error {
			response.Header.Del(noSniffHeader) // Gateway đã đặt header này
			return nil
		},
		ErrorLog: slog.NewLogLogger(logger.Handler(), slog.LevelWarn),
	}
	return func(c *gin.Context) {
		c.Set(forwardedKey, true)
		proxy := *proxy
		proxy.ErrorHandler = func(_ http.ResponseWriter, request *http.Request, err error) {
			var timeout net.Error
			switch {
			case errors.Is(request.Context().Err(), context.Canceled):
				c.AbortWithStatus(statusClientClosed)
			case errors.As(err, &timeout) && timeout.Timeout():
				logger.ErrorContext(request.Context(), "forward timed out")
				writeError(c, &Error{Status: http.StatusGatewayTimeout, Code: "GATEWAY_TIMEOUT", Message: "The gateway did not answer in time"})
			default:
				// Lỗi mạng chỉ có địa chỉ nội bộ, không có nội dung request.
				logger.ErrorContext(request.Context(), "forward failed", slog.String("error", err.Error()))
				writeError(c, &Error{Status: http.StatusServiceUnavailable, Code: "SERVICE_UNAVAILABLE", Message: "The gateway is temporarily unavailable"})
			}
		}
		proxy.ServeHTTP(c.Writer, c.Request)
	}
}
