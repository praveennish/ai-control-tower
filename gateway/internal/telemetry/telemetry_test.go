package telemetry

import (
	"context"
	"testing"

	"github.com/prometheus/client_golang/prometheus"
	oteltrace "go.opentelemetry.io/otel/trace"
)

func TestSetupTracingWithAndWithoutAnExporter(t *testing.T) {
	for _, endpoint := range []string{"", "http://127.0.0.1:4318/v1/traces"} {
		tr, err := SetupTracing(context.Background(), "gateway", "test", endpoint, 1)
		if err != nil {
			t.Fatalf("endpoint %q: %v", endpoint, err)
		}
		_, span := tr.Tracer.Start(context.Background(), "x")
		if !span.SpanContext().IsValid() || !span.SpanContext().IsSampled() {
			t.Fatalf("endpoint %q: spans need valid, sampled trace IDs for log correlation", endpoint)
		}
		span.End()
		_ = tr.Provider.Shutdown(context.Background())
	}
}

func TestSampleRatioZeroStillGivesTraceIDs(t *testing.T) {
	tr, _ := SetupTracing(context.Background(), "gateway", "test", "", 0)
	_, span := tr.Tracer.Start(context.Background(), "x")
	if !span.SpanContext().IsValid() || span.SpanContext().IsSampled() {
		t.Fatal("ratio 0: the trace ID still exists (for logs) but is not sampled")
	}
	if Exemplar(oteltrace.ContextWithSpan(context.Background(), span)) != nil {
		t.Fatal("unsampled traces must not become exemplars (they would link to nothing)")
	}
}

func TestExemplarsLinkToSampledTraces(t *testing.T) {
	tr, _ := SetupTracing(context.Background(), "gateway", "test", "", 1)
	ctx, span := tr.Tracer.Start(context.Background(), "x")
	defer span.End()
	ex := Exemplar(ctx)
	if ex["trace_id"] != span.SpanContext().TraceID().String() {
		t.Fatalf("exemplar: %v", ex)
	}
	if Exemplar(context.Background()) != nil {
		t.Fatal("no span, no exemplar")
	}
	m := NewMetrics(Gauges{BundleAgeSeconds: func() float64 { return 3 }, BundleVersion: func() float64 { return 1 }, UsageBacklog: func() float64 { return 0 }})
	ObserveWithExemplar(ctx, m.Overhead, 0.004)
	ObserveWithExemplar(context.Background(), m.Overhead, 0.006)
	families, err := m.Registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, f := range families {
		if f.GetName() == "act_gateway_overhead_seconds" {
			for _, b := range f.GetMetric()[0].GetHistogram().GetBucket() {
				if b.GetExemplar() != nil {
					found = true
				}
			}
		}
	}
	if !found {
		t.Fatal("no exemplar recorded on the overhead histogram")
	}
}

func TestObserveWithoutExemplarSupport(t *testing.T) {
	s := prometheus.NewSummary(prometheus.SummaryOpts{Name: "s", Help: "h"})
	ObserveWithExemplar(context.Background(), s, 1) // a plain observer must still work
}
