package bundle

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"time"
)

// EnvelopeFormat names the signed envelope the Control Tower sends (act_control_tower/signing.py).
const EnvelopeFormat = "act.signed.v1"

// Heartbeat is the Control Tower's signed "version V is still current at time T" (UC-3).
type Heartbeat struct {
	Kind     string    `json:"kind"`
	Version  string    `json:"version"`
	IssuedAt time.Time `json:"issued_at"`
}

// SignatureError means a bundle or heartbeat could not be verified. It is logged as a security event.
type SignatureError struct{ Reason string }

func (e *SignatureError) Error() string { return "signature check failed: " + e.Reason }

// Verifier checks Ed25519 signatures against the Control Tower's public key.
type Verifier struct {
	key   ed25519.PublicKey
	keyID string
}

// NewVerifier takes the base64 public key (GATEWAY_BUNDLE_PUBLIC_KEY).
func NewVerifier(publicKeyB64 string) (*Verifier, error) {
	raw, err := base64.StdEncoding.DecodeString(publicKeyB64)
	if err != nil || len(raw) != ed25519.PublicKeySize {
		return nil, fmt.Errorf("bundle public key must be base64 of %d bytes", ed25519.PublicKeySize)
	}
	sum := sha256.Sum256(raw)
	return &Verifier{key: ed25519.PublicKey(raw), keyID: hex.EncodeToString(sum[:])[:16]}, nil
}

// KeyID is the first 16 hex characters of SHA-256(public key), as the Control Tower computes it.
func (v *Verifier) KeyID() string { return v.keyID }

// verify checks a base64 payload and signature and returns the signed bytes.
func (v *Verifier) verify(keyID, payloadB64, signatureB64 string) ([]byte, error) {
	if keyID != v.keyID {
		return nil, &SignatureError{Reason: fmt.Sprintf("key id %q is not the configured key %q", keyID, v.keyID)}
	}
	payload, err := base64.StdEncoding.DecodeString(payloadB64)
	if err != nil {
		return nil, &SignatureError{Reason: "payload is not base64"}
	}
	sig, err := base64.StdEncoding.DecodeString(signatureB64)
	if err != nil || len(sig) != ed25519.SignatureSize {
		return nil, &SignatureError{Reason: "signature is not a base64 Ed25519 signature"}
	}
	if !ed25519.Verify(v.key, payload, sig) {
		return nil, &SignatureError{Reason: "signature does not match the payload"}
	}
	return payload, nil
}

// OpenBundle verifies a signed envelope (a 200 response body) and decodes the bundle strictly.
func (v *Verifier) OpenBundle(envelope []byte) (*Bundle, error) {
	var env struct {
		Format    string `json:"format"`
		KeyID     string `json:"key_id"`
		Payload   string `json:"payload"`
		Signature string `json:"signature"`
	}
	if err := strictDecode(envelope, &env); err != nil {
		return nil, fmt.Errorf("decode envelope: %w", err)
	}
	if env.Format != EnvelopeFormat {
		return nil, fmt.Errorf("envelope format %q is not %q", env.Format, EnvelopeFormat)
	}
	payload, err := v.verify(env.KeyID, env.Payload, env.Signature)
	if err != nil {
		return nil, err
	}
	var b Bundle
	if err := strictDecode(payload, &b); err != nil {
		return nil, fmt.Errorf("decode bundle: %w", err)
	}
	if b.Kind != "bundle" {
		return nil, &SignatureError{Reason: fmt.Sprintf("signed payload is a %q, not a bundle", b.Kind)}
	}
	return &b, nil
}

// OpenHeartbeat verifies a heartbeat sent in the headers of a 304 response.
func (v *Verifier) OpenHeartbeat(keyID, payloadB64, signatureB64 string) (*Heartbeat, error) {
	payload, err := v.verify(keyID, payloadB64, signatureB64)
	if err != nil {
		return nil, err
	}
	var hb Heartbeat
	if err := strictDecode(payload, &hb); err != nil {
		return nil, fmt.Errorf("decode heartbeat: %w", err)
	}
	if hb.Kind != "heartbeat" {
		return nil, &SignatureError{Reason: fmt.Sprintf("signed payload is a %q, not a heartbeat", hb.Kind)}
	}
	return &hb, nil
}

// strictDecode rejects unknown fields, so a format change fails loudly instead of being ignored.
func strictDecode(data []byte, v any) error {
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	return dec.Decode(v)
}
