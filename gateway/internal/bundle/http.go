package bundle

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"strings"
)

const maxBundleBytes = 16 << 20 // 16 MiB

// HTTPSource polls the Control Tower's bundle endpoint (GET /api/v1/gateway/bundle, ADR-0006).
type HTTPSource struct {
	BaseURL   string // Control Tower base URL, for example http://control-tower:8000
	Token     string // gateway service token (ADR-0008)
	GatewayID string // reported to the System API, for the staleness view
	Verifier  *Verifier
	Client    *http.Client
}

// Poll asks for the bundle. With If-None-Match it gets 304 and a signed heartbeat when nothing
// changed; otherwise a new signed bundle.
func (s *HTTPSource) Poll(ctx context.Context, currentVersion string) (Update, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet,
		strings.TrimRight(s.BaseURL, "/")+"/api/v1/gateway/bundle", nil)
	if err != nil {
		return Update{}, err
	}
	req.Header.Set("Authorization", "Bearer "+s.Token)
	req.Header.Set("X-Gateway-Id", s.GatewayID)
	if currentVersion != "" {
		req.Header.Set("If-None-Match", `"`+currentVersion+`"`)
	}
	resp, err := s.Client.Do(req)
	if err != nil {
		return Update{}, fmt.Errorf("fetch bundle: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	switch resp.StatusCode {
	case http.StatusOK:
		body, err := io.ReadAll(io.LimitReader(resp.Body, maxBundleBytes))
		if err != nil {
			return Update{}, fmt.Errorf("read bundle: %w", err)
		}
		b, err := s.Verifier.OpenBundle(body)
		if err != nil {
			return Update{}, err
		}
		return Update{Bundle: b}, nil
	case http.StatusNotModified:
		hb, err := s.Verifier.OpenHeartbeat(resp.Header.Get("X-ACT-Key-Id"),
			resp.Header.Get("X-ACT-Heartbeat"), resp.Header.Get("X-ACT-Heartbeat-Signature"))
		if err != nil {
			return Update{}, err
		}
		return Update{Heartbeat: hb}, nil
	default:
		return Update{}, fmt.Errorf("fetch bundle: Control Tower answered %d", resp.StatusCode)
	}
}
