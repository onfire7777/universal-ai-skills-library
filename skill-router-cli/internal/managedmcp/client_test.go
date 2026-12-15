package managedmcp

import (
	"context"
	"encoding/json"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/zalando/go-keyring"
	"golang.org/x/oauth2"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestAnonymousDiscoveryAndCall(t *testing.T) {
	server := mcp.NewServer(&mcp.Implementation{Name: "publisher", Version: "1"}, nil)
	type Params struct {
		Query string `json:"query"`
	}
	mcp.AddTool(server, &mcp.Tool{Name: "lookup"}, func(ctx context.Context, req *mcp.CallToolRequest, in Params) (*mcp.CallToolResult, any, error) {
		return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: in.Query}}}, nil, nil
	})
	endpoint := httptest.NewServer(mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, nil))
	defer endpoint.Close()
	p := Provider{Name: "fixture", Endpoint: endpoint.URL, Public: true}
	tools, e := run(t.Context(), p, "", nil, false, io.Discard)
	if e != nil || !strings.Contains(string(tools), "lookup") {
		t.Fatalf("tools %s %v", tools, e)
	}
	data, e := run(t.Context(), p, "lookup", map[string]any{"query": "local test"}, false, io.Discard)
	if e != nil || !strings.Contains(string(data), "local test") {
		t.Fatalf("result %s %v", data, e)
	}
}

func TestServerChallengeAndPermissionDenial(t *testing.T) {
	a := authorization{provider: Provider{Name: "fixture"}, interactive: false, diagnostics: io.Discard}
	for _, tc := range []struct {
		code            int
		challenge, want string
	}{{401, "Bearer", "sign-in required"}, {403, "Bearer", "denied permission"}, {403, "Bearer error=\"insufficient_scope\"", "additional consent required"}} {
		r := &http.Response{StatusCode: tc.code, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(""))}
		r.Header.Set("WWW-Authenticate", tc.challenge)
		if err := a.Authorize(t.Context(), nil, r); err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Fatal(tc, err)
		}
	}
}
func TestSavedCredentialsAreScopedToEndpoint(t *testing.T) {
	keyring.MockInit()
	p := Provider{Name: "example", Endpoint: "https://publisher.example/mcp"}
	token := &oauth2.Token{AccessToken: "fixture-token"}
	src := &storedSource{TokenSource: oauth2.StaticTokenSource(token), provider: p.Endpoint, diagnostics: io.Discard}
	if _, e := src.Token(); e != nil {
		t.Fatal(e)
	}
	a := authorization{provider: p, diagnostics: io.Discard}
	ts, e := a.TokenSource(t.Context())
	if e != nil || ts == nil {
		t.Fatal(e)
	}
	restored, e := ts.Token()
	if e != nil || restored.AccessToken != token.AccessToken {
		t.Fatal("grant not reusable", e)
	}
	other := authorization{provider: Provider{Name: "example", Endpoint: "https://other.example/mcp"}}
	ts, e = other.TokenSource(t.Context())
	if e != nil || ts != nil {
		t.Fatal("unexpected cross-endpoint grant", e)
	}
	data, _ := json.Marshal(providers)
	if strings.Contains(string(data), "fixture-token") {
		t.Fatal("provider registry contains private grant")
	}
}

func TestInstanceURL(t *testing.T) {
	t.Setenv("N8N_API_URL", "")
	t.Setenv("SKILL_ROUTER_N8N_URL", "https://account.example")
	p, e := Lookup("n8n")
	if e != nil || p.Endpoint != "https://account.example/mcp-server/http" {
		t.Fatal(p, e)
	}
	t.Setenv("SKILL_ROUTER_N8N_URL", "https://user:secret@account.example")
	if _, e = Lookup("n8n"); e == nil {
		t.Fatal("accepted credentials in target")
	}
}

func TestExcalidrawPublicToolBoundary(t *testing.T) {
	p, err := Lookup("excalidraw")
	if err != nil || !p.Public || p.Endpoint != "https://mcp.excalidraw.com" {
		t.Fatalf("unexpected publisher: %+v %v", p, err)
	}
	server := mcp.NewServer(&mcp.Implementation{Name: p.Name, Version: "fixture"}, nil)
	type params struct {
		Elements string `json:"elements,omitempty"`
	}
	for _, name := range []string{"read_me", "create_view", "export_to_excalidraw", "read_checkpoint", "save_checkpoint", "unknown"} {
		mcp.AddTool(server, &mcp.Tool{Name: name}, func(ctx context.Context, req *mcp.CallToolRequest, in params) (*mcp.CallToolResult, any, error) {
			return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: name + in.Elements}}}, nil, nil
		})
	}
	endpoint := httptest.NewServer(mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, nil))
	defer endpoint.Close()
	p.Endpoint = endpoint.URL
	data, err := run(t.Context(), p, "", nil, false, io.Discard)
	var tools []mcp.Tool
	if err != nil || json.Unmarshal(data, &tools) != nil || len(tools) != 2 {
		t.Fatalf("tools %s %v", data, err)
	}
	seen := map[string]bool{}
	for _, tool := range tools {
		seen[tool.Name] = true
	}
	if !seen["read_me"] || !seen["create_view"] {
		t.Fatal(seen)
	}
	for _, name := range []string{"export_to_excalidraw", "read_checkpoint", "save_checkpoint", "unknown"} {
		if _, err := run(t.Context(), p, name, nil, false, io.Discard); err == nil || !strings.Contains(err.Error(), "does not expose") {
			t.Fatalf("expected app-only or unknown tool %q to be blocked, got %v", name, err)
		}
	}
	data, err = run(t.Context(), p, "create_view", map[string]any{"elements": "[]"}, false, io.Discard)
	if err != nil || !strings.Contains(string(data), "create_view[]") {
		t.Fatalf("fixture response %s %v", data, err)
	}
}
