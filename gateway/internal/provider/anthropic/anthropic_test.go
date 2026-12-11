package anthropic

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/openai"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
)

func decode(t *testing.T, body string) *openai.ChatRequest {
	t.Helper()
	req, err := openai.DecodeChatRequest([]byte(body))
	if err != nil {
		t.Fatalf("test request rejected: %s", err.Message)
	}
	return req
}

func TestTranslateRequest(t *testing.T) {
	chat := decode(t, `{"model":"bank-chat-standard","stop":["END"],"parallel_tool_calls":false,
		"tools":[{"type":"function","function":{"name":"get_status","description":"Look up a case"}}],
		"messages":[{"role":"system","content":"Be brief."},{"role":"user","content":"Status of D-1?"},
		{"role":"assistant","content":"Checking.","tool_calls":[
			{"id":"call_1","type":"function","function":{"name":"get_status","arguments":"{\"id\":\"D-1\"}"}},
			{"id":"call_2","type":"function","function":{"name":"get_status","arguments":"{\"id\":\"D-2\"}"}}]},
		{"role":"tool","tool_call_id":"call_1","content":"open"},
		{"role":"tool","tool_call_id":"call_2","content":"closed"},
		{"role":"system","content":"Answer in one line."}]}`)
	got, err := translateRequest(&provider.Request{Chat: chat, Model: "claude-haiku-5-5", MaxTokens: 300})
	if err != nil {
		t.Fatal(err)
	}
	wire, _ := json.Marshal(got)
	want := `{"model":"claude-haiku-5-5","max_tokens":300,"system":"Be brief.\n\nAnswer in one line.",` +
		`"messages":[{"role":"user","content":[{"type":"text","text":"Status of D-1?"}]},` +
		`{"role":"assistant","content":[{"type":"text","text":"Checking."},` +
		`{"type":"tool_use","id":"call_1","name":"get_status","input":{"id":"D-1"}},` +
		`{"type":"tool_use","id":"call_2","name":"get_status","input":{"id":"D-2"}}]},` +
		`{"role":"user","content":[{"type":"tool_result","tool_use_id":"call_1","content":"open"},` +
		`{"type":"tool_result","tool_use_id":"call_2","content":"closed"}]}],` +
		`"stop_sequences":["END"],` +
		`"tools":[{"name":"get_status","description":"Look up a case","input_schema":{"type":"object","properties":{}}}],` +
		`"tool_choice":{"type":"auto","disable_parallel_tool_use":true}}`
	if string(wire) != want {
		t.Fatalf("wire request:\n got %s\nwant %s", wire, want)
	}
}

func TestToolChoiceMapping(t *testing.T) {
	base := `{"model":"m","messages":[{"role":"user","content":"q"}],"tools":[{"type":"function","function":{"name":"f"}}]`
	cases := map[string]string{
		base + `}`:                          `null`,
		base + `,"tool_choice":"auto"}`:     `{"type":"auto"}`,
		base + `,"tool_choice":"none"}`:     `{"type":"none"}`,
		base + `,"tool_choice":"required"}`: `{"type":"any"}`,
		base + `,"tool_choice":{"type":"function","function":{"name":"f"}}}`: `{"type":"tool","name":"f"}`,
	}
	for body, want := range cases {
		got, _ := json.Marshal(translateToolChoice(decode(t, body)))
		if string(got) != want {
			t.Errorf("%s\n got %s, want %s", body, got, want)
		}
	}
}

func TestSamplingIsPassedThroughWhenSent(t *testing.T) {
	got, err := translateRequest(&provider.Request{
		Chat: decode(t, `{"model":"m","temperature":0.3,"top_p":0.8,"messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 1,
	})
	if err != nil || *got.Temperature != 0.3 || *got.TopP != 0.8 {
		t.Fatalf("got %+v %v", got, err)
	}
}

func TestToolArgumentsMustBeAnObject(t *testing.T) {
	chat := decode(t, `{"model":"m","messages":[{"role":"assistant","tool_calls":[
		{"id":"c","type":"function","function":{"name":"f","arguments":"[1,2]"}}]}]}`)
	_, err := translateRequest(&provider.Request{Chat: chat, Model: "x", MaxTokens: 1})
	var invalid *provider.InvalidRequestError
	if !errors.As(err, &invalid) || invalid.Param != "messages[0].tool_calls[0].function.arguments" {
		t.Fatalf("got %v", err)
	}
}

func TestOnlySystemMessagesIsInvalid(t *testing.T) {
	_, err := translateRequest(&provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"system","content":"s"}]}`)})
	var invalid *provider.InvalidRequestError
	if !errors.As(err, &invalid) || invalid.Param != "messages" {
		t.Fatalf("got %v", err)
	}
}

func TestTranslateResponse(t *testing.T) {
	cases := []struct {
		name, body, wantText, wantFinish string
		wantCalls                        int
	}{
		{"text with thinking first", `{"content":[{"type":"thinking","thinking":"","signature":"s"},{"type":"text","text":"Hello"}],"stop_reason":"end_turn"}`, "Hello", "stop", 0},
		{"tool use", `{"content":[{"type":"tool_use","id":"toolu_1","name":"f","input":{"a":1}}],"stop_reason":"tool_use"}`, "<nil>", "tool_calls", 1},
		{"max tokens", `{"content":[{"type":"text","text":"Hel"}],"stop_reason":"max_tokens"}`, "Hel", "length", 0},
		{"stop sequence", `{"content":[{"type":"text","text":"a"}],"stop_reason":"stop_sequence"}`, "a", "stop", 0},
		{"refusal", `{"content":[],"stop_reason":"refusal"}`, "", "content_filter", 0},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var msg messageResponse
			if err := json.Unmarshal([]byte(tc.body), &msg); err != nil {
				t.Fatal(err)
			}
			res, err := translateResponse(&msg, "req_1")
			if err != nil {
				t.Fatal(err)
			}
			text := "<nil>"
			if res.Text != nil {
				text = *res.Text
			}
			if text != tc.wantText || res.FinishReason != tc.wantFinish || len(res.ToolCalls) != tc.wantCalls {
				t.Fatalf("got text %q finish %q calls %d", text, res.FinishReason, len(res.ToolCalls))
			}
		})
	}
}

func TestUnknownStopReasonIsAnUpstreamError(t *testing.T) {
	_, err := translateResponse(&messageResponse{StopReason: "mystery"}, "req_1")
	var perr *provider.Error
	if !errors.As(err, &perr) {
		t.Fatalf("got %v", err)
	}
}

// fakeAnthropic answers like the Messages API and records what it received.
func fakeAnthropic(t *testing.T, status int, body string, delay time.Duration) (*httptest.Server, *http.Request) {
	t.Helper()
	got := &http.Request{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		*got = *r.Clone(context.Background())
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-time.After(delay):
		case <-r.Context().Done():
			return
		}
		w.Header().Set("request-id", "req_fake_1")
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	t.Cleanup(srv.Close)
	return srv, got
}

func TestCompleteSendsHeadersAndParsesUsage(t *testing.T) {
	srv, got := fakeAnthropic(t, 200, `{"content":[{"type":"text","text":"hi"}],"stop_reason":"end_turn",
		"usage":{"input_tokens":10,"output_tokens":3,"cache_creation_input_tokens":2,"cache_read_input_tokens":1}}`, 0)
	c := &Client{BaseURL: srv.URL + "/", APIKey: "sk-test", HTTP: srv.Client()}
	res, err := c.Complete(context.Background(), &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5})
	if err != nil {
		t.Fatal(err)
	}
	if got.URL.Path != "/v1/messages" || got.Header.Get("x-api-key") != "sk-test" || got.Header.Get("anthropic-version") != APIVersion {
		t.Fatalf("request: path %s headers %v", got.URL.Path, got.Header)
	}
	if res.PromptTokens != 13 || res.CompletionTokens != 3 || res.ProviderID != "req_fake_1" {
		t.Fatalf("result: %+v", res)
	}
}

func TestCompleteMapsErrors(t *testing.T) {
	cases := []struct {
		name    string
		status  int
		body    string
		timeout bool
		errType string
	}{
		{"overloaded", 529, `{"type":"error","error":{"type":"overloaded_error","message":"Overloaded"},"request_id":"r"}`, false, "overloaded_error"},
		{"rate limited", 429, `{"type":"error","error":{"type":"rate_limit_error","message":"slow down"}}`, false, "rate_limit_error"},
		{"bad request", 400, `{"type":"error","error":{"type":"invalid_request_error","message":"temperature: not supported"}}`, false, "invalid_request_error"},
		{"provider timeout", 504, `{"type":"error","error":{"type":"timeout_error","message":"t"}}`, true, ""},
		{"not json", 500, `<html>oops</html>`, false, ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			srv, _ := fakeAnthropic(t, tc.status, tc.body, 0)
			c := &Client{BaseURL: srv.URL, APIKey: "k", HTTP: srv.Client()}
			_, err := c.Complete(context.Background(), &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5})
			if tc.timeout {
				if !errors.Is(err, provider.ErrTimeout) {
					t.Fatalf("got %v, want ErrTimeout", err)
				}
				return
			}
			var perr *provider.Error
			if !errors.As(err, &perr) || perr.Status != tc.status || perr.Type != tc.errType {
				t.Fatalf("got %#v", err)
			}
		})
	}
}

func TestCompleteTimesOutOnTheGatewayDeadline(t *testing.T) {
	srv, _ := fakeAnthropic(t, 200, `{}`, 2*time.Second)
	c := &Client{BaseURL: srv.URL, APIKey: "k", HTTP: srv.Client()}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	_, err := c.Complete(ctx, &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5})
	if !errors.Is(err, provider.ErrTimeout) {
		t.Fatalf("got %v, want ErrTimeout", err)
	}
}

func TestConnectionRefusedIsAnUpstreamError(t *testing.T) {
	srv, _ := fakeAnthropic(t, 200, `{}`, 0)
	url := srv.URL
	srv.Close()
	c := &Client{BaseURL: url, APIKey: "k", HTTP: &http.Client{}}
	_, err := c.Complete(context.Background(), &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5})
	var perr *provider.Error
	if !errors.As(err, &perr) || !strings.Contains(perr.Detail, "refused") {
		t.Fatalf("got %v", err)
	}
}
