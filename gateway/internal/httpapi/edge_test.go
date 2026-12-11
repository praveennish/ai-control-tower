package httpapi

import (
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/openai"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
)

func TestRoutingEdges(t *testing.T) {
	e := newEnv(t, nil)
	cases := []struct {
		method, path string
		status       int
	}{
		{"GET", "/v1/chat/completions", 405},
		{"PUT", "/v1/chat/completions", 405},
		{"POST", "/v1/models", 405},
		{"GET", "/v1/completions", 404},
		{"GET", "/v1/chat/completions/extra", 404},
		{"POST", "/healthz", 405},
	}
	for _, tc := range cases {
		if rec := e.do(t, tc.method, tc.path, goodKey, ""); rec.Code != tc.status {
			t.Errorf("%s %s: got %d, want %d", tc.method, tc.path, rec.Code, tc.status)
		}
	}
	if e.provider.calls != 0 {
		t.Fatal("provider called")
	}
}

func TestAuthenticationEdges(t *testing.T) {
	e := newEnv(t, nil)
	for name, header := range map[string]string{
		"empty bearer":        "Bearer ",
		"basic scheme":        "Basic " + goodKey,
		"key without scheme":  goodKey,
		"key with extra text": "Bearer " + goodKey + "x",
		"key case changed":    "Bearer " + strings.ToUpper(goodKey),
	} {
		t.Run(name, func(t *testing.T) {
			rec := e.do(t, "POST", "/v1/chat/completions", "", chat(""), "Authorization", header)
			assertError(t, rec, 401, "invalid_api_key", "")
		})
	}
}

func TestEmptyAndMalformedBodiesAfterAuth(t *testing.T) {
	e := newEnv(t, nil)
	for name, body := range map[string]string{"empty": "", "null": "null", "array": "[]", "truncated": `{"model":"bank-chat-standard"`} {
		t.Run(name, func(t *testing.T) {
			assertError(t, e.do(t, "POST", "/v1/chat/completions", goodKey, body), 400, "invalid_request", "")
		})
	}
}

func TestHeaderValidation(t *testing.T) {
	e := newEnv(t, nil)
	valid := []string{
		"traceparent", "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
		"X-Data-Classification", "confidential",
		"X-Agent-Run-Id", "run.42:a-b_c",
		"X-Agent-Step-Id", strings.Repeat("s", 128),
	}
	if rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""), valid...); rec.Code != 200 {
		t.Fatalf("valid headers rejected: %d %s", rec.Code, rec.Body)
	}
	for _, tc := range []struct{ header, value string }{
		{"traceparent", "00-4BF92F3577B34DA6A3CE929D0E0E4736-00F067AA0BA902B7-01"},
		{"X-Data-Classification", "secret"},
		{"X-Agent-Run-Id", "has spaces"},
		{"X-Agent-Step-Id", strings.Repeat("s", 129)},
	} {
		rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""), tc.header, tc.value)
		assertError(t, rec, 400, "invalid_request", tc.header)
	}
	if strings.Contains(e.logs.String(), "has spaces") {
		t.Fatal("an invalid header value reached the logs")
	}
}

func TestModelsEndpointIsGovernedToo(t *testing.T) {
	stale := newEnv(t, nil)
	*stale.now = t0.Add(time.Hour)
	assertError(t, stale.do(t, "GET", "/v1/models", goodKey, ""), 503, "governance_unavailable", "")

	global := newEnv(t, func(b *bundle.Bundle) { b.Suspensions = []bundle.Suspension{{Kind: bundle.KindGlobal}} })
	assertError(t, global.do(t, "GET", "/v1/models", goodKey, ""), 403, "asset_suspended", "")

	consumer := newEnv(t, func(b *bundle.Bundle) {
		b.Suspensions = []bundle.Suspension{{Kind: bundle.KindConsumer, ID: "app-alpha"}}
	})
	assertError(t, consumer.do(t, "GET", "/v1/models", goodKey, ""), 403, "asset_suspended", "")
	if rec := consumer.do(t, "GET", "/v1/models", otherKey, ""); rec.Code != 200 {
		t.Fatalf("another consumer is unaffected: got %d", rec.Code)
	}
}

func TestSuspendingAnotherConsumerDoesNotAffectThisOne(t *testing.T) {
	e := newEnv(t, func(b *bundle.Bundle) {
		b.Suspensions = []bundle.Suspension{{Kind: bundle.KindConsumer, ID: "app-beta"}}
	})
	if rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat("")); rec.Code != 200 {
		t.Fatalf("got %d", rec.Code)
	}
}

func TestToolCallResponseShape(t *testing.T) {
	e := newEnv(t, nil)
	e.provider.result = &provider.Result{
		FinishReason: "tool_calls", PromptTokens: 3, CompletionTokens: 2,
		ToolCalls: []openaiToolCall{{ID: "toolu_1", Type: "function", Function: openaiFunctionCall{Name: "f", Arguments: `{"a":1}`}}},
	}
	rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat(`,"tools":[{"type":"function","function":{"name":"f"}}]`))
	body := rec.Body.String()
	if rec.Code != 200 || !strings.Contains(body, `"content":null`) || !strings.Contains(body, `"finish_reason":"tool_calls"`) ||
		!strings.Contains(body, `"arguments":"{\"a\":1}"`) {
		t.Fatalf("got %d %s", rec.Code, body)
	}
}

// Requests keep being governed correctly while new bundles are installed concurrently. Run with
// -race: the snapshot is swapped atomically and never mutated.
func TestConcurrentRequestsDuringBundleSwaps(t *testing.T) {
	e := newEnv(t, nil)
	stop := make(chan struct{})
	var swaps sync.WaitGroup
	swaps.Add(1)
	go func() {
		defer swaps.Done()
		for i := 1; ; i++ {
			select {
			case <-stop:
				return
			default:
			}
			b := *e.bundle
			b.IssuedAt = t0.Add(time.Duration(i) * time.Millisecond)
			b.Version = "policy-" + strings.Repeat("x", i%5)
			_ = e.store.Install(&b)
		}
	}()
	var reqs sync.WaitGroup
	for w := 0; w < 8; w++ {
		reqs.Add(1)
		go func() {
			defer reqs.Done()
			for i := 0; i < 50; i++ {
				if rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat("")); rec.Code != 200 {
					t.Errorf("got %d during a swap", rec.Code)
					return
				}
			}
		}()
	}
	reqs.Wait()
	close(stop)
	swaps.Wait()
}

type (
	openaiToolCall     = openai.ToolCall
	openaiFunctionCall = openai.FunctionCall
)
