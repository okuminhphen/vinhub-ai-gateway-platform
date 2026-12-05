# Routing Migration Guide: Legacy Tier Routing → Dynamic Jev Smart Routing

## What Changed

1. **Routing Policy Model**:
   - Previously required static `rules` mapping `easy` / `medium` / `hard` difficulty tiers to fixed primary/fallback models.
   - Now supports `smart_routing` (`SmartRoutingObjective`) with strategy (`balanced`, `cost_optimized`, `quality_optimized`, `latency_optimized`, `custom`), dynamic model discovery, optional allowlists, estimated cost ceiling, and minimum Jev selection probability.
   - Legacy policies containing `rules` remain readable and functional for backward compatibility.

2. **Policy Screens Split (1 App = 1 Policy)**:
   - `/policies` now redirects to `/routing-policy`.
   - `/routing-policy` manages per-application Dynamic Jev Smart Routing with direct Admin activation/rollback (no held-out regression gate prerequisite).
   - `/guardrail-policy` manages per-application enterprise guardrails (PII, Prompt Injection, Data Egress, Content/Topic/Regex DLP, Output Guardrail, Presets, Simulator).

3. **Database Migrations**:
   - `migrations/022_guardrail_policies.sql`: Adds guardrail tables and makes `f03_activations.evaluation_run_id` nullable.
   - `migrations/023_smart_routing_capabilities.sql`: Adds `display_name`, `description`, `metadata_source`, `metadata_updated_at` to `models`, and `routing_decision jsonb` to `request_traces`. No existing columns or data are dropped.

4. **Frontend Updates**:
   - `/routing-policy`: Replaced Easy/Medium/Hard tier form with Dynamic Jev strategy, candidate pool, and fallback controls.
   - `/models`: Displays dynamic capability badges and adds a **Refresh Metadata** action.
   - `RoutingDecisionPanel`: Displays Jev selection distribution, eligible/excluded candidates, decision source, and routing latency.

5. **Deferred Scope**:
   - Benchmark & Evaluation harness updates (Section 19 / `docs/ROUTING_BENCHMARK.md`) are intentionally deferred to the next phase per team instruction.
