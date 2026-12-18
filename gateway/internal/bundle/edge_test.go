package bundle

import (
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestValidateCoversEveryRule(t *testing.T) {
	cases := []struct {
		name   string
		break_ func(b *Bundle)
		want   string
	}{
		{"missing version", func(b *Bundle) { b.Version = "" }, "version is required"},
		{"missing issued_at", func(b *Bundle) { b.IssuedAt = time.Time{} }, "issued_at is required"},
		{"provider without base_url", func(b *Bundle) { b.Providers["mock"] = Provider{Type: "mock", SecretRef: "K"} }, "base_url and secret_ref"},
		{"provider without secret_ref", func(b *Bundle) { b.Providers["mock"] = Provider{Type: "mock", BaseURL: "http://x"} }, "base_url and secret_ref"},
		{"route without id", func(b *Bundle) { b.Routes[0].ID = "" }, "missing or not unique"},
		{"route version 0", func(b *Bundle) { b.Routes[0].Version = 0 }, "version must be >= 1"},
		{"route max_tokens 0", func(b *Bundle) { b.Routes[0].MaxTokens = 0 }, "default_max_tokens"},
		{"target without model", func(b *Bundle) { b.Routes[0].Targets[0].Model = "" }, "model is required"},
		{"consumer without id", func(b *Bundle) { b.Consumers[0].ID = "" }, "missing or not unique"},
		{"duplicate consumer", func(b *Bundle) { b.Consumers = append(b.Consumers, Consumer{ID: "app-1"}) }, "missing or not unique"},
		{"uppercase key hash", func(b *Bundle) { b.Consumers[0].KeyHashes = []string{strings.Repeat("A", 64)} }, "64 lowercase hex"},
		{"consumer suspension without id", func(b *Bundle) { b.Suspensions = []Suspension{{Kind: KindConsumer}} }, "asset_id is required"},
		{"spend day missing", func(b *Bundle) { b.Spend.Day = "" }, "spend.day"},
		{"spend day malformed", func(b *Bundle) { b.Spend.Day = "11/12/2026" }, "spend.day"},
		{"negative cap", func(b *Bundle) { b.Spend.Providers = map[string]ProviderSpend{"mock": {CapNano: -1}} }, "cap and spent"},
		{"negative price", func(b *Bundle) { b.Routes[0].Targets[0].PriceOutNano = -5 }, "prices must be >= 0"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			b := validBundle()
			tc.break_(b)
			if err := b.Validate(); err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("got %v, want an error containing %q", err, tc.want)
			}
		})
	}
}

func TestValidateReportsEveryProblemAtOnce(t *testing.T) {
	b := validBundle()
	b.Version, b.Profile = "", "prod"
	err := b.Validate()
	if err == nil || !strings.Contains(err.Error(), "version is required") || !strings.Contains(err.Error(), "profile") {
		t.Fatalf("got %v", err)
	}
}

func TestEmptyCatalogIsValid(t *testing.T) {
	b := &Bundle{Kind: "bundle", SchemaVersion: 1, Version: "1", IssuedAt: t0, Profile: "demo", Spend: Spend{Day: "2026-12-11"}}
	if err := b.Validate(); err != nil {
		t.Fatalf("an empty but well-formed bundle must be installable (everything is refused): %v", err)
	}
}

// testSigner returns a verifier and a function that signs a payload into an envelope with a
// throwaway key.
func testSigner(t *testing.T) (*Verifier, func([]byte) []byte) {
	t.Helper()
	pub, priv, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatal(err)
	}
	v, _ := NewVerifier(base64.StdEncoding.EncodeToString(pub))
	sign := func(payload []byte) []byte {
		env, _ := json.Marshal(map[string]string{
			"format": EnvelopeFormat, "key_id": v.KeyID(),
			"payload":   base64.StdEncoding.EncodeToString(payload),
			"signature": base64.StdEncoding.EncodeToString(ed25519.Sign(priv, payload)),
		})
		return env
	}
	return v, sign
}

func TestVerifierRejectsMalformedParts(t *testing.T) {
	c, envelope := loadContract(t)
	v, _ := NewVerifier(c.PublicKey)
	cases := map[string][3]string{
		"payload not base64":     {c.Bundle["key_id"], "%%%", c.Bundle["signature"]},
		"signature not base64":   {c.Bundle["key_id"], c.Bundle["payload"], "%%%"},
		"signature wrong length": {c.Bundle["key_id"], c.Bundle["payload"], base64.StdEncoding.EncodeToString([]byte("short"))},
		"empty everything":       {"", "", ""},
	}
	for name, parts := range cases {
		if _, err := v.OpenHeartbeat(parts[0], parts[1], parts[2]); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	for name, raw := range map[string]string{
		"not JSON":       `{"format":`,
		"wrong format":   strings.Replace(string(envelope), EnvelopeFormat, "act.signed.v0", 1),
		"array envelope": `[]`,
	} {
		if _, err := v.OpenBundle([]byte(raw)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestSignedPayloadsTheGatewayCannotFullyReadAreRefused(t *testing.T) {
	// Correctly signed but not understood: the gateway never enforces a policy it can only partly read.
	v, sign := testSigner(t)
	if _, err := v.OpenBundle(sign([]byte(`{"kind":"bundle","schema_version":1,"surprise":true}`))); err == nil ||
		!strings.Contains(err.Error(), "surprise") {
		t.Fatalf("unknown field: got %v", err)
	}
	if _, err := v.OpenBundle(sign([]byte(`not json`))); err == nil {
		t.Fatal("signed garbage accepted")
	}
	payload := []byte(`{"kind":"heartbeat","version":"1","issued_at":"2026-12-11T08:00:00Z","extra":1}`)
	env := sign(payload)
	var parts map[string]string
	_ = json.Unmarshal(env, &parts)
	if _, err := v.OpenHeartbeat(parts["key_id"], parts["payload"], parts["signature"]); err == nil {
		t.Fatal("heartbeat with an unknown field accepted")
	}
}

func TestHTTPSourceEdges(t *testing.T) {
	c, _ := loadContract(t)
	v, _ := NewVerifier(c.PublicKey)
	cases := map[string]http.HandlerFunc{
		"304 without heartbeat headers": func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusNotModified) },
		"200 with an HTML body":         func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write([]byte("<html>proxy error</html>")) },
		"500":                           func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusInternalServerError) },
		"redirect loop": func(w http.ResponseWriter, r *http.Request) {
			http.Redirect(w, r, r.URL.String(), http.StatusFound)
		},
	}
	for name, handler := range cases {
		t.Run(name, func(t *testing.T) {
			srv := httptest.NewServer(handler)
			defer srv.Close()
			src := &HTTPSource{BaseURL: srv.URL, Token: "t", GatewayID: "g", Verifier: v, Client: srv.Client()}
			if upd, err := src.Poll(context.Background(), "1"); err == nil {
				t.Fatalf("accepted: %+v", upd)
			}
		})
	}
	bad := &HTTPSource{BaseURL: "http://[::1", Verifier: v, Client: http.DefaultClient}
	if _, err := bad.Poll(context.Background(), ""); err == nil {
		t.Fatal("invalid URL accepted")
	}
}

func TestRefreshRejectsAnEmptyUpdate(t *testing.T) {
	st := NewStore(5*time.Minute, func() time.Time { return t0 })
	var logs strings.Builder
	st.refresh(context.Background(), &scriptedSource{updates: []Update{{}}, errs: []error{nil}},
		slog.New(slog.NewJSONHandler(&logs, nil)))
	if !strings.Contains(logs.String(), "neither a bundle nor a heartbeat") {
		t.Fatalf("log: %s", logs.String())
	}
}

// FuzzOpenBundle feeds random envelopes to the verifier: it must refuse them without panicking.
// Run longer with: go test -fuzz=FuzzOpenBundle ./internal/bundle
func FuzzOpenBundle(f *testing.F) {
	raw, err := os.ReadFile("testdata/contract.json")
	if err != nil {
		f.Fatal(err)
	}
	var c contract
	_ = json.Unmarshal(raw, &c)
	envelope, _ := json.Marshal(c.Bundle)
	f.Add(envelope)
	f.Add([]byte(`{"format":"act.signed.v1","key_id":"x","payload":"","signature":""}`))
	f.Add([]byte(`{}`))
	v, _ := NewVerifier(c.PublicKey)
	f.Fuzz(func(t *testing.T, data []byte) {
		b, err := v.OpenBundle(data)
		if (b == nil) == (err == nil) {
			t.Fatalf("exactly one of bundle and error must be set: %v %v", b, err)
		}
	})
}
