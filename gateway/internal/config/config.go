// Package config loads gateway settings from environment variables and fails fast when one is
// invalid, so a misconfigured gateway never starts.
package config

import (
	"errors"
	"fmt"
	"net/url"
	"strconv"
	"time"
)

// Config holds the gateway settings.
type Config struct {
	Port            int           // GATEWAY_PORT
	ControlTowerURL string        // GATEWAY_CT_URL: where signed bundles come from (UC-3)
	ControlTowerTok string        // GATEWAY_CT_TOKEN: gateway service token (ADR-0008)
	BundlePublicKey string        // GATEWAY_BUNDLE_PUBLIC_KEY: base64 Ed25519 key that signs bundles
	GatewayID       string        // GATEWAY_ID: shown in the Control Tower's System API
	BundleRefresh   time.Duration // GATEWAY_BUNDLE_REFRESH: poll interval (UC-3)
	MaxStaleness    time.Duration // POLICY_MAX_STALENESS: D-001
	ProviderTimeout time.Duration // GATEWAY_PROVIDER_TIMEOUT: then 504 upstream_timeout
	MaxBodyBytes    int64         // GATEWAY_MAX_BODY_BYTES
	UsageFlush      time.Duration // GATEWAY_USAGE_FLUSH: how often usage events go to the Control Tower
	MetricsPort     int           // GATEWAY_METRICS_PORT: Prometheus /metrics, internal only
	OTLPEndpoint    string        // OTEL_EXPORTER_OTLP_TRACES_ENDPOINT: traces go here; none when empty
	TraceSample     float64       // GATEWAY_TRACE_SAMPLE_RATIO: share of new traces kept (N12: 1.0)
}

// Load reads the configuration. getenv is os.Getenv in production and a map lookup in tests;
// hostname is the default gateway ID.
func Load(getenv func(string) string, hostname string) (*Config, error) {
	var errs []error
	str := func(key, def string) string {
		if v := getenv(key); v != "" {
			return v
		}
		return def
	}
	dur := func(key, def string) time.Duration {
		d, err := time.ParseDuration(str(key, def))
		if err != nil || d <= 0 {
			errs = append(errs, fmt.Errorf("%s must be a positive duration such as 15s", key))
		}
		return d
	}
	num := func(key, def string) int64 {
		n, err := strconv.ParseInt(str(key, def), 10, 64)
		if err != nil || n <= 0 {
			errs = append(errs, fmt.Errorf("%s must be a positive integer", key))
		}
		return n
	}

	cfg := &Config{
		Port:            int(num("GATEWAY_PORT", "8080")),
		ControlTowerURL: getenv("GATEWAY_CT_URL"),
		ControlTowerTok: getenv("GATEWAY_CT_TOKEN"),
		BundlePublicKey: getenv("GATEWAY_BUNDLE_PUBLIC_KEY"),
		GatewayID:       str("GATEWAY_ID", hostname),
		BundleRefresh:   dur("GATEWAY_BUNDLE_REFRESH", "15s"),
		MaxStaleness:    dur("POLICY_MAX_STALENESS", "5m"),
		ProviderTimeout: dur("GATEWAY_PROVIDER_TIMEOUT", "60s"),
		MaxBodyBytes:    num("GATEWAY_MAX_BODY_BYTES", "1048576"),
		UsageFlush:      dur("GATEWAY_USAGE_FLUSH", "5s"),
		MetricsPort:     int(num("GATEWAY_METRICS_PORT", "9464")),
		OTLPEndpoint:    getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"),
	}
	ratio, err := strconv.ParseFloat(str("GATEWAY_TRACE_SAMPLE_RATIO", "1"), 64)
	if err != nil || ratio < 0 || ratio > 1 {
		errs = append(errs, errors.New("GATEWAY_TRACE_SAMPLE_RATIO must be a number from 0 to 1"))
	}
	cfg.TraceSample = ratio
	if cfg.MetricsPort == cfg.Port {
		errs = append(errs, errors.New("GATEWAY_METRICS_PORT must differ from GATEWAY_PORT"))
	}
	for name, value := range map[string]string{
		"GATEWAY_CT_URL": cfg.ControlTowerURL, "GATEWAY_CT_TOKEN": cfg.ControlTowerTok,
		"GATEWAY_BUNDLE_PUBLIC_KEY": cfg.BundlePublicKey,
	} {
		if value == "" {
			errs = append(errs, fmt.Errorf("%s is required", name))
		}
	}
	if u, err := url.Parse(cfg.ControlTowerURL); cfg.ControlTowerURL != "" && (err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "") {
		errs = append(errs, errors.New("GATEWAY_CT_URL must be an http(s) URL"))
	}
	if cfg.Port > 65535 || cfg.MetricsPort > 65535 {
		errs = append(errs, errors.New("GATEWAY_PORT and GATEWAY_METRICS_PORT must be at most 65535"))
	}
	if cfg.BundleRefresh > 0 && cfg.MaxStaleness > 0 && cfg.BundleRefresh >= cfg.MaxStaleness {
		errs = append(errs, errors.New("GATEWAY_BUNDLE_REFRESH must be shorter than POLICY_MAX_STALENESS"))
	}
	if err := errors.Join(errs...); err != nil {
		return nil, err
	}
	return cfg, nil
}
