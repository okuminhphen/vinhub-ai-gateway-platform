package provider

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/chat"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

const testKey = "synthetic-key"

// payload là nội dung một lượt gọi trong file mẫu, theo dạng PromptRouter của Python đưa cho provider.
type payload struct {
	Messages []struct {
		Role       string `json:"role"`
		Content    string `json:"content"`
		ToolCallID string `json:"tool_call_id"`
		ToolCalls  []struct {
			ID       string `json:"id"`
			Function struct {
				Name      string `json:"name"`
				Arguments string `json:"arguments"`
			} `json:"function"`
		} `json:"tool_calls"`
	} `json:"messages"`
	Tools             json.RawMessage `json:"tools"`
	ToolChoice        json.RawMessage `json:"tool_choice"`
	ParallelToolCalls json.RawMessage `json:"parallel_tool_calls"`
	ResponseFormat    json.RawMessage `json:"response_format"`
	Temperature       *float64        `json:"temperature"`
}

func (p *payload) request(t *testing.T, vendor Vendor, model string, maxOutputTokens int64) *Request {
	t.Helper()
	python := func(raw json.RawMessage) json.RawMessage {
		if raw == nil {
			return nil
		}
		text, err := pyjson.Format(string(raw))
		if err != nil {
			t.Fatal(err)
		}
		return json.RawMessage(text)
	}
	request := &Request{
		Vendor: vendor, Model: model, Key: testKey, Temperature: p.Temperature, MaxOutputTokens: maxOutputTokens,
		Options: chat.Options{
			Tools: python(p.Tools), ToolChoice: python(p.ToolChoice),
			ParallelToolCalls: python(p.ParallelToolCalls), ResponseFormat: python(p.ResponseFormat),
		},
	}
	for _, message := range p.Messages {
		read := chat.Message{Role: message.Role, Content: message.Content, ToolCallID: message.ToolCallID}
		for _, call := range message.ToolCalls {
			read.ToolCalls = append(read.ToolCalls, chat.ToolCall{
				ID: call.ID, Name: call.Function.Name, Arguments: call.Function.Arguments,
			})
		}
		request.Messages = append(request.Messages, read)
	}
	return request
}

func readGolden[T any](t *testing.T, name string) []T {
	t.Helper()
	data, err := os.ReadFile("../../testdata/golden/providers/" + name + ".json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []T
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) == 0 {
		t.Fatalf("%s holds no cases", name)
	}
	return cases
}

// newTestClient trả Client mà mọi hãng đều trỏ về handler.
func newTestClient(t *testing.T, handler http.HandlerFunc) *Client {
	t.Helper()
	server := httptest.NewServer(handler)
	t.Cleanup(server.Close)
	address, err := url.Parse(server.URL)
	if err != nil {
		t.Fatal(err)
	}
	return NewClient(TestEndpoints(address), "")
}

func TestRequestsMatchPython(t *testing.T) {
	type goldenRequest struct {
		Path    string            `json:"path"`
		Headers map[string]string `json:"headers"`
		Body    map[string]any    `json:"body"`
	}
	for vendor := range Endpoints() {
		var sent struct {
			path   string
			header http.Header
			body   []byte
		}
		client := newTestClient(t, func(_ http.ResponseWriter, r *http.Request) {
			sent.path, sent.header = r.URL.Path, r.Header
			sent.body, _ = io.ReadAll(r.Body)
		})
		separated := map[string]map[string]any{}
		for _, want := range readGolden[struct {
			Case            string         `json:"case"`
			Model           string         `json:"model"`
			MaxOutputTokens int64          `json:"max_output_tokens"`
			Payload         payload        `json:"payload"`
			Request         *goldenRequest `json:"request"`
		}](t, string(vendor)) {
			sent.body = nil
			_, err := client.Complete(t.Context(), want.Payload.request(t, vendor, want.Model, want.MaxOutputTokens))

			if want.Request == nil {
				if failure := (&Error{}); sent.body != nil || !errors.As(err, &failure) || failure.Kind != Unknown {
					t.Errorf("%s %s: sent %s, %v; want an unknown error and no call", want.Model, want.Case, sent.body, err)
				}
				continue
			}
			// LiteLLM chưa biết hai model Gemini 4 này nhận lời nhắc hệ thống nên gửi nó như lời của người dùng. Go gửi như
			// với gemini-4-hydrogen.
			switch want.Model {
			case "gemini-4-hydrogen":
				separated[want.Case] = want.Request.Body
			case "gemini-4-neon", "gemini-4-carbon":
				if separated[want.Case]["system_instruction"] != nil {
					want.Request.Body = separated[want.Case]
				}
			}

			if path := "/" + string(vendor) + want.Request.Path; sent.path != path {
				t.Errorf("%s %s: path is %s, want %s", want.Model, want.Case, sent.path, path)
			}
			for name, value := range want.Request.Headers {
				if got := sent.header.Get(name); got != strings.ReplaceAll(value, "<key>", testKey) {
					t.Errorf("%s %s: header %s is %q, want %q", want.Model, want.Case, name, got, value)
				}
			}
			var body map[string]any
			if err := json.Unmarshal(sent.body, &body); err != nil {
				t.Errorf("%s %s: %v", want.Model, want.Case, err)
			} else if !reflect.DeepEqual(body, want.Request.Body) {
				expected, _ := json.Marshal(want.Request.Body)
				t.Errorf("%s %s: sent\n%s\nwant\n%s", want.Model, want.Case, sent.body, expected)
			}
		}
	}
}

func TestOpenAIAnswersMatchPython(t *testing.T) { testAnswers(t, "openai_replies") }
func TestGeminiAnswersMatchPython(t *testing.T) { testAnswers(t, "gemini_replies") }

func testAnswers(t *testing.T, golden string) {
	t.Helper()
	type goldenCall struct{ ID, Name, Arguments string }
	for _, want := range readGolden[struct {
		Case    string  `json:"case"`
		Vendor  Vendor  `json:"vendor"`
		Model   string  `json:"model"`
		Payload payload `json:"payload"`
		Status  int     `json:"status"`
		Body    *string `json:"body"`
		Outcome struct {
			Error        Kind         `json:"error"`
			Status       int          `json:"status"`
			Content      string       `json:"content"`
			FinishReason string       `json:"finish_reason"`
			ToolCalls    []goldenCall `json:"tool_calls"`
			Usage        *[2]int64    `json:"usage"`
		} `json:"outcome"`
	}](t, golden) {
		t.Run(want.Case, func(t *testing.T) {
			client := newTestClient(t, func(w http.ResponseWriter, _ *http.Request) {
				if want.Body == nil {
					panic(http.ErrAbortHandler) // ngắt kết nối giữa chừng
				}
				w.WriteHeader(want.Status)
				_, _ = io.WriteString(w, *want.Body)
			})
			got, err := client.Complete(t.Context(), want.Payload.request(t, want.Vendor, want.Model, 100))

			var usage *Usage
			if tokens := want.Outcome.Usage; tokens != nil {
				usage = &Usage{PromptTokens: tokens[0], CompletionTokens: tokens[1]}
			}
			if want.Case == "usage_null" || want.Case == "usage_empty" {
				usage = nil // Python ghi 0 token, tức là miễn phí. Đúng ra là chưa đo được.
			}
			if want.Vendor == Gemini && want.Case == "no_usage" { // LiteLLM bỏ cả câu trả lời vì thiếu usage
				want.Outcome.Error, want.Outcome.Content, want.Outcome.FinishReason = "", "Trời nắng", "stop"
			}
			if want.Outcome.Error != "" {
				var failure *Error
				if !errors.As(err, &failure) {
					t.Fatalf("got %+v, %v; want error %s", got, err, want.Outcome.Error)
				}
				if failure.Kind != want.Outcome.Error || failure.Status != want.Outcome.Status || !reflect.DeepEqual(failure.Usage, usage) {
					t.Errorf("got %+v usage %v, want %+v usage %v", failure, failure.Usage, want.Outcome, usage)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got.Content != want.Outcome.Content || got.FinishReason != want.Outcome.FinishReason || !reflect.DeepEqual(got.Usage, usage) {
				t.Errorf("got %+v usage %v, want %+v usage %v", got, got.Usage, want.Outcome, usage)
			}
			if len(got.ToolCalls) != len(want.Outcome.ToolCalls) {
				t.Fatalf("got tool calls %+v, want %+v", got.ToolCalls, want.Outcome.ToolCalls)
			}
			for i, call := range want.Outcome.ToolCalls {
				if call.ID == "<generated>" {
					if !strings.HasPrefix(got.ToolCalls[i].ID, "call_") || len(got.ToolCalls[i].ID) != len("call_")+24 {
						t.Errorf("generated ID is %q", got.ToolCalls[i].ID)
					}
					got.ToolCalls[i].ID = call.ID
				}
				if want.Case == "tool_call_object_arguments" { // LiteLLM viết chữ có dấu thành mã \u
					call.Arguments, _ = pyjson.Format(call.Arguments)
				}
				if got.ToolCalls[i] != chat.ToolCall(call) {
					t.Errorf("got tool call %+v, want %+v", got.ToolCalls[i], call)
				}
			}
		})
	}
}

var question = &Request{
	Vendor: OpenAI, Model: "gpt-6.2-sol", Key: testKey, MaxOutputTokens: 10,
	Messages: []chat.Message{{Role: "user", Content: "Xin chào"}},
}

func TestSlowAnswerIsATimeout(t *testing.T) {
	for name, handler := range map[string]http.HandlerFunc{
		"before the headers": func(_ http.ResponseWriter, r *http.Request) { <-r.Context().Done() },
		"in the middle of the body": func(w http.ResponseWriter, r *http.Request) {
			_, _ = io.WriteString(w, `{"choices": [`)
			w.(http.Flusher).Flush()
			<-r.Context().Done()
		},
	} {
		t.Run(name, func(t *testing.T) {
			client := newTestClient(t, func(w http.ResponseWriter, r *http.Request) {
				_, _ = io.Copy(io.Discard, r.Body) // đọc hết body thì server mới biết client đã ngắt
				handler(w, r)
			})
			ctx, cancel := context.WithTimeout(t.Context(), 50*time.Millisecond)
			defer cancel()
			_, err := client.Complete(ctx, question)
			if failure := (&Error{}); !errors.As(err, &failure) || failure.Kind != Timeout {
				t.Errorf("got %v, want a timeout", err)
			}
		})
	}
}

func TestCancelledCallIsNotAVendorFailure(t *testing.T) {
	client := newTestClient(t, func(_ http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		<-r.Context().Done()
	})
	ctx, cancel := context.WithCancel(t.Context())
	time.AfterFunc(50*time.Millisecond, cancel)
	if _, err := client.Complete(ctx, question); !errors.Is(err, context.Canceled) {
		t.Errorf("got %v, want context.Canceled", err)
	}
}

func TestUnreachableVendorIsAConnectionError(t *testing.T) {
	server := httptest.NewServer(http.NotFoundHandler())
	address, _ := url.Parse(server.URL)
	server.Close()
	_, err := NewClient(TestEndpoints(address), "").Complete(t.Context(), question)
	if failure := (&Error{}); !errors.As(err, &failure) || failure.Kind != Connection {
		t.Errorf("got %v, want a connection error", err)
	}
}

func TestTruncatedAnswerIsAConnectionError(t *testing.T) {
	client := newTestClient(t, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Length", "100")
		_, _ = io.WriteString(w, `{"choices": [`)
	})
	_, err := client.Complete(t.Context(), question)
	if failure := (&Error{}); !errors.As(err, &failure) || failure.Kind != Connection {
		t.Errorf("got %v, want a connection error", err)
	}
}

// Đi theo chuyển hướng sẽ gửi key và nội dung tới một địa chỉ không nằm trong danh sách.
func TestRedirectIsNotFollowed(t *testing.T) {
	followed := false
	other := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { followed = true }))
	defer other.Close()
	client := newTestClient(t, func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL, http.StatusTemporaryRedirect)
	})
	_, err := client.Complete(t.Context(), question)
	if failure := (&Error{}); !errors.As(err, &failure) || failure.Kind != Unknown || followed {
		t.Errorf("got %v, followed %v; want an unknown error and no second call", err, followed)
	}
}

func TestErrorsDoNotCarryVendorText(t *testing.T) {
	client := newTestClient(t, func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusUnauthorized)
		_, _ = io.WriteString(w, `{"error": {"message": "Incorrect API key provided: `+testKey+`"}}`)
	})
	_, err := client.Complete(t.Context(), question)
	if err == nil || strings.Contains(err.Error(), testKey) || strings.Contains(err.Error(), "Incorrect") {
		t.Errorf("error is %v", err)
	}
}

func TestReasoningEffort(t *testing.T) {
	for _, test := range []struct {
		model, configured string
		withTools         bool
		want              string
	}{
		{"gpt-6-luna", "", false, "none"},
		{"gpt-6-luna", "high", false, "none"}, // cấu hình chỉ áp dụng cho dòng gpt-5 và o
		{"gpt-5", "", false, "minimal"},
		{"gpt-5-mini", "none", false, "minimal"}, // dòng này từ chối "none"
		{"gpt-5.4-mini", "", false, "low"},
		{"gpt-5.4-mini", "none", false, "none"},
		{"gpt-5.4-mini", "high", false, "high"},
		{"gpt-5.4-mini", "high", true, "none"},
		{"gpt-5.1", "high", true, "high"},
		{"o4-mini", "medium", false, "medium"},
		{"gpt-6.2-sol", "high", false, ""}, // không phải dòng nhận cấu hình này
		{"gpt-4.1", "high", false, ""},
	} {
		if got := openAIEffort(test.model, test.configured, test.withTools); got != test.want {
			t.Errorf("openAIEffort(%q, %q, %v) = %q, want %q", test.model, test.configured, test.withTools, got, test.want)
		}
	}
}

func TestTemperatureIsOnlySentWhereAccepted(t *testing.T) {
	for _, test := range []struct {
		vendor Vendor
		model  string
		want   bool
	}{
		{OpenAI, "gpt-4.1", false}, {OpenAI, "gpt-5.6-luna", true}, {OpenAI, "gpt-6.2-astra", true}, {OpenAI, "o3", true},
		{Anthropic, "claude-3-haiku", false}, {Anthropic, "claude-sonnet-4-6", false}, {Anthropic, "claude-opus-4-0", false},
		{Anthropic, "claude-opus-4-61", true}, {Anthropic, "claude-opus-4-7", true}, {Anthropic, "claude-haiku-5-5", true},
		{DeepSeek, "deepseek-v4-flash", false}, {Alibaba, "qwen-flash", false},
	} {
		if got := rejectsTemperature(test.vendor, test.model); got != test.want {
			t.Errorf("rejectsTemperature(%s, %s) = %v, want %v", test.vendor, test.model, got, test.want)
		}
	}
}

func TestCallDoesNotChangeTheRequest(t *testing.T) {
	client := newTestClient(t, func(http.ResponseWriter, *http.Request) {})
	request := &Request{Vendor: OpenAI, Model: "gpt-6.2-sol", MaxOutputTokens: 10, Messages: []chat.Message{
		{Role: "user", Content: "a"},
		{Role: "assistant", ToolCalls: []chat.ToolCall{{ID: "x", Name: "f", Arguments: "{}"}}},
		{Role: "tool", ToolCallID: "x", Content: "1"},
	}}
	_, _ = client.Complete(t.Context(), request)
	if request.Messages[1].ToolCalls[0].ID != "x" || request.Messages[2].ToolCallID != "x" {
		t.Error("the next model in the chain would receive changed tool call IDs")
	}
}

func FuzzOpenAIAnswer(f *testing.F) {
	f.Add([]byte(`{"choices": [{"message": {"content": "a"}, "finish_reason": "stop"}]}`))
	f.Add([]byte(`{"choices": [{"message": {"tool_calls": [{"id": 1, "function": null}]}}]}`))
	request := &Request{Options: chat.Options{Tools: json.RawMessage(`[]`), ResponseFormat: json.RawMessage(`{}`)}}
	f.Fuzz(func(t *testing.T, body []byte) {
		answer, err := finish(openAIAnswer(body, request))
		if (answer == nil) == (err == nil) {
			t.Errorf("%q gives %v, %v", body, answer, err)
		}
		if answer != nil && len(answer.ToolCalls) == 0 && len(bytes.TrimSpace([]byte(answer.Content))) == 0 {
			t.Errorf("%q gives an empty answer", body)
		}
	})
}
