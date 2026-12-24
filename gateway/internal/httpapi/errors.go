package httpapi

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"
)

// Error là lỗi trả cho người gọi. Message không được chứa nội dung request hoặc lỗi gốc của provider.
type Error struct {
	Status  int
	Code    string
	Message string
	Param   string // tham số mà Gateway không hỗ trợ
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
	id := newRequestID()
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
	writeJSON(c, failure.Status, gin.H{"error": body})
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
func writeJSON(c *gin.Context, status int, body gin.H) {
	data, err := json.Marshal(body)
	if err != nil {
		panic(err)
	}
	c.Data(status, "application/json", data)
}
