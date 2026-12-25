package httpapi

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"testing"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
)

const testKey = "Bearer gw_secret-key"

var testCaller = auth.Caller{AppID: "app_1", KeyID: "key_1"}

// fakeKeys chấp nhận testKey, hoặc trả err với mọi key.
type fakeKeys struct{ err error }

func (f fakeKeys) Authenticate(_ context.Context, authorization string) (auth.Caller, error) {
	if f.err != nil {
		return auth.Caller{}, f.err
	}
	if authorization != testKey {
		return auth.Caller{}, auth.ErrInvalidKey
	}
	return testCaller, nil
}

func TestKeyErrors(t *testing.T) {
	for _, test := range []struct {
		err    error
		status int
		body   string
	}{
		{auth.ErrInvalidKey, http.StatusUnauthorized,
			`{"error":{"code":"UNAUTHORIZED","message":"Authentication required or invalid credentials","type":"invalid_request_error"}}`},
		{auth.ErrAppDisabled, http.StatusForbidden,
			`{"error":{"code":"FORBIDDEN","message":"Operation not permitted","type":"invalid_request_error"}}`},
		{fmt.Errorf("%w: %w", auth.ErrUnavailable, errors.New("db.internal")), http.StatusServiceUnavailable,
			`{"error":{"code":"SERVICE_UNAVAILABLE","message":"The database is unavailable","type":"server_error"}}`},
		{context.Canceled, statusClientClosed, ""},
	} {
		handler, _ := newTestServer(t, func(o *Options) { o.Keys = fakeKeys{test.err} })
		response := call(handler, "GET", "/v1/models", "")
		if response.Code != test.status || response.Body.String() != test.body {
			t.Errorf("%v = %d %s", test.err, response.Code, response.Body)
		}
	}
}
