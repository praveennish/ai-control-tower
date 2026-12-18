package bundle

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"strings"
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 11, 8, 0, 0, 0, time.UTC)

func validBundle() *Bundle {
	return &Bundle{
		Kind:          "bundle",
		SchemaVersion: 1,
		Version:       "v1",
		IssuedAt:      t0,
		Profile:       "dev",
		Providers: map[string]Provider{
			"mock": {Type: "mock", BaseURL: "http://mock:8002", SecretRef: "MOCK_KEY"},
		},
		Routes: []Route{{
			ID: "route-chat", Alias: "bank-chat-standard", Version: 1, MaxTokens: 1024, DefaultMaxTokens: 256,
			Targets: []Target{{Provider: "mock", Model: "claude-haiku-5-5"}},
		}},
		Consumers: []Consumer{{
			ID: "app-1", KeyHashes: []string{strings.Repeat("a", 64)}, EntitledAliases: []string{"bank-chat-standard"},
		}},
		Suspensions: []Suspension{{Kind: KindAlias, ID: "bank-chat-standard"}},
		Spend:       Spend{Day: "2026-12-11", Providers: map[string]ProviderSpend{}},
	}
}

func TestValidateAcceptsAValidBundle(t *testing.T) {
	if err := validBundle().Validate(); err != nil {
		t.Fatalf("valid bundle rejected: %v", err)
	}
}

func TestValidateRejectsBrokenBundles(t *testing.T) {
	cases := []struct {
		name   string
		break_ func(b *Bundle)
		want   string
	}{
		{"kind", func(b *Bundle) { b.Kind = "heartbeat" }, "kind"},
		{"schema version", func(b *Bundle) { b.SchemaVersion = 2 }, "schema_version"},
		{"profile", func(b *Bundle) { b.Profile = "prod" }, "profile"},
		{"provider type", func(b *Bundle) { b.Providers["mock"] = Provider{Type: "openai", BaseURL: "x", SecretRef: "y"} }, "not supported"},
		{"unknown provider", func(b *Bundle) { b.Routes[0].Targets[0].Provider = "nope" }, "unknown provider"},
		{"no targets", func(b *Bundle) { b.Routes[0].Targets = nil }, "at least one target"},
		{"bad alias", func(b *Bundle) { b.Routes[0].Alias = "Bank Chat" }, "not a valid alias"},
		{"token limits", func(b *Bundle) { b.Routes[0].DefaultMaxTokens = 4096 }, "default_max_tokens"},
		{"duplicate alias", func(b *Bundle) { b.Routes = append(b.Routes, b.Routes[0]) }, "appears twice"},
		{"bad key hash", func(b *Bundle) { b.Consumers[0].KeyHashes = []string{"plaintext-key"} }, "64 lowercase hex"},
		{"shared key hash", func(b *Bundle) {
			b.Consumers = append(b.Consumers, Consumer{ID: "app-2", KeyHashes: b.Consumers[0].KeyHashes})
		}, "more than one consumer"},
		{"agent suspension", func(b *Bundle) { b.Suspensions = []Suspension{{Kind: "agent", ID: "a"}} }, "not supported in Milestone 1"},
		{"global with id", func(b *Bundle) { b.Suspensions = []Suspension{{Kind: KindGlobal, ID: "x"}} }, "no asset_id"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			b := validBundle()
			tc.break_(b)
			err := b.Validate()
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("got %v, want an error containing %q", err, tc.want)
			}
		})
	}
}

func TestStoreFreshnessFollowsD001(t *testing.T) {
	now := t0
	st := NewStore(5*time.Minute, func() time.Time { return now })

	if _, err := st.Current(); err != ErrNoBundle {
		t.Fatalf("empty store: got %v, want ErrNoBundle", err)
	}
	if err := st.Install(validBundle()); err != nil {
		t.Fatal(err)
	}
	now = t0.Add(5 * time.Minute)
	if _, err := st.Current(); err != nil {
		t.Fatalf("exactly at max staleness: got %v, want fresh", err)
	}
	now = t0.Add(5*time.Minute + time.Second)
	if _, err := st.Current(); err != ErrStale {
		t.Fatalf("past max staleness: got %v, want ErrStale", err)
	}
}

func TestAgeIsMeasuredFromReceiptNotFromTheControlTowersClock(t *testing.T) {
	now := t0
	st := NewStore(5*time.Minute, func() time.Time { return now })
	b := validBundle()
	b.IssuedAt = t0.Add(-time.Hour) // the Control Tower's clock is an hour behind
	if err := st.Install(b); err != nil {
		t.Fatal(err)
	}
	if _, err := st.Current(); err != nil {
		t.Fatalf("clock skew must not make a just-received bundle stale: %v", err)
	}
}

func TestHeartbeatRenewsFreshness(t *testing.T) {
	now := t0
	st := NewStore(5*time.Minute, func() time.Time { return now })
	if err := st.Install(validBundle()); err != nil {
		t.Fatal(err)
	}
	now = t0.Add(4 * time.Minute)
	if err := st.Touch(&Heartbeat{Kind: "heartbeat", Version: "v1", IssuedAt: t0.Add(4 * time.Minute)}); err != nil {
		t.Fatal(err)
	}
	now = t0.Add(8 * time.Minute)
	if _, err := st.Current(); err != nil {
		t.Fatalf("4 minutes after a heartbeat: got %v, want fresh", err)
	}
}

func TestReplaysAndMismatchesAreRejected(t *testing.T) {
	st := NewStore(5*time.Minute, func() time.Time { return t0 })
	if err := st.Touch(&Heartbeat{Version: "v1", IssuedAt: t0}); err == nil {
		t.Fatal("heartbeat accepted before any bundle")
	}
	if err := st.Install(validBundle()); err != nil {
		t.Fatal(err)
	}
	replay := validBundle()
	if err := st.Install(replay); err == nil || !strings.Contains(err.Error(), "replay") {
		t.Fatalf("same issued_at again: got %v, want a replay rejection", err)
	}
	if err := st.Touch(&Heartbeat{Version: "v1", IssuedAt: t0}); err == nil {
		t.Fatal("heartbeat with an old issued_at accepted")
	}
	if err := st.Touch(&Heartbeat{Version: "v9", IssuedAt: t0.Add(time.Minute)}); err == nil {
		t.Fatal("heartbeat for another version accepted")
	}
}

func TestInvalidBundleKeepsThePreviousOne(t *testing.T) {
	st := NewStore(5*time.Minute, func() time.Time { return t0 })
	if err := st.Install(validBundle()); err != nil {
		t.Fatal(err)
	}
	broken := validBundle()
	broken.Version = "v2"
	broken.IssuedAt = t0.Add(time.Minute)
	broken.Profile = "nope"
	if err := st.Install(broken); err == nil {
		t.Fatal("broken bundle was installed")
	}
	snap, err := st.Current()
	if err != nil || snap.Bundle.Version != "v1" || st.Version() != "v1" {
		t.Fatalf("got %v %v, want v1 still installed", snap, err)
	}
}

func TestSnapshotLookups(t *testing.T) {
	snap := newSnapshot(validBundle())
	if c := snap.ConsumerByKeyHash(strings.Repeat("a", 64)); c == nil || c.ID != "app-1" {
		t.Fatalf("consumer lookup: got %+v", c)
	}
	if snap.ConsumerByKeyHash(strings.Repeat("b", 64)) != nil {
		t.Fatal("unknown hash matched a consumer")
	}
	if r := snap.RouteByAlias("bank-chat-standard"); r == nil || r.RouteLabel() != "bank-chat-standard@v1" {
		t.Fatalf("route lookup: got %+v", r)
	}
	if !snap.Suspended(KindAlias, "bank-chat-standard") || snap.Suspended(KindGlobal, "") {
		t.Fatal("suspension lookup is wrong")
	}
}

// scriptedSource returns prepared updates, one per poll.
type scriptedSource struct {
	updates  []Update
	errs     []error
	versions []string
}

func (s *scriptedSource) Poll(_ context.Context, current string) (Update, error) {
	s.versions = append(s.versions, current)
	u, err := s.updates[0], s.errs[0]
	s.updates, s.errs = s.updates[1:], s.errs[1:]
	return u, err
}

func TestRefreshAppliesUpdatesAndKeepsTheLastGoodBundle(t *testing.T) {
	now := t0
	st := NewStore(5*time.Minute, func() time.Time { return now })
	var logs strings.Builder
	log := slog.New(slog.NewJSONHandler(&logs, nil))
	src := &scriptedSource{
		updates: []Update{{Bundle: validBundle()}, {Heartbeat: &Heartbeat{Kind: "heartbeat", Version: "v1", IssuedAt: t0.Add(time.Minute)}}, {}, {}},
		errs:    []error{nil, nil, errors.New("connection refused"), &SignatureError{Reason: "bad"}},
	}
	st.refresh(context.Background(), src, log)
	now = t0.Add(4 * time.Minute)
	st.refresh(context.Background(), src, log) // heartbeat at minute 4
	now = t0.Add(6 * time.Minute)
	st.refresh(context.Background(), src, log) // Control Tower down
	st.refresh(context.Background(), src, log) // forged bundle
	if _, err := st.Current(); err != nil {
		t.Fatalf("2 minutes after the heartbeat: got %v", err)
	}
	if src.versions[0] != "" || src.versions[1] != "v1" {
		t.Fatalf("If-None-Match versions: got %v", src.versions)
	}
	for _, want := range []string{"bundle.installed", "bundle.refresh_failed", "security.bundle_signature_invalid"} {
		if !strings.Contains(logs.String(), want) {
			t.Errorf("log misses %s", want)
		}
	}
	now = t0.Add(10 * time.Minute)
	if _, err := st.Current(); err != ErrStale {
		t.Fatalf("6 minutes after the last proof: got %v, want ErrStale", err)
	}
}

type failingSource struct{}

func (failingSource) Poll(context.Context, string) (Update, error) {
	return Update{}, errors.New("down")
}

func TestRunStopsWhenContextIsCancelled(t *testing.T) {
	st := NewStore(5*time.Minute, time.Now)
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		st.Run(ctx, failingSource{}, time.Hour, slog.New(slog.NewTextHandler(io.Discard, nil)))
		close(done)
	}()
	cancel()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("Run did not stop")
	}
}
