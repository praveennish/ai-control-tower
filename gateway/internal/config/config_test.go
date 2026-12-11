package config

import (
	"strings"
	"testing"
	"time"
)

func env(m map[string]string) func(string) string { return func(k string) string { return m[k] } }

func TestDefaults(t *testing.T) {
	cfg, err := Load(env(map[string]string{"GATEWAY_BUNDLE_FILE": "/etc/act/bundle.json"}))
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Port != 8080 || cfg.BundleRefresh != 15*time.Second || cfg.MaxStaleness != 5*time.Minute ||
		cfg.ProviderTimeout != 60*time.Second || cfg.MaxBodyBytes != 1<<20 {
		t.Fatalf("defaults: %+v", cfg)
	}
}

func TestInvalidSettingsFailFast(t *testing.T) {
	cases := map[string]map[string]string{
		"GATEWAY_BUNDLE_FILE":      {},
		"POLICY_MAX_STALENESS":     {"GATEWAY_BUNDLE_FILE": "f", "POLICY_MAX_STALENESS": "five minutes"},
		"GATEWAY_PORT must be a":   {"GATEWAY_BUNDLE_FILE": "f", "GATEWAY_PORT": "http"},
		"at most 65535":            {"GATEWAY_BUNDLE_FILE": "f", "GATEWAY_PORT": "70000"},
		"shorter than":             {"GATEWAY_BUNDLE_FILE": "f", "GATEWAY_BUNDLE_REFRESH": "10m"},
		"GATEWAY_PROVIDER_TIMEOUT": {"GATEWAY_BUNDLE_FILE": "f", "GATEWAY_PROVIDER_TIMEOUT": "-1s"},
	}
	for want, vars := range cases {
		if _, err := Load(env(vars)); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%v: got %v, want an error containing %q", vars, err, want)
		}
	}
}
