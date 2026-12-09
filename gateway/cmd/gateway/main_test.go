package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

// GO: tests are functions named TestXxx(t *testing.T) in *_test.go files; run with `go test ./...`.
// This is a table-driven test, the most common Go testing style (like pytest.mark.parametrize).
func TestHealthEndpoints(t *testing.T) {
	cases := []struct {
		name       string
		path       string
		wantStatus int
	}{
		{name: "liveness is ok", path: "/healthz", wantStatus: http.StatusOK},
		{name: "not ready without a policy bundle", path: "/readyz", wantStatus: http.StatusServiceUnavailable},
	}

	mux := newMux()
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			rec := httptest.NewRecorder() // GO: an in-memory ResponseWriter; no network needed.
			mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, tc.path, nil))
			if rec.Code != tc.wantStatus {
				t.Fatalf("GET %s: got status %d, want %d", tc.path, rec.Code, tc.wantStatus)
			}
		})
	}
}

func TestEnvOr(t *testing.T) {
	t.Setenv("ACT_TEST_VAR", "set")
	if got := envOr("ACT_TEST_VAR", "fallback"); got != "set" {
		t.Fatalf("got %q, want %q", got, "set")
	}
	if got := envOr("ACT_TEST_VAR_MISSING", "fallback"); got != "fallback" {
		t.Fatalf("got %q, want %q", got, "fallback")
	}
}
