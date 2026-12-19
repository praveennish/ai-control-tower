// Command gateway is the AI Gateway: the runtime control plane that enforces the policy bundle on
// every model call (ADR-0026).
//
// It polls the Control Tower for the Ed25519-signed policy bundle (UC-3) and governs every request
// from it in memory (D-001).
//
// Go notes for Python developers are marked "GO:" throughout this file.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/config"
	"github.com/praveennish/ai-control-tower/gateway/internal/httpapi"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider/anthropic"
	"github.com/praveennish/ai-control-tower/gateway/internal/spend"
	"github.com/praveennish/ai-control-tower/gateway/internal/telemetry"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// version is overwritten at build time:
//
//	go build -ldflags "-X main.version=1.2.3" ./cmd/gateway
//
// GO: package-level variables are like module-level globals in Python.
var version = "dev"

func main() {
	// GO: slog is the standard-library structured logger. JSONHandler writes one JSON object per
	// line to stdout (ADR-0020: logs go to stdout and are collected into Loki).
	// Every line names its service, so the log store can label it without knowing container names.
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("service", "gateway")
	if err := run(logger); err != nil {
		logger.Error("gateway failed", "event", "server.failed", "error", err)
		os.Exit(1)
	}
}

func run(logger *slog.Logger) error {
	host, _ := os.Hostname()
	cfg, err := config.Load(os.Getenv, host)
	if err != nil {
		return fmt.Errorf("invalid configuration: %w", err)
	}
	verifier, err := bundle.NewVerifier(cfg.BundlePublicKey)
	if err != nil {
		return fmt.Errorf("invalid configuration: %w", err)
	}

	// GO: NotifyContext returns a context that is cancelled when SIGINT or SIGTERM arrives.
	// A context is how Go passes cancellation and deadlines; it is passed explicitly as the first
	// argument.
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop() // GO: defer runs when run returns, like a finally block.

	tracing, err := telemetry.SetupTracing(ctx, "gateway", version, cfg.OTLPEndpoint, cfg.TraceSample)
	if err != nil {
		return fmt.Errorf("tracing: %w", err)
	}
	defer func() {
		flushCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = tracing.Provider.Shutdown(flushCtx) // send the last spans
	}()

	store := bundle.NewStore(cfg.MaxStaleness, time.Now)
	source := &bundle.HTTPSource{
		BaseURL:   cfg.ControlTowerURL,
		Token:     cfg.ControlTowerTok,
		GatewayID: cfg.GatewayID,
		Verifier:  verifier,
		Client:    &http.Client{Timeout: 10 * time.Second},
	}
	// GO: "go f()" starts f in a goroutine, a lightweight concurrent function. The refresher polls
	// for a new bundle every interval until ctx is cancelled.
	go store.Run(ctx, source, cfg.BundleRefresh, logger)
	logger.Info("policy source configured", "event", "bundle.source", "control_tower", cfg.ControlTowerURL,
		"key_id", verifier.KeyID(), "gateway_id", cfg.GatewayID)

	// The instance name adds a per-start suffix to the gateway ID, so usage-event sequence numbers
	// never collide with those sent before a restart.
	ledger := spend.NewLedger(cfg.GatewayID+"/"+randomSuffix(), time.Now)
	flusher := &spend.Flusher{
		BaseURL: cfg.ControlTowerURL,
		Token:   cfg.ControlTowerTok,
		Ledger:  ledger,
		Client:  &http.Client{Timeout: 10 * time.Second},
		Log:     logger,
	}
	flushDone := make(chan struct{})
	go func() {
		flusher.Run(ctx, cfg.UsageFlush)
		close(flushDone)
	}()

	metrics := telemetry.NewMetrics(telemetry.Gauges{
		BundleAgeSeconds: store.AgeSeconds,
		BundleVersion: func() float64 {
			v, _ := strconv.ParseFloat(store.Version(), 64)
			return v
		},
		UsageBacklog: func() float64 { return float64(ledger.Backlog()) },
	})
	metricsSrv := &http.Server{
		Addr:              net.JoinHostPort("", strconv.Itoa(cfg.MetricsPort)),
		Handler:           metricsMux(metrics),
		ReadHeaderTimeout: 5 * time.Second,
	}
	go func() {
		// Internal port only: Prometheus scrapes it; it is never published to consumers.
		if err := metricsSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			logger.Error("metrics server failed", "event", "metrics.failed", "error", err)
		}
	}()
	defer func() { _ = metricsSrv.Close() }()

	handler := &httpapi.Handler{
		Store:           store,
		Spend:           ledger,
		Tracer:          tracing.Tracer,
		Metrics:         metrics,
		Providers:       newProviderFactory(os.Getenv),
		Log:             logger,
		Now:             time.Now,
		MaxBodyBytes:    cfg.MaxBodyBytes,
		ProviderTimeout: cfg.ProviderTimeout,
		RetryAfter:      cfg.BundleRefresh,
	}
	srv := &http.Server{
		Addr:              net.JoinHostPort("", strconv.Itoa(cfg.Port)),
		Handler:           handler.Routes(),
		ReadHeaderTimeout: 10 * time.Second, // protects against slow-header (slowloris) clients
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      cfg.ProviderTimeout + 10*time.Second,
		IdleTimeout:       120 * time.Second,
	}

	// GO: a buffered channel lets the server goroutine report a start-up failure to this one.
	serveErr := make(chan error, 1)
	go func() {
		logger.Info("gateway starting", "event", "server.starting", "addr", srv.Addr, "version", version)
		// GO: errors are ordinary return values, not exceptions. ErrServerClosed is the normal
		// result of a graceful shutdown, so it is not treated as a failure.
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			serveErr <- err
		}
	}()

	// GO: select waits for whichever happens first: a shutdown signal or a server failure.
	select {
	case err := <-serveErr:
		return err
	case <-ctx.Done():
	}

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil {
		return fmt.Errorf("shutdown: %w", err)
	}
	<-flushDone // the flusher makes a last delivery attempt once ctx is cancelled
	logger.Info("gateway stopped", "event", "server.stopped")
	return nil
}

// newProviderFactory returns the function that builds provider clients. A provider's secret_ref
// names an environment variable that holds its API key; in the cloud the instance fills these
// variables from SSM at boot (discussion 013, D4), so the key is never in the bundle.
// One HTTP client (with its connection pool) is shared by every provider call.
func newProviderFactory(getenv func(string) string) httpapi.ProviderFactory {
	httpClient := &http.Client{Transport: http.DefaultTransport.(*http.Transport).Clone()}
	return func(id string, p bundle.Provider) (provider.Client, error) {
		key := getenv(p.SecretRef)
		if key == "" {
			return nil, fmt.Errorf("provider %q: secret %q is not set", id, p.SecretRef)
		}
		return &anthropic.Client{BaseURL: p.BaseURL, APIKey: key, HTTP: httpClient}, nil
	}
}

// randomSuffix returns 8 random hex characters.
func randomSuffix() string {
	b := make([]byte, 4)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// metricsMux serves /metrics in OpenMetrics format, which carries exemplars (trace IDs).
func metricsMux(m *telemetry.Metrics) *http.ServeMux {
	mux := http.NewServeMux()
	mux.Handle("GET /metrics", promhttp.HandlerFor(m.Registry, promhttp.HandlerOpts{EnableOpenMetrics: true}))
	return mux
}
