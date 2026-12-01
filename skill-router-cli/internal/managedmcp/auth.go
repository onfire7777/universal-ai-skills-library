package managedmcp

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/modelcontextprotocol/go-sdk/auth"
	"github.com/modelcontextprotocol/go-sdk/oauthex"
	"github.com/zalando/go-keyring"
	"golang.org/x/oauth2"
)

var ErrSignIn = errors.New("sign-in required")
var ErrConsent = errors.New("additional consent required")
var ErrPermission = errors.New("denied permission")
var ErrHost = errors.New("requires its approved host")

const keyringService = "Universal AI Skills Router MCP"

type savedGrant struct {
	Config oauth2.Config
	Token  *oauth2.Token
}
type storedSource struct {
	oauth2.TokenSource
	grant       savedGrant
	provider    string
	diagnostics io.Writer
	mu          sync.Mutex
}

func (s *storedSource) Token() (*oauth2.Token, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	t, err := s.TokenSource.Token()
	if err != nil {
		return nil, err
	}
	if s.grant.Token == nil || s.grant.Token.AccessToken != t.AccessToken || s.grant.Token.RefreshToken != t.RefreshToken {
		s.grant.Token = t
		data, err := json.Marshal(s.grant)
		if err != nil {
			return nil, err
		}
		if err = keyring.Set(keyringService, s.provider, string(data)); err != nil {
			fmt.Fprintln(s.diagnostics, "The operating-system credential store is unavailable. This sign-in is valid for this session.")
		}
	}
	return t, nil
}

type authorization struct {
	provider    Provider
	interactive bool
	diagnostics io.Writer
	once        sync.Once
	mu          sync.Mutex
	source      oauth2.TokenSource
}

func (a *authorization) TokenSource(ctx context.Context) (oauth2.TokenSource, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.once.Do(func() {
		data, err := keyring.Get(keyringService, a.provider.Endpoint)
		if err != nil {
			return
		}
		var grant savedGrant
		if json.Unmarshal([]byte(data), &grant) != nil || grant.Token == nil {
			return
		}
		// An expired access-only grant must result in a new server challenge.
		if !grant.Token.Valid() && grant.Token.RefreshToken == "" {
			return
		}
		a.source = &storedSource{TokenSource: grant.Config.TokenSource(ctx, grant.Token), grant: grant, provider: a.provider.Endpoint, diagnostics: a.diagnostics}
	})
	return a.source, nil
}
func (a *authorization) Authorize(ctx context.Context, req *http.Request, resp *http.Response) error {
	// A bare permission denial is not evidence that another login can fix access.
	if resp.StatusCode != http.StatusUnauthorized && !(resp.StatusCode == http.StatusForbidden && strings.Contains(resp.Header.Get("WWW-Authenticate"), "insufficient_scope")) {
		resp.Body.Close()
		return fmt.Errorf("%s %w for this operation", a.provider.Name, ErrPermission)
	}
	if a.provider.HostOnlyAuth {
		resp.Body.Close()
		return fmt.Errorf("%s %w for private operations; use the authorized Codex connection", a.provider.Name, ErrHost)
	}
	if !a.interactive {
		resp.Body.Close()
		if resp.StatusCode == http.StatusForbidden {
			return fmt.Errorf("%w by %s for this operation", ErrConsent, a.provider.Name)
		}
		return fmt.Errorf("%w by %s for this operation", ErrSignIn, a.provider.Name)
	}
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		resp.Body.Close()
		return err
	}
	defer ln.Close()
	callback := "http://" + ln.Addr().String() + "/oauth/callback"
	cfg := &auth.AuthorizationCodeHandlerConfig{
		RedirectURL: callback, RequestRefreshToken: true,
		DynamicClientRegistrationConfig: &auth.DynamicClientRegistrationConfig{Metadata: &oauthex.ClientRegistrationMetadata{ClientName: "Universal AI Skills Router", RedirectURIs: []string{callback}, TokenEndpointAuthMethod: "none", GrantTypes: []string{"authorization_code", "refresh_token"}, ResponseTypes: []string{"code"}}},
		AuthorizationCodeFetcher: func(ctx context.Context, args *auth.AuthorizationArgs) (*auth.AuthorizationResult, error) {
			return receiveCode(ctx, ln, args.URL, a.provider.Name, a.diagnostics)
		},
		NewTokenSource: func(c context.Context, config *oauth2.Config, token *oauth2.Token) (oauth2.TokenSource, error) {
			src := &storedSource{TokenSource: config.TokenSource(c, token), grant: savedGrant{Config: *config}, provider: a.provider.Endpoint, diagnostics: a.diagnostics}
			if _, err := src.Token(); err != nil {
				return nil, err
			}
			return src, nil
		},
	}
	if a.provider.ClientIDEnv != "" {
		if id := os.Getenv(a.provider.ClientIDEnv); id != "" {
			cfg.PreregisteredClient = &oauthex.ClientCredentials{ClientID: id}
			cfg.DynamicClientRegistrationConfig = nil
		}
	}
	handler, err := auth.NewAuthorizationCodeHandler(cfg)
	if err != nil {
		resp.Body.Close()
		return err
	}
	if err = handler.Authorize(ctx, req, resp); err != nil {
		return fmt.Errorf("%s authorization: %w", a.provider.Name, err)
	}
	ts, err := handler.TokenSource(ctx)
	if err != nil {
		return err
	}
	a.mu.Lock()
	a.source = ts
	a.mu.Unlock()
	return nil
}
func receiveCode(ctx context.Context, ln net.Listener, raw, provider string, out io.Writer) (*auth.AuthorizationResult, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || u.User != nil {
		return nil, errors.New("publisher authorization requires an HTTPS browser URL")
	}
	state := u.Query().Get("state")
	if state == "" {
		return nil, errors.New("authorization URL missing state")
	}
	type response struct {
		result *auth.AuthorizationResult
		err    error
	}
	ch := make(chan response, 1)
	srv := &http.Server{ReadHeaderTimeout: 5 * time.Second, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.URL.Path != "/oauth/callback" || r.Host != ln.Addr().String() {
			http.NotFound(w, r)
			return
		}
		q := r.URL.Query()
		if subtle.ConstantTimeCompare([]byte(q.Get("state")), []byte(state)) != 1 {
			http.Error(w, "Invalid sign-in request.", 400)
			return
		}
		res := response{result: &auth.AuthorizationResult{Code: q.Get("code"), State: state, Iss: q.Get("iss")}}
		if q.Get("error") != "" || res.result.Code == "" {
			res.err = errors.New("provider sign-in was declined or did not return an authorization code")
		}
		w.Header().Set("Cache-Control", "no-store")
		fmt.Fprintln(w, "You can return to the router.")
		select {
		case ch <- res:
		default:
		}
	})}
	defer srv.Close()
	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			select {
			case ch <- response{err: err}:
			default:
			}
		}
	}()
	var command *exec.Cmd
	switch runtime.GOOS {
	case "darwin":
		command = exec.CommandContext(ctx, "open", raw)
	case "windows":
		command = exec.CommandContext(ctx, "rundll32.exe", "url.dll,FileProtocolHandler", raw)
	default:
		command = exec.CommandContext(ctx, "xdg-open", raw)
	}
	fmt.Fprintf(out, "Sign in to %s in your browser.\n", provider)
	if err := command.Run(); err != nil {
		fmt.Fprintln(out, "Open the publisher sign-in page:", raw)
	}
	select {
	case r := <-ch:
		return r.result, r.err
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}
