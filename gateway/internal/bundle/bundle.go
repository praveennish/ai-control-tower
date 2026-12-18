// Package bundle holds the policy bundle: everything the gateway needs to govern a request without
// calling the Control Tower (ADR-0006). It owns the staleness clock behind D-001: a bundle older than
// the maximum staleness is treated as no bundle at all, and traffic is refused.
//
// Bundles arrive signed (Ed25519) from the Control Tower (signed.go, http.go). Only verified bundles
// reach the Store.
package bundle

import (
	"errors"
	"fmt"
	"regexp"
	"slices"
	"time"
)

// Profiles a bundle may declare (L1).
var validProfiles = []string{"dev", "test", "demo"}

// Suspension kinds in Milestone 1 (UC-6). "agent" arrives in Milestone 2 with B13.
const (
	KindConsumer = "consumer"
	KindAlias    = "alias"
	KindRoute    = "route"
	KindGlobal   = "global"
)

var aliasPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9-]*$`)
var keyHashPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

// Bundle is the policy the gateway enforces. The Control Tower includes only approved assets and
// active consumer keys, so anything absent from the bundle is refused.
//
// GO: the `json:"..."` tags name the JSON fields, like pydantic field aliases.
type Bundle struct {
	Kind          string              `json:"kind"`
	SchemaVersion int                 `json:"schema_version"`
	Version       string              `json:"version"`
	IssuedAt      time.Time           `json:"issued_at"`
	Profile       string              `json:"profile"`
	Providers     map[string]Provider `json:"providers"`
	Routes        []Route             `json:"routes"`
	Consumers     []Consumer          `json:"consumers"`
	Suspensions   []Suspension        `json:"suspensions"`
	Spend         Spend               `json:"spend"`
}

// Spend is the Control Tower's authoritative spend for one Asia/Dubai day (UC-4).
type Spend struct {
	Day string `json:"day"` // YYYY-MM-DD, Asia/Dubai
	// Providers lists every capped provider. A priced model whose provider is missing here is
	// treated as having a cap of zero (fail closed).
	Providers map[string]ProviderSpend `json:"providers"`
	// Acks maps a gateway instance to the last usage-event sequence number counted in SpentNano.
	Acks map[string]int64 `json:"acks"`
}

// ProviderSpend is one provider's cap and today's counted spend, in nano-USD (10^-9 USD).
type ProviderSpend struct {
	CapNano   int64 `json:"cap_nano_usd"`
	SpentNano int64 `json:"spent_nano_usd"`
}

// Provider is an approved model provider endpoint.
type Provider struct {
	// Type selects the adapter. "mock" and "anthropic" both use the Anthropic adapter (ADR-0009).
	Type    string `json:"type"`
	BaseURL string `json:"base_url"`
	// SecretRef names where the provider API key lives: an environment variable in Milestone 1,
	// an SSM parameter from step 7. The key itself is never in the bundle.
	SecretRef string `json:"secret_ref"`
	Region    string `json:"region"`
	Resident  bool   `json:"resident"`
}

// Route maps a logical alias to provider models. Targets are tried in order from Milestone 3
// (failover); in Milestone 1 the first target serves every request.
type Route struct {
	ID               string    `json:"id"`
	Alias            string    `json:"alias"`
	Version          int       `json:"version"`
	CreatedAt        time.Time `json:"created_at"`
	MaxTokens        int       `json:"max_tokens"`
	DefaultMaxTokens int       `json:"default_max_tokens"`
	Targets          []Target  `json:"targets"`
}

// Target is one provider model behind a route, with what it can honour (ADR-0027).
type Target struct {
	Provider                 string `json:"provider"`
	Model                    string `json:"model"`
	SupportsSampling         bool   `json:"supports_sampling"`
	SupportsForcedToolChoice bool   `json:"supports_forced_tool_choice"`
	// Prices in nano-USD per token (USD per million tokens x 1000), rounded up by the Control Tower.
	PriceInNano  int64 `json:"price_in_nano_usd_per_token"`
	PriceOutNano int64 `json:"price_out_nano_usd_per_token"`
}

// Priced reports whether calls to this target cost money and so fall under the spend cap.
func (t *Target) Priced() bool { return t.PriceInNano > 0 || t.PriceOutNano > 0 }

// Consumer is an onboarded application (UC-2). Only SHA-256 hashes of its keys are stored.
type Consumer struct {
	ID              string   `json:"id"`
	Name            string   `json:"name"`
	Team            string   `json:"team"`
	KeyHashes       []string `json:"key_hashes"`
	EntitledAliases []string `json:"entitled_aliases"`
}

// Suspension is an active kill-switch entry (A5, UC-6).
type Suspension struct {
	Kind  string    `json:"asset_kind"`
	ID    string    `json:"asset_id"`
	Since time.Time `json:"since"`
}

// RouteLabel is the value of the X-ACT-Route header, for example "bank-chat-standard@v3".
func (r *Route) RouteLabel() string { return fmt.Sprintf("%s@v%d", r.Alias, r.Version) }

// Validate checks that the bundle is internally consistent. A bundle that fails is never installed;
// the gateway keeps the previous one, whose age keeps growing (D-001).
func (b *Bundle) Validate() error {
	var errs []error
	add := func(format string, args ...any) { errs = append(errs, fmt.Errorf(format, args...)) }

	if b.Kind != "bundle" {
		add("kind %q is not \"bundle\"", b.Kind)
	}
	if b.SchemaVersion != 1 {
		add("schema_version %d is not supported (want 1)", b.SchemaVersion)
	}
	if b.Version == "" {
		add("version is required")
	}
	if b.IssuedAt.IsZero() {
		add("issued_at is required")
	}
	if !slices.Contains(validProfiles, b.Profile) {
		add("profile %q is not one of %v", b.Profile, validProfiles)
	}
	for id, p := range b.Providers {
		if p.Type != "mock" && p.Type != "anthropic" {
			add("provider %q: type %q is not supported", id, p.Type)
		}
		if p.BaseURL == "" || p.SecretRef == "" {
			add("provider %q: base_url and secret_ref are required", id)
		}
	}

	aliases := map[string]bool{}
	routeIDs := map[string]bool{}
	for i, r := range b.Routes {
		if !aliasPattern.MatchString(r.Alias) {
			add("routes[%d]: alias %q is not a valid alias", i, r.Alias)
		}
		if aliases[r.Alias] {
			add("routes[%d]: alias %q appears twice", i, r.Alias)
		}
		aliases[r.Alias] = true
		if r.ID == "" || routeIDs[r.ID] {
			add("routes[%d]: id %q is missing or not unique", i, r.ID)
		}
		routeIDs[r.ID] = true
		if r.Version < 1 {
			add("routes[%d]: version must be >= 1", i)
		}
		if r.MaxTokens < 1 || r.DefaultMaxTokens < 1 || r.DefaultMaxTokens > r.MaxTokens {
			add("routes[%d]: need 1 <= default_max_tokens <= max_tokens", i)
		}
		if len(r.Targets) == 0 {
			add("routes[%d]: at least one target is required", i)
		}
		for j, t := range r.Targets {
			if _, ok := b.Providers[t.Provider]; !ok {
				add("routes[%d].targets[%d]: unknown provider %q", i, j, t.Provider)
			}
			if t.Model == "" {
				add("routes[%d].targets[%d]: model is required", i, j)
			}
			if t.PriceInNano < 0 || t.PriceOutNano < 0 {
				add("routes[%d].targets[%d]: prices must be >= 0", i, j)
			}
		}
	}

	consumerIDs := map[string]bool{}
	hashes := map[string]bool{}
	for i, c := range b.Consumers {
		if c.ID == "" || consumerIDs[c.ID] {
			add("consumers[%d]: id %q is missing or not unique", i, c.ID)
		}
		consumerIDs[c.ID] = true
		for _, h := range c.KeyHashes {
			if !keyHashPattern.MatchString(h) {
				add("consumers[%d]: key hash is not 64 lowercase hex characters", i)
			}
			if hashes[h] {
				add("consumers[%d]: a key hash is used by more than one consumer", i)
			}
			hashes[h] = true
		}
	}

	if _, err := time.Parse(time.DateOnly, b.Spend.Day); err != nil {
		add("spend.day %q is not a YYYY-MM-DD date", b.Spend.Day)
	}
	for id, ps := range b.Spend.Providers {
		if ps.CapNano < 0 || ps.SpentNano < 0 {
			add("spend.providers[%q]: cap and spent must be >= 0", id)
		}
	}
	for i, s := range b.Suspensions {
		switch s.Kind {
		case KindGlobal:
			if s.ID != "" {
				add("suspensions[%d]: global suspensions have no asset_id", i)
			}
		case KindConsumer, KindAlias, KindRoute:
			if s.ID == "" {
				add("suspensions[%d]: asset_id is required for %s", i, s.Kind)
			}
		default:
			add("suspensions[%d]: asset_kind %q is not supported in Milestone 1", i, s.Kind)
		}
	}
	return errors.Join(errs...)
}
