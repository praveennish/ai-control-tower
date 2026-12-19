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
| **Integration (end-to-end)** | The real services work together: Control Tower + PostgreSQL + gateway + mock, driven by an OpenAI SDK | `tests/integration/` on the Docker Compose stack (ADR-0028); `make integration` | Every push (CI job `integration`) | Built (39 tests, including a Chromium browser test of the UI) |
| **Performance** | NFR targets: N1 gateway overhead p95 < 10 ms; N3 Control Tower API p95 < 300 ms and UI pages p95 < 2 s; N2 200 RPS and stress (M3) | `tests/perf/m1.js`, k6 (ADR-0028); `make perf` | Separate `perf` workflow: by hand, at the milestone gate, and when the suite changes | Built (step 6d): N1 0.23 ms, N3 API 64 ms, UI 78 ms (p95, CI runner) |
| **Resilience** | Fail-closed behaviour under outages (N5, P1 for every control, N6) | `tests/integration/test_3_resilience.py`: stops the Control Tower, the database and the provider | Every push (CI) | Built |
| **Supply chain** (I3) | No fixable HIGH or CRITICAL vulnerability in dependencies or images; no committed secret; no HIGH Dockerfile misconfiguration; an SBOM per image | Trivy via `tools/ci/scan.sh` (CI jobs `supply-chain` and `images`); `make scan` | Every push (CI) | Built (step 6c) |
| **Deployment policy** (I3) | The rules Trivy can't read in Compose: explicit image versions, non-root containers, secrets from variables, metrics port never published | `tests/policy/` | Every push (CI) | Built (step 6c, 9 tests) |

**Coverage gate (N15):** at least 80% of statements, enforced in CI. Today: Python **98.8%**, Go **91.3%**.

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

✅ = automated test in the repo. Integration tests (`it/…`) live in `tests/integration/` and run against the real stack.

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
| Real OpenAI SDK through the real stack: text, tool loop, forced tool choice, headers, refusals, provider 529/500/timeout | integration | ✅ `it/test_1_requests.py` (13 cases) |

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
| New key works and revoked key is refused within one poll; entitlement removal → 404 | integration | ✅ `it/test_key_issue_and_revocation`, `test_entitlement_removal` |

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
| **Real Control Tower stopped → still served within the limit → 503 + Retry-After after it, not before → recovery** (N5) | resilience | ✅ `it/test_control_tower_outage_fails_closed_then_recovers` |
| Database stopped → Control Tower not ready, gateway keeps its last good bundle | resilience | ✅ `it/test_database_outage_keeps_the_gateway_governed` |
| Provider stopped → 502/504, never a hang; recovery | resilience | ✅ `it/test_provider_outage_is_an_upstream_error_not_a_hang` |
| Gateway with the wrong public key never serves | security | ✅ `it/test_gateway_with_the_wrong_signing_key_never_serves` |

### UC-4 Spend cap

| Scenario | Kind | Test |
|---|---|---|
| Cap exactly reached passes; one nano-USD over refuses; zero cap refuses | boundary | ✅ `spend TestCapBoundaries` |
| Priced model, no cap → refused (gateway) and not approvable (Control Tower) | fail closed | ✅ `TestPricedCallWithoutACapIsRefused`, `TestPricedRouteWithoutACapFailsClosed`, `test_priced_model_needs_a_capped_provider` |
| 200 concurrent reservations / 40 concurrent paid requests never exceed the cap | concurrency | ✅ `TestConcurrentRequestsNeverExceedTheCap`, `TestConcurrentPaidRequestsStayUnderTheCap` |
| 429 with `Retry-After` to Dubai midnight; provider not called; checked after route limits | negative | ✅ `TestSpendCapRefusesWithRetryAfterUntilDubaiMidnight`, `TestRouteLimitsAreCheckedBeforeSpend` |
| Success charged actual usage; timeout charged worst case; error 0; unsent request released | edge | ✅ `TestCostIsSettledFromActualUsage`, `TestOutcomesAreChargedSafely`, `TestProviderFactoryFailureReleasesTheReservation` |
| No double counting with acks; other gateways' acks ignored; undelivered events always count | correctness | ✅ `TestAcknowledgedEventsAreNotCountedTwice`, `TestOtherGatewaysAcksDoNotPruneOurEvents`, `TestUnsentEventsAreNeverPruned` |
| Dubai midnight resets; a call across midnight is charged to its start day | edge | ✅ `TestDubaiDayAndReset`, `TestNewDayStartsFromZero`, `TestCallAcrossMidnightIsChargedToItsStartDay`, `test_dubai_day_boundaries` |
| Usage delivered in order, retried, flushed at shutdown; ingestion idempotent | reliability | ✅ `TestFlusherDeliversInOrderAndRetries`, `TestFlusherRunFlushesOnShutdown`, `test_usage_events_are_stored_once` |
| Bad usage events refused (negative cost, prompt field, bad day, batch sizes) | negative | ✅ `test_invalid_usage_is_refused`, `test_batch_size_limits` |
| Bundle spend section: caps, today only, acks; uncapped providers absent | contract | ✅ `test_bundle_carries_caps_today_spend_and_acks`, contract fixture |
| Real stack: cap reached → 429; counted ≤ cap; free aliases unaffected; raising the cap takes effect; every call metered | integration | ✅ `it/test_2_spend.py` |

### UC-5 Telemetry

| Scenario | Kind | Test |
|---|---|---|
| Span tree server → chat → provider call with GenAI attributes, tokens and cost | positive | ✅ `TestSpanTreeFollowsGenAIConventions` |
| Caller's `traceparent` continued; same trace ID in usage event and access log | correlation | ✅ `TestCallersTraceIsContinued`, Control Tower `test_api_calls_are_traced…` |
| No prompt or reply text on spans; SQL spans carry no values | privacy (C7) | ✅ `TestNoPromptOrReplyTextOnSpans`, `test_api_calls_are_traced…` |
| Refusals tagged, provider and server failures marked as errors | negative | ✅ `TestRefusalsAndFailuresAreVisibleOnSpans` |
| `Server-Timing` on success and on refusals | positive | ✅ `TestServerTimingHeader`, `it/test_server_timing…` |
| Metric labels bounded (a made-up alias never becomes a label; route templates, not paths) | security | ✅ `TestMetricsAreRecordedWithBoundedLabels`, `test_metrics_use_route_templates_not_raw_paths` |
| Exemplars only for sampled traces; sampling ratio 0 still gives trace IDs | edge | ✅ `TestExemplarsLinkToSampledTraces`, `TestSampleRatioZeroStillGivesTraceIDs` |
| Tracing setup works with and without an exporter (start-up) | regression | ✅ `TestSetupTracingWithAndWithoutAnExporter` (found a schema-version clash that stopped start-up) |
| Spend metrics survive a database outage | resilience | ✅ `test_spend_metrics_survive_a_database_outage` |
| Dashboards match their generator; every panel queries a real metric | consistency | ✅ `test_dashboards.py` |
| Real stack: trace in Tempo, metrics in Prometheus (all targets up), log line in Loki by trace ID, dashboards and linked data sources in Grafana | integration | ✅ `it/test_2_telemetry.py` (CI) |

### UC-6 Kill switch

| Scenario | Kind | Test |
|---|---|---|
| Suspend each kind; bad kinds, ids and reasons | positive / negative | ✅ `test_suspend` (9 cases) |
| Suspend, duplicate 409, resume, suspend again, audit | lifecycle | ✅ `test_suspend_resume_lifecycle_is_audited` |
| 8 racing suspensions → exactly one wins | concurrency | ✅ `test_duplicate_create_under_concurrency_yields_one_winner` |
| Enforcement order and hiding from unentitled callers | security | ✅ `TestCheckOrder` |
| Other consumers unaffected | isolation | ✅ `TestSuspendingAnotherConsumerDoesNotAffectThisOne` |
| Alias, route, consumer and global suspensions take effect within one poll; others unaffected; resume works | integration | ✅ `it/test_2_governance.py` |
| Route update serves a new version (`@v2`); audit and System API show the activity | integration | ✅ `it/test_route_update_creates_a_new_version`, `test_audit_and_system_views` |

### Control Tower UI (step 6b)

| Scenario | Kind | Test |
|---|---|---|
| Every page needs a login; an expired session during an HTMX refresh goes to the login page | security | ✅ `test_pages_need_a_login`, `test_an_expired_session_during_an_htmx_refresh_goes_to_login` |
| Wrong password, unknown user and empty password all get one generic answer; no session | negative | ✅ `test_wrong_credentials_get_one_generic_message` |
| CSRF token required on login, logout, suspend, resume and onboard; a forged token changes nothing | security | ✅ `test_*_needs_the_csrf_token`, `test_login_without_the_csrf_token_is_refused` |
| Login only redirects to local pages; it rotates the CSRF token; cookie is HttpOnly, SameSite=Strict, Secure | security | ✅ `test_login_only_redirects_to_local_pages`, `test_login_rotates_the_csrf_token`, `test_session_cookie_flags` |
| Strict CSP, no inline styles, `no-store` on pages, frame and sniffing protection | security | ✅ `test_security_headers` |
| Viewer can't suspend; viewer and operator can't onboard; nothing reaches the Control Tower | roles | ✅ `test_a_viewer_sees_suspensions_but_cannot_change_them`, `test_only_an_admin_can_onboard` |
| Suspend and resume with the person's name; global stop needs a confirmation; bad kinds and IDs refused before any call | positive / negative | ✅ `test_operator_suspends_and_resumes_with_their_name`, `test_global_stop_needs_an_explicit_confirmation`, `test_resume_checks_the_suspension_id` |
| Onboarding creates, approves and issues a key shown once; refusals keep the form; only approved aliases offered | positive / negative | ✅ `test_admin_onboards_a_consumer_and_sees_the_key_once`, `test_a_refused_onboarding_keeps_the_form` |
| Control Tower down or failing: a clear page, no internal details | resilience | ✅ `test_control_tower_down`, `test_control_tower_server_error` |
| Passwords: scrypt round trip, weak or malformed hashes rejected; settings fail fast; dev-secrets output is valid | unit | ✅ `test_units.py` |
| On the real stack: a consumer onboarded in the UI calls the gateway; a UI suspension returns 403 at the gateway, then resume restores 200; audit names `ui:operator` / `ui:admin` | integration | ✅ `it/test_2_ui.py` |
| In Chromium: login, HTMX loads under the CSP and refreshes the status panel, suspend and resume an alias, no CSP violations | browser | ✅ `it/test_ui_in_a_real_browser` |

### Mock provider

73 tests plus schema edge cases: reply shapes, validation, faults, rate limits, settings, and Anthropic SDK fidelity (`services/mock-provider/tests/`).

## 4. Integration and performance suites — ADR-0028

**Integration (`tests/integration/`, pytest, built):** runs against the real Docker Compose stack with
short timings (`docker-compose.integration.yml`: 2 s poll, 12 s staleness, 3 s provider timeout). Each run
creates its own catalog through the Control Tower API, so it can run again on the same stack. Results of the
first run: kill switch effective in about 1 s; fail-closed 11.9 s after the Control Tower stopped (limit 12 s);
recovery 2 s after it restarted.

**Performance (`tests/perf/m1.js`, built in step 6d):** three phases one after another, each with its
own catalog.
- **N1 gateway overhead:** the gateway reports its own time and the provider's in a `Server-Timing`
  header, so overhead is measured exactly rather than estimated. Gate: p95 < 10 ms. First CI run:
  0.23 ms (median 0.05 ms, p99 1.27 ms) over 68,728 requests. Cross-check: the
  `act_gateway_overhead_seconds` histogram reported 0.97 ms, the most its smallest bucket (1 ms) can
  resolve.
- **N3 Control Tower API:** p95 < 300 ms on catalog reads and changes. First CI run: 64 ms.
- **N3 UI pages:** p95 < 2 s for signed-in page loads. First CI run: 78 ms.
- **N2 throughput (M3):** 200 RPS against the mock on the demo instance.
- **Stress:** ramp until errors appear, to find the breaking point and show the gateway degrades
  safely (it refuses or times out; it never serves ungoverned traffic).
