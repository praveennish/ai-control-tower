// Package anthropic is the adapter for the Anthropic Messages API (POST /v1/messages). The mock
// provider speaks the same API, so dev, test and demo all run this code (ADR-0009).
package anthropic

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"

	"github.com/praveennish/ai-control-tower/gateway/internal/openai"
	"github.com/praveennish/ai-control-tower/gateway/internal/provider"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/propagation"
)

// APIVersion is the anthropic-version header the gateway sends. On this version, temperature,
// top_p and top_k are rejected by the API, which is why routes declare supports_sampling (ADR-0027).
const APIVersion = "2026-10-21"

const maxResponseBytes = 10 << 20 // 10 MiB

// Client calls one Anthropic-compatible endpoint.
type Client struct {
	BaseURL string
	APIKey  string
	HTTP    *http.Client
}

// Complete translates the request, calls the provider and translates the answer.
func (c *Client) Complete(ctx context.Context, req *provider.Request) (*provider.Result, error) {
	body, err := translateRequest(req)
	if err != nil {
		return nil, err
	}
	payload, err := json.Marshal(body)
	if err != nil {
		return nil, fmt.Errorf("encode anthropic request: %w", err)
	}
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost,
		strings.TrimRight(c.BaseURL, "/")+"/v1/messages", bytes.NewReader(payload))
	if err != nil {
		return nil, fmt.Errorf("build anthropic request: %w", err)
	}
	httpReq.Header.Set("content-type", "application/json")
	httpReq.Header.Set("x-api-key", c.APIKey)
	httpReq.Header.Set("anthropic-version", APIVersion)
	// W3C Trace Context to the provider, so its side of the call can join our trace (E1).
	otel.GetTextMapPropagator().Inject(ctx, propagation.HeaderCarrier(httpReq.Header))

	resp, err := c.HTTP.Do(httpReq)
	if err != nil {
		if isTimeout(ctx, err) {
			return nil, provider.ErrTimeout
		}
		return nil, &provider.Error{Detail: err.Error()}
	}
	defer func() { _ = resp.Body.Close() }()
	requestID := resp.Header.Get("request-id")

	raw, err := io.ReadAll(io.LimitReader(resp.Body, maxResponseBytes))
	if err != nil {
		if isTimeout(ctx, err) {
			return nil, provider.ErrTimeout
		}
		return nil, &provider.Error{Status: resp.StatusCode, Detail: "read body: " + err.Error(), ProviderID: requestID}
	}
	if resp.StatusCode != http.StatusOK {
		return nil, decodeError(resp.StatusCode, raw, requestID)
	}
	var msg messageResponse
	if err := json.Unmarshal(raw, &msg); err != nil {
		return nil, &provider.Error{Status: resp.StatusCode, Detail: "decode body: " + err.Error(), ProviderID: requestID}
	}
	return translateResponse(&msg, requestID)
}

func isTimeout(ctx context.Context, err error) bool {
	if errors.Is(ctx.Err(), context.DeadlineExceeded) || errors.Is(err, context.DeadlineExceeded) {
		return true
	}
	var netErr interface{ Timeout() bool }
	return errors.As(err, &netErr) && netErr.Timeout()
}

func decodeError(status int, raw []byte, requestID string) error {
	var env struct {
		Error struct {
			Type    string `json:"type"`
			Message string `json:"message"`
		} `json:"error"`
		RequestID string `json:"request_id"`
	}
	_ = json.Unmarshal(raw, &env)
	if requestID == "" {
		requestID = env.RequestID
	}
	if status == http.StatusGatewayTimeout || env.Error.Type == "timeout_error" {
		return provider.ErrTimeout
	}
	return &provider.Error{Status: status, Type: env.Error.Type, Detail: env.Error.Message, ProviderID: requestID}
}

// --- Anthropic wire types (only the fields the gateway uses) ---

type messageRequest struct {
	Model         string          `json:"model"`
	MaxTokens     int             `json:"max_tokens"`
	System        string          `json:"system,omitempty"`
	Messages      []wireMessage   `json:"messages"`
	StopSequences []string        `json:"stop_sequences,omitempty"`
	Temperature   *float64        `json:"temperature,omitempty"`
	TopP          *float64        `json:"top_p,omitempty"`
	Tools         []wireTool      `json:"tools,omitempty"`
	ToolChoice    *wireToolChoice `json:"tool_choice,omitempty"`
}

type wireMessage struct {
	Role    string      `json:"role"`
	Content []wireBlock `json:"content"`
}

type wireBlock struct {
	Type      string          `json:"type"`
	Text      string          `json:"text,omitempty"`
	ID        string          `json:"id,omitempty"`
	Name      string          `json:"name,omitempty"`
	Input     json.RawMessage `json:"input,omitempty"`
	ToolUseID string          `json:"tool_use_id,omitempty"`
	Content   *string         `json:"content,omitempty"`
}

type wireTool struct {
	Name        string          `json:"name"`
	Description string          `json:"description,omitempty"`
	InputSchema json.RawMessage `json:"input_schema"`
}

type wireToolChoice struct {
	Type                   string `json:"type"`
	Name                   string `json:"name,omitempty"`
	DisableParallelToolUse bool   `json:"disable_parallel_tool_use,omitempty"`
}

type messageResponse struct {
	Content []struct {
		Type  string          `json:"type"`
		Text  string          `json:"text"`
		ID    string          `json:"id"`
		Name  string          `json:"name"`
		Input json.RawMessage `json:"input"`
	} `json:"content"`
	StopReason string `json:"stop_reason"`
	Usage      struct {
		InputTokens              int `json:"input_tokens"`
		OutputTokens             int `json:"output_tokens"`
		CacheCreationInputTokens int `json:"cache_creation_input_tokens"`
		CacheReadInputTokens     int `json:"cache_read_input_tokens"`
	} `json:"usage"`
}

var emptyObjectSchema = json.RawMessage(`{"type":"object","properties":{}}`)

// translateRequest maps the OpenAI-style request onto the Messages API (UC-1 translation table).
func translateRequest(req *provider.Request) (*messageRequest, error) {
	chat := req.Chat
	out := &messageRequest{
		Model:         req.Model,
		MaxTokens:     req.MaxTokens,
		StopSequences: chat.StopSequences,
		Temperature:   chat.Temperature,
		TopP:          chat.TopP,
	}

	var system []string
	for i, m := range chat.Messages {
		switch m.Role {
		case "system":
			// The Messages API takes system text at the top level; system turns are joined in order.
			system = append(system, m.Text)
		case "user":
			out.Messages = append(out.Messages, wireMessage{Role: "user", Content: []wireBlock{{Type: "text", Text: m.Text}}})
		case "assistant":
			var blocks []wireBlock
			if m.HasText && m.Text != "" {
				blocks = append(blocks, wireBlock{Type: "text", Text: m.Text})
			}
			for j, call := range m.ToolCalls {
				input := json.RawMessage(call.Function.Arguments)
				var obj map[string]any
				if json.Unmarshal(input, &obj) != nil {
					return nil, &provider.InvalidRequestError{
						Param:   fmt.Sprintf("messages[%d].tool_calls[%d].function.arguments", i, j),
						Message: "Tool call arguments must encode a JSON object.",
					}
				}
				blocks = append(blocks, wireBlock{Type: "tool_use", ID: call.ID, Name: call.Function.Name, Input: input})
			}
			if len(blocks) == 0 {
				continue // an empty assistant turn carries nothing to send
			}
			out.Messages = append(out.Messages, wireMessage{Role: "assistant", Content: blocks})
		case "tool":
			text := m.Text
			block := wireBlock{Type: "tool_result", ToolUseID: *m.ToolCallID, Content: &text}
			// Consecutive tool results answer one assistant turn, so they share one user message.
			if n := len(out.Messages); n > 0 && out.Messages[n-1].Role == "user" && isToolResults(out.Messages[n-1]) {
				out.Messages[n-1].Content = append(out.Messages[n-1].Content, block)
			} else {
				out.Messages = append(out.Messages, wireMessage{Role: "user", Content: []wireBlock{block}})
			}
		}
	}
	out.System = strings.Join(system, "\n\n")
	if len(out.Messages) == 0 {
		return nil, &provider.InvalidRequestError{Param: "messages", Message: "At least one user, assistant or tool message is required."}
	}

	for _, t := range chat.Tools {
		schema := t.Function.Parameters
		if schema == nil {
			schema = emptyObjectSchema
		}
		desc := ""
		if t.Function.Description != nil {
			desc = *t.Function.Description
		}
		out.Tools = append(out.Tools, wireTool{Name: t.Function.Name, Description: desc, InputSchema: schema})
	}
	out.ToolChoice = translateToolChoice(chat)
	return out, nil
}

func isToolResults(m wireMessage) bool {
	for _, b := range m.Content {
		if b.Type != "tool_result" {
			return false
		}
	}
	return true
}

func translateToolChoice(chat *openai.ChatRequest) *wireToolChoice {
	if len(chat.Tools) == 0 {
		return nil
	}
	choice := &wireToolChoice{Type: "auto"}
	switch {
	case chat.Choice == nil:
	case chat.Choice.Name != "":
		choice = &wireToolChoice{Type: "tool", Name: chat.Choice.Name}
	case chat.Choice.Mode == "required":
		choice.Type = "any"
	case chat.Choice.Mode == "none":
		return &wireToolChoice{Type: "none"} // parallel_tool_calls is meaningless without tool calls
	}
	if chat.ParallelToolCalls != nil && !*chat.ParallelToolCalls {
		choice.DisableParallelToolUse = true
	}
	if chat.Choice == nil && !choice.DisableParallelToolUse {
		return nil // provider default is auto
	}
	return choice
}

// translateResponse maps a Messages response onto the neutral result. Thinking blocks are dropped:
// they are not part of the consumer contract.
func translateResponse(msg *messageResponse, requestID string) (*provider.Result, error) {
	res := &provider.Result{
		PromptTokens:     msg.Usage.InputTokens + msg.Usage.CacheCreationInputTokens + msg.Usage.CacheReadInputTokens,
		CompletionTokens: msg.Usage.OutputTokens,
		ProviderID:       requestID,
	}
	var text strings.Builder
	hasText := false
	for _, block := range msg.Content {
		switch block.Type {
		case "text":
			text.WriteString(block.Text)
			hasText = true
		case "tool_use":
			args := block.Input
			if len(args) == 0 {
				args = json.RawMessage(`{}`)
			}
			res.ToolCalls = append(res.ToolCalls, openai.ToolCall{
				ID:       block.ID,
				Type:     "function",
				Function: openai.FunctionCall{Name: block.Name, Arguments: string(args)},
			})
		}
	}
	if hasText {
		s := text.String()
		res.Text = &s
	}
	switch msg.StopReason {
	case "max_tokens":
		res.FinishReason = "length"
	case "tool_use":
		res.FinishReason = "tool_calls"
	case "refusal":
		res.FinishReason = "content_filter"
	case "end_turn", "stop_sequence", "pause_turn":
		res.FinishReason = "stop"
	default:
		return nil, &provider.Error{Status: http.StatusOK, Detail: fmt.Sprintf("unknown stop_reason %q", msg.StopReason), ProviderID: requestID}
	}
	if res.Text == nil && len(res.ToolCalls) == 0 {
		empty := ""
		res.Text = &empty
	}
	return res, nil
}
