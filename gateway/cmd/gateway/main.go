// Command gateway is the AI Control Tower data plane.
//
// Scaffold version: it only serves health endpoints. Real routes arrive in Milestone 1.
//
// Go notes for Python developers are marked "GO:" throughout this file.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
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
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))

	addr := ":" + envOr("GATEWAY_PORT", "8080")
	srv := &http.Server{
		Addr:              addr,
		Handler:           newMux(),
		ReadHeaderTimeout: 10 * time.Second, // protects against slow-header (slowloris) clients
	}

	// GO: NotifyContext returns a context that is cancelled when SIGINT or SIGTERM arrives.
	// A context is how Go passes cancellation and deadlines; there is no Python equivalent
	// built into the language, so it is passed explicitly as the first argument.
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop() // GO: defer runs when main returns, like a finally block.

	// GO: "go f()" starts f in a goroutine, a lightweight concurrent function (much cheaper than
	// a Python thread). The server runs there while main waits for a shutdown signal.
	go func() {
		logger.Info("gateway starting", "event", "server.starting", "addr", addr, "version", version)
		// GO: errors are ordinary return values, not exceptions. ErrServerClosed is the normal
		// result of a graceful shutdown, so it is not treated as a failure.
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			logger.Error("server failed", "event", "server.failed", "error", err)
			os.Exit(1)
		}
	}()

	<-ctx.Done() // GO: blocks until the context is cancelled (the signal arrived).

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil {
		logger.Error("shutdown failed", "event", "server.shutdown_failed", "error", err)
		os.Exit(1)
	}
	logger.Info("gateway stopped", "event", "server.stopped")
}

// newMux builds the HTTP routes. It is a separate function so tests can call it without
// starting a real server.
func newMux() *http.ServeMux {
	mux := http.NewServeMux()

	// Liveness: the process is running.
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	})

	// Readiness: per ADR-0007 the gateway is ready only with a fresh, verified policy bundle.
	// The scaffold has no bundle yet, so it is honestly NOT ready.
	mux.HandleFunc("GET /readyz", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusServiceUnavailable)
		_, _ = w.Write([]byte(`{"status":"not_ready","reason":"no_policy_bundle"}`))
	})

	return mux
}

// envOr returns the environment variable's value, or fallback when it is unset or empty.
func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
