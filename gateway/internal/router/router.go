// Package router resolves a logical alias to a versioned route and checks that the request fits the
// route: entitlement (404) and route limits (400, ADR-0027).
package router

import (
	"errors"
	"fmt"
	"slices"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
	"github.com/praveennish/ai-control-tower/gateway/internal/openai"
)

// ErrNotFound covers an unknown alias and an alias the consumer is not entitled to. The two are
// deliberately indistinguishable (contract C10).
var ErrNotFound = errors.New("model not found")

// LimitError is a request that is valid against the contract but exceeds what the route allows.
type LimitError struct {
	Param   string
	Message string
}

func (e *LimitError) Error() string { return e.Message }

// Resolve returns the route for alias if the consumer is entitled to it.
func Resolve(snap *bundle.Snapshot, c *bundle.Consumer, alias string) (*bundle.Route, error) {
	route := snap.RouteByAlias(alias)
	if route == nil || !slices.Contains(c.EntitledAliases, alias) {
		return nil, ErrNotFound
	}
	return route, nil
}

// CheckLimits applies the route's max_tokens and the capabilities of every target. A parameter is
// accepted only if every target supports it, so a failover (Milestone 3) can never change what the
// request means (ADR-0027). It returns the max_tokens to send.
func CheckLimits(route *bundle.Route, req *openai.ChatRequest) (int, error) {
	maxTokens := route.DefaultMaxTokens
	if req.MaxTokens != nil {
		if *req.MaxTokens > route.MaxTokens {
			return 0, &LimitError{Param: "max_tokens", Message: fmt.Sprintf(
				"Field 'max_tokens' is %d, above the maximum of %d for model '%s'.", *req.MaxTokens, route.MaxTokens, route.Alias)}
		}
		maxTokens = *req.MaxTokens
	}
	sampling, forced := true, true
	for _, t := range route.Targets {
		sampling = sampling && t.SupportsSampling
		forced = forced && t.SupportsForcedToolChoice
	}
	if !sampling {
		for _, p := range []struct {
			name string
			set  bool
		}{{"temperature", req.Temperature != nil}, {"top_p", req.TopP != nil}} {
			if p.set {
				return 0, &LimitError{Param: p.name, Message: fmt.Sprintf(
					"Model '%s' does not support '%s'. Remove it from the request.", route.Alias, p.name)}
			}
		}
	}
	if !forced && req.Choice.Forced() {
		return 0, &LimitError{Param: "tool_choice", Message: fmt.Sprintf(
			"Model '%s' cannot force a tool call. Use tool_choice 'auto' or 'none'.", route.Alias)}
	}
	return maxTokens, nil
}
