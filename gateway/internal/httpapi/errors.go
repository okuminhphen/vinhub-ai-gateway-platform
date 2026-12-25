package httpapi

import (
	"crypto/rand"
	"encoding/hex"

	"github.com/gin-gonic/gin"
)

// Error là lỗi trả cho người gọi. Message không được chứa nội dung request hoặc lỗi gốc của provider.
type Error struct {
	Status  int
	Code    string
	Message string
}

func (e *Error) Error() string { return e.Code }

const requestIDHeader = "X-Request-Id"

// newRequestID có cùng dạng với mã của Gateway Python.
func newRequestID() string {
	var random [16]byte
	_, _ = rand.Read(random[:]) // từ Go 1.24 hàm này không trả lỗi
	return "req_" + hex.EncodeToString(random[:])
}

// writeError dùng cùng khung lỗi với FastAPI (src/api/errors.py).
func writeError(c *gin.Context, failure *Error) {
	id := newRequestID()
	c.Header(requestIDHeader, id)
	c.AbortWithStatusJSON(failure.Status, gin.H{
		"error":      gin.H{"code": failure.Code, "message": failure.Message, "details": nil},
		"request_id": id,
	})
}
