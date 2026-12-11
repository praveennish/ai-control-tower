// Package provider defines what the gateway needs from a model provider, independent of any vendor
// API. Adapters (for example provider/anthropic) translate to and from the vendor's format.
package provider

import (
	"context"
	"errors"
	"fmt"

	"github.com/praveennish/ai-control-tower/gateway/internal/openai"
)

// Request is a validated consumer request plus the route decisions the gateway made.
type Request struct {
	Chat      *openai.ChatRequest
	Model     string // physical provider model id
	MaxTokens int    // after applying the route default
}

// Result is the provider's answer in neutral form.
type Result struct {
	Text             *string // nil when the model only called tools
	ToolCalls        []openai.ToolCall
	FinishReason     string // OpenAI vocabulary: stop, length, tool_calls, content_filter
	PromptTokens     int
	CompletionTokens int
	ProviderID       string // provider's own request id, for support and traces
}

// Client calls one provider endpoint.
type Client interface {
	Complete(ctx context.Context, req *Request) (*Result, error)
}

// ErrTimeout means the provider did not answer within the gateway's deadline (504 upstream_timeout).
var ErrTimeout = errors.New("provider timed out")

// Error is a provider failure (502 upstream_error). Detail is for logs only and never sent to the
// caller, so provider internals and prompt fragments do not leak.
type Error struct {
	Status     int    // provider HTTP status, 0 if no response
	Type       string // provider error type, for example "overloaded_error"
	Detail     string
	ProviderID string
}

func (e *Error) Error() string {
	return fmt.Sprintf("provider error: status=%d type=%s: %s", e.Status, e.Type, e.Detail)
}

// InvalidRequestError means the request could not be translated for this provider (for example
// tool call arguments that are not a JSON object). It maps to 400 invalid_request.
type InvalidRequestError struct {
	Param   string
	Message string
}

func (e *InvalidRequestError) Error() string { return e.Message }
