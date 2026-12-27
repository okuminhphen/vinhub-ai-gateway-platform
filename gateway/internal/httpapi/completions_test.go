package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"strings"
	"testing"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/auth"
)

// fakeLimits trả retryAfter cho mọi request và đếm số lần bị trừ.
type fakeLimits struct {
	retryAfter int
	err        error
	taken      []string
}

func (f *fakeLimits) Take(_ context.Context, appID string) (int, error) {
	f.taken = append(f.taken, appID)
	return f.retryAfter, f.err
}

// newCompletionsServer trả Gateway đứng trước một FastAPI giả luôn trả 418, để biết request nào được chuyển đi.
func newCompletionsServer(t *testing.T, changes ...func(*Options)) (http.Handler, *fakeLimits, *[]string) {
	t.Helper()
	forwarded := &[]string{}
	python := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		*forwarded = append(*forwarded, string(body))
		w.WriteHeader(http.StatusTeapot)
	}))
	t.Cleanup(python.Close)
	target, err := url.Parse(python.URL)
	if err != nil {
		t.Fatal(err)
	}
	limits := &fakeLimits{}
	handler, _ := newTestServer(t, append([]func(*Options){func(o *Options) { o.AIService, o.Limits = target, limits }}, changes...)...)
	return handler, limits, forwarded
}

func complete(handler http.Handler, body string, headers ...string) *httptest.ResponseRecorder {
	request := httptest.NewRequest("POST", "/v1/chat/completions", strings.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	for i := 0; i < len(headers); i += 2 {
		request.Header.Set(headers[i], headers[i+1])
	}
	return callOverNetwork(handler, request)
}

// callOverNetwork gửi request với testKey nếu chưa có key khác.
func callOverNetwork(handler http.Handler, request *http.Request) *httptest.ResponseRecorder {
	if request.Header.Get("Authorization") == "" {
		request.Header.Set("Authorization", testKey)
	}
	// ReverseProxy cần một kết nối thật, bộ ghi của httptest không đủ.
	server := httptest.NewServer(handler)
	defer server.Close()
	target, _ := url.Parse(server.URL)
	request.URL.Scheme, request.URL.Host, request.RequestURI = target.Scheme, target.Host, ""
	answer, err := server.Client().Do(request)
	if err != nil {
		panic(err)
	}
	defer func() { _ = answer.Body.Close() }()
	response := httptest.NewRecorder()
	maps.Copy(response.Header(), answer.Header)
	response.WriteHeader(answer.StatusCode)
	_, _ = io.Copy(response, answer.Body)
	return response
}

func TestCacheKeepsExactLimit(t *testing.T) {
	req, err := parseCompletion([]byte(`{"model":"auto","messages":[{"role":"user","content":"hello"}],"max_tokens":1234567890123456789012,"max_completion_tokens":999999999999999999999}`))
	if err != nil || req.cacheLimit != "999999999999999999999" {
		t.Fatal("khóa phải giữ đúng giới hạn nhỏ hơn dù vượt int64")
	}
}

// Mẫu sinh từ route Python. Lệch ở đây nghĩa là hai Gateway trả lời khác nhau cho cùng một request.
// P135_GOLDEN_COMPLETIONS trỏ tới file khác khi cần so nhiều ca hơn.
func TestAnswersMatchPython(t *testing.T) {
	path := os.Getenv("P135_GOLDEN_COMPLETIONS")
	if path == "" {
		path = "../../testdata/golden/completions.json"
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Body  string `json:"body"`
		Error *struct {
			Status  int    `json:"status"`
			Code    string `json:"code"`
			Message string `json:"message"`
			Param   string `json:"param"`
		} `json:"error"`
		Request struct {
			Model           string   `json:"model"`
			Temperature     *float64 `json:"temperature"`
			MaxOutputTokens *int64   `json:"max_output_tokens"`
			Messages        [][4]any `json:"messages"`
			Options         string   `json:"options"`
		} `json:"request"`
	}
	if err := json.Unmarshal(data, &cases); err != nil || len(cases) < 1000 {
		t.Fatalf("%d cases, %v", len(cases), err)
	}
	for _, test := range cases {
		var got *Error
		request, err := parseCompletion([]byte(test.Body))
		if err != nil {
			got = invalidSchema()
		} else {
			got = request.refusal()
		}
		switch want := test.Error; {
		case want == nil && got != nil:
			t.Errorf("%s\n got %+v; Python accepts it", test.Body, *got)
		case want != nil && got == nil:
			t.Errorf("%s\n accepted; want %+v", test.Body, *want)
		case want != nil && !reflect.DeepEqual(*got, Error{Status: want.Status, Code: want.Code, Message: want.Message, Param: want.Param}):
			t.Errorf("%s\n got %+v; want %+v", test.Body, *got, *want)
		case want == nil:
			messages := make([][4]any, len(request.messages))
			for i, message := range request.messages {
				calls := []any{}
				for _, call := range message.ToolCalls {
					calls = append(calls, []any{call.ID, call.Name, call.Arguments})
				}
				messages[i] = [4]any{message.Role, message.Content, message.ToolCallID, calls}
			}
			if want := test.Request; request.model != want.Model || !reflect.DeepEqual(request.temperature, want.Temperature) ||
				!reflect.DeepEqual(request.maxOutputTokens, want.MaxOutputTokens) || !reflect.DeepEqual(messages, want.Messages) ||
				request.options.JSON() != want.Options {
				t.Errorf("%s\n was read as %+v with options %s; want %+v", test.Body, request, request.options.JSON(), want)
			}
		}
	}
}

// Python trả lỗi 400 không đúng khung, hoặc nhận rồi hỏng ở bước sau, với những body này. Go từ chối ngay.
func TestBodiesThatPythonHandlesBadly(t *testing.T) {
	const user = `"messages":[{"role":"user","content":"x"}]`
	for name, body := range map[string]string{
		"invalid UTF-8":            "{\"model\":\"auto\xff\"," + user + "}",
		"UTF-16":                   "\xff\xfe{\x00}\x00",
		"too deep":                 `{"model":"auto",` + user + `,"functions":[{"a":` + strings.Repeat("[", 20_000) + strings.Repeat("]", 20_000) + `}]}`,
		"not a number":             `{"model":"auto",` + user + `,"functions":[{"a":NaN}]}`,
		"high surrogate alone":     `{"model":"auto",` + user + `,"functions":[{"a":"\ud83d"}]}`,
		"high surrogate then text": `{"model":"auto",` + user + `,"functions":[{"a":"\ud83d\u0061"}]}`,
		"low surrogate alone":      `{"model":"auto",` + user + `,"functions":[{"a":"\\\ude00"}]}`,
	} {
		if _, err := parseCompletion([]byte(body)); !errors.Is(err, errBrokenJSON) {
			t.Errorf("%s: %v", name, err)
		}
	}
	for _, text := range []string{`\ud83d\ude00`, `\\ud83d`, `\\\\ude00`, `\u0061\n\\`} {
		if hasLoneSurrogate([]byte(`"` + text + `"`)) {
			t.Errorf("%s has no lone surrogate", text)
		}
	}
}

func TestContentTypeLikePython(t *testing.T) {
	for contentType, want := range map[string]bool{
		"application/json": true, "Application/JSON; charset=utf-8": true, "application/vnd.api+json": true, " application/json ": true,
		"": false, "text/plain": false, "text/json": false, "application/x-www-form-urlencoded": false, "json": false, "application/json/x": false,
	} {
		if got := isJSON(contentType); got != want {
			t.Errorf("isJSON(%q) = %v", contentType, got)
		}
	}
}

func TestOrderOfChecks(t *testing.T) {
	const valid, invalid = `{"model":"auto","messages":[{"role":"user","content":"x"}]}`, `{"model":"auto"}`
	stream := strings.Replace(valid, "{", `{"stream":true,`, 1)
	huge := `{"model":"` + strings.Repeat("a", maxBodyBytes) + `"}`
	for name, test := range map[string]struct {
		body    string
		headers []string
		limits  fakeLimits
		status  int
		code    string
		taken   int
	}{
		"broken JSON before the key":  {`{`, []string{"Authorization", "Bearer bad"}, fakeLimits{}, 422, "SCHEMA_VALIDATION_ERROR", 0},
		"key before the schema":       {invalid, []string{"Authorization", "Bearer bad"}, fakeLimits{}, 401, "UNAUTHORIZED", 0},
		"key before the content type": {`{`, []string{"Authorization", "Bearer bad", "Content-Type", "text/plain"}, fakeLimits{}, 401, "UNAUTHORIZED", 0},
		"key before the size":         {huge, []string{"Authorization", "Bearer bad"}, fakeLimits{}, 401, "UNAUTHORIZED", 0},
		"too large":                   {huge, nil, fakeLimits{retryAfter: 9}, 400, "INPUT_TOO_LARGE", 0},
		"empty body":                  {``, nil, fakeLimits{retryAfter: 9}, 422, "SCHEMA_VALIDATION_ERROR", 0},
		"another content type":        {valid, []string{"Content-Type", "text/plain"}, fakeLimits{}, 422, "SCHEMA_VALIDATION_ERROR", 0},
		"schema before the limit":     {invalid, nil, fakeLimits{retryAfter: 9}, 422, "SCHEMA_VALIDATION_ERROR", 0},
		"limit before the refusal":    {stream, nil, fakeLimits{retryAfter: 9}, 429, "RATE_LIMIT_EXCEEDED", 1},
		"refusal uses the limit":      {stream, nil, fakeLimits{}, 400, "STREAM_NOT_SUPPORTED", 1},
		"caller left":                 {stream, nil, fakeLimits{err: context.Canceled}, statusClientClosed, "", 1},
		// FastAPI trừ hạn mức cho request được chuyển đi, nên Go không trừ dù đã hết.
		"served by FastAPI": {valid, nil, fakeLimits{retryAfter: 9}, http.StatusTeapot, "", 0},
	} {
		t.Run(name, func(t *testing.T) {
			handler, _, forwarded := newCompletionsServer(t, func(o *Options) { o.Limits = &test.limits })
			response := complete(handler, test.body, test.headers...)

			if response.Code != test.status || !strings.Contains(response.Body.String(), test.code) {
				t.Errorf("answer = %d %.300s", response.Code, response.Body)
			}
			if len(test.limits.taken) != test.taken {
				t.Errorf("the limit was used %d times; want %d", len(test.limits.taken), test.taken)
			}
			if want := test.status == http.StatusTeapot; (len(*forwarded) == 1) != want {
				t.Errorf("forwarded = %.300q", *forwarded)
			}
			if retry := response.Header().Get("Retry-After"); (retry == "9") != (test.status == 429) {
				t.Errorf("Retry-After = %q", retry)
			}
		})
	}
}

func TestForwardedBodyIsUntouched(t *testing.T) {
	handler, limits, forwarded := newCompletionsServer(t)
	body := "\ufeff" + ` { "model" : "auto", "messages": [{"role":"user","content":"\u0078"}], "model": "gpt" } `
	if response := complete(handler, body); response.Code != http.StatusTeapot || len(*forwarded) != 1 || (*forwarded)[0] != body {
		t.Errorf("answer = %d, FastAPI received %q", response.Code, *forwarded)
	}
	complete(handler, `{"model":"auto","messages":[{"role":"user","content":" "}]}`)
	if got := fmt.Sprint(limits.taken); got != "["+testCaller.AppID+"]" {
		t.Errorf("the limit was used by %s", got)
	}
}

func TestUnsupportedParameterIsNamed(t *testing.T) {
	handler, _, _ := newCompletionsServer(t, func(o *Options) { o.Keys = fakeKeys{} })
	response := complete(handler, `{"model":"auto","messages":[{"role":"user","content":"secret","name":"x"}]}`)
	want := `{"error":{"code":"UNSUPPORTED_PARAMETER","message":"'messages[0].name' is not supported by this gateway",` +
		`"param":"messages[0].name","type":"invalid_request_error"}}`
	if response.Code != 400 || response.Body.String() != want {
		t.Errorf("answer = %d %s", response.Code, response.Body)
	}
}

func TestDisabledApplicationBeforeTheSchema(t *testing.T) {
	handler, _, _ := newCompletionsServer(t, func(o *Options) { o.Keys = fakeKeys{auth.ErrAppDisabled} })
	if response := complete(handler, `{}`); response.Code != http.StatusForbidden {
		t.Errorf("answer = %d %s", response.Code, response.Body)
	}
}
