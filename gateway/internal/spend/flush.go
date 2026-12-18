package spend

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"strings"
	"time"
)

const batchSize = 500

// Flusher delivers usage events to the Control Tower in order (UC-4 steps 7 and 8). A failed batch
// is kept and sent again; the Control Tower ignores events it already has, so resending is safe.
type Flusher struct {
	BaseURL string // Control Tower base URL
	Token   string // gateway service token
	Ledger  *Ledger
	Client  *http.Client
	Log     *slog.Logger
}

// Run flushes every interval until ctx is cancelled, then makes a last attempt.
func (f *Flusher) Run(ctx context.Context, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			final, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			if err := f.Flush(final); err != nil {
				f.Log.Warn("usage events not delivered at shutdown", "event", "usage.flush_failed",
					"error", err, "backlog", f.Ledger.Backlog())
			}
			return
		case <-ticker.C:
			if err := f.Flush(ctx); err != nil {
				f.Log.Warn("usage flush failed", "event", "usage.flush_failed", "error", err,
					"backlog", f.Ledger.Backlog())
			}
		}
	}
}

// Flush sends every unsent event, oldest first, in batches.
func (f *Flusher) Flush(ctx context.Context) error {
	for {
		events := f.Ledger.Unsent(batchSize)
		if len(events) == 0 {
			return nil
		}
		if err := f.send(ctx, events); err != nil {
			return err
		}
		f.Ledger.MarkSent(len(events))
	}
}

func (f *Flusher) send(ctx context.Context, events []Event) error {
	body, err := json.Marshal(map[string]any{"gateway_instance": f.Ledger.Instance(), "events": events})
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost,
		strings.TrimRight(f.BaseURL, "/")+"/api/v1/gateway/usage-events", bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+f.Token)
	req.Header.Set("Content-Type", "application/json")
	resp, err := f.Client.Do(req)
	if err != nil {
		return fmt.Errorf("send usage events: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 1<<16))
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("send usage events: Control Tower answered %d", resp.StatusCode)
	}
	return nil
}
