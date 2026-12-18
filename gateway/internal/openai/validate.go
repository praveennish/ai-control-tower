package openai

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"strings"
)

// Limits from the contract.
const (
	maxMessages    = 256
	maxTokensLimit = 8192
	maxStops       = 4
	maxTools       = 64
	maxUserLen     = 256
	maxAliasLen    = 128
	maxToolDescLen = 1024
)

var (
	aliasPattern    = regexp.MustCompile(`^[a-z0-9][a-z0-9-]*$`)
	toolNamePattern = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
)

// RequestError is a contract violation. Param names the offending field, as in the error envelope.
type RequestError struct {
	Param   string
	Message string
}

func (e *RequestError) Error() string { return e.Message }

func invalid(param, format string, args ...any) *RequestError {
	return &RequestError{Param: param, Message: fmt.Sprintf(format, args...)}
}

// PeekModel returns the "model" field of a JSON body without validating anything else. The gateway
// uses it to check alias and route suspensions before full validation (contract check order).
func PeekModel(body []byte) string {
	var probe struct {
		Model any `json:"model"`
	}
	if json.Unmarshal(body, &probe) != nil {
		return ""
	}
	if s, ok := probe.Model.(string); ok {
		return s
	}
	return ""
}

// DecodeChatRequest decodes and validates a request body against the contract.
func DecodeChatRequest(body []byte) (*ChatRequest, *RequestError) {
	// GO: encoding/json happily decodes `null` into an empty struct, so check the shape first.
	if trimmed := bytes.TrimSpace(body); len(trimmed) > 0 && trimmed[0] != '{' {
		if json.Valid(trimmed) {
			return nil, invalid("", "The request body must be a JSON object.")
		}
		return nil, invalid("", "The request body is not valid JSON.")
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	dec.DisallowUnknownFields()
	var req ChatRequest
	if err := dec.Decode(&req); err != nil {
		return nil, decodeError(err)
	}
	if _, err := dec.Token(); !errors.Is(err, io.EOF) {
		return nil, invalid("", "The request body must contain a single JSON object.")
	}
	if err := req.validate(); err != nil {
		return nil, err
	}
	return &req, nil
}

// contractPath writes a decoder field path in the contract's style. Since Go 1.25 encoding/json
// reports array positions as path segments ("messages.0.tool_calls.1"); the contract, like the rest of
// this validator, writes them as indexes ("messages[0].tool_calls[1]").
func contractPath(field string) string {
	var b strings.Builder
	for i, part := range strings.Split(field, ".") {
		switch {
		case part != "" && strings.Trim(part, "0123456789") == "":
			b.WriteString("[" + part + "]")
		case i > 0:
			b.WriteString("." + part)
		default:
			b.WriteString(part)
		}
	}
	return b.String()
}

func decodeError(err error) *RequestError {
	var syntaxErr *json.SyntaxError
	var typeErr *json.UnmarshalTypeError
	switch {
	case errors.As(err, &syntaxErr), errors.Is(err, io.EOF), errors.Is(err, io.ErrUnexpectedEOF):
		return invalid("", "The request body is not valid JSON.")
	case errors.As(err, &typeErr):
		if typeErr.Field == "" {
			return invalid("", "The request body must be a JSON object.")
		}
		field := contractPath(typeErr.Field)
		return invalid(field, "Field '%s' must be of type %s.", field, jsonType(typeErr.Type.Kind().String()))
	}
	// GO: encoding/json reports unknown fields only as text: `json: unknown field "logprobs"`.
	if name, ok := strings.CutPrefix(err.Error(), "json: unknown field "); ok {
		name = strings.Trim(name, `"`)
		return invalid(name, "Unknown field '%s'. This API accepts only the fields listed in the consumer contract.", name)
	}
	return invalid("", "The request body could not be decoded: %v", err)
}

func jsonType(goKind string) string {
	switch goKind {
	case "string":
		return "string"
	case "int", "int64", "float64":
		return "number"
	case "bool":
		return "boolean"
	case "slice":
		return "array"
	default:
		return "object"
	}
}

func (r *ChatRequest) validate() *RequestError {
	switch {
	case r.Model == "":
		return invalid("model", "Field 'model' is required.")
	case len(r.Model) > maxAliasLen || !aliasPattern.MatchString(r.Model):
		return invalid("model", "Field 'model' must be a logical model alias such as 'bank-chat-standard'.")
	case len(r.Messages) == 0:
		return invalid("messages", "Field 'messages' must contain at least one message.")
	case len(r.Messages) > maxMessages:
		return invalid("messages", "Field 'messages' may contain at most %d messages.", maxMessages)
	}
	for i := range r.Messages {
		if err := r.Messages[i].validate(fmt.Sprintf("messages[%d]", i)); err != nil {
			return err
		}
	}
	if r.MaxTokens != nil && (*r.MaxTokens < 1 || *r.MaxTokens > maxTokensLimit) {
		return invalid("max_tokens", "Field 'max_tokens' must be between 1 and %d.", maxTokensLimit)
	}
	if r.Temperature != nil && (*r.Temperature < 0 || *r.Temperature > 1) {
		return invalid("temperature", "Field 'temperature' must be between 0 and 1.")
	}
	if r.TopP != nil && (*r.TopP <= 0 || *r.TopP > 1) {
		return invalid("top_p", "Field 'top_p' must be greater than 0 and at most 1.")
	}
	if r.N != nil && *r.N != 1 {
		return invalid("n", "Field 'n' accepts only 1.")
	}
	if r.Stream != nil && *r.Stream {
		return invalid("stream", "Streaming is not supported yet; send 'stream': false or omit it.")
	}
	if r.User != nil && len(*r.User) > maxUserLen {
		return invalid("user", "Field 'user' may be at most %d characters.", maxUserLen)
	}
	stops, err := decodeStop(r.Stop)
	if err != nil {
		return err
	}
	r.StopSequences = stops
	if err := r.validateTools(); err != nil {
		return err
	}
	return nil
}

func (m *Message) validate(at string) *RequestError {
	text, hasText, err := decodeContent(m.Content, at)
	if err != nil {
		return err
	}
	m.Text, m.HasText = text, hasText
	switch m.Role {
	case "system", "user":
		if m.ToolCalls != nil || m.ToolCallID != nil {
			return invalid(at, "A %s message may contain only 'role' and 'content'.", m.Role)
		}
		if !hasText || text == "" {
			return invalid(at+".content", "A %s message needs non-empty text content.", m.Role)
		}
	case "assistant":
		if m.ToolCallID != nil {
			return invalid(at+".tool_call_id", "An assistant message may not contain 'tool_call_id'.")
		}
		if m.ToolCalls != nil && len(m.ToolCalls) == 0 {
			return invalid(at+".tool_calls", "Field 'tool_calls' must contain at least one call when present.")
		}
		if m.Content == nil && len(m.ToolCalls) == 0 {
			return invalid(at, "An assistant message needs 'content', 'tool_calls', or both.")
		}
		for j, call := range m.ToolCalls {
			p := fmt.Sprintf("%s.tool_calls[%d]", at, j)
			switch {
			case call.ID == "":
				return invalid(p+".id", "Each tool call needs an 'id'.")
			case call.Type != "function":
				return invalid(p+".type", "Tool call 'type' must be 'function'.")
			case call.Function.Name == "":
				return invalid(p+".function.name", "Each tool call needs a function name.")
			case !json.Valid([]byte(call.Function.Arguments)):
				return invalid(p+".function.arguments", "Tool call arguments must be a JSON-encoded string.")
			}
		}
	case "tool":
		if m.ToolCalls != nil {
			return invalid(at+".tool_calls", "A tool message may not contain 'tool_calls'.")
		}
		if m.ToolCallID == nil || *m.ToolCallID == "" {
			return invalid(at+".tool_call_id", "A tool message needs 'tool_call_id'.")
		}
		if !hasText {
			return invalid(at+".content", "A tool message needs string 'content'.")
		}
	case "":
		return invalid(at+".role", "Each message needs a 'role'.")
	default:
		return invalid(at+".role", "Role '%s' is not supported; use system, user, assistant or tool.", m.Role)
	}
	return nil
}

// decodeContent accepts a JSON string or null. Arrays (multimodal content parts) are not supported
// in Milestone 1.
func decodeContent(raw json.RawMessage, at string) (text string, hasText bool, err *RequestError) {
	if raw == nil || string(raw) == "null" {
		return "", false, nil
	}
	if json.Unmarshal(raw, &text) != nil {
		return "", false, invalid(at+".content", "Message content must be a string; content parts are not supported.")
	}
	return text, true, nil
}

func decodeStop(raw json.RawMessage) ([]string, *RequestError) {
	if raw == nil {
		return nil, nil
	}
	var one string
	if json.Unmarshal(raw, &one) == nil {
		if one == "" {
			return nil, invalid("stop", "Stop sequences must not be empty.")
		}
		return []string{one}, nil
	}
	var many []string
	if json.Unmarshal(raw, &many) != nil || len(many) == 0 || len(many) > maxStops {
		return nil, invalid("stop", "Field 'stop' must be a string or an array of 1 to %d strings.", maxStops)
	}
	for _, s := range many {
		if s == "" {
			return nil, invalid("stop", "Stop sequences must not be empty.")
		}
	}
	return many, nil
}

func (r *ChatRequest) validateTools() *RequestError {
	if r.Tools != nil && len(r.Tools) == 0 {
		return invalid("tools", "Field 'tools' must contain at least one tool when present.")
	}
	if len(r.Tools) > maxTools {
		return invalid("tools", "Field 'tools' may contain at most %d tools.", maxTools)
	}
	names := map[string]bool{}
	for i, t := range r.Tools {
		p := fmt.Sprintf("tools[%d]", i)
		switch {
		case t.Type != "function":
			return invalid(p+".type", "Tool 'type' must be 'function'.")
		case !toolNamePattern.MatchString(t.Function.Name):
			return invalid(p+".function.name", "Tool names must be 1 to 64 letters, digits, '_' or '-'.")
		case names[t.Function.Name]:
			return invalid(p+".function.name", "Tool names must be unique.")
		case t.Function.Description != nil && len(*t.Function.Description) > maxToolDescLen:
			return invalid(p+".function.description", "Tool descriptions may be at most %d characters.", maxToolDescLen)
		}
		if t.Function.Parameters != nil {
			var obj map[string]any
			if json.Unmarshal(t.Function.Parameters, &obj) != nil {
				return invalid(p+".function.parameters", "Tool parameters must be a JSON Schema object.")
			}
		}
		names[t.Function.Name] = true
	}

	choice, err := decodeToolChoice(r.ToolChoice)
	if err != nil {
		return err
	}
	if choice != nil && len(r.Tools) == 0 {
		return invalid("tool_choice", "Field 'tool_choice' is only valid together with 'tools'.")
	}
	if choice != nil && choice.Name != "" && !names[choice.Name] {
		return invalid("tool_choice", "Field 'tool_choice' names '%s', which is not in 'tools'.", choice.Name)
	}
	if r.ParallelToolCalls != nil && len(r.Tools) == 0 {
		return invalid("parallel_tool_calls", "Field 'parallel_tool_calls' is only valid together with 'tools'.")
	}
	r.Choice = choice
	return nil
}

func decodeToolChoice(raw json.RawMessage) (*ToolChoice, *RequestError) {
	if raw == nil {
		return nil, nil
	}
	var mode string
	if json.Unmarshal(raw, &mode) == nil {
		if mode != "none" && mode != "auto" && mode != "required" {
			return nil, invalid("tool_choice", "Field 'tool_choice' must be 'none', 'auto', 'required' or a named function.")
		}
		return &ToolChoice{Mode: mode}, nil
	}
	var named struct {
		Type     string `json:"type"`
		Function struct {
			Name string `json:"name"`
		} `json:"function"`
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if dec.Decode(&named) != nil || named.Type != "function" || !toolNamePattern.MatchString(named.Function.Name) {
		return nil, invalid("tool_choice", "Field 'tool_choice' must be 'none', 'auto', 'required' or a named function.")
	}
	return &ToolChoice{Name: named.Function.Name}, nil
}
