package main

import (
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/telemetry"
)

func TestProviderFactoryResolvesTheSecretReference(t *testing.T) {
	factory := newProviderFactory(func(k string) string {
		if k == "MOCK_PROVIDER_API_KEY" {
			return "dev-mock-key"
		}
		return ""
	})
	if _, err := factory("mock", bundle.Provider{Type: "mock", BaseURL: "http://mock", SecretRef: "MOCK_PROVIDER_API_KEY"}); err != nil {
		t.Fatalf("got %v", err)
	}
	if _, err := factory("anthropic", bundle.Provider{Type: "anthropic", BaseURL: "https://x", SecretRef: "MISSING"}); err == nil {
		t.Fatal("a provider without its secret was accepted")
	}
}

func TestMetricsEndpointServesOpenMetrics(t *testing.T) {
	m := telemetry.NewMetrics(telemetry.Gauges{
		BundleAgeSeconds: func() float64 { return 4 }, BundleVersion: func() float64 { return 9 },
		UsageBacklog: func() float64 { return 0 },
	})
	rec := httptest.NewRecorder()
	req := httptest.NewRequest("GET", "/metrics", nil)
	req.Header.Set("Accept", "application/openmetrics-text; version=1.0.0")
	metricsMux(m).ServeHTTP(rec, req)
	body := rec.Body.String()
	if rec.Code != 200 || !strings.Contains(body, "act_policy_bundle_age_seconds 4") ||
		!strings.Contains(body, "act_policy_bundle_version 9") || !strings.HasSuffix(strings.TrimSpace(body), "# EOF") {
		t.Fatalf("got %d:\n%s", rec.Code, body)
	}
}
