// Milestone 1 performance gate (ADR-0028, discussion 012 S5): requirements N1 and N3.
//
//   N1  Gateway overhead p95 < 10 ms, provider time excluded. Each response's Server-Timing header
//       carries the gateway's own measurement (gw = total, provider = the provider call), so
//       overhead = gw - provider is exact and unaffected by the load generator's own delays.
//   N3  Control Tower API p95 < 300 ms; UI pages p95 < 2 s (client-measured).
//
// The three scenarios run one after another, so they don't compete for the same machine. The script
// creates its own catalog through the Control Tower API, so it runs on any stack with test settings.
//
//   k6 run tests/perf/m1.js   (environment: CT_ADMIN_TOKEN, UI_DEMO_PASSWORD_VIEWER, and optionally
//                              ACT_GATEWAY_URL, ACT_CT_URL, ACT_UI_URL, ACT_MOCK_URL, PERF_SECONDS)

import http from "k6/http";
import { check, fail, sleep } from "k6";
import { Trend } from "k6/metrics";

const GATEWAY = __ENV.ACT_GATEWAY_URL || "http://localhost:8080";
const CT = __ENV.ACT_CT_URL || "http://localhost:8000";
const UI = __ENV.ACT_UI_URL || "http://localhost:8001";
const MOCK_FOR_GATEWAY = __ENV.ACT_MOCK_URL || "http://mock-provider:8002";
const SECONDS = Number(__ENV.PERF_SECONDS || 60);
const RUN = Math.random().toString(16).slice(2, 8);
const name = (suffix) => `perf-${RUN}-${suffix}`;

const overhead = new Trend("gateway_overhead_ms", true);

export const options = {
  scenarios: {
    gateway: {
      executor: "constant-vus",
      exec: "gateway",
      vus: 20,
      duration: `${SECONDS}s`,
    },
    control_tower: {
      executor: "constant-vus",
      exec: "controlTower",
      vus: 5,
      duration: `${Math.round(SECONDS * 0.6)}s`,
      startTime: `${SECONDS + 5}s`,
    },
    ui: {
      executor: "constant-vus",
      exec: "ui",
      vus: 3,
      duration: `${Math.round(SECONDS * 0.6)}s`,
      startTime: `${Math.round(SECONDS * 1.6) + 10}s`,
    },
  },
  thresholds: {
    gateway_overhead_ms: ["p(95)<10"], // N1
    "http_req_duration{scenario:control_tower}": ["p(95)<300"], // N3, API
    "http_req_duration{scenario:ui}": ["p(95)<2000"], // N3, UI pages
    "checks{scenario:gateway}": ["rate>0.999"],
    "checks{scenario:control_tower}": ["rate>0.999"],
    "checks{scenario:ui}": ["rate>0.999"],
  },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max", "count"],
  // k6 clears cookies at every iteration by default; UI users stay signed in, as people do.
  noCookiesReset: true,
};

// --- setup: a catalog of our own -----------------------------------------------------------------

function admin(method, path, body) {
  const res = http.request(method, `${CT}/api/v1${path}`, body ? JSON.stringify(body) : null, {
    headers: {
      Authorization: `Bearer ${__ENV.CT_ADMIN_TOKEN}`,
      "Content-Type": "application/json",
      "X-Acting-User": "perf-runner",
    },
    tags: { phase: "setup" },
  });
  if (res.status >= 300) fail(`${method} ${path}: ${res.status} ${res.body}`);
  return res.json();
}

export function setup() {
  if (!__ENV.CT_ADMIN_TOKEN) fail("CT_ADMIN_TOKEN is not set");
  const owned = { owner: "perf-owner", team_id: name("team"), risk_tier: "low" };
  admin("POST", "/teams", { id: name("team"), name: "Performance", cost_centre: "CC-PERF" });
  admin("POST", "/providers", {
    id: name("mock"), type: "mock", base_url: MOCK_FOR_GATEWAY, secret_ref: "MOCK_PROVIDER_API_KEY",
    region: "local", resident: true, ...owned,
  });
  admin("POST", `/providers/${name("mock")}/approve`);
  admin("POST", "/models", {
    id: name("model"), provider_id: name("mock"), provider_model_id: "claude-haiku-5-5",
    max_data_class: "internal", price_in_per_mtok_usd: 0, price_out_per_mtok_usd: 0,
    supports_sampling: false, supports_forced_tool_choice: true, ...owned,
  });
  admin("POST", `/models/${name("model")}/approve`);
  admin("POST", "/routes", {
    id: name("route"), alias: name("chat"), max_tokens: 256, default_max_tokens: 16,
    targets: [name("model")], ...owned,
  });
  admin("POST", `/routes/${name("route")}/approve`);
  admin("POST", "/consumers", {
    id: name("app"), name: "Performance client", entitled_aliases: [name("chat")], ...owned,
  });
  admin("POST", `/consumers/${name("app")}/approve`);
  const key = admin("POST", `/consumers/${name("app")}/keys`).secret;

  // Wait until the gateways have the new policy (one poll).
  for (let i = 0; i < 60; i++) {
    if (chat(key, { phase: "setup" }).status === 200) return { key, alias: name("chat") };
    sleep(1);
  }
  fail("the gateway never accepted the new key");
}

// --- N1: the gateway -----------------------------------------------------------------------------

function chat(key, tags, alias) {
  return http.post(
    `${GATEWAY}/v1/chat/completions`,
    JSON.stringify({
      model: alias || name("chat"),
      messages: [{ role: "user", content: "Summarise the card dispute policy in one sentence." }],
      max_tokens: 16,
    }),
    { headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, tags },
  );
}

// Server-Timing: gw;dur=0.85, provider;dur=0.41  ->  0.44 ms of gateway overhead
export function serverOverhead(header) {
  const dur = {};
  for (const part of (header || "").split(",")) {
    const m = part.trim().match(/^(\w+);dur=([\d.]+)$/);
    if (m) dur[m[1]] = Number(m[2]);
  }
  return dur.gw !== undefined && dur.provider !== undefined ? dur.gw - dur.provider : null;
}

export function gateway(data) {
  const res = chat(data.key, { name: "POST /v1/chat/completions" }, data.alias);
  const ms = serverOverhead(res.headers["Server-Timing"]);
  if (ms !== null) overhead.add(ms);
  check(res, {
    "gateway 200": (r) => r.status === 200,
    "Server-Timing present": () => ms !== null,
  });
}

// --- N3: the Control Tower API -------------------------------------------------------------------

const READS = ["/system", "/consumers", "/routes", "/models", "/suspensions", "/spend",
  "/audit-events?limit=50"];

export function controlTower() {
  const headers = { Authorization: `Bearer ${__ENV.CT_ADMIN_TOKEN}`, "X-Acting-User": "perf-runner" };
  for (const path of READS) {
    const res = http.get(`${CT}/api/v1${path}`, { headers, tags: { name: `GET ${path.split("?")[0]}` } });
    check(res, { "API read 200": (r) => r.status === 200 });
  }
  // A change, audited and version-bumping like any other (about one in five iterations).
  if (Math.random() < 0.2) {
    const id = `perf-${RUN}-t${__VU}-${__ITER}`;
    const res = http.post(
      `${CT}/api/v1/teams`,
      JSON.stringify({ id, name: "Perf write", cost_centre: "CC-PERF" }),
      { headers: { ...headers, "Content-Type": "application/json" }, tags: { name: "POST /teams" } },
    );
    check(res, { "API write 201": (r) => r.status === 201 });
  }
}

// --- N3: UI pages --------------------------------------------------------------------------------

let signedIn = false;

function csrf(body) {
  const m = body.match(/name="csrf_token" value="([^"]+)"/);
  return m ? m[1] : "";
}

export function ui() {
  if (!signedIn) {
    const form = http.get(`${UI}/login`, { tags: { name: "GET /login" } });
    const res = http.post(
      `${UI}/login`,
      { username: "viewer", password: __ENV.UI_DEMO_PASSWORD_VIEWER, csrf_token: csrf(form.body) },
      { redirects: 0, tags: { name: "POST /login" } },
    );
    signedIn = check(res, { "login 303": (r) => r.status === 303 });
    if (!signedIn) return;
  }
  for (const path of ["/", "/overview/status", "/catalog/consumers", "/catalog/routes", "/kill-switch"]) {
    const res = http.get(`${UI}${path}`, { redirects: 0, tags: { name: `GET ${path}` } });
    check(res, { "UI page 200": (r) => r.status === 200 });
  }
}

// --- results -------------------------------------------------------------------------------------

function q(metric, stat) {
  const m = metric && metric.values;
  return m && m[stat] !== undefined ? m[stat] : NaN;
}

export function handleSummary(data) {
  const m = data.metrics;
  const ok = (name) => Object.values(m[name] ? m[name].thresholds || {} : {}).every((t) => t.ok);
  const row = (label, target, metric, stat, pass) =>
    `| ${label} | ${target} | ${q(metric, stat).toFixed(2)} ms | ${pass ? "pass" : "**FAIL**"} |`;
  const gw = m["http_reqs{scenario:gateway}"] || m.http_reqs;
  const lines = [
    "## Milestone 1 performance gate (k6)",
    "",
    "| Requirement | Target | p95 | Result |",
    "|---|---|---|---|",
    row("N1 gateway overhead (provider excluded)", "< 10 ms", m.gateway_overhead_ms, "p(95)", ok("gateway_overhead_ms")),
    row("N3 Control Tower API", "< 300 ms", m["http_req_duration{scenario:control_tower}"], "p(95)",
      ok("http_req_duration{scenario:control_tower}")),
    row("N3 UI pages", "< 2000 ms", m["http_req_duration{scenario:ui}"], "p(95)", ok("http_req_duration{scenario:ui}")),
    "",
    `Gateway overhead: median ${q(m.gateway_overhead_ms, "med").toFixed(2)} ms, p99 ${q(m.gateway_overhead_ms, "p(99)").toFixed(2)} ms, ` +
      `max ${q(m.gateway_overhead_ms, "max").toFixed(2)} ms over ${q(m.gateway_overhead_ms, "count") || "all"} requests.`,
    `Total requests: ${q(m.http_reqs, "count")}, at ${q(m.http_reqs, "rate").toFixed(1)} per second overall.`,
    "",
  ];
  const markdown = lines.join("\n");
  return {
    stdout: markdown + "\n",
    "perf-summary.md": markdown,
    "perf-summary.json": JSON.stringify(data, null, 2),
  };
}
