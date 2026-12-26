package httpapi

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

// Error là lỗi trả cho người gọi. Message không được chứa nội dung request hoặc lỗi gốc của provider.
type Error struct {
	Status  int
	Code    string
	Message string
	Param   string // tham số mà Gateway không hỗ trợ
	// Các trường dưới chỉ có khi request đã vào bước định tuyến.
	Details   map[string]any
	RequestID string // rỗng thì tạo mã mới
	Cache     *trace.Cache
}

func (e *Error) Error() string { return e.Code }

const requestIDHeader = "X-Request-Id"

// newRequestID có cùng dạng với mã của Gateway Python.
func newRequestID() string {
	var random [16]byte
	_, _ = rand.Read(random[:]) // từ Go 1.24 hàm này không trả lỗi
	return "req_" + hex.EncodeToString(random[:])
}

// writeError dùng cùng khung lỗi với FastAPI: kiểu OpenAI cho /v1 (src/api/gateway.py), kiểu chung cho phần còn lại
// (src/api/errors.py).
func writeError(c *gin.Context, failure *Error) {
	id := failure.RequestID
	if id == "" {
		id = newRequestID()
	}
	c.Header(requestIDHeader, id)
	c.Abort()
	if !strings.HasPrefix(c.Request.URL.Path, "/v1/") {
		writeJSON(c, failure.Status, gin.H{
			"error":      gin.H{"code": failure.Code, "message": failure.Message, "details": nil},
			"request_id": id,
		})
		return
	}
	body := gin.H{"message": failure.Message, "type": errorType(failure.Status), "code": failure.Code}
	if failure.Param != "" {
		body["param"] = failure.Param
	}
	if failure.Details != nil {
		body["details"] = failure.Details
	}
	answer := gin.H{"error": body}
	if failure.Cache != nil {
		answer["gateway_metadata"] = failure.Cache
		c.Header(gatewayCacheHeader, failure.Cache.Status)
	}
	writeJSON(c, failure.Status, answer)
}

func errorType(status int) string {
	switch {
	case status >= http.StatusInternalServerError:
		return "server_error"
	case status == http.StatusTooManyRequests:
		return "rate_limit_error"
	}
	return "invalid_request_error"
}

// writeJSON không kèm charset như c.JSON, để header giống FastAPI.
func writeJSON(c *gin.Context, status int, body any) {
	var data bytes.Buffer
	encoder := json.NewEncoder(&data)
	encoder.SetEscapeHTML(false) // câu trả lời của model thường có mã nguồn
	if err := encoder.Encode(body); err != nil {
		panic(err)
	}
	c.Data(status, "application/json", bytes.TrimSuffix(data.Bytes(), []byte("\n")))
}
