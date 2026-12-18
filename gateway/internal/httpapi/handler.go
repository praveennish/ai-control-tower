// Package httpapi serves the consumer API (api/openapi/consumer-v1.yaml) and the health endpoints.
//
// Every request is governed in memory from the current policy bundle, in the contract's check order:
// bundle fresh (503) → API key (401) → suspensions (403) → body valid (400) → alias entitled (404)
// → route limits (400) → spend reservation (429) → provider call (502/504) → settle cost → 200.
// No call is made to the Control Tower on this path (D-001).
package httpapi

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"math"
	"net/http"
	"regexp"
	"slices"
	"time"

	"github.com/praveennish/ai-control-tower/gateway/internal/auth"
	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/openai"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
	"github.com/praveennish/ai-control-tower/gateway/internal/router"
	"github.com/praveennish/ai-control-tower/gateway/internal/spend"
)

// estimateInputTokens overestimates a request's input tokens from its size in bytes: real
// tokenizers average about 4 characters per token, and JSON punctuation adds bytes, not tokens.
func estimateInputTokens(body []byte) int64 { return (int64(len(body))*2 + 6) / 7 }

// ProviderFactory builds a client for a bundle provider. It resolves the provider's secret
// reference, so the handler never sees where keys come from.
type ProviderFactory func(id string, p bundle.Provider) (provider.Client, error)

// Handler serves the gateway's HTTP API.
type Handler struct {
	Store           *bundle.Store
	Providers       ProviderFactory
	Spend           *spend.Ledger
	Log             *slog.Logger
	Now             func() time.Time
	MaxBodyBytes    int64
	ProviderTimeout time.Duration
	// RetryAfter is sent with 503 governance_unavailable: one bundle refresh interval.
	RetryAfter time.Duration
}

// Routes returns the HTTP routes.
func (h *Handler) Routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", h.healthz)
	mux.HandleFunc("GET /readyz", h.readyz)
	mux.HandleFunc("POST /v1/chat/completions", h.governed(h.chatCompletions))
	mux.HandleFunc("GET /v1/models", h.governed(h.listModels))
	return mux
}

// requestContext carries what one request has established so far, for the handler and the access log.
type requestContext struct {
	id       string
	start    time.Time
	snap     *bundle.Snapshot
	consumer *bundle.Consumer
	alias    string
	route    *bundle.Route
	model    string
	status   int
	code     string
	usage    *openai.Usage
	costNano int64
}

func (h *Handler) healthz(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

// readyz is ready only with a fresh policy bundle (ADR-0007).
func (h *Handler) readyz(w http.ResponseWriter, _ *http.Request) {
	snap, err := h.Store.Current()
	switch {
	case errors.Is(err, bundle.ErrNoBundle):
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "not_ready", "reason": "no_policy_bundle"})
	case err != nil:
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "not_ready", "reason": "policy_bundle_stale"})
	default:
		writeJSON(w, http.StatusOK, map[string]string{"status": "ready", "policy_version": snap.Bundle.Version})
	}
}

// governed runs the checks every consumer endpoint shares: request ID, bundle freshness, API key and
// the global and consumer suspensions. It writes one access-log line per request.
func (h *Handler) governed(next func(http.ResponseWriter, *http.Request, *requestContext)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		rc := &requestContext{id: newULID(h.Now()), start: h.Now(), status: http.StatusOK}
		w.Header().Set("X-Request-Id", rc.id)
		defer h.accessLog(r, rc)

		snap, err := h.Store.Current()
		if err != nil {
			retry := int(math.Ceil(h.RetryAfter.Seconds()))
			writeError(w, rc, errGovernanceUnavailable,
				"Governance is temporarily unavailable. The request was not processed.", "", max(retry, 1))
			return
		}
		rc.snap = snap

		key := auth.BearerKey(r)
		consumer := snap.ConsumerByKeyHash(auth.HashKey(key))
		if key == "" || consumer == nil {
			writeError(w, rc, errInvalidAPIKey, "Invalid or revoked API key.", "", 0)
			return
		}
		rc.consumer = consumer

		if snap.Suspended(bundle.KindGlobal, "") {
			writeError(w, rc, errAssetSuspended, "All AI traffic is suspended by the platform operator.", "", 0)
			return
		}
		if snap.Suspended(bundle.KindConsumer, consumer.ID) {
			writeError(w, rc, errAssetSuspended, "This consumer is suspended by the platform operator.", "", 0)
			return
		}
		w.Header().Set("X-ACT-Profile", snap.Bundle.Profile)
		w.Header().Set("X-ACT-Policy-Version", snap.Bundle.Version)
		next(w, r, rc)
	}
}

func (h *Handler) chatCompletions(w http.ResponseWriter, r *http.Request, rc *requestContext) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, h.MaxBodyBytes))
	if err != nil {
		var tooBig *http.MaxBytesError
		if errors.As(err, &tooBig) {
			writeError(w, rc, errInvalidRequest, "The request body is too large.", "", 0)
			return
		}
		writeError(w, rc, errInvalidRequest, "The request body could not be read.", "", 0)
		return
	}

	// Alias and route suspensions come before body validation (contract check order), so the alias
	// is read leniently first. A body without a readable alias fails validation next anyway. Only
	// entitled callers learn that an alias is suspended; others get 404 later (contract C10).
	rc.alias = openai.PeekModel(body)
	if route := rc.snap.RouteByAlias(rc.alias); route != nil && slices.Contains(rc.consumer.EntitledAliases, rc.alias) {
		if rc.snap.Suspended(bundle.KindAlias, rc.alias) {
			writeError(w, rc, errAssetSuspended, "This model is suspended by the platform operator.", "", 0)
			return
		}
		if rc.snap.Suspended(bundle.KindRoute, route.ID) {
			writeError(w, rc, errAssetSuspended, "This model's route is suspended by the platform operator.", "", 0)
			return
		}
	}

	if param, msg := validateHeaders(r); param != "" {
		writeError(w, rc, errInvalidRequest, msg, param, 0)
		return
	}
	req, reqErr := openai.DecodeChatRequest(body)
	if reqErr != nil {
		writeError(w, rc, errInvalidRequest, reqErr.Message, reqErr.Param, 0)
		return
	}

	route, err := router.Resolve(rc.snap, rc.consumer, req.Model)
	if err != nil {
		writeError(w, rc, errModelNotFound, "Model '"+req.Model+"' was not found.", "model", 0)
		return
	}
	rc.route = route
	maxTokens, err := router.CheckLimits(route, req)
	if err != nil {
		var limit *router.LimitError
		errors.As(err, &limit)
		writeError(w, rc, errInvalidRequest, limit.Message, limit.Param, 0)
		return
	}

	target := route.Targets[0] // Milestone 3 adds failover to the next target.
	rc.model = target.Model

	// Spend cap (ADR-0018, UC-4): reserve the worst case before any paid call. Input tokens are
	// estimated from the request size (at least one token per 3.5 bytes, an overestimate).
	worstCase := estimateInputTokens(body)*target.PriceInNano + int64(maxTokens)*target.PriceOutNano
	reservation, err := h.Spend.Reserve(rc.snap.Bundle.Spend, target.Provider, worstCase)
	if err != nil {
		retry := int(math.Ceil(spend.UntilMidnight(h.Now()).Seconds()))
		writeError(w, rc, errSpendCapExceeded,
			"Daily spend cap reached for this provider. Retry after the reset at midnight Asia/Dubai.", "", retry)
		return
	}

	client, err := h.Providers(target.Provider, rc.snap.Bundle.Providers[target.Provider])
	if err != nil {
		h.Spend.Release(reservation)
		h.Log.Error("provider not usable", "event", "provider.unavailable", "request_id", rc.id,
			"provider", target.Provider, "error", err)
		writeError(w, rc, errUpstream, "The model provider returned an error.", "", 0)
		return
	}

	ctx, cancel := context.WithTimeout(r.Context(), h.ProviderTimeout)
	defer cancel()
	started := h.Now()
	res, err := client.Complete(ctx, &provider.Request{Chat: req, Model: target.Model, MaxTokens: maxTokens})
	event := spend.Event{
		RequestID: rc.id, ConsumerID: rc.consumer.ID, Alias: route.Alias, RouteVersion: route.Version,
		Model: target.Model, LatencyMs: h.Now().Sub(started).Milliseconds(),
	}
	if err != nil {
		var invalid *provider.InvalidRequestError
		switch {
		case errors.As(err, &invalid):
			h.Spend.Release(reservation) // nothing was sent to the provider
		case errors.Is(err, provider.ErrTimeout):
			// The provider may have done (and billed) the work: charge the worst case (fail closed).
			event.Status, event.CostNano = http.StatusGatewayTimeout, reservation.Amount
			h.Spend.Settle(reservation, event)
		default:
			event.Status = http.StatusBadGateway // an error answer is not billed
			h.Spend.Settle(reservation, event)
		}
		h.writeProviderError(w, rc, err)
		return
	}
	event.Status, event.TokensIn, event.TokensOut = http.StatusOK, res.PromptTokens, res.CompletionTokens
	event.CostNano = int64(res.PromptTokens)*target.PriceInNano + int64(res.CompletionTokens)*target.PriceOutNano
	h.Spend.Settle(reservation, event)
	rc.costNano = event.CostNano

	usage := openai.Usage{
		PromptTokens:     res.PromptTokens,
		CompletionTokens: res.CompletionTokens,
		TotalTokens:      res.PromptTokens + res.CompletionTokens,
	}
	rc.usage = &usage
	w.Header().Set("X-ACT-Route", route.RouteLabel())
	writeJSON(w, http.StatusOK, openai.ChatCompletion{
		ID:      "chatcmpl-" + rc.id,
		Object:  "chat.completion",
		Created: h.Now().Unix(),
		Model:   req.Model, // the alias, never the physical model (C7)
		Choices: []openai.Choice{{
			Index:        0,
			Message:      openai.ResponseMessage{Role: "assistant", Content: res.Text, ToolCalls: res.ToolCalls},
			FinishReason: res.FinishReason,
		}},
		Usage: usage,
	})
}

func (h *Handler) writeProviderError(w http.ResponseWriter, rc *requestContext, err error) {
	var invalid *provider.InvalidRequestError
	var perr *provider.Error
	switch {
	case errors.As(err, &invalid):
		writeError(w, rc, errInvalidRequest, invalid.Message, invalid.Param, 0)
	case errors.Is(err, provider.ErrTimeout):
		h.Log.Warn("provider timed out", "event", "provider.timeout", "request_id", rc.id, "model", rc.model)
		writeError(w, rc, errUpstreamTimeout, "The model provider timed out.", "", 0)
	case errors.As(err, &perr):
		h.Log.Warn("provider error", "event", "provider.error", "request_id", rc.id, "model", rc.model,
			"provider_status", perr.Status, "provider_error_type", perr.Type, "provider_request_id", perr.ProviderID,
			"detail", perr.Detail)
		writeError(w, rc, errUpstream, "The model provider returned an error.", "", 0)
	default:
		h.Log.Error("provider call failed", "event", "provider.failed", "request_id", rc.id, "error", err)
		writeError(w, rc, errUpstream, "The model provider returned an error.", "", 0)
	}
}

// listModels returns the aliases this consumer may use right now. Unentitled and suspended aliases
// are not revealed.
func (h *Handler) listModels(w http.ResponseWriter, _ *http.Request, rc *requestContext) {
	list := openai.ModelList{Object: "list", Data: []openai.Model{}}
	for _, alias := range rc.consumer.EntitledAliases {
		route := rc.snap.RouteByAlias(alias)
		if route == nil || rc.snap.Suspended(bundle.KindAlias, alias) || rc.snap.Suspended(bundle.KindRoute, route.ID) {
			continue
		}
		list.Data = append(list.Data, openai.Model{
			ID: alias, Object: "model", Created: route.CreatedAt.Unix(), OwnedBy: "ai-control-tower",
		})
	}
	writeJSON(w, http.StatusOK, list)
}

var (
	traceparentPattern = regexp.MustCompile(`^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$`)
	agentIDPattern     = regexp.MustCompile(`^[A-Za-z0-9._:-]{1,128}$`)
	dataClasses        = []string{"public", "internal", "confidential", "restricted"}
)

// validateHeaders checks the optional headers the contract defines. It returns the header name and
// a message when one is invalid.
func validateHeaders(r *http.Request) (string, string) {
	if v := r.Header.Get("traceparent"); v != "" && !traceparentPattern.MatchString(v) {
		return "traceparent", "Header 'traceparent' must follow the W3C Trace Context format."
	}
	if v := r.Header.Get("X-Data-Classification"); v != "" && !slices.Contains(dataClasses, v) {
		return "X-Data-Classification", "Header 'X-Data-Classification' must be public, internal, confidential or restricted."
	}
	for _, name := range []string{"X-Agent-Run-Id", "X-Agent-Step-Id"} {
		if v := r.Header.Get(name); v != "" && !agentIDPattern.MatchString(v) {
			return name, "Header '" + name + "' must be 1 to 128 letters, digits or . _ : -"
		}
	}
	return "", ""
}

// accessLog writes one structured line per request. It never logs prompt or response content (C7).
func (h *Handler) accessLog(r *http.Request, rc *requestContext) {
	attrs := []any{
		"event", "request.completed", "request_id", rc.id, "method", r.Method, "path", r.URL.Path,
		"status", rc.status, "latency_ms", h.Now().Sub(rc.start).Milliseconds(),
	}
	if rc.code != "" {
		attrs = append(attrs, "error_code", rc.code)
	}
	if rc.snap != nil {
		attrs = append(attrs, "policy_version", rc.snap.Bundle.Version)
	}
	if rc.consumer != nil {
		attrs = append(attrs, "consumer", rc.consumer.ID)
	}
	if rc.alias != "" {
		attrs = append(attrs, "alias", rc.alias)
	}
	if rc.route != nil {
		attrs = append(attrs, "route", rc.route.RouteLabel(), "model", rc.model)
	}
	if rc.usage != nil {
		attrs = append(attrs, "prompt_tokens", rc.usage.PromptTokens, "completion_tokens", rc.usage.CompletionTokens,
			"cost_nano_usd", rc.costNano)
	}
	// Only well-formed header values are logged, so a caller cannot write arbitrary text into logs.
	if v := r.Header.Get("X-Data-Classification"); slices.Contains(dataClasses, v) {
		attrs = append(attrs, "data_classification", v)
	}
	for name, key := range map[string]string{"X-Agent-Run-Id": "agent_run_id", "X-Agent-Step-Id": "agent_step_id"} {
		if v := r.Header.Get(name); agentIDPattern.MatchString(v) {
			attrs = append(attrs, key, v)
		}
	}
	h.Log.Info("request completed", attrs...)
}
