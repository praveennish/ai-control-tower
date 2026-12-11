package bundle

import (
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

// contract is testdata/contract.json, written by the Control Tower's Python tests
// (services/control-tower/tests/test_bundle_contract.py) with a test-only key.
type contract struct {
	PublicKey   string            `json:"public_key"`
	ConsumerKey string            `json:"consumer_key"`
	Bundle      map[string]string `json:"bundle"`
	Heartbeat   map[string]string `json:"heartbeat"`
}

func loadContract(t *testing.T) (contract, []byte) {
	t.Helper()
	raw, err := os.ReadFile("testdata/contract.json")
	if err != nil {
		t.Fatal(err)
	}
	var c contract
	if err := json.Unmarshal(raw, &c); err != nil {
		t.Fatal(err)
	}
	envelope, _ := json.Marshal(c.Bundle)
	return c, envelope
}

func TestControlTowerBundleVerifiesAndDecodes(t *testing.T) {
	c, envelope := loadContract(t)
	v, err := NewVerifier(c.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	b, err := v.OpenBundle(envelope)
	if err != nil {
		t.Fatalf("the Control Tower's bundle was rejected: %v", err)
	}
	if err := b.Validate(); err != nil {
		t.Fatalf("the Control Tower's bundle is invalid for the gateway: %v", err)
	}
	snap := newSnapshot(b)
	consumer := snap.ConsumerByKeyHash(hashForTest(c.ConsumerKey))
	if consumer == nil || consumer.ID != "dispute-assistant" {
		t.Fatalf("consumer lookup by key hash failed: %+v", consumer)
	}
	route := snap.RouteByAlias("bank-chat-standard")
	if route == nil || route.Targets[0].Model != "claude-sonnet-5-5" || route.Targets[0].SupportsSampling {
		t.Fatalf("route: %+v", route)
	}
	if !snap.Suspended(KindAlias, "bank-chat-standard") {
		t.Fatal("the alias suspension did not arrive")
	}
	want := time.Date(2026, 12, 11, 8, 0, 0, 123456000, time.UTC)
	if !b.IssuedAt.Equal(want) || b.Profile != "dev" {
		t.Fatalf("header: issued_at %v profile %q", b.IssuedAt, b.Profile)
	}

	hb, err := v.OpenHeartbeat(c.Heartbeat["key_id"], c.Heartbeat["payload"], c.Heartbeat["signature"])
	if err != nil || hb.Version != b.Version {
		t.Fatalf("heartbeat: %+v %v", hb, err)
	}
}

func TestTamperedOrForeignBundlesAreRejected(t *testing.T) {
	c, _ := loadContract(t)
	v, _ := NewVerifier(c.PublicKey)

	tampered := cloneMap(c.Bundle)
	payload, _ := base64.StdEncoding.DecodeString(tampered["payload"])
	payload = []byte(strings.Replace(string(payload), `"max_tokens":4096`, `"max_tokens":8192`, 1))
	tampered["payload"] = base64.StdEncoding.EncodeToString(payload)

	otherPub, otherPriv, _ := ed25519.GenerateKey(nil)
	foreign := cloneMap(c.Bundle)
	orig, _ := base64.StdEncoding.DecodeString(c.Bundle["payload"])
	foreign["signature"] = base64.StdEncoding.EncodeToString(ed25519.Sign(otherPriv, orig))
	otherVerifier, _ := NewVerifier(base64.StdEncoding.EncodeToString(otherPub))
	foreign["key_id"] = otherVerifier.KeyID()

	wrongKeyID := cloneMap(c.Bundle)
	wrongKeyID["key_id"] = "0000000000000000"

	// A heartbeat payload signed by the right key must not pass as a bundle.
	swapped := cloneMap(c.Bundle)
	swapped["payload"], swapped["signature"] = c.Heartbeat["payload"], c.Heartbeat["signature"]

	for name, env := range map[string]map[string]string{
		"tampered payload": tampered, "foreign key": foreign, "wrong key id": wrongKeyID, "heartbeat as bundle": swapped,
	} {
		raw, _ := json.Marshal(env)
		_, err := v.OpenBundle(raw)
		var sigErr *SignatureError
		if !errors.As(err, &sigErr) {
			t.Errorf("%s: got %v, want a SignatureError", name, err)
		}
	}

	unknownField := cloneMap(c.Bundle)
	unknownField["extra"] = "x"
	raw, _ := json.Marshal(unknownField)
	if _, err := v.OpenBundle(raw); err == nil {
		t.Error("envelope with an unknown field accepted")
	}
	if _, err := v.OpenHeartbeat(c.Heartbeat["key_id"], c.Bundle["payload"], c.Bundle["signature"]); err == nil {
		t.Error("a bundle passed as a heartbeat")
	}
}

func TestNewVerifierRejectsBadKeys(t *testing.T) {
	for _, key := range []string{"", "not base64!", base64.StdEncoding.EncodeToString([]byte("short"))} {
		if _, err := NewVerifier(key); err == nil {
			t.Errorf("key %q accepted", key)
		}
	}
}

func TestHTTPSource(t *testing.T) {
	c, envelope := loadContract(t)
	v, _ := NewVerifier(c.PublicKey)
	var gotAuth, gotIfNoneMatch, gotGateway string
	status := http.StatusOK
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotAuth, gotIfNoneMatch, gotGateway = r.Header.Get("Authorization"), r.Header.Get("If-None-Match"), r.Header.Get("X-Gateway-Id")
		if r.URL.Path != "/api/v1/gateway/bundle" {
			http.NotFound(w, r)
			return
		}
		switch status {
		case http.StatusOK:
			_, _ = w.Write(envelope)
		case http.StatusNotModified:
			w.Header().Set("X-ACT-Key-Id", c.Heartbeat["key_id"])
			w.Header().Set("X-ACT-Heartbeat", c.Heartbeat["payload"])
			w.Header().Set("X-ACT-Heartbeat-Signature", c.Heartbeat["signature"])
			w.WriteHeader(http.StatusNotModified)
		default:
			w.WriteHeader(status)
		}
	}))
	defer srv.Close()
	src := &HTTPSource{BaseURL: srv.URL + "/", Token: "gw-token", GatewayID: "gw-1", Verifier: v, Client: srv.Client()}

	upd, err := src.Poll(context.Background(), "")
	if err != nil || upd.Bundle == nil {
		t.Fatalf("200: %+v %v", upd, err)
	}
	if gotAuth != "Bearer gw-token" || gotIfNoneMatch != "" || gotGateway != "gw-1" {
		t.Fatalf("request headers: auth %q inm %q gw %q", gotAuth, gotIfNoneMatch, gotGateway)
	}

	status = http.StatusNotModified
	upd, err = src.Poll(context.Background(), upd.Bundle.Version)
	if err != nil || upd.Heartbeat == nil || gotIfNoneMatch != `"`+upd.Heartbeat.Version+`"` {
		t.Fatalf("304: %+v %v (If-None-Match %q)", upd, err, gotIfNoneMatch)
	}

	status = http.StatusUnauthorized
	if _, err := src.Poll(context.Background(), ""); err == nil || !strings.Contains(err.Error(), "401") {
		t.Fatalf("401: got %v", err)
	}
	srv.Close()
	if _, err := src.Poll(context.Background(), ""); err == nil {
		t.Fatal("unreachable Control Tower: no error")
	}
}

func cloneMap(m map[string]string) map[string]string {
	out := make(map[string]string, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

func hashForTest(key string) string {
	sum := sha256.Sum256([]byte(key))
	return hex.EncodeToString(sum[:])
}
