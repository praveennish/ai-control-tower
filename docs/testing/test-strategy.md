# Test strategy and scenario catalogue

| | |
|---|---|
| Status | Living document, updated with every build step |
| Owner rule | A milestone is **not done** until every test level below that applies to it passes (working agreement item 10) |
| Requirements | N1, N2, N3, N5, N6, N15; D4 (backlog) |

## 1. Test levels

| Level | What it proves | Where | When it runs | Status |
|---|---|---|---|---|
| **Unit** | One function or type behaves, including boundaries and bad input | `*_test.go`, `services/*/tests/` | Every push (CI) | Built |
| **Component** | A whole service in-process: handlers, check order, database, with fakes only at the edges | `gateway/internal/httpapi`, Control Tower tests on real PostgreSQL | Every push (CI) | Built |
| **Contract** | Two sides agree on a format | OpenAPI lint; Python-signed bundle verified in Go (`testdata/contract.json`); Anthropic and OpenAI SDK fidelity tests | Every push (CI) | Built |
| **Fuzz** | Random input never crashes the parsers | `FuzzDecodeChatRequest`, `FuzzOpenBundle` | Short run on every push; long runs before a milestone | Built |
| **Concurrency** | No data races; no double-processing under parallel requests | `go test -race`; concurrent bundle swaps; concurrent Control Tower changes | Every push (CI) | Built |
| **Integration (end-to-end)** | The real services work together: Control Tower + PostgreSQL + gateway + mock, driven by an OpenAI SDK | `tests/integration/` *(proposed, see section 4)* | Every push (CI) | **Planned**: run by hand so far (009 §2) |
| **Performance and stress** | NFR targets: N1 gateway overhead p95 < 10 ms; N3 Control Tower API p95 < 300 ms; N2 200 RPS (M3) | `tests/perf/` *(proposed)* | Short smoke on push; full run at the milestone gate | **Planned** |
| **Resilience** | Fail-closed behaviour under outages (N5, P1 for every control, N6) | Part of integration: stop the Control Tower, the database, the provider | Every push, plus the milestone gate | **Planned**: run by hand so far |

**Coverage gate (N15):** at least 80% of statements, enforced in CI. Today: Python **99%**, Go **93%**.

## 2. What "edge and negative cases" means here

Every component is tested for:

1. **Boundaries:** the largest and smallest allowed values pass, and one step beyond fails (256/257 messages, 8192/8193 tokens, 64/65 tools, 128/129-character names).
2. **Malformed input:** empty, `null`, arrays, wrong types, truncated JSON, unknown fields, content parts, invalid UTF-8 (fuzz).
3. **Order conflicts:** when two checks fail at once, the right one wins (a global stop beats a malformed body; an unentitled caller can't learn that an alias is suspended).
4. **Auth abuse:** missing, empty, wrong-scheme, case-changed and other consumers' keys; the gateway token on admin endpoints; forged, foreign, replayed and swapped signatures.
5. **Dependency failure:** provider 401/429/500/529/504, timeouts, oversized and non-JSON bodies, a database outage, Control Tower outages.
6. **Concurrency:** parallel requests during policy swaps; racing writes (one active suspension per asset, enforced by a unique index).
7. **Rollback:** a failed change leaves no partial state and doesn't raise the bundle version.
8. **Data handling:** prompts, replies, keys and invalid header values never reach logs or bundles.

## 3. Scenario catalogue

✅ = automated test in the repo. 🟡 = verified by hand (009 §2), to be automated by the integration suite.

### UC-1 Governed chat completion (gateway)

| Scenario | Kind | Test |
|---|---|---|
| Text reply with headers, usage and request ID | positive | ✅ `httpapi TestSuccessfulCompletion` |
| Route default `max_tokens` applied | positive | ✅ `TestRouteDefaultMaxTokens` |
| Each check-order failure returns its code, and the provider is never called | negative | ✅ `TestCheckOrder` (16 cases) |
| Contract boundaries accepted / one step past rejected | edge | ✅ `openai TestBoundaryValuesAreAccepted`, `TestMoreInvalidRequests` |
| 35 malformed-request shapes | negative | ✅ `TestInvalidRequestsAreRejected` |
| Random bytes never crash the decoder | fuzz | ✅ `FuzzDecodeChatRequest` |
| Wrong method or path | negative | ✅ `TestRoutingEdges` |
| Bad auth header shapes | negative | ✅ `TestAuthenticationEdges` |
| Invalid optional headers rejected and kept out of logs | negative | ✅ `TestHeaderValidation` |
| Sampling / forced tool choice unsupported on route (ADR-0027) | negative | ✅ `TestCheckOrder`, `TestEveryTargetMustSupportAParameter` |
| Provider timeout, 529, untranslatable input; details never leak | negative | ✅ `TestProviderFailures`, adapter `TestCompleteMapsErrors`, `TestProviderFailureEdges` |
| Tool loop translation (calls, results, parallel results) | positive | ✅ adapter `TestTranslateRequest`, `TestRequestTranslationEdges` |
| Oversized provider response | edge | ✅ `TestOversizedProviderResponseIsCutAndRejected` |
| Body over the size limit | edge | ✅ `TestBodyTooLarge` |
| Parallel requests during policy swaps (race detector) | concurrency | ✅ `TestConcurrentRequestsDuringBundleSwaps` |
| Real OpenAI SDK through the real stack | integration | 🟡 008 §2, 009 §2 |

### UC-2 Onboarding, catalog and keys (Control Tower)

| Scenario | Kind | Test |
|---|---|---|
| Seeded catalog, approvals, audit | positive | ✅ `test_catalog.py` |
| Approval order enforced (provider → model → route) | negative | ✅ `test_approval_order_is_enforced` |
| Validation: unknown fields, missing owner, bad IDs, lengths | negative | ✅ `test_provider_validation`, `test_route_validation`, `test_length_and_unknown_field_limits` |
| Key shown once, hash stored, unique, revocable | positive / security | ✅ `test_key_is_shown_once…`, `test_each_issued_key_is_unique`, `test_revoke_key` |
| Keys for unknown or other consumers | negative | ✅ `test_keys_for_unknown_or_other_consumers` |
| Failed route update leaves nothing behind | rollback | ✅ `test_failed_route_update_changes_nothing` |
| 20 concurrent changes → version +20 exactly | concurrency | ✅ `test_concurrent_changes_each_raise_the_version_once` |
| Admin vs gateway token; acting user required and validated | security | ✅ `test_admin_token_is_required`, `test_invalid_acting_users_are_refused` |
| Models and migrations never drift | integrity | ✅ `test_migrations_match_the_models` |
| Database down → not ready, no partial bundle | resilience | ✅ `test_readyz_reports_a_database_outage`, `test_bundle_endpoint_fails_cleanly…` |
| Revoked key refused at the gateway within one poll | integration | 🟡 009 §2 |

### UC-3 Signed bundle and fail-closed (D-001, N5)

| Scenario | Kind | Test |
|---|---|---|
| Only approved, complete assets and active keys in the bundle | positive / negative | ✅ `test_only_approved_and_complete_assets_are_included`, `test_retiring_the_provider…` |
| 304 + signed heartbeat; changes give 200 | positive | ✅ `test_unchanged_catalog_gets_304…`, `test_unmatched_if_none_match…` |
| Python-signed bundle verifies in Go | contract | ✅ `TestControlTowerBundleVerifiesAndDecodes`, `test_contract_fixture…` |
| Tampered, foreign-key, wrong-key-ID, swapped-kind, unknown-field payloads | security | ✅ `TestTamperedOrForeignBundlesAreRejected`, `TestSignedPayloadsTheGatewayCannotFullyReadAreRefused` |
| Replayed bundle or heartbeat | security | ✅ `TestReplaysAndMismatchesAreRejected` |
| Age from receipt despite clock skew | edge | ✅ `TestAgeIsMeasuredFromReceipt…` |
| Fresh at the limit, stale one second later | boundary | ✅ `TestStoreFreshnessFollowsD001` |
| Control Tower down / bad answers / HTML / redirect loop | resilience | ✅ `TestRefreshAppliesUpdates…`, `TestHTTPSourceEdges` |
| Random envelopes never crash the verifier | fuzz | ✅ `FuzzOpenBundle` |
| **Real Control Tower stopped → 503 after the limit → recovery** (N5) | integration | 🟡 009 §2 |
| Gateway with the wrong public key never serves | integration | 🟡 009 §2 |

### UC-6 Kill switch

| Scenario | Kind | Test |
|---|---|---|
| Suspend each kind; bad kinds, ids and reasons | positive / negative | ✅ `test_suspend` (9 cases) |
| Suspend, duplicate 409, resume, suspend again, audit | lifecycle | ✅ `test_suspend_resume_lifecycle_is_audited` |
| 8 racing suspensions → exactly one wins | concurrency | ✅ `test_duplicate_create_under_concurrency_yields_one_winner` |
| Enforcement order and hiding from unentitled callers | security | ✅ `TestCheckOrder` |
| Other consumers unaffected | isolation | ✅ `TestSuspendingAnotherConsumerDoesNotAffectThisOne` |
| Takes effect at the gateway within one poll | integration | 🟡 009 §2 |

### Mock provider

73 tests plus schema edge cases: reply shapes, validation, faults, rate limits, settings, and Anthropic SDK fidelity (`services/mock-provider/tests/`).

## 4. Proposed: integration and performance suites (decision needed)

**Integration (`tests/integration/`, pytest):** start the real stack, then automate every 🟡 row above:
kill switch timing, key revocation, Control Tower outage and recovery (N5), database outage, wrong
signing key, the OpenAI SDK tool loop, and provider failures through the gateway.

**Performance (`tests/perf/`):**
- **N1 gateway overhead:** the gateway reports its own time and the provider's in a `Server-Timing`
  header, so overhead is measured exactly rather than estimated. Gate: p95 < 10 ms.
- **N3 Control Tower API:** p95 < 300 ms on catalog reads and changes.
- **N2 throughput (M3):** 200 RPS against the mock on the demo instance.
- **Stress:** ramp until errors appear, to find the breaking point and show the gateway degrades
  safely (it refuses or times out; it never serves ungoverned traffic).
