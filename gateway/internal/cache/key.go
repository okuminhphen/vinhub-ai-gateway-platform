package cache

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strconv"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
)

// Key giữ thứ tự trường của ResponseCache.key, kể cả content=null khi assistant chỉ gọi tool.
func (c *Cache) Key(cfg *runtimeconfig.Config, model string, temperature *float64, messages []chat.Message, maxTokens json.Number, options chat.Options) string {
	fingerprint := cfg.ResponseCache.Fingerprint
	if model == "auto" {
		fingerprint = cfg.ResponseCache.AutoFingerprint
	}
	var temp any
	if temperature != nil {
		// Luôn là số thực của Python, kể cả khi client gửi 1.
		temp = json.Number(strconv.FormatFloat(*temperature, 'e', -1, 64))
	}
	pairs := make([][2]string, len(messages))
	body := options.JSON()
	extended := body != ""
	for i, m := range messages {
		pairs[i] = [2]string{m.Role, m.Content}
		extended = extended || len(m.ToolCalls) > 0 || m.ToolCallID != ""
	}
	payload := []any{cfg.ApplicationID, cfg.PolicyVersion, cfg.ActivationID, fingerprint, model, temp, pairs}
	if maxTokens != "" {
		payload = append(payload, maxTokens)
	}
	if extended {
		type message struct {
			Role    string              `json:"role"`
			Content *string             `json:"content"`
			Calls   []chat.WireToolCall `json:"tool_calls,omitempty"`
			ID      string              `json:"tool_call_id,omitempty"`
		}
		extra := struct {
			Options  json.RawMessage `json:"options"`
			Messages []message       `json:"messages"`
		}{}
		if body != "" {
			extra.Options = json.RawMessage(body)
		}
		for _, m := range messages {
			w := m.Wire()
			extra.Messages = append(extra.Messages, message{w.Role, w.Content, w.ToolCalls, w.ToolCallID})
		}
		payload = append(payload, extra)
	}
	canonical, err := compactJSON(payload)
	if err != nil {
		return ""
	}
	mac := hmac.New(sha256.New, c.hmacKey)
	mac.Write(canonical)
	return hex.EncodeToString(mac.Sum(nil))
}

func compactJSON(payload any) ([]byte, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	// pyjson khôi phục số thực và chuỗi Unicode, Compact chỉ bỏ khoảng trắng ngoài chuỗi.
	normalized, err := pyjson.Format(string(raw))
	if err != nil {
		return nil, err
	}
	var canonical bytes.Buffer
	err = json.Compact(&canonical, []byte(normalized))
	return canonical.Bytes(), err
}
