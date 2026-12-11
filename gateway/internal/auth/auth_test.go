package auth

import (
	"net/http/httptest"
	"testing"
)

func TestHashKey(t *testing.T) {
	// SHA-256("abc"), a published test vector.
	if got := HashKey("abc"); got != "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" {
		t.Fatalf("got %s", got)
	}
}

func TestBearerKey(t *testing.T) {
	cases := map[string]string{
		"Bearer act_live_1":  "act_live_1",
		"bearer act_live_1 ": "act_live_1",
		"Basic dXNlcjpwYXNz": "",
		"act_live_1":         "",
		"":                   "",
	}
	for header, want := range cases {
		r := httptest.NewRequest("GET", "/", nil)
		if header != "" {
			r.Header.Set("Authorization", header)
		}
		if got := BearerKey(r); got != want {
			t.Errorf("BearerKey(%q) = %q, want %q", header, got, want)
		}
	}
}
