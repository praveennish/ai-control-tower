package bundle

import (
	"context"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 11, 8, 0, 0, 0, time.UTC)

func validBundle() *Bundle {
	return &Bundle{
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

func TestInvalidBundleKeepsThePreviousOne(t *testing.T) {
	st := NewStore(5*time.Minute, func() time.Time { return t0 })
	if err := st.Install(validBundle()); err != nil {
		t.Fatal(err)
	}
	broken := validBundle()
	broken.Version = "v2"
	broken.Profile = "nope"
	if err := st.Install(broken); err == nil {
		t.Fatal("broken bundle was installed")
	}
	snap, err := st.Current()
	if err != nil || snap.Bundle.Version != "v1" {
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

type failingSource struct{}

func (failingSource) Fetch(context.Context) (*Bundle, error) { return nil, os.ErrNotExist }

func TestFileSourceAndRefresh(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "bundle.json")
	content := `{"schema_version":1,"version":"dev-1","profile":"dev","providers":{},"routes":[],"consumers":[],"suspensions":[]}`
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	now := t0
	clock := func() time.Time { return now }
	st := NewStore(5*time.Minute, clock)
	log := slog.New(slog.NewTextHandler(io.Discard, nil))

	st.refresh(context.Background(), FileSource{Path: path, Now: clock}, log)
	snap, err := st.Current()
	if err != nil || !snap.Bundle.IssuedAt.Equal(t0) {
		t.Fatalf("file bundle: got %v %v, want issued_at stamped at read time", snap, err)
	}

	// The source fails from now on: the last good bundle stays until it is too old.
	now = t0.Add(4 * time.Minute)
	st.refresh(context.Background(), failingSource{}, log)
	if _, err := st.Current(); err != nil {
		t.Fatalf("within staleness after a failed refresh: got %v", err)
	}
	now = t0.Add(6 * time.Minute)
	if _, err := st.Current(); err != ErrStale {
		t.Fatalf("after staleness: got %v, want ErrStale", err)
	}
}

func TestFileSourceRejectsUnknownFields(t *testing.T) {
	path := filepath.Join(t.TempDir(), "bundle.json")
	if err := os.WriteFile(path, []byte(`{"schema_version":1,"surprise":true}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := (FileSource{Path: path, Now: time.Now}).Fetch(context.Background()); err == nil ||
		!strings.Contains(err.Error(), "surprise") {
		t.Fatalf("got %v, want an unknown-field error", err)
	}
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
