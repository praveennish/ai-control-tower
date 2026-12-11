// Package config loads gateway settings from environment variables and fails fast when one is
// invalid, so a misconfigured gateway never starts.
package config

import (
	"errors"
	"fmt"
	"strconv"
	"time"
)

// Config holds the gateway settings.
type Config struct {
	Port            int           // GATEWAY_PORT
	BundleFile      string        // GATEWAY_BUNDLE_FILE: dev stand-in until step 4
	BundleRefresh   time.Duration // GATEWAY_BUNDLE_REFRESH: poll interval (UC-3)
	MaxStaleness    time.Duration // POLICY_MAX_STALENESS: D-001
	ProviderTimeout time.Duration // GATEWAY_PROVIDER_TIMEOUT: then 504 upstream_timeout
	MaxBodyBytes    int64         // GATEWAY_MAX_BODY_BYTES
}

// Load reads the configuration. getenv is os.Getenv in production and a map lookup in tests.
func Load(getenv func(string) string) (*Config, error) {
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
		BundleFile:      getenv("GATEWAY_BUNDLE_FILE"),
		BundleRefresh:   dur("GATEWAY_BUNDLE_REFRESH", "15s"),
		MaxStaleness:    dur("POLICY_MAX_STALENESS", "5m"),
		ProviderTimeout: dur("GATEWAY_PROVIDER_TIMEOUT", "60s"),
		MaxBodyBytes:    num("GATEWAY_MAX_BODY_BYTES", "1048576"),
	}
	if cfg.BundleFile == "" {
		errs = append(errs, errors.New("GATEWAY_BUNDLE_FILE is required until the Control Tower serves bundles (step 4)"))
	}
	if cfg.Port > 65535 {
		errs = append(errs, errors.New("GATEWAY_PORT must be at most 65535"))
	}
	if cfg.BundleRefresh > 0 && cfg.MaxStaleness > 0 && cfg.BundleRefresh >= cfg.MaxStaleness {
		errs = append(errs, errors.New("GATEWAY_BUNDLE_REFRESH must be shorter than POLICY_MAX_STALENESS"))
	}
	if err := errors.Join(errs...); err != nil {
		return nil, err
	}
	return cfg, nil
}
