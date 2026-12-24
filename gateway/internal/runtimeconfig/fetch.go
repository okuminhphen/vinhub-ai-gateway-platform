package runtimeconfig

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
)

// Gói thật cỡ vài chục KB. Mức này chỉ để một câu trả lời hỏng không chiếm hết bộ nhớ.
const maxConfigBytes = 8 << 20

var errUnreachable = errors.New("AI service is unreachable")

// NewFetcher gọi GET /internal/v1/gateway-config/{app_id} của FastAPI. signer là nil thì không gửi token, chỉ dùng được
// khi FastAPI chạy ở chế độ development và cũng chưa cấu hình khóa.
func NewFetcher(service *url.URL, signer *auth.TokenSigner) Fetcher {
	client := &http.Client{
		Transport: &http.Transport{
			Proxy:               nil,
			DialContext:         (&net.Dialer{Timeout: 2 * time.Second}).DialContext,
			MaxIdleConnsPerHost: 16,
			IdleConnTimeout:     3 * time.Second, // ngắn hơn 5 giây của uvicorn
		},
		// Endpoint nội bộ không chuyển hướng. Đi theo sẽ gửi token tới nơi khác.
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	return func(ctx context.Context, appID string) (*Config, error) {
		target := service.JoinPath("internal/v1/gateway-config", url.PathEscape(appID))
		request, err := http.NewRequestWithContext(ctx, http.MethodGet, target.String(), nil)
		if err != nil {
			return nil, fmt.Errorf("build request: %w", err)
		}
		if signer != nil {
			token, err := signer.Sign(auth.AIService)
			if err != nil {
				return nil, fmt.Errorf("sign internal token: %w", err)
			}
			request.Header.Set(auth.InternalTokenHeader, token)
		}
		response, err := client.Do(request)
		if err != nil {
			return nil, fmt.Errorf("%w: %w", errUnreachable, err)
		}
		defer func() { _ = response.Body.Close() }()
		body, err := io.ReadAll(io.LimitReader(response.Body, maxConfigBytes))
		if err != nil {
			return nil, fmt.Errorf("%w: %w", errUnreachable, err)
		}
		if response.StatusCode != http.StatusOK {
			var failure struct {
				Error struct {
					Code string `json:"code"`
				} `json:"error"`
			}
			_ = json.Unmarshal(body, &failure)
			// Bản FastAPI cũ chưa có endpoint này cũng trả 404, nhưng với mã khác.
			if response.StatusCode == http.StatusNotFound && failure.Error.Code == "NO_ROUTE" {
				return nil, ErrNoPolicy
			}
			return nil, fmt.Errorf("AI service answered %d", response.StatusCode)
		}
		config := &Config{}
		if err := json.Unmarshal(body, config); err != nil {
			return nil, fmt.Errorf("read configuration: %w", err)
		}
		if config.SafetyRules.SHA256 == "" {
			return nil, errors.New("read configuration: the answer is not a gateway configuration")
		}
		return config, nil
	}
}
