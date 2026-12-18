package httpapi

import (
	"errors"
	"strings"
	"sync"
	"testing"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
)

const paidAlias = "bank-chat-premium"

// withPaidRoute adds a priced route on a capped provider: 1000 nano-USD per input token and
// 5000 per output token, default max_tokens 100.
func withPaidRoute(capNano int64) func(b *bundle.Bundle) {
	return func(b *bundle.Bundle) {
		b.Providers["paid"] = bundle.Provider{Type: "anthropic", BaseURL: "http://paid", SecretRef: "K"}
		b.Routes = append(b.Routes, bundle.Route{
			ID: "route-premium", Alias: paidAlias, Version: 1, CreatedAt: t0, MaxTokens: 1024, DefaultMaxTokens: 100,
			Targets: []bundle.Target{{Provider: "paid", Model: "claude-opus-5-5", PriceInNano: 1000, PriceOutNano: 5000}},
		})
		b.Consumers[0].EntitledAliases = append(b.Consumers[0].EntitledAliases, paidAlias)
		b.Spend.Providers["paid"] = bundle.ProviderSpend{CapNano: capNano}
	}
}

func paidChat(extra string) string {
	return `{"model":"` + paidAlias + `","messages":[{"role":"user","content":"Hello"}]` + extra + `}`
}

// The worst case for paidChat(""): about 31 input tokens x 1000 + 100 output tokens x 5000.
func worstCase() int64 { return estimateInputTokens([]byte(paidChat("")))*1000 + 100*5000 }

func TestSpendCapRefusesWithRetryAfterUntilDubaiMidnight(t *testing.T) {
	e := newEnv(t, withPaidRoute(worstCase()-1))
	rec := e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(""))
	assertError(t, rec, 429, "spend_cap_exceeded", "")
	// t0 is 08:00 UTC = 12:00 in Dubai: 12 hours to the reset.
	if got := rec.Header().Get("Retry-After"); got != "43200" {
		t.Fatalf("Retry-After: got %q", got)
	}
	if e.provider.calls != 0 {
		t.Fatal("a refused paid request reached the provider")
	}
}

func TestLowerMaxTokensFitsUnderTheCap(t *testing.T) {
	e := newEnv(t, withPaidRoute(worstCase()-1))
	if rec := e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(`,"max_tokens":10`)); rec.Code != 200 {
		t.Fatalf("a smaller reservation must fit: %d %s", rec.Code, rec.Body)
	}
}

func TestPricedRouteWithoutACapFailsClosed(t *testing.T) {
	e := newEnv(t, func(b *bundle.Bundle) {
		withPaidRoute(1_000_000_000)(b)
		delete(b.Spend.Providers, "paid")
	})
	assertError(t, e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat("")), 429, "spend_cap_exceeded", "")
}

func TestRouteLimitsAreCheckedBeforeSpend(t *testing.T) {
	e := newEnv(t, withPaidRoute(0))
	assertError(t, e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(`,"max_tokens":5000`)), 400, "invalid_request", "max_tokens")
}

func TestCostIsSettledFromActualUsage(t *testing.T) {
	e := newEnv(t, withPaidRoute(1_000_000_000))
	e.provider.result.PromptTokens, e.provider.result.CompletionTokens = 12, 5
	if rec := e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat("")); rec.Code != 200 {
		t.Fatalf("got %d", rec.Code)
	}
	events := e.ledger.Unsent(10)
	if len(events) != 1 {
		t.Fatalf("events: %+v", events)
	}
	ev := events[0]
	if ev.CostNano != 12*1000+5*5000 || ev.Status != 200 || ev.ProviderID != "paid" || ev.ConsumerID != "app-alpha" ||
		ev.Alias != paidAlias || ev.RouteVersion != 1 || ev.Model != "claude-opus-5-5" || ev.TokensIn != 12 || ev.TokensOut != 5 {
		t.Fatalf("event: %+v", ev)
	}
	if !strings.Contains(e.logs.String(), `"cost_nano_usd":37000`) {
		t.Fatalf("cost missing from the access log: %s", e.logs.String())
	}
}

func TestOutcomesAreChargedSafely(t *testing.T) {
	cases := []struct {
		name       string
		err        error
		wantEvents int
		wantCost   func() int64
		wantStatus int
	}{
		{"timeout is charged the worst case", provider.ErrTimeout, 1, worstCase, 504},
		{"provider error is not charged", &provider.Error{Status: 529}, 1, func() int64 { return 0 }, 502},
		{"untranslatable request never reached the provider", &provider.InvalidRequestError{Param: "messages", Message: "x"}, 0, nil, 0},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e := newEnv(t, withPaidRoute(1_000_000_000))
			e.provider.err = tc.err
			e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(""))
			events := e.ledger.Unsent(10)
			if len(events) != tc.wantEvents {
				t.Fatalf("events: %+v", events)
			}
			if tc.wantEvents == 1 && (events[0].CostNano != tc.wantCost() || events[0].Status != tc.wantStatus) {
				t.Fatalf("event: %+v", events[0])
			}
		})
	}
}

func TestFreeRoutesAreMeteredAtZeroCost(t *testing.T) {
	e := newEnv(t, nil)
	e.do(t, "POST", "/v1/chat/completions", goodKey, chat(""))
	events := e.ledger.Unsent(10)
	if len(events) != 1 || events[0].CostNano != 0 || events[0].ProviderID != "mock" {
		t.Fatalf("events: %+v", events)
	}
}

func TestRefusedRequestsAreNotMetered(t *testing.T) {
	e := newEnv(t, withPaidRoute(0))
	e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(""))
	e.do(t, "POST", "/v1/chat/completions", "wrong", chat(""))
	if n := len(e.ledger.Unsent(10)); n != 0 {
		t.Fatalf("refused requests produced %d events", n)
	}
}

func TestConcurrentPaidRequestsStayUnderTheCap(t *testing.T) {
	capNano := worstCase() * 5
	e := newEnv(t, withPaidRoute(capNano))
	e.provider.result.PromptTokens, e.provider.result.CompletionTokens = 31, 100 // close to the worst case
	var wg sync.WaitGroup
	var mu sync.Mutex
	codes := map[int]int{}
	for i := 0; i < 40; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			rec := e.do(t, "POST", "/v1/chat/completions", goodKey, paidChat(""))
			mu.Lock()
			codes[rec.Code]++
			mu.Unlock()
		}()
	}
	wg.Wait()
	var spent int64
	for _, ev := range e.ledger.Unsent(100) {
		spent += ev.CostNano
	}
	if spent > capNano {
		t.Fatalf("spent %d over the cap %d (codes %v)", spent, capNano, codes)
	}
	if codes[200] == 0 || codes[429] == 0 || codes[200]+codes[429] != 40 {
		t.Fatalf("codes: %v", codes)
	}
}

func TestProviderFactoryFailureReleasesTheReservation(t *testing.T) {
	e := newEnv(t, withPaidRoute(worstCase()))
	h := e.handlerWithProviders(func(string, bundle.Provider) (provider.Client, error) { return nil, errors.New("no key") })
	for i := 0; i < 3; i++ {
		rec := e.doWith(t, h, "POST", "/v1/chat/completions", goodKey, paidChat(""))
		assertError(t, rec, 502, "upstream_error", "")
	}
	// Had the reservations leaked, the cap (room for exactly one) would now refuse with 429.
}
