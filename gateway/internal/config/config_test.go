package config

import (
	"strings"
	"testing"
	"time"
)

func env(m map[string]string) func(string) string { return func(k string) string { return m[k] } }

var required = map[string]string{
	"GATEWAY_CT_URL": "http://control-tower:8000", "GATEWAY_CT_TOKEN": "t", "GATEWAY_BUNDLE_PUBLIC_KEY": "k",
}

func with(extra map[string]string) map[string]string {
	out := map[string]string{}
	for k, v := range required {
		out[k] = v
	}
	for k, v := range extra {
		out[k] = v
	}
	return out
}

func TestDefaults(t *testing.T) {
	cfg, err := Load(env(required), "host-1")
	if err != nil {
		t.Fatal(err)
	}
	if cfg.MetricsPort != 9464 || cfg.TraceSample != 1 || cfg.OTLPEndpoint != "" || cfg.UsageFlush.Seconds() != 5 {
		t.Fatalf("telemetry defaults: %+v", cfg)
	}
	if cfg.GatewayID != "host-1" || cfg.ControlTowerURL != "http://control-tower:8000" {
		t.Fatalf("identity: %+v", cfg)
	}
	if cfg.Port != 8080 || cfg.BundleRefresh != 15*time.Second || cfg.MaxStaleness != 5*time.Minute ||
		cfg.ProviderTimeout != 60*time.Second || cfg.MaxBodyBytes != 1<<20 {
		t.Fatalf("defaults: %+v", cfg)
	}
}

func TestInvalidSettingsFailFast(t *testing.T) {
	cases := map[string]map[string]string{
		"GATEWAY_CT_TOKEN is required": {"GATEWAY_CT_URL": "http://ct", "GATEWAY_BUNDLE_PUBLIC_KEY": "k"},
		"GATEWAY_BUNDLE_PUBLIC_KEY":    {"GATEWAY_CT_URL": "http://ct", "GATEWAY_CT_TOKEN": "t"},
		"http(s) URL":                  with(map[string]string{"GATEWAY_CT_URL": "ftp://ct"}),
		"POLICY_MAX_STALENESS":         with(map[string]string{"POLICY_MAX_STALENESS": "five minutes"}),
		"GATEWAY_PORT must be a":       with(map[string]string{"GATEWAY_PORT": "http"}),
		"at most 65535":                with(map[string]string{"GATEWAY_PORT": "70000"}),
		"shorter than":                 with(map[string]string{"GATEWAY_BUNDLE_REFRESH": "10m"}),
		"GATEWAY_PROVIDER_TIMEOUT":     with(map[string]string{"GATEWAY_PROVIDER_TIMEOUT": "-1s"}),
		"SAMPLE_RATIO":                 with(map[string]string{"GATEWAY_TRACE_SAMPLE_RATIO": "1.5"}),
		"must differ":                  with(map[string]string{"GATEWAY_METRICS_PORT": "8080"}),
	}
	for want, vars := range cases {
		if _, err := Load(env(vars), "h"); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%v: got %v, want an error containing %q", vars, err, want)
		}
	}
}
