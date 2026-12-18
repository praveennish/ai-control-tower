// Package spend enforces the hard daily spend cap (L4, UC-4, ADR-0018).
//
// Before a paid call the gateway reserves the worst-case cost; after the call it settles the actual
// cost. The cap check counts, for one provider and one Asia/Dubai day:
//
//	spent the Control Tower has counted (from the signed bundle)
//	+ this gateway's costs the Control Tower hasn't counted yet (events after the bundle's ack)
//	+ open reservations
//	+ this request's worst case            must be <= the cap
//
// So the cap is hard on one gateway even with many concurrent requests. Across several gateways,
// overshoot is bounded by one bundle interval (UC-4).
//
// Money is whole nano-USD (10^-9 USD) in int64, never floats.
package spend

import (
	"errors"
	"sync"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
)

// Dubai is the business day's time zone: a fixed UTC+4 (no daylight saving). A fixed zone is used
// because the gateway's minimal image has no time-zone database.
var Dubai = time.FixedZone("Asia/Dubai", 4*60*60)

// Day returns the Asia/Dubai date of t as YYYY-MM-DD.
func Day(t time.Time) string { return t.In(Dubai).Format(time.DateOnly) }

// UntilMidnight is the time left until the next Asia/Dubai midnight, when the cap resets.
func UntilMidnight(t time.Time) time.Duration {
	local := t.In(Dubai)
	next := time.Date(local.Year(), local.Month(), local.Day()+1, 0, 0, 0, 0, Dubai)
	return next.Sub(local)
}

// ErrCapExceeded means the request's worst-case cost would take the provider over its daily cap.
var ErrCapExceeded = errors.New("daily spend cap reached")

// Event is one provider call, sent to the Control Tower (POST /api/v1/gateway/usage-events).
// It never contains prompt or reply text (C7).
type Event struct {
	Seq          int64     `json:"seq"`
	RequestID    string    `json:"request_id"`
	ConsumerID   string    `json:"consumer_id"`
	Alias        string    `json:"alias"`
	RouteVersion int       `json:"route_version"`
	ProviderID   string    `json:"provider_id"`
	Model        string    `json:"model"`
	TokensIn     int       `json:"tokens_in"`
	TokensOut    int       `json:"tokens_out"`
	CostNano     int64     `json:"cost_nano_usd"`
	Status       int       `json:"status"`
	LatencyMs    int64     `json:"latency_ms"`
	Day          string    `json:"day"`
	At           time.Time `json:"at"`
	TraceID      string    `json:"trace_id,omitempty"` // links the cost to its trace (E1)
}

// Reservation holds a worst-case amount against one provider's cap until it is settled or released.
type Reservation struct {
	id       int64
	provider string
	day      string
	Amount   int64
}

// Ledger is this gateway's view of today's spend. It is safe for concurrent use.
type Ledger struct {
	instance string
	now      func() time.Time

	mu           sync.Mutex
	nextSeq      int64
	nextRes      int64
	reservations map[int64]*Reservation
	// events not yet confirmed by a bundle ack, oldest first; events[:sent] reached the Control Tower
	events []Event
	sent   int
}

// NewLedger creates a ledger for one gateway instance (gateway ID plus a per-start suffix, so
// sequence numbers never collide after a restart).
func NewLedger(instance string, now func() time.Time) *Ledger {
	return &Ledger{instance: instance, now: now, reservations: map[int64]*Reservation{}}
}

// Instance is this gateway's instance name, as sent with usage events.
func (l *Ledger) Instance() string { return l.instance }

// Reserve holds amount against the provider's cap. A zero amount (a free model) always succeeds
// and holds nothing. A priced call to a provider with no cap in the bundle is refused (fail closed).
func (l *Ledger) Reserve(sp bundle.Spend, provider string, amount int64) (*Reservation, error) {
	day := Day(l.now())
	if amount <= 0 {
		return &Reservation{provider: provider, day: day}, nil
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	l.prune(sp)
	limit, ok := sp.Providers[provider]
	if !ok {
		return nil, ErrCapExceeded
	}
	var counted int64
	if sp.Day == day {
		counted = limit.SpentNano
	}
	if counted+l.uncounted(sp, provider, day)+amount > limit.CapNano {
		return nil, ErrCapExceeded
	}
	l.nextRes++
	res := &Reservation{id: l.nextRes, provider: provider, day: day, Amount: amount}
	l.reservations[res.id] = res
	return res, nil
}

// uncounted is what this gateway knows about that the bundle doesn't: newer events and open
// reservations, for one provider and day. Callers hold l.mu.
func (l *Ledger) uncounted(sp bundle.Spend, provider, day string) int64 {
	var total int64
	ack := sp.Acks[l.instance]
	for i := range l.events {
		e := &l.events[i]
		// An event the Control Tower never received can't be in its total, whatever the ack says.
		counted := i < l.sent && e.Seq <= ack
		if !counted && e.ProviderID == provider && e.Day == day {
			total += e.CostNano
		}
	}
	for _, r := range l.reservations {
		if r.provider == provider && r.day == day {
			total += r.Amount
		}
	}
	return total
}

// prune forgets delivered events that the bundle already counts. Callers hold l.mu.
func (l *Ledger) prune(sp bundle.Spend) {
	ack := sp.Acks[l.instance]
	n := 0
	for n < l.sent && l.events[n].Seq <= ack {
		n++
	}
	if n > 0 {
		l.events = append(l.events[:0:0], l.events[n:]...)
		l.sent -= n
	}
}

// Settle releases the reservation and records the call with its actual cost. The day stays the
// reservation's day, so a call that crosses midnight is charged to the day it started.
func (l *Ledger) Settle(res *Reservation, ev Event) {
	l.mu.Lock()
	defer l.mu.Unlock()
	delete(l.reservations, res.id)
	l.nextSeq++
	ev.Seq, ev.Day, ev.ProviderID = l.nextSeq, res.day, res.provider
	if ev.At.IsZero() {
		ev.At = l.now().UTC()
	}
	l.events = append(l.events, ev)
}

// Release drops a reservation without recording a call (the provider was never called).
func (l *Ledger) Release(res *Reservation) {
	l.mu.Lock()
	defer l.mu.Unlock()
	delete(l.reservations, res.id)
}

// Unsent returns up to max events not yet delivered to the Control Tower, oldest first.
func (l *Ledger) Unsent(max int) []Event {
	l.mu.Lock()
	defer l.mu.Unlock()
	end := min(l.sent+max, len(l.events))
	return append([]Event(nil), l.events[l.sent:end]...)
}

// MarkSent records that the oldest n unsent events reached the Control Tower. They stay counted
// locally until a bundle acknowledges them.
func (l *Ledger) MarkSent(n int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.sent = min(l.sent+n, len(l.events))
}

// Backlog is the number of events waiting to be delivered.
func (l *Ledger) Backlog() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	return len(l.events) - l.sent
}
