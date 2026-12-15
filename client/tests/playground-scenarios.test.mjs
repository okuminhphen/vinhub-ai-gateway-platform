import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const lib = (name) => import(pathToFileURL(path.join(process.env.F05_CONTRACT_DIR, "compiled", "lib", `${name}.js`)).href);
const { SCENARIOS, scenarioSettings } = await lib("playgroundScenarios");
const { parseOptions } = await lib("playgroundRequest");
const { ROUTING_LEVELS, levelLabel } = await lib("routingLevels");
const { routingReasonText } = await lib("routingReason");

test("Mọi kịch bản gửi được ngay và kết quả mẫu khớp tên tool", () => {
  assert.equal(SCENARIOS.length, 6);
  for (const scenario of SCENARIOS) {
    const { options, toolsError, schemaError } = parseOptions(scenarioSettings(scenario));
    assert.ok(!toolsError && !schemaError && scenario.system && scenario.prompt, scenario.id);
    const names = (options.tools ?? []).map((tool) => tool.function.name);
    assert.deepEqual(Object.keys(scenario.results ?? {}), names, scenario.id);
  }
});

test("Đổi kịch bản không để sót tool hay schema của kịch bản trước", () => {
  const plain = SCENARIOS.find((item) => !item.tools && !item.schema);
  assert.deepEqual(parseOptions(scenarioSettings(plain)).options, {});
});

test("Vòng tool nói rõ là giữ model; mức độ hiện tên tiếng Việt", () => {
  const decision = (strategy, source, p) => ({ strategy, selected_model: "m", decision: { source, selection_probability: p, candidate_count: 3 } });
  assert.match(routingReasonText({ routing_reason: "Tool loop; same model", routing_decision: decision("irt_router_v3:tool_loop", "tool_loop", null) }), /^Giữ m /);
  assert.match(routingReasonText({ routing_reason: "IRT router v3", routing_decision: decision("irt_router_v3:dam_bao_cao", "irt_router", 0.9) }), /mức Đảm bảo cao/);
  assert.equal(new Set(ROUTING_LEVELS.map(levelLabel)).size, 5);
  assert.equal(levelLabel("la"), "la");
});
