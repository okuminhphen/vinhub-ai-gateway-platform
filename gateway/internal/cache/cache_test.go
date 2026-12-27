package cache

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

const testKey = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="

type memory struct {
	t                 *testing.T
	generation, value string
	down              bool
}

func (m *memory) Eval(ctx context.Context, script string, keys []string, args ...any) *redis.Cmd {
	if len(keys) != 1 || keys[0] != "p135:f01:response:v1:test:app" {
		m.t.Fatal("sai vùng cache")
	}
	if _, ok := ctx.Deadline(); !ok {
		m.t.Fatal("thiếu timeout")
	}
	cmd := redis.NewCmd(ctx)
	if m.down {
		cmd.SetErr(errors.New("offline"))
		return cmd
	}
	switch script {
	case readScript:
		if args[2] != 86401 {
			m.t.Fatal("sai TTL hash")
		}
		if m.generation == "" {
			m.generation = args[0].(string)
		}
		var v any
		if m.value != "" {
			v = m.value
		}
		cmd.SetVal([]any{m.generation, v})
	case writeScript:
		if args[3] != 60 || args[4] != 128 || args[5] != 86401 {
			m.t.Fatal("sai giới hạn")
		}
		if m.generation == args[0] && m.value == "" {
			m.value = args[2].(string)
			cmd.SetVal(int64(1))
		} else {
			cmd.SetVal(int64(0))
		}
	case discardScript:
		if args[1] == m.value {
			m.value = ""
		}
		cmd.SetVal(int64(1))
	default:
		m.t.Fatal("sai script")
	}
	return cmd
}

func entry() Response {
	model := "a"
	return Response{Answer: "Xin chào", SourceRequestID: "req_1", Routing: trace.Routing{ActualModel: &model, SelectedModel: model, PolicyVersion: "v1", Reason: "IRT router v3", FallbackModels: []string{}}}
}

func TestReadWrite(t *testing.T) {
	store := &memory{t: t}
	c := New(store, testKey, "test", 50*time.Millisecond)
	if New(store, "invalid", "test", 50*time.Millisecond) != nil {
		t.Fatal("invalid key")
	}
	ctx := t.Context()
	digest := strings.Repeat("a", 64)
	read := func(key, model string) *Lookup {
		l, err := c.Lookup(ctx, "app", key, 60, []string{model})
		if err != nil {
			t.Fatal(err)
		}
		return l
	}
	miss := read(digest, "a")
	c.now = func() time.Time { return time.Unix(-1, 0) }
	if c.Write(ctx, miss, entry()) || store.value != "" {
		t.Fatal("ghi thời điểm âm vào cache")
	}
	c.now = time.Now
	if miss.Response != nil || !c.Write(ctx, miss, entry()) || c.Write(ctx, miss, entry()) {
		t.Fatal("miss/write")
	}
	if hit := read(digest, "a").Response; hit == nil || hit.Answer != entry().Answer || hit.SourceRequestID != "req_1" {
		t.Fatal("hit")
	}
	valid := store.value
	now := time.Now()
	badMetadata := entry()
	badMetadata.SourceRequestID = "not an identifier"
	raw, err := json.Marshal(badMetadata)
	if err != nil {
		t.Fatal(err)
	}
	malformed := c.cipher.Seal(append([]byte(digest+":"), raw...), now)
	for _, tc := range []struct {
		name, token, key, model string
		offset                  time.Duration
	}{
		{"malformed", "bad", digest, "a", 0}, {"tampered", valid[:50] + "!" + valid[51:], digest, "a", 0},
		{"invalid metadata", malformed, digest, "a", 0},
		{"expired", valid, digest, "a", 62 * time.Second}, {"future", valid, digest, "a", -62 * time.Second},
		{"wrong key", valid, strings.Repeat("b", 64), "a", 0}, {"revoked", valid, digest, "b", 0},
	} {
		store.value = tc.token
		c.now = func() time.Time { return now.Add(tc.offset) }
		if read(tc.key, tc.model).Response != nil || store.value != "" {
			t.Fatalf("%s: expected discard", tc.name)
		}
	}
	store.generation = "next"
	if c.Write(ctx, miss, entry()) || store.value != "" {
		t.Fatal("ghi lại sau purge")
	}
	big := entry()
	for _, n := range []int{49000, 65536} {
		big.Answer = strings.Repeat("x", n)
		if c.Write(ctx, read(digest, "a"), big) {
			t.Fatal("quá trần kích thước")
		}
	}
	store.down = true
	if _, err := c.Lookup(ctx, "app", digest, 60, nil); err == nil || c.Write(ctx, miss, entry()) {
		t.Fatal("redis offline")
	}
}

func TestCanonicalKey(t *testing.T) {
	c := New(&memory{t: t}, testKey, "test", 50*time.Millisecond)
	cfg := &runtimeconfig.Config{ApplicationID: "app", PolicyVersion: "v1", ActivationID: "x",
		ResponseCache: &runtimeconfig.ResponseCache{Fingerprint: "fp", AutoFingerprint: "fp:irt"}}
	temp := 1.0
	messages := []chat.Message{
		{Role: "user", Content: "Chào <&>\n"},
		{Role: "assistant", ToolCalls: []chat.ToolCall{{ID: "id", Name: "fn", Arguments: "{}"}}},
		{Role: "tool", ToolCallID: "id", Content: "được"},
	}
	options := chat.Options{ResponseFormat: json.RawMessage(`{"type": "json_object"}`)}
	want := `["app","v1","x","fp:irt","auto",1.0,[["user","Chào <&>\n"],["assistant",""],["tool","được"]],40,` +
		`{"options":{"response_format":{"type":"json_object"}},"messages":[{"role":"user","content":"Chào <&>\n"},` +
		`{"role":"assistant","content":null,"tool_calls":[{"id":"id","type":"function","function":{"name":"fn","arguments":"{}"}}]},` +
		`{"role":"tool","content":"được","tool_call_id":"id"}]}]`
	raw, _ := base64.URLEncoding.DecodeString(testKey)
	derive := hmac.New(sha256.New, raw)
	derive.Write([]byte("p135/f01/cache-key/v1"))
	mac := hmac.New(sha256.New, derive.Sum(nil))
	mac.Write([]byte(want))
	if c.Key(cfg, "auto", &temp, messages, "40", options) != hex.EncodeToString(mac.Sum(nil)) {
		t.Fatal("sai JSON chuẩn hóa")
	}
}

func TestPythonScripts(t *testing.T) {
	data, err := os.ReadFile("../../../src/services/response_cache.py")
	if err != nil {
		t.Fatal(err)
	}
	source := strings.ReplaceAll(string(data), "\r\n", "\n")
	for name, script := range map[string]string{"_READ": readScript, "_WRITE": writeScript, "_DISCARD": discardScript} {
		if !strings.Contains(source, name+` = """`+script+`"""`) {
			t.Errorf("lệch script %s", name)
		}
	}
}

func TestPythonGolden(t *testing.T) {
	raw, err := os.ReadFile("../../testdata/golden/response_cache.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Token          string
		Timestamp      int64
		RoutingReasons []string
		Cases          []struct {
			Key, Model  string
			Messages    []chat.Message
			Options     chat.Options
			Temperature *float64
			MaxTokens   json.Number
		}
	}
	if err = json.Unmarshal(raw, &golden); err != nil || len(golden.Cases) < 5 {
		t.Fatalf("mẫu cache: %v", err)
	}
	if !slices.Equal(routingReasons, golden.RoutingReasons) {
		t.Errorf("lệch lý do định tuyến: Go %q, Python %q", routingReasons, golden.RoutingReasons)
	}
	store := &memory{t: t, value: golden.Token}
	c := New(store, testKey, "test", 50*time.Millisecond)
	c.now = func() time.Time { return time.Unix(golden.Timestamp, 0) }
	cfg := &runtimeconfig.Config{ApplicationID: "app", PolicyVersion: "v1", ActivationID: "activation", ResponseCache: &runtimeconfig.ResponseCache{Fingerprint: "fp:guard", AutoFingerprint: "fp:guard:irt-attempt-timeout=1000"}}
	for i, tc := range golden.Cases {
		key := c.Key(cfg, tc.Model, tc.Temperature, tc.Messages, tc.MaxTokens, tc.Options)
		if key != tc.Key {
			t.Errorf("sai khóa mẫu %d", i)
		}
	}
	hit, err := c.Lookup(t.Context(), "app", golden.Cases[0].Key, 60, []string{"a"})
	if err != nil || hit.Response == nil || hit.Response.Answer != entry().Answer {
		t.Fatal("không đọc được mẫu Python")
	}
}
