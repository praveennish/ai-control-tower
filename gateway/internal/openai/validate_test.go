package openai

import (
	"strings"
	"testing"
)

func TestValidRequestsDecode(t *testing.T) {
	cases := map[string]string{
		"minimal": `{"model":"bank-chat-standard","messages":[{"role":"user","content":"hi"}]}`,
		"full": `{"model":"bank-chat-standard","max_tokens":100,"temperature":0.2,"top_p":0.9,"stop":["END"],
			"n":1,"stream":false,"user":"u-1","parallel_tool_calls":false,"tool_choice":"required",
			"tools":[{"type":"function","function":{"name":"get_status","description":"d","parameters":{"type":"object"}}}],
			"messages":[{"role":"system","content":"s"},{"role":"user","content":"q"},
			{"role":"assistant","content":null,"tool_calls":[{"id":"call_1","type":"function","function":{"name":"get_status","arguments":"{}"}}]},
			{"role":"tool","tool_call_id":"call_1","content":"done"},{"role":"assistant","content":"answer"}]}`,
		"named tool choice": `{"model":"m","messages":[{"role":"user","content":"q"}],
			"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":{"type":"function","function":{"name":"f"}}}`,
		"stop string":       `{"model":"m","messages":[{"role":"user","content":"q"}],"stop":"END"}`,
		"empty tool result": `{"model":"m","messages":[{"role":"tool","tool_call_id":"c","content":""}]}`,
	}
	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeChatRequest([]byte(body)); err != nil {
				t.Fatalf("rejected: %s (param %s)", err.Message, err.Param)
			}
		})
	}
}

func TestDecodedFields(t *testing.T) {
	req, err := DecodeChatRequest([]byte(`{"model":"m","stop":"X","messages":[{"role":"user","content":"q"}],
		"tools":[{"type":"function","function":{"name":"f"}}],"tool_choice":{"type":"function","function":{"name":"f"}}}`))
	if err != nil {
		t.Fatal(err)
	}
	if len(req.StopSequences) != 1 || req.StopSequences[0] != "X" {
		t.Fatalf("stop: got %v", req.StopSequences)
	}
	if !req.Choice.Forced() || req.Choice.Name != "f" {
		t.Fatalf("tool choice: got %+v", req.Choice)
	}
	if !req.Messages[0].HasText || req.Messages[0].Text != "q" {
		t.Fatalf("content: got %+v", req.Messages[0])
	}
}

func TestInvalidRequestsAreRejected(t *testing.T) {
	user := `"messages":[{"role":"user","content":"q"}]`
	tool := `"tools":[{"type":"function","function":{"name":"f"}}]`
	cases := []struct {
		name, body, param, msg string
	}{
		{"not json", `{"model":`, "", "not valid JSON"},
		{"array body", `[1]`, "", "JSON object"},
		{"two objects", `{"model":"m",` + user + `}{}`, "", "single JSON object"},
		{"unknown field", `{"model":"m",` + user + `,"logprobs":true}`, "logprobs", "Unknown field"},
		{"unknown nested field", `{"model":"m","messages":[{"role":"user","content":"q","name":"x"}]}`, "name", "Unknown field"},
		{"wrong type", `{"model":"m",` + user + `,"max_tokens":"ten"}`, "max_tokens", "number"},
		{"missing model", `{` + user + `}`, "model", "required"},
		{"bad alias", `{"model":"Claude Opus",` + user + `}`, "model", "alias"},
		{"no messages", `{"model":"m","messages":[]}`, "messages", "at least one"},
		{"bad role", `{"model":"m","messages":[{"role":"developer","content":"q"}]}`, "messages[0].role", "not supported"},
		{"no role", `{"model":"m","messages":[{"content":"q"}]}`, "messages[0].role", "needs a 'role'"},
		{"empty user", `{"model":"m","messages":[{"role":"user","content":""}]}`, "messages[0].content", "non-empty"},
		{"content parts", `{"model":"m","messages":[{"role":"user","content":[{"type":"text","text":"q"}]}]}`, "messages[0].content", "content parts"},
		{"user with tool_call_id", `{"model":"m","messages":[{"role":"user","content":"q","tool_call_id":"c"}]}`, "messages[0]", "only 'role' and 'content'"},
		{"empty assistant", `{"model":"m","messages":[{"role":"assistant"}]}`, "messages[0]", "both"},
		{"bad tool args", `{"model":"m","messages":[{"role":"assistant","tool_calls":[{"id":"c","type":"function","function":{"name":"f","arguments":"{oops"}}]}]}`, "messages[0].tool_calls[0].function.arguments", "JSON"},
		{"tool without id", `{"model":"m","messages":[{"role":"tool","content":"r"}]}`, "messages[0].tool_call_id", "tool_call_id"},
		{"max_tokens zero", `{"model":"m",` + user + `,"max_tokens":0}`, "max_tokens", "between 1 and 8192"},
		{"max_tokens huge", `{"model":"m",` + user + `,"max_tokens":9000}`, "max_tokens", "between 1 and 8192"},
		{"temperature", `{"model":"m",` + user + `,"temperature":1.7}`, "temperature", "between 0 and 1"},
		{"top_p zero", `{"model":"m",` + user + `,"top_p":0}`, "top_p", "greater than 0"},
		{"n", `{"model":"m",` + user + `,"n":2}`, "n", "only 1"},
		{"stream", `{"model":"m",` + user + `,"stream":true}`, "stream", "Streaming"},
		{"long user", `{"model":"m",` + user + `,"user":"` + strings.Repeat("u", 257) + `"}`, "user", "at most 256"},
		{"too many stops", `{"model":"m",` + user + `,"stop":["a","b","c","d","e"]}`, "stop", "1 to 4"},
		{"empty stop", `{"model":"m",` + user + `,"stop":""}`, "stop", "not be empty"},
		{"tool type", `{"model":"m",` + user + `,"tools":[{"type":"retrieval","function":{"name":"f"}}]}`, "tools[0].type", "function"},
		{"tool name", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"bad name"}}]}`, "tools[0].function.name", "letters"},
		{"duplicate tools", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"f"}},{"type":"function","function":{"name":"f"}}]}`, "tools[1].function.name", "unique"},
		{"tool params", `{"model":"m",` + user + `,"tools":[{"type":"function","function":{"name":"f","parameters":[1]}}]}`, "tools[0].function.parameters", "JSON Schema"},
		{"choice without tools", `{"model":"m",` + user + `,"tool_choice":"auto"}`, "tool_choice", "together with 'tools'"},
		{"bad choice", `{"model":"m",` + user + `,` + tool + `,"tool_choice":"any"}`, "tool_choice", "named function"},
		{"unknown named tool", `{"model":"m",` + user + `,` + tool + `,"tool_choice":{"type":"function","function":{"name":"g"}}}`, "tool_choice", "not in 'tools'"},
		{"parallel without tools", `{"model":"m",` + user + `,"parallel_tool_calls":true}`, "parallel_tool_calls", "together with 'tools'"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := DecodeChatRequest([]byte(tc.body))
			if err == nil {
				t.Fatal("accepted, want a 400")
			}
			if err.Param != tc.param || !strings.Contains(err.Message, tc.msg) {
				t.Fatalf("got param %q message %q, want param %q message containing %q", err.Param, err.Message, tc.param, tc.msg)
			}
		})
	}
}

func TestPeekModel(t *testing.T) {
	cases := map[string]string{
		`{"model":"bank-chat-standard","extra":1}`: "bank-chat-standard",
		`{"model":7}`: "",
		`not json`:    "",
	}
	for body, want := range cases {
		if got := PeekModel([]byte(body)); got != want {
			t.Errorf("PeekModel(%s) = %q, want %q", body, got, want)
		}
	}
}
