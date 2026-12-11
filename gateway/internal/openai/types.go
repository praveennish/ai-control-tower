// Package openai holds the consumer contract types (api/openapi/consumer-v1.yaml): an
// OpenAI-compatible subset of chat completions, decoded strictly so that unknown fields are
// rejected (contract decision C1).
package openai

import "encoding/json"

// ChatRequest is POST /v1/chat/completions. Optional numbers are pointers so that "absent" and
// "zero" can be told apart.
//
// GO: json.RawMessage keeps a field's raw JSON so it can be checked later, for fields that may be a
// string or an object (stop, tool_choice) or a string or null (message content).
type ChatRequest struct {
	Model             string          `json:"model"`
	Messages          []Message       `json:"messages"`
	MaxTokens         *int            `json:"max_tokens,omitempty"`
	Temperature       *float64        `json:"temperature,omitempty"`
	TopP              *float64        `json:"top_p,omitempty"`
	Stop              json.RawMessage `json:"stop,omitempty"`
	N                 *int            `json:"n,omitempty"`
	Stream            *bool           `json:"stream,omitempty"`
	User              *string         `json:"user,omitempty"`
	Tools             []Tool          `json:"tools,omitempty"`
	ToolChoice        json.RawMessage `json:"tool_choice,omitempty"`
	ParallelToolCalls *bool           `json:"parallel_tool_calls,omitempty"`

	// Filled in by Validate from Stop and ToolChoice.
	StopSequences []string    `json:"-"`
	Choice        *ToolChoice `json:"-"`
}

// Message is one conversation turn. The contract defines one schema per role; Validate enforces
// which fields each role may carry.
type Message struct {
	Role       string          `json:"role"`
	Content    json.RawMessage `json:"content,omitempty"`
	ToolCalls  []ToolCall      `json:"tool_calls,omitempty"`
	ToolCallID *string         `json:"tool_call_id,omitempty"`

	// Text is the decoded content; HasText is false when content was absent or null.
	Text    string `json:"-"`
	HasText bool   `json:"-"`
}

// Tool is a function the model may ask the caller to run.
type Tool struct {
	Type     string       `json:"type"`
	Function FunctionSpec `json:"function"`
}

// FunctionSpec describes a tool's function.
type FunctionSpec struct {
	Name        string          `json:"name"`
	Description *string         `json:"description,omitempty"`
	Parameters  json.RawMessage `json:"parameters,omitempty"`
}

// ToolCall is a tool call made by the model, in requests (history) and responses.
type ToolCall struct {
	ID       string       `json:"id"`
	Type     string       `json:"type"`
	Function FunctionCall `json:"function"`
}

// FunctionCall carries the function name and its arguments as a JSON-encoded string.
type FunctionCall struct {
	Name      string `json:"name"`
	Arguments string `json:"arguments"`
}

// ToolChoice is the decoded tool_choice: Mode is none, auto or required, or Name is set for a
// named function.
type ToolChoice struct {
	Mode string
	Name string
}

// Forced reports whether the caller requires a tool call ("required" or a named function).
func (c *ToolChoice) Forced() bool { return c != nil && (c.Mode == "required" || c.Name != "") }

// ChatCompletion is the response body.
type ChatCompletion struct {
	ID      string   `json:"id"`
	Object  string   `json:"object"`
	Created int64    `json:"created"`
	Model   string   `json:"model"`
	Choices []Choice `json:"choices"`
	Usage   Usage    `json:"usage"`
}

// Choice is the single choice in a completion (n is always 1).
type Choice struct {
	Index        int             `json:"index"`
	Message      ResponseMessage `json:"message"`
	FinishReason string          `json:"finish_reason"`
}

// ResponseMessage is the assistant's reply. Content is null when the model only calls tools.
type ResponseMessage struct {
	Role      string     `json:"role"`
	Content   *string    `json:"content"`
	ToolCalls []ToolCall `json:"tool_calls,omitempty"`
}

// Usage reports token counts.
type Usage struct {
	PromptTokens     int `json:"prompt_tokens"`
	CompletionTokens int `json:"completion_tokens"`
	TotalTokens      int `json:"total_tokens"`
}

// ModelList is the response of GET /v1/models.
type ModelList struct {
	Object string  `json:"object"`
	Data   []Model `json:"data"`
}

// Model is one logical alias the caller may use.
type Model struct {
	ID      string `json:"id"`
	Object  string `json:"object"`
	Created int64  `json:"created"`
	OwnedBy string `json:"owned_by"`
}
