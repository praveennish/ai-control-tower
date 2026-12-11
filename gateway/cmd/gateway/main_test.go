package main

import (
	"testing"

	"github.com/praveennish/ai-control-tower/gateway/internal/bundle"
)

func TestProviderFactoryResolvesTheSecretReference(t *testing.T) {
	factory := newProviderFactory(func(k string) string {
		if k == "MOCK_PROVIDER_API_KEY" {
			return "dev-mock-key"
		}
		return ""
	})
	if _, err := factory("mock", bundle.Provider{Type: "mock", BaseURL: "http://mock", SecretRef: "MOCK_PROVIDER_API_KEY"}); err != nil {
		t.Fatalf("got %v", err)
	}
	if _, err := factory("anthropic", bundle.Provider{Type: "anthropic", BaseURL: "https://x", SecretRef: "MISSING"}); err == nil {
		t.Fatal("a provider without its secret was accepted")
	}
}
