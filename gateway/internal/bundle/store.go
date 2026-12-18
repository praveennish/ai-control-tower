package bundle

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"sync/atomic"
	"time"
)

// Errors returned by Store.Current. Both mean "fail closed" (503 governance_unavailable).
var (
	ErrNoBundle = errors.New("no policy bundle has been installed")
	ErrStale    = errors.New("policy bundle is older than the maximum staleness")
)

// Snapshot is an installed bundle plus lookup indexes. It is immutable once installed, so request
// handlers can read it without locks while a refresh installs a newer one.
type Snapshot struct {
	Bundle *Bundle

	consumersByHash map[string]*Consumer
	routesByAlias   map[string]*Route
	suspended       map[string]bool // key: kind + "/" + id; global uses "global/"
}

func newSnapshot(b *Bundle) *Snapshot {
	s := &Snapshot{
		Bundle:          b,
		consumersByHash: map[string]*Consumer{},
		routesByAlias:   map[string]*Route{},
		suspended:       map[string]bool{},
	}
	// GO: take the address of the slice element (&b.Consumers[i]), not of the loop variable copy.
	for i := range b.Consumers {
		for _, h := range b.Consumers[i].KeyHashes {
			s.consumersByHash[h] = &b.Consumers[i]
		}
	}
	for i := range b.Routes {
		s.routesByAlias[b.Routes[i].Alias] = &b.Routes[i]
	}
	for _, sus := range b.Suspensions {
		s.suspended[sus.Kind+"/"+sus.ID] = true
	}
	return s
}

// ConsumerByKeyHash returns the consumer that owns the key hash, or nil.
func (s *Snapshot) ConsumerByKeyHash(hash string) *Consumer { return s.consumersByHash[hash] }

// RouteByAlias returns the route for an alias, or nil.
func (s *Snapshot) RouteByAlias(alias string) *Route { return s.routesByAlias[alias] }

// Suspended reports whether an asset is suspended. Use KindGlobal with an empty id for the
// "stop all AI traffic" switch.
func (s *Snapshot) Suspended(kind, id string) bool { return s.suspended[kind+"/"+id] }

// state is what the Store swaps atomically: the snapshot and the proof of its freshness.
type state struct {
	snap *Snapshot
	// receivedAt is when this gateway last received a valid signed bundle or heartbeat. Age is
	// measured from here with the local monotonic clock, so clock skew between hosts doesn't
	// matter (UC-3).
	receivedAt time.Time
	// issuedAt is the Control Tower's time on the last accepted bundle or heartbeat. Each new one
	// must be later, so an old signed message can't be replayed to fake freshness.
	issuedAt time.Time
}

// Store holds the current snapshot and decides whether it is fresh enough to use.
type Store struct {
	maxStaleness time.Duration
	now          func() time.Time
	mu           sync.Mutex // serialises writers; readers use the atomic pointer
	current      atomic.Pointer[state]
}

// NewStore creates an empty store. Until the first bundle is installed, Current returns ErrNoBundle.
func NewStore(maxStaleness time.Duration, now func() time.Time) *Store {
	return &Store{maxStaleness: maxStaleness, now: now}
}

// Install validates a verified bundle and makes it current. An invalid bundle, or one not issued
// after the current proof of freshness, is rejected and the previous one stays in place.
func (st *Store) Install(b *Bundle) error {
	if err := b.Validate(); err != nil {
		return fmt.Errorf("bundle %q rejected: %w", b.Version, err)
	}
	st.mu.Lock()
	defer st.mu.Unlock()
	if cur := st.current.Load(); cur != nil && !b.IssuedAt.After(cur.issuedAt) {
		return fmt.Errorf("bundle %q rejected: issued_at %s is not after %s (replay?)",
			b.Version, b.IssuedAt.Format(time.RFC3339Nano), cur.issuedAt.Format(time.RFC3339Nano))
	}
	st.current.Store(&state{snap: newSnapshot(b), receivedAt: st.now(), issuedAt: b.IssuedAt})
	return nil
}

// Touch records a verified heartbeat: the Control Tower confirms the current version is still
// valid, so the bundle is fresh again without being downloaded (ADR-0006).
func (st *Store) Touch(hb *Heartbeat) error {
	st.mu.Lock()
	defer st.mu.Unlock()
	cur := st.current.Load()
	switch {
	case cur == nil:
		return errors.New("heartbeat before any bundle")
	case hb.Version != cur.snap.Bundle.Version:
		return fmt.Errorf("heartbeat for version %q, but %q is installed", hb.Version, cur.snap.Bundle.Version)
	case !hb.IssuedAt.After(cur.issuedAt):
		return fmt.Errorf("heartbeat issued_at %s is not after %s (replay?)",
			hb.IssuedAt.Format(time.RFC3339Nano), cur.issuedAt.Format(time.RFC3339Nano))
	}
	st.current.Store(&state{snap: cur.snap, receivedAt: st.now(), issuedAt: hb.IssuedAt})
	return nil
}

// Current returns the snapshot if it is fresh: now - receivedAt <= max staleness (D-001).
func (st *Store) Current() (*Snapshot, error) {
	cur := st.current.Load()
	if cur == nil {
		return nil, ErrNoBundle
	}
	if st.age(cur) > st.maxStaleness {
		return nil, ErrStale
	}
	return cur.snap, nil
}

// age is the time since the last proof of freshness, or 0 when nothing is installed.
func (st *Store) age(cur *state) time.Duration {
	if cur == nil {
		return 0
	}
	return st.now().Sub(cur.receivedAt)
}

// AgeSeconds is the time since the last proof of freshness, for the act_policy_bundle_age_seconds
// gauge. It is -1 before the first bundle, so a dashboard can tell "never" from "just now".
func (st *Store) AgeSeconds() float64 {
	cur := st.current.Load()
	if cur == nil {
		return -1
	}
	return st.age(cur).Seconds()
}

// Version returns the installed bundle version, or "" when there is none.
func (st *Store) Version() string {
	if cur := st.current.Load(); cur != nil {
		return cur.snap.Bundle.Version
	}
	return ""
}

// Update is what a Source returns: a new bundle, or a heartbeat for the installed version.
type Update struct {
	Bundle    *Bundle
	Heartbeat *Heartbeat
}

// Source produces verified updates. HTTPSource talks to the Control Tower.
type Source interface {
	Poll(ctx context.Context, currentVersion string) (Update, error)
}

// Run polls the source now and then every interval until ctx is cancelled. A failed poll or a
// rejected update is logged and the previous bundle stays installed, so its age keeps growing and
// the gateway fails closed once it passes the maximum staleness.
func (st *Store) Run(ctx context.Context, src Source, interval time.Duration, log *slog.Logger) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		st.refresh(ctx, src, log)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

func (st *Store) refresh(ctx context.Context, src Source, log *slog.Logger) {
	upd, err := src.Poll(ctx, st.Version())
	switch {
	case err != nil:
	case upd.Bundle != nil:
		err = st.Install(upd.Bundle)
	case upd.Heartbeat != nil:
		err = st.Touch(upd.Heartbeat)
	default:
		err = errors.New("source returned neither a bundle nor a heartbeat")
	}
	if err != nil {
		var sigErr *SignatureError
		if errors.As(err, &sigErr) {
			// A security event: someone or something served a bundle we can't trust.
			log.Error("policy bundle signature rejected", "event", "security.bundle_signature_invalid", "error", err)
			return
		}
		log.Warn("policy bundle refresh failed", "event", "bundle.refresh_failed", "error", err,
			"age_seconds", st.age(st.current.Load()).Seconds())
		return
	}
	if upd.Bundle != nil {
		log.Info("policy bundle installed", "event", "bundle.installed", "version", upd.Bundle.Version)
	}
}
