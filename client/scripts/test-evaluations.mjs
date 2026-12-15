/* Offline cross-language contract check. Generated files live under the ignored .next directory. */
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";

const client = path.resolve(import.meta.dirname, "..");
const repo = path.dirname(client);
const output = path.join(client, ".next", "f05-client-contract");
fs.mkdirSync(output, { recursive: true });
// P135_PYTHON wins (set by scripts/check_local.py), then the repo .venv, then python on PATH (CI has no .venv).
const venvPython = process.platform === "win32" ? path.join(repo, ".venv", "Scripts", "python.exe") : path.join(repo, ".venv", "bin", "python");
const python = process.env.P135_PYTHON || (fs.existsSync(venvPython) ? venvPython : (process.platform === "win32" ? "python" : "python3"));
const exported = spawnSync(python, ["-X", "utf8", "-m", "tests.fixtures.f05.client_contract"], { cwd: repo, encoding: "utf8", windowsHide: true });
if (exported.status !== 0) { process.stderr.write(exported.stderr || "Fixture export failed"); process.exit(1); }
const fixtures = JSON.parse(exported.stdout);
fs.writeFileSync(path.join(output, "responses.json"), JSON.stringify(fixtures));
const types = { datasets: "Page<DatasetMetadata>", datasets_next: "Page<DatasetMetadata>", dataset_draft: "DatasetMetadata", dataset_published: "DatasetMetadata",
  accepted: "RunAccepted", accepted_retry: "RunAccepted", pending: "EvaluationRunView", running: "EvaluationRunView", completed: "EvaluationRunView", failed: "EvaluationRunView",
  regression_pass: "EvaluationRunView", regression_fail: "EvaluationRunView", regression_insufficient_data: "EvaluationRunView",
  cases: "Page<EvaluationCaseView>", export: "EvaluationExport", grant: "ReportGrant", publication: "QualityObservation",
  app_report: "ReportProjection", app_cases: "Page<EvaluationCaseView>", app_export: "EvaluationExport", run_input: "EvaluationRunInput" };
const imports = [...new Set(Object.values(types).flatMap(value => value.match(/[A-Z][A-Za-z]+/g)))];
const declarations = Object.entries(types).map(([key, type]) => `export const fixture_${key}: ${type} = ${JSON.stringify(fixtures[key])};`).join("\n");
fs.writeFileSync(path.join(output, "fixtures.ts"), `import type {${imports.join(",")}} from "../../src/lib/evaluations";\n${declarations}\n`);
function run(args, options = {}) {
  const result = spawnSync(process.execPath, args, { cwd: client, stdio: "inherit", windowsHide: true, ...options });
  if (result.status !== 0) process.exit(result.status || 1);
}
const flags = ["--target", "ES2022", "--module", "commonjs", "--moduleResolution", "node", "--lib", "ES2022,DOM", "--strict", "--jsx", "react-jsx", "--skipLibCheck", "--types", "node"];
run(["node_modules/typescript/bin/tsc", ...flags, "--noEmit", path.join(output, "fixtures.ts")]);
run(["node_modules/typescript/bin/tsc", ...flags, "--rootDir", "src", "--outDir", path.join(output, "compiled"),
  "src/lib/evaluations.ts", "src/lib/observability.ts", "src/lib/noRoute.ts", "src/lib/routingReason.ts", "src/lib/auditReason.ts", "src/lib/integrationSample.ts", "src/lib/playgroundRequest.ts", "src/lib/playgroundScenarios.ts", "src/lib/providerVendors.ts", "src/components/RequestCost.tsx", "src/components/NoRouteNotice.tsx", "src/components/FallbackNotice.tsx"]);
run(["--test", "tests/evaluations.test.mjs", "tests/observability.test.mjs", "tests/request-cost.test.mjs", "tests/no-route.test.mjs", "tests/routing-reason.test.mjs", "tests/audit-reason.test.mjs", "tests/integration-sample.test.mjs", "tests/provider-vendors.test.mjs", "tests/playground-request.test.mjs", "tests/playground-scenarios.test.mjs"], { env: { ...process.env, F05_CONTRACT_DIR: output } });
