package spend

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
)

// 2026-12-11 18:00 UTC is 22:00 in Dubai: two hours before the cap resets.
var t0 = time.Date(2026, 12, 11, 18, 0, 0, 0, time.UTC)

func capped(capNano, spentNano int64) bundle.Spend {
	return bundle.Spend{
		Day:       Day(t0),
		Providers: map[string]bundle.ProviderSpend{"paid": {CapNano: capNano, SpentNano: spentNano}},
		Acks:      map[string]int64{},
	}
}

func clockAt(t time.Time) (func() time.Time, *time.Time) {
	now := t
	return func() time.Time { return now }, &now
}

func TestDubaiDayAndReset(t *testing.T) {
	if got := Day(time.Date(2026, 12, 11, 19, 59, 59, 0, time.UTC)); got != "2026-12-11" {
		t.Fatalf("23:59:59 Dubai: got %s", got)
	}
	if got := Day(time.Date(2026, 12, 11, 20, 0, 0, 0, time.UTC)); got != "2026-12-12" {
		t.Fatalf("00:00 Dubai: got %s", got)
	}
	if got := UntilMidnight(t0); got != 2*time.Hour {
		t.Fatalf("until midnight: got %v", got)
	}
	if got := UntilMidnight(time.Date(2026, 12, 11, 20, 0, 0, 0, time.UTC)); got != 24*time.Hour {
		t.Fatalf("exactly at midnight: got %v", got)
	}
}

func TestFreeCallsNeedNoCap(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	res, err := l.Reserve(bundle.Spend{Day: Day(t0)}, "mock", 0)
	if err != nil {
		t.Fatalf("free call refused: %v", err)
	}
	l.Settle(res, Event{Status: 200})
	if ev := l.Unsent(10); len(ev) != 1 || ev[0].CostNano != 0 || ev[0].ProviderID != "mock" || ev[0].Seq != 1 {
		t.Fatalf("event: %+v", ev)
	}
}

func TestPricedCallWithoutACapIsRefused(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	if _, err := l.Reserve(bundle.Spend{Day: Day(t0)}, "uncapped", 1); !errors.Is(err, ErrCapExceeded) {
		t.Fatalf("got %v, want fail closed", err)
	}
}

func TestCapBoundaries(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 400)
	if _, err := l.Reserve(sp, "paid", 600); err != nil {
		t.Fatalf("exactly at the cap must pass: %v", err)
	}
	if _, err := l.Reserve(sp, "paid", 1); !errors.Is(err, ErrCapExceeded) {
		t.Fatalf("one nano over the cap: got %v", err)
	}
	if _, err := l.Reserve(capped(1000, 1000), "paid", 1); !errors.Is(err, ErrCapExceeded) {
		t.Fatal("cap already reached")
	}
	if _, err := l.Reserve(capped(0, 0), "paid", 1); !errors.Is(err, ErrCapExceeded) {
		t.Fatal("zero cap must refuse every priced call")
	}
}

func TestSettlementReplacesTheReservation(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 0)
	res, _ := l.Reserve(sp, "paid", 900)
	l.Settle(res, Event{CostNano: 100, Status: 200})
	// 900 reserved became 100 spent: 900 is free again.
	if _, err := l.Reserve(sp, "paid", 900); err != nil {
		t.Fatalf("after settling below the reservation: %v", err)
	}
	other, err := l.Reserve(sp, "paid", 1)
	if err == nil {
		l.Release(other)
		t.Fatal("100 spent + 900 reserved + 1 must exceed 1000")
	}
}

func TestReleaseFreesTheReservation(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 0)
	res, _ := l.Reserve(sp, "paid", 1000)
	l.Release(res)
	if _, err := l.Reserve(sp, "paid", 1000); err != nil {
		t.Fatalf("released reservation still counted: %v", err)
	}
	if l.Backlog() != 0 {
		t.Fatal("a release must not record an event")
	}
}

func TestAcknowledgedEventsAreNotCountedTwice(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 0)
	res, _ := l.Reserve(sp, "paid", 300)
	l.Settle(res, Event{CostNano: 300})
	l.MarkSent(1)

	// The Control Tower has now counted event 1: its 300 is in spent, and acked.
	counted := capped(1000, 300)
	counted.Acks["gw/1"] = 1
	if _, err := l.Reserve(counted, "paid", 700); err != nil {
		t.Fatalf("double counting: %v", err)
	}
	// Before the ack, the same 300 is counted locally instead.
	l2 := NewLedger("gw/2", clock)
	r2, _ := l2.Reserve(sp, "paid", 300)
	l2.Settle(r2, Event{CostNano: 300})
	if _, err := l2.Reserve(sp, "paid", 701); err == nil {
		t.Fatal("unacknowledged spend was ignored")
	}
}

func TestOtherGatewaysAcksDoNotPruneOurEvents(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 0)
	res, _ := l.Reserve(sp, "paid", 500)
	l.Settle(res, Event{CostNano: 500})
	l.MarkSent(1)
	other := capped(1000, 0)
	other.Acks["gw/OTHER"] = 99
	if _, err := l.Reserve(other, "paid", 501); err == nil {
		t.Fatal("another instance's ack dropped our uncounted spend")
	}
}

func TestUnsentEventsAreNeverPruned(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 0)
	res, _ := l.Reserve(sp, "paid", 400)
	l.Settle(res, Event{CostNano: 400})
	// A (wrong) ack that covers an event this gateway never delivered must not drop it.
	odd := capped(1000, 0)
	odd.Acks["gw/1"] = 5
	if _, err := l.Reserve(odd, "paid", 601); err == nil {
		t.Fatal("undelivered spend was forgotten")
	}
	if l.Backlog() != 1 {
		t.Fatalf("backlog: %d", l.Backlog())
	}
}

func TestNewDayStartsFromZero(t *testing.T) {
	clock, now := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(1000, 0)
	res, _ := l.Reserve(sp, "paid", 1000)
	l.Settle(res, Event{CostNano: 1000})
	if _, err := l.Reserve(sp, "paid", 1); err == nil {
		t.Fatal("cap reached today")
	}
	*now = t0.Add(2 * time.Hour) // midnight in Dubai
	// The bundle is still yesterday's: its spent and our yesterday events don't count today.
	if _, err := l.Reserve(capped(1000, 1000), "paid", 1000); err != nil {
		t.Fatalf("the cap must reset at Dubai midnight: %v", err)
	}
}

func TestCallAcrossMidnightIsChargedToItsStartDay(t *testing.T) {
	clock, now := clockAt(t0.Add(2*time.Hour - time.Second))
	l := NewLedger("gw/1", clock)
	res, _ := l.Reserve(capped(1000, 0), "paid", 10)
	*now = t0.Add(2*time.Hour + time.Second)
	l.Settle(res, Event{CostNano: 10})
	if ev := l.Unsent(1); ev[0].Day != "2026-12-11" {
		t.Fatalf("day: %s", ev[0].Day)
	}
}

// The core guarantee: whatever the concurrency, settled cost never exceeds the cap.
func TestConcurrentRequestsNeverExceedTheCap(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	sp := capped(10_000, 0)
	var spent atomic.Int64
	var wg sync.WaitGroup
	for i := 0; i < 200; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			res, err := l.Reserve(sp, "paid", 700) // worst case
			if err != nil {
				return
			}
			actual := int64(300 + i%5*100) // the real cost is at most the worst case
			l.Settle(res, Event{CostNano: actual})
			spent.Add(actual)
		}()
	}
	wg.Wait()
	if spent.Load() > 10_000 {
		t.Fatalf("spent %d over a cap of 10000", spent.Load())
	}
	if spent.Load() == 0 {
		t.Fatal("nothing was allowed")
	}
}

func TestUnsentAndMarkSent(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	for i := 0; i < 5; i++ {
		res, _ := l.Reserve(bundle.Spend{Day: Day(t0)}, "mock", 0)
		l.Settle(res, Event{RequestID: string(rune('a' + i))})
	}
	first := l.Unsent(2)
	if len(first) != 2 || first[0].Seq != 1 || first[1].Seq != 2 {
		t.Fatalf("first batch: %+v", first)
	}
	l.MarkSent(2)
	if rest := l.Unsent(10); len(rest) != 3 || rest[0].Seq != 3 {
		t.Fatalf("rest: %+v", rest)
	}
	l.MarkSent(100) // never past the end
	if l.Backlog() != 0 || len(l.Unsent(10)) != 0 {
		t.Fatal("backlog after marking everything sent")
	}
}

func TestFlusherDeliversInOrderAndRetries(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	for i := 0; i < batchSize+3; i++ {
		res, _ := l.Reserve(bundle.Spend{Day: Day(t0)}, "mock", 0)
		l.Settle(res, Event{RequestID: "r"})
	}
	var mu sync.Mutex
	var seqs []int64
	fail := true
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/gateway/usage-events" || r.Header.Get("Authorization") != "Bearer tok" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		mu.Lock()
		defer mu.Unlock()
		if fail {
			fail = false
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		var body struct {
			Instance string  `json:"gateway_instance"`
			Events   []Event `json:"events"`
		}
		_ = json.NewDecoder(r.Body).Decode(&body)
		if body.Instance != "gw/1" {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		for _, e := range body.Events {
			seqs = append(seqs, e.Seq)
		}
		_, _ = w.Write([]byte(`{"accepted":1,"duplicates":0,"last_seq":1}`))
	}))
	defer srv.Close()
	f := &Flusher{BaseURL: srv.URL, Token: "tok", Ledger: l, Client: srv.Client(), Log: slog.New(slog.NewTextHandler(io.Discard, nil))}

	if err := f.Flush(context.Background()); err == nil {
		t.Fatal("a failed delivery must be reported")
	}
	if l.Backlog() != batchSize+3 {
		t.Fatalf("a failed batch must stay queued: backlog %d", l.Backlog())
	}
	if err := f.Flush(context.Background()); err != nil {
		t.Fatal(err)
	}
	if l.Backlog() != 0 || len(seqs) != batchSize+3 || seqs[0] != 1 || seqs[len(seqs)-1] != int64(batchSize+3) {
		t.Fatalf("delivered %d events, backlog %d", len(seqs), l.Backlog())
	}
	for i := 1; i < len(seqs); i++ {
		if seqs[i] != seqs[i-1]+1 {
			t.Fatalf("out of order at %d", i)
		}
	}
}

func TestFlusherRunFlushesOnShutdown(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	var got atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		got.Add(1)
		_, _ = w.Write([]byte(`{}`))
	}))
	defer srv.Close()
	f := &Flusher{BaseURL: srv.URL, Token: "t", Ledger: l, Client: srv.Client(), Log: slog.New(slog.NewTextHandler(io.Discard, nil))}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { f.Run(ctx, time.Hour); close(done) }()
	res, _ := l.Reserve(bundle.Spend{Day: Day(t0)}, "mock", 0)
	l.Settle(res, Event{})
	cancel()
	<-done
	if got.Load() != 1 || l.Backlog() != 0 {
		t.Fatalf("shutdown flush: calls %d backlog %d", got.Load(), l.Backlog())
	}
}

func TestFlusherReportsUnreachableControlTower(t *testing.T) {
	clock, _ := clockAt(t0)
	l := NewLedger("gw/1", clock)
	res, _ := l.Reserve(bundle.Spend{Day: Day(t0)}, "mock", 0)
	l.Settle(res, Event{})
	f := &Flusher{BaseURL: "http://127.0.0.1:1", Token: "t", Ledger: l, Client: &http.Client{Timeout: time.Second}}
	if err := f.Flush(context.Background()); err == nil || l.Backlog() != 1 {
		t.Fatalf("got %v, backlog %d", err, l.Backlog())
	}
}
