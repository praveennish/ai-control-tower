// Package telemetry sets up tracing (OpenTelemetry, GenAI semantic conventions) and metrics
// (Prometheus) for the gateway (UC-5, E1, E2, N12).
//
// Rules:
//   - No prompt or reply content on spans, metrics or logs (C7).
//   - Metric labels are bounded: consumer, alias, provider, model, status, error code. Never a
//     request or trace ID as a label; trace IDs travel as exemplars instead.
package telemetry

import (
	"context"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	semconv "go.opentelemetry.io/otel/semconv/v1.39.0"
	"go.opentelemetry.io/otel/trace"
)

// TracerName is the instrumentation scope of the gateway's spans.
const TracerName = "github.com/praveennish/ai-control-tower/gateway"

// Tracing holds the tracer provider and how to shut it down.
type Tracing struct {
	Provider *sdktrace.TracerProvider
	Tracer   trace.Tracer
}

// SetupTracing creates the tracer provider. Spans always get trace IDs (so logs and usage events can
// carry them); they are exported only when an OTLP endpoint is configured. sampleRatio is the share
// of new traces kept (1.0 in the demo, N12); a caller's sampling decision is respected.
func SetupTracing(ctx context.Context, service, version, otlpEndpoint string, sampleRatio float64,
	extra ...sdktrace.TracerProviderOption) (*Tracing, error) {
	res, err := resource.Merge(resource.Default(), resource.NewWithAttributes(semconv.SchemaURL,
		semconv.ServiceName(service), semconv.ServiceVersion(version)))
	if err != nil {
		return nil, err
	}
	opts := []sdktrace.TracerProviderOption{
		sdktrace.WithResource(res),
		sdktrace.WithSampler(sdktrace.ParentBased(sdktrace.TraceIDRatioBased(sampleRatio))),
	}
	if otlpEndpoint != "" {
		exporter, err := otlptracehttp.New(ctx, otlptracehttp.WithEndpointURL(otlpEndpoint))
		if err != nil {
			return nil, err
		}
		opts = append(opts, sdktrace.WithBatcher(exporter, sdktrace.WithBatchTimeout(2*time.Second)))
	}
	provider := sdktrace.NewTracerProvider(append(opts, extra...)...)
	otel.SetTracerProvider(provider)
	// W3C Trace Context: continue the caller's trace (contract `traceparent`) and pass it on.
	otel.SetTextMapPropagator(propagation.TraceContext{})
	return &Tracing{Provider: provider, Tracer: provider.Tracer(TracerName)}, nil
}

// Metrics are the gateway's Prometheus metrics (E2, N1, UC-5 dashboards).
type Metrics struct {
	Registry *prometheus.Registry

	Requests         *prometheus.CounterVec
	Duration         *prometheus.HistogramVec
	Overhead         prometheus.Histogram
	ProviderDuration *prometheus.HistogramVec
	Tokens           *prometheus.CounterVec
	Cost             *prometheus.CounterVec
	BundleAge        prometheus.GaugeFunc
	BundleVersion    prometheus.GaugeFunc
	UsageBacklog     prometheus.GaugeFunc
}

// Latency buckets in seconds, from 1 ms (gateway overhead) to 60 s (slow model calls).
var buckets = []float64{.001, .0025, .005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 30, 60}

// Gauges are read when Prometheus scrapes.
type Gauges struct {
	BundleAgeSeconds func() float64
	BundleVersion    func() float64
	UsageBacklog     func() float64
}

// NewMetrics registers the gateway's metrics on a fresh registry.
func NewMetrics(g Gauges) *Metrics {
	reg := prometheus.NewRegistry()
	m := &Metrics{
		Registry: reg,
		Requests: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "act_gateway_requests_total",
			Help: "Consumer requests by outcome. code is the contract error code, or ok.",
		}, []string{"consumer", "alias", "provider", "status", "code"}),
		Duration: prometheus.NewHistogramVec(prometheus.HistogramOpts{
			Name: "act_gateway_request_duration_seconds", Help: "Total time in the gateway, provider included.",
			Buckets: buckets,
		}, []string{"alias", "status"}),
		Overhead: prometheus.NewHistogram(prometheus.HistogramOpts{
			Name:    "act_gateway_overhead_seconds",
			Help:    "Gateway time excluding the provider call (N1 target: p95 < 10 ms).",
			Buckets: buckets,
		}),
		ProviderDuration: prometheus.NewHistogramVec(prometheus.HistogramOpts{
			Name: "act_gateway_provider_duration_seconds", Help: "Provider call time.", Buckets: buckets,
		}, []string{"provider", "model", "outcome"}),
		Tokens: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "act_gateway_tokens_total", Help: "Tokens by consumer, alias and provider.",
		}, []string{"consumer", "alias", "provider", "direction"}),
		Cost: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "act_gateway_cost_usd_total", Help: "Settled cost in USD by consumer and provider.",
		}, []string{"consumer", "provider"}),
		BundleAge: prometheus.NewGaugeFunc(prometheus.GaugeOpts{
			Name: "act_policy_bundle_age_seconds",
			Help: "Seconds since the last verified bundle or heartbeat (alert at 120 s; fail closed at the limit).",
		}, g.BundleAgeSeconds),
		BundleVersion: prometheus.NewGaugeFunc(prometheus.GaugeOpts{
			Name: "act_policy_bundle_version", Help: "Installed policy bundle version (0 when none).",
		}, g.BundleVersion),
		UsageBacklog: prometheus.NewGaugeFunc(prometheus.GaugeOpts{
			Name: "act_usage_backlog_events", Help: "Usage events waiting for delivery to the Control Tower.",
		}, g.UsageBacklog),
	}
	reg.MustRegister(m.Requests, m.Duration, m.Overhead, m.ProviderDuration, m.Tokens, m.Cost,
		m.BundleAge, m.BundleVersion, m.UsageBacklog,
		prometheus.NewGoCollector(), prometheus.NewProcessCollector(prometheus.ProcessCollectorOpts{}))
	return m
}

// Exemplar returns the trace ID as a Prometheus exemplar, so a latency point links to its trace.
func Exemplar(ctx context.Context) prometheus.Labels {
	sc := trace.SpanContextFromContext(ctx)
	if !sc.IsValid() || !sc.IsSampled() {
		return nil
	}
	return prometheus.Labels{"trace_id": sc.TraceID().String()}
}

// ObserveWithExemplar records a histogram value, linked to the trace when there is one.
func ObserveWithExemplar(ctx context.Context, h prometheus.Observer, seconds float64) {
	if ex := Exemplar(ctx); ex != nil {
		if eo, ok := h.(prometheus.ExemplarObserver); ok {
			eo.ObserveWithExemplar(seconds, ex)
			return
		}
	}
	h.Observe(seconds)
}
