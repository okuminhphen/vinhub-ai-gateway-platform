package auth

import (
	"fmt"
	"net"
	"net/http"
	"time"
)

// NewInternalClient tạo client gọi một service nội bộ, kèm token cho service đó. signer là nil thì không gửi token, chỉ
// dùng được khi service nhận chạy ở chế độ development và cũng chưa cấu hình khóa.
func NewInternalClient(audience string, signer *TokenSigner) *http.Client {
	return &http.Client{
		Transport: &signingTransport{
			audience: audience, signer: signer,
			base: &http.Transport{
				Proxy:               nil, // lời gọi nội bộ không đi qua proxy của máy
				DialContext:         (&net.Dialer{Timeout: 2 * time.Second}).DialContext,
				MaxIdleConnsPerHost: 256,
				IdleConnTimeout:     3 * time.Second, // ngắn hơn 5 giây của uvicorn
			},
		},
		// Endpoint nội bộ không chuyển hướng. Đi theo sẽ gửi token tới nơi khác.
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

type signingTransport struct {
	audience string
	signer   *TokenSigner
	base     http.RoundTripper
}

func (t *signingTransport) RoundTrip(request *http.Request) (*http.Response, error) {
	if t.signer != nil {
		token, err := t.signer.Sign(t.audience)
		if err != nil {
			return nil, fmt.Errorf("sign internal token: %w", err)
		}
		request = request.Clone(request.Context())
		request.Header.Set(InternalTokenHeader, token)
	}
	return t.base.RoundTrip(request)
}
