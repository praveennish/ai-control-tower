package bundle

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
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

// Store holds the current snapshot and decides whether it is fresh enough to use.
type Store struct {
	maxStaleness time.Duration
	now          func() time.Time
	current      atomic.Pointer[Snapshot]
}

// NewStore creates an empty store. Until the first bundle is installed, Current returns ErrNoBundle.
func NewStore(maxStaleness time.Duration, now func() time.Time) *Store {
	return &Store{maxStaleness: maxStaleness, now: now}
}

// Install validates a bundle and makes it current. An invalid bundle is rejected and the previous
// one stays in place.
func (st *Store) Install(b *Bundle) error {
	if err := b.Validate(); err != nil {
		return fmt.Errorf("bundle %q rejected: %w", b.Version, err)
	}
	st.current.Store(newSnapshot(b))
	return nil
}

// Current returns the snapshot if it is fresh: now - issued_at <= max staleness (D-001).
func (st *Store) Current() (*Snapshot, error) {
	snap := st.current.Load()
	if snap == nil {
		return nil, ErrNoBundle
	}
	if st.now().Sub(snap.Bundle.IssuedAt) > st.maxStaleness {
		return nil, ErrStale
	}
	return snap, nil
}

// Source produces bundles. FileSource in step 3; the Control Tower client in step 4.
type Source interface {
	Fetch(ctx context.Context) (*Bundle, error)
}

// Run fetches a bundle now and then every interval until ctx is cancelled. A failed fetch or an
// invalid bundle is logged and the previous bundle stays installed, so its age keeps growing and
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
	b, err := src.Fetch(ctx)
	if err == nil {
		err = st.Install(b)
	}
	if err != nil {
		log.Warn("policy bundle refresh failed", "event", "bundle.refresh_failed", "error", err)
		return
	}
	log.Debug("policy bundle installed", "event", "bundle.installed", "version", b.Version)
}
