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
   - `migrations/023_smart_routing_capabilities.sql`: Adds `display_name`, `description`, `metadata_source`, `metadata_updated_at` to `models`, and `routing_decision jsonb` to `requests`.
   - `migrations/026_jev_only_routing.sql`: Converts any remaining legacy tier policies into Dynamic Jev `balanced (0.7/0.2/0.1)`, clears legacy `rules`, and backfills verified model metadata (`display_name`, `description`, `metadata_source`).

4. **Frontend Updates**:
   - `/routing-policy`: Single unified model pool selector (Jev auto-ranks `#1` primary and `#2 → #3…` fallbacks), strategy & model badges across Active/List/Versions/Activate views, and an expandable Policy Detail card.
   - `/models`: Displays dynamic capability badges and adds a **Refresh Metadata** action.
   - `/requests` & `RoutingDecisionPanel`: Displays Jev strategy, selection distribution, eligible/excluded candidates, routing latency, and `jev-router` cost instead of legacy `Easy/Medium/Hard` difficulty labels.
   - `/evaluations`: Removed from Dashboard navigation and routes; public benchmarking is now handled by the standalone Jev benchmark runner.

5. **Public Benchmark & Live Reports**:
   - Standalone Jev public benchmark harness documented in [ROUTING_BENCHMARK.md](ROUTING_BENCHMARK.md) (`eval/run_jev_public_benchmark.py`).
   - Verified live reports on MMLU-Pro (420 cases total, `gemini-3.5-flash-lite` vs `gpt-5.4` low vs `router-jev (balanced)`):
     - `dev` (120 cases): **G-Core PASS** ([REPORT.md](../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md))
     - `public-test` (300 cases): **G-Core PASS** ([REPORT.md](../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md))
