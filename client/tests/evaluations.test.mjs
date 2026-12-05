import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const root = process.env.F05_CONTRACT_DIR;
const fixture = JSON.parse(fs.readFileSync(path.join(root, "responses.json"), "utf8"));
const { default: api } = await import(pathToFileURL(path.join(root, "compiled", "lib", "evaluations.js")).href);
const originalFetch = global.fetch;

function mock(t, handler) {
  global.fetch = handler;
  t.after(() => { global.fetch = originalFetch; });
}
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

test("submission retry keeps the exact key and frozen body after a network failure", async t => {
  const body = { ...fixture.run_input };
  const operation = new api.EvaluationSubmission(body, "client_retry");
  body.policy_version = "changed_after_click";
  const attempts = [];
  mock(t, async (url, options) => {
    assert.equal(new URL(url).pathname, "/api/v1/admin/evaluations/runs");
    assert.equal(options.headers.Authorization, "Bearer local-token");
    assert.equal(options.cache, "no-store");
    attempts.push([options.headers["Idempotency-Key"], options.body]);
    if (attempts.length === 1) throw new TypeError("network interrupted");
    return json(fixture.accepted, 202);
  });
  await assert.rejects(api.startEvaluation("local-token", operation), TypeError);
  assert.deepEqual(await api.startEvaluation("local-token", operation), fixture.accepted);
  assert.deepEqual(attempts[0], attempts[1]);
  assert.equal(JSON.parse(attempts[1][1]).policy_version, fixture.run_input.policy_version);
});

test("submission key does not need randomUUID, which plain-HTTP pages lack", t => {
  Object.defineProperty(globalThis.crypto, "randomUUID", { value: undefined, configurable: true });
  t.after(() => { delete globalThis.crypto.randomUUID; });
  const first = new api.EvaluationSubmission(fixture.run_input);
  const second = new api.EvaluationSubmission(fixture.run_input);
  assert.match(first.idempotencyKey, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  assert.notEqual(first.idempotencyKey, second.idempotencyKey);
});

test("run lifecycle and gate retain null, measured zero, source and coverage", async t => {
  for (const key of ["pending", "running", "completed", "failed", "regression_insufficient_data"]) {
    mock(t, async () => json(fixture[key]));
    const view = await api.getEvaluationRun("token", fixture[key].run_id);
    assert.equal(view.status, fixture[key].status);
    if (view.status !== "completed") assert.equal(view.report, null);
    else assert.deepEqual(view.report.results[1].coverage, fixture[key].report.results[1].coverage);
  }
  const allCases = fixture.export.cases;
  assert(allCases.some(row => row.latency.value === "0"));
  assert(allCases.some(row => row.latency.value === null));
  assert.equal(fixture.regression_insufficient_data.regression.status, "insufficient_data");
});

test("dataset and case pagination preserve cursor and filters", async t => {
  const cursor = fixture.datasets.next_cursor;
  mock(t, async url => {
    const parsed = new URL(url);
    assert.equal(parsed.searchParams.get("cursor"), cursor);
    assert.equal(parsed.searchParams.get("limit"), "1");
    return json(fixture.datasets_next);
  });
  assert.deepEqual(await api.getEvaluationDatasets("token", { cursor, limit: 1 }), fixture.datasets_next);
  mock(t, async url => {
    assert.equal(new URL(url).searchParams.get("strategy"), "intelligent_router");
    return json(fixture.cases);
  });
  assert.equal((await api.getEvaluationCases("token", fixture.completed.run_id, { strategy: "intelligent_router" })).next_cursor, fixture.cases.next_cursor);
});

test("app reads and export use the scoped route and keep private apps absent", async t => {
  const id = fixture.completed.report.report_id;
  mock(t, async url => {
    assert.equal(new URL(url).pathname, `/api/v1/applications/app_001/evaluation-reports/${id}/export`);
    return json(fixture.app_export);
  });
  const output = await api.exportAppEvaluationReport("token", "app_001", id);
  assert(!JSON.stringify(output).includes("app_002"));
  assert(!JSON.stringify(output).includes("dev_3"));
});

test("share, revoke 204, publication and safe 404 follow the API contract", async t => {
  const id = fixture.completed.report.report_id;
  mock(t, async (url, options) => {
    if (options.method === "DELETE") return new Response(null, { status: 204 });
    assert.equal(JSON.parse(options.body).application_id, "app_001");
    return json(fixture.grant, 201);
  });
  assert.equal((await api.shareEvaluationReport("token", id, "app_001")).grant_id, fixture.grant.grant_id);
  assert.equal(await api.revokeEvaluationShare("token", id, "app_001"), undefined);
  mock(t, async () => json(fixture.publication, 201));
  assert.equal((await api.publishEvaluationQuality("token", id, {
    application_id: "app_001", model_id: "model_balanced", strategy: "intelligent_router", rubric_version: "rubric_fixture_v1", publication_policy_version: "quality_router_fixture_v1",
  })).score, "0.5");
  mock(t, async () => json({ ...fixture.not_found, debug: "private-canary" }, 404));
  await assert.rejects(api.getAppEvaluationReport("token", "app_002", id), error => error.status === 404 && !error.message.includes("private-canary"));
  await assert.rejects(async () => api.getEvaluationRun("token", "../admin"), error => error.status === 404);
});

test("401/403/409/422 remain typed errors and abort stays cancellable", async t => {
  for (const [status, key] of [[401, "unauthorized"], [403, "forbidden"], [409, "conflict"], [422, "invalid"]]) {
    mock(t, async () => json(fixture[key], status));
    await assert.rejects(api.getEvaluationRun("token", fixture.completed.run_id), error => error instanceof api.EvaluationHttpError && error.status === status && error.code === fixture[key].error.code);
  }
  const controller = new AbortController();
  controller.abort();
  mock(t, async (_url, options) => { assert.equal(options.signal, controller.signal); throw new DOMException("Aborted", "AbortError"); });
  await assert.rejects(api.getEvaluationRun("token", fixture.completed.run_id, {}, controller.signal), error => error.name === "AbortError");
});

test("run errors explain egress denial and keep arbitrary backend text private", async t => {
  const submission = new api.EvaluationSubmission(fixture.run_input);
  mock(t, async () => json({ error: {
    code: "INVALID_EVALUATION", message: "private-canary", details: { reason: "APP_EGRESS_DENIED" },
  } }, 400));
  await assert.rejects(api.startEvaluation("token", submission), error =>
    error.code === "INVALID_EVALUATION" && error.message.includes("chưa được phép gọi nhà cung cấp")
    && !error.message.includes("private-canary"));

  mock(t, async () => json({ error: {
    code: "INVALID_EVALUATION", message: "private-canary", details: { reason: "UNKNOWN_REASON" },
  } }, 400));
  await assert.rejects(api.startEvaluation("token", submission), error =>
    error.message.includes("kiểm tra dataset") && !error.message.includes("private-canary"));
});

test("resume posts to the run without a body and keeps 409 typed", async t => {
  const id = fixture.running.run_id;
  mock(t, async (url, options) => {
    assert.equal(new URL(url).pathname, `/api/v1/admin/evaluations/runs/${id}/resume`);
    assert.equal(options.method, "POST");
    assert.equal(options.body, undefined);
    return json({ run_id: id, status: "running" }, 202);
  });
  assert.deepEqual(await api.resumeEvaluationRun("token", id), { run_id: id, status: "running" });
  mock(t, async () => json({ error: { code: "CONFLICT" } }, 409));
  await assert.rejects(api.resumeEvaluationRun("token", id), error => error.status === 409 && error.code === "CONFLICT");
});

test("a run stalls only after ten minutes without a status or pair change", () => {
  const running = { status: "running", progress: { completed_pairs: 1, expected_pairs: 4 } };
  const start = api.markProgress(undefined, running, 1_000);
  const same = api.markProgress(start, running, 1_000 + api.STALL_AFTER_MS - 1);
  assert.equal(same, start);
  assert.equal(api.isStalled(same, 1_000 + api.STALL_AFTER_MS - 1), false);
  assert.equal(api.isStalled(same, 1_000 + api.STALL_AFTER_MS), true);
  assert.equal(api.STALL_AFTER_MS, 600_000);
  const advanced = api.markProgress(start, { ...running, progress: { completed_pairs: 2, expected_pairs: 4 } }, 500_000);
  assert.deepEqual(advanced, { signature: "running:2", since: 500_000 });
  assert.equal(api.markProgress(start, { ...running, status: "pending" }, 2_000).since, 2_000);
});

