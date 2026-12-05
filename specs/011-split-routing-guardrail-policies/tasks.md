# Tasks: Split Policy Management into `/routing-policy` and `/guardrail-policy`

**Input**: [spec.md](spec.md), [plan.md](plan.md)

## Phase 1: Schema, Models & Database Migration
- [x] T001 Create `src/models/guardrail.py` with enterprise guardrail Pydantic models, snapshots, presets, activation, and simulator schemas
- [x] T002 Update `src/models/policy.py` to make `evaluation_run_id` optional in `ActivateRequest` and `ActivationRecord`
- [x] T003 Create `migrations/022_guardrail_policies.sql` for guardrail tables and nullable `f03_activations.evaluation_run_id`
- [x] T004 Update `src/services/policy_store.py` and `src/services/postgres_policy_store.py` to store/load guardrail policies, versions, active versions, and activations

## Phase 2: Backend Services & FastAPI Endpoints
- [x] T005 Update `src/services/policy.py` (enforce 1 routing policy per app) and `src/services/activation.py` (direct activate/rollback when `evaluation_run_id` is omitted)
- [x] T006 Create `src/services/guardrail_engine.py` for input/output/egress guardrail evaluation
- [x] T007 Create `src/services/guardrail.py` (`GuardrailPolicyService`) for 1-app-1-policy CRUD, versioning, direct activation/rollback, history, and presets
- [x] T008 Create `src/api/admin_guardrail.py` and register router in `src/main.py`

## Phase 3: Gateway Runtime Integration
- [x] T009 Integrate `GuardrailPolicySnapshot` resolution and `guardrail_engine` enforcement into `src/services/gateway.py` and `src/services/active_gateway.py`

## Phase 4: Frontend `/routing-policy` & `/guardrail-policy`
- [x] T010 Update `client/src/components/icons.tsx` (add `shield` icon) and `client/src/components/AppShell.tsx` (split sidebar into `/routing-policy` and `/guardrail-policy`)
- [x] T011 Update `client/src/lib/f03Api.ts` (direct activation without `evaluation_run_id`) and create `client/src/lib/guardrailApi.ts`
- [x] T012 Build `/routing-policy` screen (`page.tsx`, `routing-policies-panel.tsx`, `routing-policy-editor.tsx`) — app-scoped, cloneable, simplified without held-out regression and without the 6 removed fields; redirect `/policies` to `/routing-policy`
- [x] T013 Build `/guardrail-policy` screen (`page.tsx`, `guardrail-policies-panel.tsx`, `guardrail-policy-editor.tsx`, `guardrail-simulator.tsx`) — enterprise presets, clone, 5 guardrail domains, direct activate/rollback, version history, interactive simulator

## Phase 5: Tests & Verification
- [x] T014 Add backend unit, API, and gateway integration tests for routing direct activation and enterprise guardrails
- [x] T015 Run backend test suite and frontend lint/build checks and verify results
