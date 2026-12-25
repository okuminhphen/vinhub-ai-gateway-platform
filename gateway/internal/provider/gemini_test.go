package provider

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

const weatherTool = `[{"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object"}}}]`

// Gemini trả 400 nếu lượt sau không gửi lại đúng chữ ký suy luận, nên chữ ký phải đi hết một vòng qua ứng dụng.
func TestThoughtSignatureSurvivesAToolLoop(t *testing.T) {
	var sent []byte
	reply := `{"candidates": [{"content": {"parts": [
		{"functionCall": {"name": "get_weather", "args": {"city": "Huế"}, "id": "x1"}, "thoughtSignature": "c2lnbmF0dXJl+/=="},
		{"functionCall": {"name": "get_weather"}}
	]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 1, "totalTokenCount": 1}}`
	client := newTestClient(t, func(w http.ResponseWriter, r *http.Request) {
		sent, _ = io.ReadAll(r.Body)
		_, _ = io.WriteString(w, reply)
	})
	request := &Request{
		Vendor: Gemini, Model: "gemini-4-hydrogen", MaxOutputTokens: 10,
		Messages: []chat.Message{{Role: "user", Content: "Thời tiết?"}},
		Options:  chat.Options{Tools: json.RawMessage(weatherTool)},
	}
	answer, err := client.Complete(t.Context(), request)
	if err != nil {
		t.Fatal(err)
	}
	if len(answer.ToolCalls) != 2 || answer.ToolCalls[1].Arguments != "{}" {
		t.Fatalf("got tool calls %+v", answer.ToolCalls)
	}

	request.Messages = append(request.Messages, chat.Message{Role: "assistant", ToolCalls: answer.ToolCalls})
	for _, call := range answer.ToolCalls {
		request.Messages = append(request.Messages, chat.Message{Role: "tool", ToolCallID: call.ID, Content: "31"})
	}
	_, _ = client.Complete(t.Context(), request)

	var next geminiRequest
	if err := json.Unmarshal(sent, &next); err != nil {
		t.Fatal(err)
	}
	if len(next.Contents) != 3 || len(next.Contents[1].Parts) != 2 || len(next.Contents[2].Parts) != 2 {
		t.Fatalf("sent %s", sent)
	}
	first, second := next.Contents[1].Parts[0], next.Contents[1].Parts[1]
	if first.ThoughtSignature != "c2lnbmF0dXJl+/==" || second.ThoughtSignature != "" {
		t.Errorf("signatures are %q and %q", first.ThoughtSignature, second.ThoughtSignature)
	}
	for i, call := range []*geminiCall{first.FunctionCall, second.FunctionCall} {
		if result := next.Contents[2].Parts[i].FunctionResponse; result.ID != call.ID || strings.Contains(call.ID, signatureMark) {
			t.Errorf("tool call %q is answered by %q", call.ID, result.ID)
		}
	}
}

func TestOlderGeminiGetsNoToolCallIDs(t *testing.T) {
	body, err := geminiBody(&Request{Vendor: Gemini, Model: "gemini-2.5-flash", Messages: []chat.Message{
		{Role: "user", Content: "a"},
		{Role: "assistant", ToolCalls: []chat.ToolCall{{ID: "x", Name: "f"}}},
		{Role: "tool", ToolCallID: "x", Content: "1"},
	}})
	if err != nil {
		t.Fatal(err)
	}
	data, _ := json.Marshal(body)
	if text := string(data); strings.Contains(text, `"id"`) || strings.Contains(text, "thought") || !strings.Contains(text, `"args":{}`) {
		t.Errorf("sent %s", text)
	}
}

func TestBrokenConversationIsNotSentToGemini(t *testing.T) {
	client := newTestClient(t, func(http.ResponseWriter, *http.Request) { t.Error("the vendor was called") })
	for name, messages := range map[string][]chat.Message{
		"broken arguments": {{Role: "assistant", ToolCalls: []chat.ToolCall{{ID: "x", Name: "f", Arguments: "{"}}}},
		"orphan result":    {{Role: "tool", ToolCallID: "x", Content: "1"}},
	} {
		_, err := client.Complete(t.Context(), &Request{Vendor: Gemini, Model: "gemini-4-hydrogen", Messages: messages})
		if failure := (&Error{}); !errors.As(err, &failure) || failure.Kind != Unknown {
			t.Errorf("%s: got %v, want an unknown error", name, err)
		}
	}
}

func geminiSchema(t *testing.T, schema string) (string, error) {
	t.Helper()
	declarations, err := geminiDeclarations(json.RawMessage(`[{"function": {"name": "f", "parameters": ` + schema + `}}]`))
	if err != nil {
		return "", err
	}
	text, err := declarations[0].Parameters.MarshalJSON()
	if err != nil {
		t.Fatal(err)
	}
	return string(text), nil
}

func TestGeminiSchema(t *testing.T) {
	for name, test := range map[string]struct{ schema, want string }{
		"properties keep their order": {
			`{"properties": {"z": {"type": "string"}, "a": {"type": "string"}, "m": {"type": "string"}}}`,
			`{"properties": {"z": {"type": "string"}, "a": {"type": "string"}, "m": {"type": "string"}}, "type": "object"}`,
		},
		// LiteLLM xóa cả tham số có tên trùng với từ khóa.
		"a parameter named like a keyword": {
			`{"type": "object", "properties": {"strict": {"type": "boolean"}, "$ref": {"type": "string"}}, "strict": true}`,
			`{"properties": {"strict": {"type": "boolean"}, "$ref": {"type": "string"}}, "type": "object"}`,
		},
		// LiteLLM bỏ sót chuỗi rỗng nằm trong anyOf, và Gemini từ chối chuỗi đó.
		"empty enum value in a branch": {
			`{"properties": {"a": {"anyOf": [{"type": "string", "enum": ["", "x"]}]}}}`,
			`{"properties": {"a": {"anyOf": [{"enum": [null, "x"], "type": "string"}]}}, "type": "object"}`,
		},
		"definitions inside a property": {
			`{"properties": {"a": {"$defs": {"B": {"type": "string"}}, "properties": {"b": {"$ref": "#/$defs/B"}}}}}`,
			`{"properties": {"a": {"properties": {"b": {"type": "string"}}, "type": "object"}}, "type": "object"}`,
		},
	} {
		if got, err := geminiSchema(t, test.schema); err != nil || got != test.want {
			t.Errorf("%s: got %s, %v\nwant %s", name, got, err, test.want)
		}
	}
}

// Vài trăm byte $ref lồng nhau có thể nở ra hàng tỷ node.
func TestGeminiSchemaDoesNotExplode(t *testing.T) {
	schema := &pyjson.Object{}
	definitions := &pyjson.Object{}
	for level := range 30 {
		next := string(rune('a' + level + 1))
		value, err := pyjson.Read(`{"properties": {"x": {"$ref": "#/$defs/` + next + `"}, "y": {"$ref": "#/$defs/` + next + `"}}}`)
		if err != nil {
			t.Fatal(err)
		}
		definitions.Set(string(rune('a'+level)), value)
	}
	schema.Set("$defs", definitions)
	schema.Set("$ref", "#/$defs/a")
	text, _ := schema.MarshalJSON()
	if got, err := geminiSchema(t, string(text)); err == nil {
		t.Errorf("got a schema of %d bytes, want an error", len(got))
	}
}

func FuzzGeminiAnswer(f *testing.F) {
	f.Add([]byte(`{"candidates": [{"content": {"parts": [{"text": "a"}]}, "finishReason": "STOP"}]}`))
	f.Add([]byte(`{"candidates": [{"content": {"parts": [{"functionCall": {"name": "f", "args": 1}, "thoughtSignature": "a"}]}}]}`))
	request := &Request{Options: chat.Options{Tools: json.RawMessage(`[]`), ResponseFormat: json.RawMessage(`{}`)}}
	f.Fuzz(func(t *testing.T, body []byte) {
		answer, err := finish(geminiAnswer(body, request))
		if (answer == nil) == (err == nil) {
			t.Errorf("%q gives %v, %v", body, answer, err)
		}
		if answer != nil && len(answer.ToolCalls) == 0 && len(bytes.TrimSpace([]byte(answer.Content))) == 0 {
			t.Errorf("%q gives an empty answer", body)
		}
	})
}

func FuzzGeminiSchema(f *testing.F) {
	f.Add([]byte(`{"type": ["object", "null"], "properties": {"a": {"$ref": "#/$defs/A"}}, "$defs": {"A": {"anyOf": [{"$ref": "#/$defs/A"}, {}]}}}`))
	f.Add([]byte(`{"type": "array", "enum": [1, null, ""], "items": {"type": "integer", "enum": ["01"]}}`))
	f.Fuzz(func(t *testing.T, schema []byte) {
		if !json.Valid(schema) {
			t.Skip()
		}
		declarations, err := geminiDeclarations(json.RawMessage(`[{"function": {"parameters": ` + string(schema) + `}}]`))
		if err == nil && string(schema) != "null" && declarations[0].Parameters == nil {
			t.Errorf("%s is dropped without an error", schema)
		}
	})
}
