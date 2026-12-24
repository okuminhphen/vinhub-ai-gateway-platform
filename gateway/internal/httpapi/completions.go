package httpapi

import (
	"bytes"
	"errors"
	"io"
	"net/http"
	"strconv"

	"github.com/gin-gonic/gin"
)

// Nginx đã chặn body lớn hơn 1 MB. Mức này bảo vệ bộ nhớ khi Gateway được gọi thẳng, và lớn hơn mọi trần input.
const maxBodyBytes = 8 << 20

// completions kiểm tra theo đúng thứ tự của FR-013-02 rồi mới chuyển request đi.
func completions(options Options, forward gin.HandlerFunc) gin.HandlerFunc {
	return func(c *gin.Context) {
		body, err := io.ReadAll(http.MaxBytesReader(c.Writer, c.Request.Body, maxBodyBytes))
		var tooLarge *http.MaxBytesError
		if err != nil && !errors.As(err, &tooLarge) {
			c.AbortWithStatus(statusClientClosed)
			return
		}

		request, schemaError := completionRequest{}, errSchema
		if tooLarge == nil && len(body) > 0 && isJSON(c.GetHeader("Content-Type")) {
			request, schemaError = parseCompletion(body)
		}
		if errors.Is(schemaError, errBrokenJSON) {
			writeError(c, invalidSchema())
			return
		}
		caller, ok := authenticate(c, options.Keys)
		if !ok {
			return
		}
		switch {
		case tooLarge != nil:
			writeError(c, badRequest("INPUT_TOO_LARGE", "Request body is larger than "+strconv.Itoa(maxBodyBytes)+" bytes"))
			return
		case schemaError != nil:
			writeError(c, invalidSchema())
			return
		}

		failure := request.refusal()
		if failure == nil {
			// FastAPI phục vụ request này và trừ hạn mức, nên ở đây không trừ.
			replay(c.Request, body)
			forward(c)
			return
		}
		retryAfter, err := options.Limits.Take(c.Request.Context(), caller.AppID)
		if err != nil {
			c.AbortWithStatus(statusClientClosed)
			return
		}
		if retryAfter > 0 {
			c.Header("Retry-After", strconv.Itoa(retryAfter))
			failure = &Error{
				Status: http.StatusTooManyRequests, Code: "RATE_LIMIT_EXCEEDED",
				Message: "Too many requests for this application; retry later",
			}
		}
		writeError(c, failure)
	}
}

func invalidSchema() *Error {
	return &Error{Status: http.StatusUnprocessableEntity, Code: "SCHEMA_VALIDATION_ERROR", Message: "Request schema is invalid"}
}

// replay đặt lại body đã đọc để chuyển request đi.
func replay(request *http.Request, body []byte) {
	request.GetBody = func() (io.ReadCloser, error) { return io.NopCloser(bytes.NewReader(body)), nil }
	request.Body, _ = request.GetBody()
	request.ContentLength, request.TransferEncoding = int64(len(body)), nil
}
