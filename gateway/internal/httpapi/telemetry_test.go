package httpapi

import (
	"context"
	"regexp"
	"strings"
	"testing"

	"github.com/praveennish/ai-control-tower/gateway/internal/telemetry"
	"github.com/prometheus/client_golang/prometheus/testutil"
	"github.com/prometheus/common/expfmt"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
)

// telemetryEnv is an env whose handler records spans in memory and keeps metrics.
func telemetryEnv(t *testing.T) (*env, *tracetest.SpanRecorder, *telemetry.Metrics) {
	t.Helper()
	e := newEnv(t, withPaidRoute(1_000_000_000))
	recorder := tracetest.NewSpanRecorder()
	tracing, err := telemetry.SetupTracing(context.Background(), "gateway-test", "t", "", 1,
		sdktrace.WithSpanProcessor(recorder))
	if err != nil {
		t.Fatal(err)
	}
	metrics := telemetry.NewMetrics(telemetry.Gauges{
		BundleAgeSeconds: e.store.AgeSeconds, BundleVersion: func() float64 { return 7 },
		UsageBacklog: func() float64 { return float64(e.ledger.Backlog()) },
	})
	h := &Handler{
		Store: e.store, Spend: e.ledger, Tracer: tracing.Tracer, Metrics: metrics,
		Providers: e.providers(), Log: e.log(), Now: e.clock(), MaxBodyBytes: 1 << 20,
		ProviderTimeout: 1e9, RetryAfter: 15e9,
	}
	e.handler = h.Routes()
	return e, recorder, metrics
}

func attrs(span sdktrace.ReadOnlySpan) map[string]attribute.Value {
	out := map[string]attribute.Value{}
	for _, kv := range span.Attributes() {
		out[string(kv.Key)] = kv.Value
	}
	return out
}

func byName(spans []sdktrace.ReadOnlySpan, name string) sdktrace.ReadOnlySpan {
	for _, s := range spans {
		if s.Name() == name {
			return s
		}
	}
	return nil
}

func TestSpanTreeFollowsGenAIConventions(t *testing.T) {
	e, recorder, _ := telemetryEnv(t)
	e.provider.result.PromptTokens, e.provider.result.CompletionTokens = 12, 5
	rec := e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(""))
	if rec.Code != 200 {
		t.Fatalf("got %d", rec.Code)
	}
	spans := recorder.Ended()
	server, chat, call := byName(spans, "POST /v1/chat/completions"), byName(spans, "chat "+paidAlias), byName(spans, "POST /v1/messages")
	if server == nil || chat == nil || call == nil {
		t.Fatalf("spans: %v", spans)
	}
	if chat.Parent().SpanID() != server.SpanContext().SpanID() || call.Parent().SpanID() != chat.SpanContext().SpanID() {
		t.Fatal("spans are not nested server → chat → provider call")
	}
	ca := attrs(chat)
	if ca["gen_ai.operation.name"].AsString() != "chat" || ca["gen_ai.request.model"].AsString() != paidAlias ||
		ca["act.consumer.id"].AsString() != "app-alpha" || ca["act.route.version"].AsInt64() != 1 {
		t.Fatalf("chat span: %v", ca)
	}
	pa := attrs(call)
	if pa["gen_ai.provider.name"].AsString() != "anthropic" || pa["gen_ai.response.model"].AsString() != "claude-opus-5-5" ||
		pa["gen_ai.usage.input_tokens"].AsInt64() != 12 || pa["gen_ai.usage.output_tokens"].AsInt64() != 5 ||
		pa["act.cost_usd"].AsFloat64() != 37000/1e9 {
		t.Fatalf("provider span: %v", pa)
	}
	if attrs(server)["http.response.status_code"].AsInt64() != 200 {
		t.Fatal("server span status")
	}
}

func TestCallersTraceIsContinued(t *testing.T) {
	e, recorder, _ := telemetryEnv(t)
	const traceID = "4bf92f3577b34da6a3ce929d0e0e4736"
	e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""), "traceparent", "00-"+traceID+"-00f067aa0ba902b7-01")
	for _, s := range recorder.Ended() {
		if s.SpanContext().TraceID().String() != traceID {
			t.Fatalf("span %s has trace %s", s.Name(), s.SpanContext().TraceID())
		}
	}
	server := byName(recorder.Ended(), "POST /v1/chat/completions")
	if server.Parent().SpanID().String() != "00f067aa0ba902b7" {
		t.Fatal("the server span is not a child of the caller's span")
	}
	// The same trace ID reaches the usage event and the access log, for correlation (E1, E3).
	if ev := e.ledger.Unsent(1); ev[0].TraceID != traceID {
		t.Fatalf("usage event trace: %q", ev[0].TraceID)
	}
	if !strings.Contains(e.logs.String(), `"trace_id":"`+traceID+`"`) {
		t.Fatal("access log misses the trace ID")
	}
}

func TestNoPromptOrReplyTextOnSpans(t *testing.T) {
	e, recorder, _ := telemetryEnv(t)
	secretPrompt := "my card number is 4111 1111 1111 1111"
	e.do(t, "POST", "/v1/chat/completions", goodKey,
		`{"model":"`+alias+`","messages":[{"role":"user","content":"`+secretPrompt+`"}]}`)
	for _, s := range recorder.Ended() {
		for _, kv := range s.Attributes() {
			if strings.Contains(kv.Value.Emit(), "4111") || strings.Contains(kv.Value.Emit(), "Hello from the provider") {
				t.Fatalf("content leaked on span %s attribute %s", s.Name(), kv.Key)
			}
		}
	}
}

func TestRefusalsAndFailuresAreVisibleOnSpans(t *testing.T) {
	e, recorder, _ := telemetryEnv(t)
	e.do(t, "POST", "/v1/chat/completions", "wrong-key", chat(""))
	server := byName(recorder.Ended(), "POST /v1/chat/completions")
	if attrs(server)["act.error_code"].AsString() != "invalid_api_key" || server.Status().Code == codes.Error {
		t.Fatal("a 4xx refusal is recorded but is not a server error")
	}
	e.provider.err = errTimeoutForTest()
	e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""))
	spans := recorder.Ended()
	call := byName(spans[len(spans)-3:], "POST /v1/messages")
	if call == nil || call.Status().Code != codes.Error {
		t.Fatal("a provider timeout must mark the provider span as an error")
	}
	if last := spans[len(spans)-1]; last.Status().Code != codes.Error {
		t.Fatal("a 504 must mark the server span as an error")
	}
}

var serverTiming = regexp.MustCompile(`^gw;dur=\d+\.\d{2}(, provider;dur=\d+\.\d{2})?$`)

func TestServerTimingHeader(t *testing.T) {
	e, _, _ := telemetryEnv(t)
	ok := e.do(t, "POST", "/v1/chat/completions", goodKey, chat("")).Header().Get("Server-Timing")
	if !serverTiming.MatchString(ok) || !strings.Contains(ok, "provider;dur=") {
		t.Fatalf("success: %q", ok)
	}
	refused := e.do(t, "POST", "/v1/chat/completions", "wrong", chat("")).Header().Get("Server-Timing")
	if !serverTiming.MatchString(refused) || strings.Contains(refused, "provider") {
		t.Fatalf("refusal: %q", refused)
	}
}

func TestMetricsAreRecordedWithBoundedLabels(t *testing.T) {
	e, _, m := telemetryEnv(t)
	e.provider.result.PromptTokens, e.provider.result.CompletionTokens = 12, 5
	e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(""))
	e.do(t, "POST", "/v1/chat/completions", "wrong", chat(""))
	// An alias the caller made up must not become a label value (cardinality attack).
	e.do(t, "POST", "/v1/chat/completions", goodKey, `{"model":"made-up-alias-123","messages":[{"role":"user","content":"x"}]}`)

	checks := map[string]float64{
		"ok":              testutil.ToFloat64(m.Requests.WithLabelValues("app-alpha", paidAlias, "paid", "200", "ok")),
		"invalid key":     testutil.ToFloat64(m.Requests.WithLabelValues("-", "-", "-", "401", "invalid_api_key")),
		"unknown alias":   testutil.ToFloat64(m.Requests.WithLabelValues("app-alpha", "-", "-", "404", "model_not_found")),
		"input tokens":    testutil.ToFloat64(m.Tokens.WithLabelValues("app-alpha", paidAlias, "paid", "in")),
		"output tokens":   testutil.ToFloat64(m.Tokens.WithLabelValues("app-alpha", paidAlias, "paid", "out")),
		"cost (USD x1e9)": testutil.ToFloat64(m.Cost.WithLabelValues("app-alpha", "paid")) * 1e9,
	}
	want := map[string]float64{"ok": 1, "invalid key": 1, "unknown alias": 1, "input tokens": 12, "output tokens": 5, "cost (USD x1e9)": 37000}
	for k, v := range want {
		if got := checks[k]; got < v-0.5 || got > v+0.5 {
			t.Errorf("%s: got %v, want %v", k, got, v)
		}
	}
	if testutil.CollectAndCount(m.Overhead) != 1 {
		t.Error("overhead histogram missing")
	}
	exposition, _ := testutil.CollectAndFormat(m.Requests, expfmt.TypeTextPlain)
	if strings.Contains(string(exposition), "made-up-alias") {
		t.Fatal("a caller-controlled alias became a metric label")
	}
}

func TestGaugesReadLiveValues(t *testing.T) {
	e, _, m := telemetryEnv(t)
	if got := testutil.ToFloat64(m.BundleAge); got != 0 {
		t.Fatalf("bundle age at install time: %v", got)
	}
	e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""))
	if testutil.ToFloat64(m.UsageBacklog) != 1 || testutil.ToFloat64(m.BundleVersion) != 7 {
		t.Fatal("gauges")
	}
}
