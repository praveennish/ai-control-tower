package openai

import (
	"fmt"
	"strings"
	"testing"
)

// Boundaries: the largest and smallest values the contract allows must be accepted.
func TestBoundaryValuesAreAccepted(t *testing.T) {
	msgs := make([]string, maxMessages)
	for i := range msgs {
		msgs[i] = `{"role":"user","content":"q"}`
	}
	tools := make([]string, maxTools)
	for i := range tools {
		tools[i] = fmt.Sprintf(`{"type":"function","function":{"name":"f%d"}}`, i)
	}
	cases := map[string]string{
		"256 messages":      `{"model":"m","messages":[` + strings.Join(msgs, ",") + `]}`,
		"64 tools":          `{"model":"m","messages":[{"role":"user","content":"q"}],"tools":[` + strings.Join(tools, ",") + `]}`,
		"max_tokens 1":      `{"model":"m","messages":[{"role":"user","content":"q"}],"max_tokens":1}`,
		"max_tokens 8192":   `{"model":"m","messages":[{"role":"user","content":"q"}],"max_tokens":8192}`,
		"temperature 0":     `{"model":"m","messages":[{"role":"user","content":"q"}],"temperature":0}`,
		"temperature 1":     `{"model":"m","messages":[{"role":"user","content":"q"}],"temperature":1}`,
		"top_p 1":           `{"model":"m","messages":[{"role":"user","content":"q"}],"top_p":1}`,
		"user 256 chars":    `{"model":"m","messages":[{"role":"user","content":"q"}],"user":"` + strings.Repeat("u", 256) + `"}`,
		"alias 128 chars":   `{"model":"` + strings.Repeat("a", 128) + `","messages":[{"role":"user","content":"q"}]}`,
		"4 stop sequences":  `{"model":"m","messages":[{"role":"user","content":"q"}],"stop":["a","b","c","d"]}`,
		"n 1, stream false": `{"model":"m","messages":[{"role":"user","content":"q"}],"n":1,"stream":false}`,
		"1024-char tool description": `{"model":"m","messages":[{"role":"user","content":"q"}],"tools":[{"type":"function","function":{"name":"f","description":"` +
			strings.Repeat("d", 1024) + `"}}]}`,
		"unicode content":            `{"model":"m","messages":[{"role":"user","content":"مرحبا 👋 \u0000"}]}`,
		"assistant content only":     `{"model":"m","messages":[{"role":"assistant","content":"earlier answer"}]}`,
		"assistant null content":     `{"model":"m","messages":[{"role":"assistant","content":null}]}`,
		"parallel_tool_calls false":  `{"model":"m","messages":[{"role":"user","content":"q"}],"tools":[{"type":"function","function":{"name":"f"}}],"parallel_tool_calls":false}`,
		"tool_choice none":           `{"model":"m","messages":[{"role":"user","content":"q"}],"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":"none"}`,
		"empty tool parameters":      `{"model":"m","messages":[{"role":"user","content":"q"}],"tools":[{"type":"function","function":{"name":"f","parameters":{}}}]}`,
		"empty-object tool argument": `{"model":"m","messages":[{"role":"assistant","tool_calls":[{"id":"c","type":"function","function":{"name":"f","arguments":"{}"}}]}]}`,
	}
	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeChatRequest([]byte(body)); err != nil {
				t.Fatalf("rejected: %s (param %s)", err.Message, err.Param)
			}
		})
	}
}

// Just past each boundary, and malformed shapes that the main table does not cover.
func TestMoreInvalidRequests(t *testing.T) {
	user := `"messages":[{"role":"user","content":"q"}]`
	msgs := make([]string, maxMessages+1)
	for i := range msgs {
		msgs[i] = `{"role":"user","content":"q"}`
	}
	tools := make([]string, maxTools+1)
	for i := range tools {
		tools[i] = fmt.Sprintf(`{"type":"function","function":{"name":"f%d"}}`, i)
	}
	cases := []struct{ name, body, param string }{
		{"257 messages", `{"model":"m","messages":[` + strings.Join(msgs, ",") + `]}`, "messages"},
		{"65 tools", `{"model":"m",` + user + `,"tools":[` + strings.Join(tools, ",") + `]}`, "tools"},
		{"alias 129 chars", `{"model":"` + strings.Repeat("a", 129) + `",` + user + `}`, "model"},
		{"alias starts with dash", `{"model":"-chat",` + user + `}`, "model"},
		{"1025-char tool description", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"f","description":"` + strings.Repeat("d", 1025) + `"}}]}`, "tools[0].function.description"},
		{"65-char tool name", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"` + strings.Repeat("n", 65) + `"}}]}`, "tools[0].function.name"},
		{"messages not an array", `{"model":"m","messages":"hello"}`, "messages"},
		{"message not an object", `{"model":"m","messages":["hello"]}`, "messages[0]"},
		{"later message not an object", `{"model":"m","messages":[{"role":"user","content":"a"},7]}`, "messages[1]"},
		{"tool call not an object", `{"model":"m","messages":[{"role":"assistant","tool_calls":["x"]}]}`, "messages[0].tool_calls[0]"},
		{"model is a number", `{"model":7,` + user + `}`, "model"},
		{"null model", `{"model":null,` + user + `}`, "model"},
		{"stop is a number", `{"model":"m",` + user + `,"stop":5}`, "stop"},
		{"stop array with empty string", `{"model":"m",` + user + `,"stop":["a",""]}`, "stop"},
		{"empty stop array", `{"model":"m",` + user + `,"stop":[]}`, "stop"},
		{"empty tools array", `{"model":"m",` + user + `,"tools":[]}`, "tools"},
		{"tool choice named with extra field", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":{"type":"function","function":{"name":"f"},"x":1}}`, "tool_choice"},
		{"tool choice wrong type", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":{"type":"tool","function":{"name":"f"}}}`, "tool_choice"},
		{"tool choice is a number", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":1}`, "tool_choice"},
		{"assistant with tool_call_id", `{"model":"m","messages":[{"role":"assistant","content":"a","tool_call_id":"c"}]}`, "messages[0].tool_call_id"},
		{"assistant empty tool_calls", `{"model":"m","messages":[{"role":"assistant","content":"a","tool_calls":[]}]}`, "messages[0].tool_calls"},
		{"assistant content parts", `{"model":"m","messages":[{"role":"assistant","content":[{"type":"text","text":"a"}]}]}`, "messages[0].content"},
		{"tool call without id", `{"model":"m","messages":[{"role":"assistant","tool_calls":[{"type":"function","function":{"name":"f","arguments":"{}"}}]}]}`, "messages[0].tool_calls[0].id"},
		{"tool call wrong type", `{"model":"m","messages":[{"role":"assistant","tool_calls":[{"id":"c","type":"code","function":{"name":"f","arguments":"{}"}}]}]}`, "messages[0].tool_calls[0].type"},
		{"tool call without name", `{"model":"m","messages":[{"role":"assistant","tool_calls":[{"id":"c","type":"function","function":{"arguments":"{}"}}]}]}`, "messages[0].tool_calls[0].function.name"},
		{"tool call without arguments", `{"model":"m","messages":[{"role":"assistant","tool_calls":[{"id":"c","type":"function","function":{"name":"f"}}]}]}`, "messages[0].tool_calls[0].function.arguments"},
		{"tool message with tool_calls", `{"model":"m","messages":[{"role":"tool","tool_call_id":"c","content":"r","tool_calls":[{"id":"c","type":"function","function":{"name":"f","arguments":"{}"}}]}]}`, "messages[0].tool_calls"},
		{"tool message null content", `{"model":"m","messages":[{"role":"tool","tool_call_id":"c","content":null}]}`, "messages[0].content"},
		{"tool message empty id", `{"model":"m","messages":[{"role":"tool","tool_call_id":"","content":"r"}]}`, "messages[0].tool_call_id"},
		{"system with tool_calls", `{"model":"m","messages":[{"role":"system","content":"s","tool_calls":[{"id":"c","type":"function","function":{"name":"f","arguments":"{}"}}]}]}`, "messages[0]"},
		{"second message invalid", `{"model":"m","messages":[{"role":"user","content":"q"},{"role":"user","content":""}]}`, "messages[1].content"},
		{"empty body", ``, ""},
		{"whitespace body", "   \n", ""},
		{"JSON null body", `null`, ""},
		{"trailing garbage", `{"model":"m",` + user + `} x`, ""},
		{"negative max_tokens", `{"model":"m",` + user + `,"max_tokens":-1}`, "max_tokens"},
		{"fractional max_tokens", `{"model":"m",` + user + `,"max_tokens":1.5}`, "max_tokens"},
		{"huge max_tokens", `{"model":"m",` + user + `,"max_tokens":99999999999999999999}`, "max_tokens"},
		{"negative temperature", `{"model":"m",` + user + `,"temperature":-0.1}`, "temperature"},
		{"top_p above 1", `{"model":"m",` + user + `,"top_p":1.01}`, "top_p"},
		{"n zero", `{"model":"m",` + user + `,"n":0}`, "n"},
		{"stream as string", `{"model":"m",` + user + `,"stream":"false"}`, "stream"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := DecodeChatRequest([]byte(tc.body))
			if err == nil {
				t.Fatal("accepted, want a 400")
			}
			if err.Param != tc.param {
				t.Fatalf("param: got %q, want %q (message %q)", err.Param, tc.param, err.Message)
			}
			if err.Error() != err.Message || err.Message == "" {
				t.Fatalf("error text: %q", err.Message)
			}
		})
	}
}

// FuzzDecodeChatRequest feeds random bytes to the decoder. Whatever arrives, it must return either a
// request or a 400 error; it must never panic. Run longer with: go test -fuzz=FuzzDecodeChatRequest
func FuzzDecodeChatRequest(f *testing.F) {
	seeds := []string{
		`{"model":"m","messages":[{"role":"user","content":"q"}]}`,
		`{"model":"m","messages":[{"role":"assistant","tool_calls":[{"id":"c","type":"function","function":{"name":"f","arguments":"{}"}}]},{"role":"tool","tool_call_id":"c","content":"r"}],"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":{"type":"function","function":{"name":"f"}}}`,
		`{"model":"m","messages":[],"stop":["a"],"temperature":2}`,
		`[]`, `null`, `{`, ``,
	}
	for _, s := range seeds {
		f.Add([]byte(s))
	}
	f.Fuzz(func(t *testing.T, body []byte) {
		req, err := DecodeChatRequest(body)
		if (req == nil) == (err == nil) {
			t.Fatalf("exactly one of request and error must be set: %v %v", req, err)
		}
		_ = PeekModel(body)
	})
}

func TestContractPath(t *testing.T) {
	for in, want := range map[string]string{
		"":                                      "",
		"model":                                 "model",
		"messages.0":                            "messages[0]",
		"messages.12.tool_calls":                "messages[12].tool_calls",
		"messages.0.tool_calls.3.function.name": "messages[0].tool_calls[3].function.name",
	} {
		if got := contractPath(in); got != want {
			t.Errorf("contractPath(%q) = %q, want %q", in, got, want)
		}
	}
}
