// Package auth authenticates consumers. The gateway never stores API keys: it hashes the presented
// key with SHA-256 and looks the hash up in the policy bundle (UC-2).
package auth

import (
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"strings"
)

// HashKey returns the lowercase hex SHA-256 of an API key, as stored in the bundle.
func HashKey(key string) string {
	sum := sha256.Sum256([]byte(key))
	return hex.EncodeToString(sum[:])
}

// BearerKey extracts the key from "Authorization: Bearer <key>". It returns "" when absent.
func BearerKey(r *http.Request) string {
	scheme, key, ok := strings.Cut(r.Header.Get("Authorization"), " ")
	if !ok || !strings.EqualFold(scheme, "Bearer") {
		return ""
	}
	return strings.TrimSpace(key)
}
