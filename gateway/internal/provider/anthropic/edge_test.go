package anthropic

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/trace"
)

func TestResponseEdges(t *testing.T) {
	cases := []struct {
		name, body, wantText, wantFinish string
		wantArgs                         string
	}{
		{"several text blocks are joined", `{"content":[{"type":"text","text":"Hel"},{"type":"text","text":"lo"}],"stop_reason":"end_turn"}`, "Hello", "stop", ""},
		{"empty reply is an empty string, not null", `{"content":[],"stop_reason":"end_turn"}`, "", "stop", ""},
		{"text and tool call together", `{"content":[{"type":"text","text":"Checking."},{"type":"tool_use","id":"t","name":"f","input":{"x":"y"}}],"stop_reason":"tool_use"}`, "Checking.", "tool_calls", `{"x":"y"}`},
		{"tool call without input", `{"content":[{"type":"tool_use","id":"t","name":"f"}],"stop_reason":"tool_use"}`, "<nil>", "tool_calls", `{}`},
		{"unknown block types are ignored", `{"content":[{"type":"redacted_thinking","data":"x"},{"type":"text","text":"ok"}],"stop_reason":"end_turn"}`, "ok", "stop", ""},
		{"pause_turn ends as stop", `{"content":[{"type":"text","text":"a"}],"stop_reason":"pause_turn"}`, "a", "stop", ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var msg messageResponse
			if err := json.Unmarshal([]byte(tc.body), &msg); err != nil {
				t.Fatal(err)
			}
			res, err := translateResponse(&msg, "r")
			if err != nil {
				t.Fatal(err)
			}
			text := "<nil>"
			if res.Text != nil {
				text = *res.Text
			}
			if text != tc.wantText || res.FinishReason != tc.wantFinish {
				t.Fatalf("got text %q finish %q", text, res.FinishReason)
			}
			if tc.wantArgs != "" && res.ToolCalls[0].Function.Arguments != tc.wantArgs {
				t.Fatalf("arguments: got %s", res.ToolCalls[0].Function.Arguments)
			}
		})
	}
}

func TestRequestTranslationEdges(t *testing.T) {
	t.Run("tool results then a user message stay separate turns", func(t *testing.T) {
		chat := decode(t, `{"model":"m","messages":[
			{"role":"assistant","tool_calls":[{"id":"c","type":"function","function":{"name":"f","arguments":"{}"}}]},
			{"role":"tool","tool_call_id":"c","content":"r"},{"role":"user","content":"thanks"}]}`)
		got, err := translateRequest(&provider.Request{Chat: chat, Model: "x", MaxTokens: 1})
		if err != nil {
			t.Fatal(err)
		}
		if len(got.Messages) != 3 || got.Messages[1].Content[0].Type != "tool_result" || got.Messages[2].Content[0].Text != "thanks" {
			t.Fatalf("got %+v", got.Messages)
		}
		if isToolResults(got.Messages[2]) {
			t.Fatal("a text message counted as tool results")
		}
	})
	t.Run("empty assistant text is dropped", func(t *testing.T) {
		chat := decode(t, `{"model":"m","messages":[{"role":"user","content":"q"},{"role":"assistant","content":""},{"role":"user","content":"again"}]}`)
		got, _ := translateRequest(&provider.Request{Chat: chat, Model: "x", MaxTokens: 1})
		if len(got.Messages) != 2 {
			t.Fatalf("got %d messages", len(got.Messages))
		}
	})
	t.Run("empty tool result content is sent as an empty string", func(t *testing.T) {
		chat := decode(t, `{"model":"m","messages":[{"role":"tool","tool_call_id":"c","content":""}]}`)
		got, _ := translateRequest(&provider.Request{Chat: chat, Model: "x", MaxTokens: 1})
		wire, _ := json.Marshal(got.Messages[0])
		if !strings.Contains(string(wire), `"content":""`) {
			t.Fatalf("got %s", wire)
		}
	})
	t.Run("user field is not forwarded", func(t *testing.T) {
		chat := decode(t, `{"model":"m","user":"customer-123","messages":[{"role":"user","content":"q"}]}`)
		got, _ := translateRequest(&provider.Request{Chat: chat, Model: "x", MaxTokens: 1})
		wire, _ := json.Marshal(got)
		if strings.Contains(string(wire), "customer-123") {
			t.Fatalf("user leaked to the provider: %s", wire)
		}
	})
}

func TestProviderFailureEdges(t *testing.T) {
	cases := []struct {
		name   string
		status int
		body   string
	}{
		{"200 that is not JSON", 200, `<html>`},
		{"200 with an unknown stop reason", 200, `{"content":[],"stop_reason":"mystery"}`},
		{"401 from the provider (our key is wrong)", 401, `{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}`},
		{"empty 503", 503, ``},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			srv, _ := fakeAnthropic(t, tc.status, tc.body, 0)
			c := &Client{BaseURL: srv.URL, APIKey: "k", HTTP: srv.Client()}
			_, err := c.Complete(context.Background(), &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5})
			var perr *provider.Error
			if !errors.As(err, &perr) {
				t.Fatalf("got %v, want a provider error", err)
			}
			if perr.Error() == "" || perr.ProviderID == "" {
				t.Fatalf("error details missing: %+v", perr)
			}
		})
	}
}

func TestOversizedProviderResponseIsCutAndRejected(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(`{"content":[{"type":"text","text":"`))
		_, _ = w.Write([]byte(strings.Repeat("a", maxResponseBytes+10)))
		_, _ = w.Write([]byte(`"}],"stop_reason":"end_turn"}`))
	}))
	defer srv.Close()
	c := &Client{BaseURL: srv.URL, APIKey: "k", HTTP: srv.Client()}
	_, err := c.Complete(context.Background(), &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5})
	var perr *provider.Error
	if !errors.As(err, &perr) {
		t.Fatalf("got %v", err)
	}
}

func TestErrorTypesHaveMessages(t *testing.T) {
	inv := &provider.InvalidRequestError{Param: "p", Message: "m"}
	if inv.Error() != "m" {
		t.Fatal(inv.Error())
	}
}

func TestTraceContextIsPassedToTheProvider(t *testing.T) {
	otel.SetTextMapPropagator(propagation.TraceContext{})
	srv, got := fakeAnthropic(t, 200, `{"content":[{"type":"text","text":"hi"}],"stop_reason":"end_turn"}`, 0)
	c := &Client{BaseURL: srv.URL, APIKey: "k", HTTP: srv.Client()}
	tid, _ := trace.TraceIDFromHex("4bf92f3577b34da6a3ce929d0e0e4736")
	sid, _ := trace.SpanIDFromHex("00f067aa0ba902b7")
	ctx := trace.ContextWithSpanContext(context.Background(),
		trace.NewSpanContext(trace.SpanContextConfig{TraceID: tid, SpanID: sid, TraceFlags: trace.FlagsSampled}))
	if _, err := c.Complete(ctx, &provider.Request{Chat: decode(t, `{"model":"m","messages":[{"role":"user","content":"q"}]}`), Model: "x", MaxTokens: 5}); err != nil {
		t.Fatal(err)
	}
	if got.Header.Get("traceparent") != "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01" {
		t.Fatalf("traceparent: %q", got.Header.Get("traceparent"))
	}
}
