package bundle

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"time"
)

// FileSource reads the bundle from a local JSON file. It is a development stand-in until the
// Control Tower serves signed bundles (Milestone 1, step 4).
//
// The file has no signature and no meaningful issued_at, so FileSource stamps issued_at with the
// time of each successful read. The staleness clock therefore behaves as it will with the real
// source: if the file disappears or becomes invalid, the last good bundle ages and the gateway
// fails closed after the maximum staleness.
type FileSource struct {
	Path string
	Now  func() time.Time
}

// Fetch reads and decodes the file. Unknown fields are rejected so that typos fail loudly.
func (f FileSource) Fetch(_ context.Context) (*Bundle, error) {
	raw, err := os.ReadFile(f.Path)
	if err != nil {
		return nil, fmt.Errorf("read bundle file: %w", err)
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var b Bundle
	if err := dec.Decode(&b); err != nil {
		return nil, fmt.Errorf("decode bundle file %s: %w", f.Path, err)
	}
	b.IssuedAt = f.Now().UTC()
	return &b, nil
}
