package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/auth"
	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
	"github.com/praveennish/ai-control-tower/gateway/internal/spend"
)

const (
	goodKey  = "act_test_key_alpha"
	otherKey = "act_test_key_beta"
	alias    = "bank-chat-standard"
)

var t0 = time.Date(2026, 12, 11, 8, 0, 0, 0, time.UTC)

// fakeProvider stands in for a provider adapter. It is safe for concurrent use.
type fakeProvider struct {
	mu     sync.Mutex
	result *provider.Result
	err    error
	calls  int
	last   *provider.Request
}

func (f *fakeProvider) Complete(_ context.Context, req *provider.Request) (*provider.Result, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls++
	f.last = req
	return f.result, f.err
}

type env struct {
	handler  http.Handler
	store    *bundle.Store
	provider *fakeProvider
	bundle   *bundle.Bundle
	now      *time.Time
	logs     *bytes.Buffer
	ledger   *spend.Ledger
}

func newEnv(t *testing.T, edit func(b *bundle.Bundle)) *env {
	t.Helper()
	text := "Hello from the provider."
	e := &env{
		provider: &fakeProvider{result: &provider.Result{Text: &text, FinishReason: "stop", PromptTokens: 12, CompletionTokens: 5}},
		logs:     &bytes.Buffer{},
	}
	now := t0
	e.now = &now
	clock := func() time.Time { return *e.now }
	e.bundle = &bundle.Bundle{
		Kind: "bundle", SchemaVersion: 1, Version: "policy-7", IssuedAt: t0, Profile: "dev",
		Providers: map[string]bundle.Provider{"mock": {Type: "mock", BaseURL: "http://mock", SecretRef: "K"}},
		Routes: []bundle.Route{
			{ID: "route-standard", Alias: alias, Version: 3, CreatedAt: t0, MaxTokens: 1024, DefaultMaxTokens: 256,
				Targets: []bundle.Target{{Provider: "mock", Model: "claude-opus-5-5"}}},
			{ID: "route-sampling", Alias: "bank-chat-sampling", Version: 1, CreatedAt: t0, MaxTokens: 1024, DefaultMaxTokens: 256,
				Targets: []bundle.Target{{Provider: "mock", Model: "other-model", SupportsSampling: true, SupportsForcedToolChoice: true}}},
			{ID: "route-secret", Alias: "bank-chat-secret", Version: 1, CreatedAt: t0, MaxTokens: 1024, DefaultMaxTokens: 256,
				Targets: []bundle.Target{{Provider: "mock", Model: "claude-opus-5-5"}}},
		},
		Consumers: []bundle.Consumer{
			{ID: "app-alpha", KeyHashes: []string{auth.HashKey(goodKey)}, EntitledAliases: []string{alias, "bank-chat-sampling"}},
			{ID: "app-beta", KeyHashes: []string{auth.HashKey(otherKey)}, EntitledAliases: []string{"bank-chat-sampling"}},
		},
		Spend: bundle.Spend{Day: spend.Day(t0), Providers: map[string]bundle.ProviderSpend{}},
	}
	if edit != nil {
		edit(e.bundle)
	}
	e.store = bundle.NewStore(5*time.Minute, clock)
	if err := e.store.Install(e.bundle); err != nil {
		t.Fatalf("test bundle invalid: %v", err)
	}
	e.ledger = spend.NewLedger("gw-test/1", clock)
	h := &Handler{
		Store: e.store,
		Spend: e.ledger,
		Providers: func(string, bundle.Provider) (provider.Client, error) {
			return e.provider, nil
		},
		Log:             slog.New(slog.NewJSONHandler(e.logs, nil)),
		Now:             clock,
		MaxBodyBytes:    1 << 20,
		ProviderTimeout: time.Second,
		RetryAfter:      15 * time.Second,
	}
	e.handler = h.Routes()
	return e
}

// handlerWithProviders builds a second handler on the same store and ledger with another
// provider factory.
func (e *env) handlerWithProviders(f ProviderFactory) http.Handler {
	h := &Handler{
		Store: e.store, Spend: e.ledger, Providers: f, Log: slog.New(slog.NewTextHandler(io.Discard, nil)),
		Now: func() time.Time { return *e.now }, MaxBodyBytes: 1 << 20, ProviderTimeout: time.Second,
		RetryAfter: 15 * time.Second,
	}
	return h.Routes()
}

func (e *env) do(t *testing.T, method, path, key, body string, headers ...string) *httptest.ResponseRecorder {
	t.Helper()
	return e.doWith(t, e.handler, method, path, key, body, headers...)
}

func (e *env) doWith(t *testing.T, h http.Handler, method, path, key, body string, headers ...string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	if key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	for i := 0; i+1 < len(headers); i += 2 {
		req.Header.Set(headers[i], headers[i+1])
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func chat(extra string) string {
	return `{"model":"` + alias + `","messages":[{"role":"user","content":"Summarise the dispute policy."}]` + extra + `}`
}

var ulid = regexp.MustCompile(`^[0-9A-HJKMNP-TV-Z]{26}$`)

func assertError(t *testing.T, rec *httptest.ResponseRecorder, status int, code, param string) {
	t.Helper()
	if rec.Code != status {
		t.Fatalf("status: got %d, want %d (body %s)", rec.Code, status, rec.Body)
	}
	var body errorBody
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatalf("error body is not JSON: %s", rec.Body)
	}
	gotParam := ""
	if body.Error.Param != nil {
		gotParam = *body.Error.Param
	}
	if body.Error.Code != code || gotParam != param {
		t.Fatalf("got code %q param %q, want %q %q (%s)", body.Error.Code, gotParam, code, param, body.Error.Message)
	}
	if body.Error.RequestID != rec.Header().Get("X-Request-Id") || !ulid.MatchString(body.Error.RequestID) {
		t.Fatalf("request id: body %q header %q", body.Error.RequestID, rec.Header().Get("X-Request-Id"))
	}
}

func TestSuccessfulCompletion(t *testing.T) {
	e := newEnv(t, nil)
	rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat(`,"max_tokens":100`),
		"X-Agent-Run-Id", "run-42", "X-Data-Classification", "internal")
	if rec.Code != http.StatusOK {
		t.Fatalf("got %d: %s", rec.Code, rec.Body)
	}
	for header, want := range map[string]string{
		"X-ACT-Route": "bank-chat-standard@v3", "X-ACT-Profile": "dev", "X-ACT-Policy-Version": "policy-7",
	} {
		if got := rec.Header().Get(header); got != want {
			t.Errorf("%s: got %q, want %q", header, got, want)
		}
	}
	var body map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &body)
	if body["model"] != alias || body["object"] != "chat.completion" ||
		body["id"] != "chatcmpl-"+rec.Header().Get("X-Request-Id") {
		t.Fatalf("body: %s", rec.Body)
	}
	usage := body["usage"].(map[string]any)
	if usage["total_tokens"] != 17.0 {
		t.Fatalf("usage: %v", usage)
	}
	if e.provider.last.Model != "claude-opus-5-5" || e.provider.last.MaxTokens != 100 {
		t.Fatalf("provider request: %+v", e.provider.last)
	}
	logLine := e.logs.String()
	for _, want := range []string{`"consumer":"app-alpha"`, `"route":"bank-chat-standard@v3"`, `"agent_run_id":"run-42"`, `"status":200`} {
		if !strings.Contains(logLine, want) {
			t.Errorf("access log misses %s: %s", want, logLine)
		}
	}
	if strings.Contains(logLine, "Summarise the dispute policy") || strings.Contains(logLine, "Hello from the provider") {
		t.Fatal("access log contains prompt or response content")
	}
}

func TestRouteDefaultMaxTokens(t *testing.T) {
	e := newEnv(t, nil)
	e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""))
	if e.provider.last.MaxTokens != 256 {
		t.Fatalf("got %d, want the route default 256", e.provider.last.MaxTokens)
	}
}

func TestCheckOrder(t *testing.T) {
	cases := []struct {
		name   string
		edit   func(b *bundle.Bundle)
		age    time.Duration
		key    string
		body   string
		header []string
		status int
		code   string
		param  string
	}{
		{name: "stale bundle beats everything", age: 6 * time.Minute, key: "", body: "garbage", status: 503, code: "governance_unavailable"},
		{name: "missing key", key: "", body: chat(""), status: 401, code: "invalid_api_key"},
		{name: "unknown key", key: "act_wrong", body: chat(""), status: 401, code: "invalid_api_key"},
		{name: "global stop beats a bad body", key: goodKey, body: "garbage", status: 403, code: "asset_suspended",
			edit: func(b *bundle.Bundle) { b.Suspensions = []bundle.Suspension{{Kind: bundle.KindGlobal}} }},
		{name: "consumer suspended", key: goodKey, body: chat(""), status: 403, code: "asset_suspended",
			edit: func(b *bundle.Bundle) {
				b.Suspensions = []bundle.Suspension{{Kind: bundle.KindConsumer, ID: "app-alpha"}}
			}},
		{name: "alias suspended beats an unknown field", key: goodKey, body: chat(`,"logprobs":true`), status: 403, code: "asset_suspended",
			edit: func(b *bundle.Bundle) { b.Suspensions = []bundle.Suspension{{Kind: bundle.KindAlias, ID: alias}} }},
		{name: "route suspended", key: goodKey, body: chat(""), status: 403, code: "asset_suspended",
			edit: func(b *bundle.Bundle) {
				b.Suspensions = []bundle.Suspension{{Kind: bundle.KindRoute, ID: "route-standard"}}
			}},
		{name: "suspension hidden from unentitled caller", key: otherKey, body: chat(""), status: 404, code: "model_not_found", param: "model",
			edit: func(b *bundle.Bundle) { b.Suspensions = []bundle.Suspension{{Kind: bundle.KindAlias, ID: alias}} }},
		{name: "unknown field", key: goodKey, body: chat(`,"logprobs":true`), status: 400, code: "invalid_request", param: "logprobs"},
		{name: "bad header", key: goodKey, body: chat(""), header: []string{"traceparent", "nope"}, status: 400, code: "invalid_request", param: "traceparent"},
		{name: "unknown alias", key: goodKey, body: `{"model":"bank-chat-premium","messages":[{"role":"user","content":"q"}]}`, status: 404, code: "model_not_found", param: "model"},
		{name: "not entitled looks the same", key: goodKey, body: `{"model":"bank-chat-secret","messages":[{"role":"user","content":"q"}]}`, status: 404, code: "model_not_found", param: "model"},
		{name: "max_tokens above route", key: goodKey, body: chat(`,"max_tokens":2000`), status: 400, code: "invalid_request", param: "max_tokens"},
		{name: "temperature unsupported (ADR-0027)", key: goodKey, body: chat(`,"temperature":0.2`), status: 400, code: "invalid_request", param: "temperature"},
		{name: "top_p unsupported", key: goodKey, body: chat(`,"top_p":0.5`), status: 400, code: "invalid_request", param: "top_p"},
		{name: "forced tool choice unsupported", key: goodKey, status: 400, code: "invalid_request", param: "tool_choice",
			body: chat(`,"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":"required"`)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e := newEnv(t, tc.edit)
			*e.now = t0.Add(tc.age)
			rec := e.do(t, "POST", "/v1/chat/completions", tc.key, tc.body, tc.header...)
			assertError(t, rec, tc.status, tc.code, tc.param)
			if e.provider.calls != 0 {
				t.Fatal("the provider was called for a refused request")
			}
			if tc.status == 503 && rec.Header().Get("Retry-After") != "15" {
				t.Fatalf("Retry-After: got %q", rec.Header().Get("Retry-After"))
			}
		})
	}
}

func TestSamplingAllowedOnCapableRoute(t *testing.T) {
	e := newEnv(t, nil)
	body := `{"model":"bank-chat-sampling","temperature":0.2,"messages":[{"role":"user","content":"q"}],
		"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":"required"}`
	if rec := e.do(t, "POST", "/v1/chat/completions", goodKey, body); rec.Code != 200 {
		t.Fatalf("got %d: %s", rec.Code, rec.Body)
	}
}

func TestEveryTargetMustSupportAParameter(t *testing.T) {
	e := newEnv(t, func(b *bundle.Bundle) {
		b.Routes[1].Targets = append(b.Routes[1].Targets, bundle.Target{Provider: "mock", Model: "fallback"})
	})
	body := `{"model":"bank-chat-sampling","temperature":0.2,"messages":[{"role":"user","content":"q"}]}`
	assertError(t, e.do(t, "POST", "/v1/chat/completions", goodKey, body), 400, "invalid_request", "temperature")
}

func TestProviderFailures(t *testing.T) {
	cases := []struct {
		name   string
		err    error
		status int
		code   string
		param  string
	}{
		{"timeout", provider.ErrTimeout, 504, "upstream_timeout", ""},
		{"overloaded", &provider.Error{Status: 529, Type: "overloaded_error", Detail: "secret detail"}, 502, "upstream_error", ""},
		{"untranslatable", &provider.InvalidRequestError{Param: "messages", Message: "bad"}, 400, "invalid_request", "messages"},
		{"other", errors.New("boom"), 502, "upstream_error", ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e := newEnv(t, nil)
			e.provider.err = tc.err
			rec := e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""))
			assertError(t, rec, tc.status, tc.code, tc.param)
			if strings.Contains(rec.Body.String(), "secret detail") {
				t.Fatal("provider detail leaked to the caller")
			}
		})
	}
}

func TestMissingProviderSecretIsAnUpstreamError(t *testing.T) {
	e := newEnv(t, nil)
	h := &Handler{
		Store: e.store, Spend: e.ledger, Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Now: func() time.Time { return t0 },
		MaxBodyBytes: 1 << 20, ProviderTimeout: time.Second, RetryAfter: time.Second,
		Providers: func(string, bundle.Provider) (provider.Client, error) { return nil, errors.New("no key") },
	}
	rec := httptest.NewRecorder()
	req := httptest.NewRequest("POST", "/v1/chat/completions", strings.NewReader(chat("")))
	req.Header.Set("Authorization", "Bearer "+goodKey)
	h.Routes().ServeHTTP(rec, req)
	assertError(t, rec, 502, "upstream_error", "")
}

func TestBodyTooLarge(t *testing.T) {
	e := newEnv(t, nil)
	big := chat(`,"user":"` + strings.Repeat("x", 2<<20) + `"`)
	assertError(t, e.do(t, "POST", "/v1/chat/completions", goodKey, big), 400, "invalid_request", "")
}

func TestListModels(t *testing.T) {
	e := newEnv(t, func(b *bundle.Bundle) {
		b.Suspensions = []bundle.Suspension{{Kind: bundle.KindRoute, ID: "route-sampling"}}
	})
	rec := e.do(t, "GET", "/v1/models", goodKey, "")
	if rec.Code != 200 {
		t.Fatalf("got %d", rec.Code)
	}
	var list struct {
		Object string `json:"object"`
		Data   []struct {
			ID      string `json:"id"`
			OwnedBy string `json:"owned_by"`
		} `json:"data"`
	}
	_ = json.Unmarshal(rec.Body.Bytes(), &list)
	if list.Object != "list" || len(list.Data) != 1 || list.Data[0].ID != alias || list.Data[0].OwnedBy != "ai-control-tower" {
		t.Fatalf("got %s", rec.Body)
	}
	assertError(t, e.do(t, "GET", "/v1/models", "", ""), 401, "invalid_api_key", "")
}

func TestReadiness(t *testing.T) {
	empty := &Handler{Store: bundle.NewStore(time.Minute, time.Now), Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Now: time.Now}
	rec := httptest.NewRecorder()
	empty.Routes().ServeHTTP(rec, httptest.NewRequest("GET", "/readyz", nil))
	if rec.Code != 503 || !strings.Contains(rec.Body.String(), "no_policy_bundle") {
		t.Fatalf("empty store: %d %s", rec.Code, rec.Body)
	}

	e := newEnv(t, nil)
	if rec := e.do(t, "GET", "/readyz", "", ""); rec.Code != 200 || !strings.Contains(rec.Body.String(), "policy-7") {
		t.Fatalf("fresh: %d %s", rec.Code, rec.Body)
	}
	*e.now = t0.Add(time.Hour)
	if rec := e.do(t, "GET", "/readyz", "", ""); rec.Code != 503 || !strings.Contains(rec.Body.String(), "policy_bundle_stale") {
		t.Fatalf("stale: %d %s", rec.Code, rec.Body)
	}
	if rec := e.do(t, "GET", "/healthz", "", ""); rec.Code != 200 {
		t.Fatalf("healthz: %d", rec.Code)
	}
}

func TestULIDsAreUniqueAndOrdered(t *testing.T) {
	a := newULID(t0)
	b := newULID(t0.Add(time.Millisecond))
	if !ulid.MatchString(a) || a == b || a > b {
		t.Fatalf("got %s then %s", a, b)
	}
}

// Small accessors used by other test files to build handlers on the same environment.
func (e *env) providers() ProviderFactory {
	return func(string, bundle.Provider) (provider.Client, error) { return e.provider, nil }
}
func (e *env) log() *slog.Logger       { return slog.New(slog.NewJSONHandler(e.logs, nil)) }
func (e *env) clock() func() time.Time { return func() time.Time { return *e.now } }
func errTimeoutForTest() error         { return provider.ErrTimeout }
