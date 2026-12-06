# Implementation Plan: Split Policy Management into `/routing-policy` and `/guardrail-policy`

The sections below record the original implementation. The last section describes the live assignment model and navigation.

**Branch**: `split_policy_screens_routing_guardrail` | **Date**: 2026-12-06 | **Spec**: [spec.md](spec.md)

## Summary

Split policy management into two dedicated, app-scoped (1 App = 1 Policy) screens with independent versioning and direct Platform Admin activation/rollback:
- Simplify `/routing-policy` (remove held-out regression gate from activation flow, remove 6 legacy/safety fields from the editor, enforce single-app scope with Clone support).
- Introduce `/guardrail-policy` with enterprise-grade guardrail schema, PostgreSQL migration `022_guardrail_policies.sql`, in-memory + Postgres persistence, FastAPI admin & active endpoints, interactive Guardrail Simulator, and Gateway runtime enforcement.

## Technical Context

- **Backend**: FastAPI, Pydantic v2, PostgreSQL (`psycopg`), in-memory `PolicyStore` for unit/API tests.
- **Frontend**: Next.js App Router (`client/src/app/(dashboard)/`), TypeScript, Tailwind CSS, existing `ui.tsx` design primitives (`Card`, `DataTable`, `StatusBadge`, `PageHeader`, `SegmentTabs`, `ErrorNote`, `btnPrimary`, `btnGhost`, `input`).
- **Auth & RBAC**: All `/admin/routing-policies*` and `/admin/guardrail-policies*` endpoints require `platform_admin` (`AdminDep`). Active read endpoints enforce `readable_apps`.

## Architecture & Module Breakdown

### 1. Backend Models & Persistence
- **`src/models/guardrail.py`** (NEW):
  - `PiiGuardrailConfig`, `PromptInjectionGuardrailConfig`, `EgressGuardrailConfig`, `ContentFilterGuardrailConfig`, `OutputGuardrailConfig`
  - `GuardrailPolicyDraft`, `GuardrailPolicyUpdate`, `GuardrailPolicySnapshot` (with deterministic `config_hash`), `GuardrailPolicyVersion`, `GuardrailPolicyMeta`
  - `GuardrailActivateRequest`, `GuardrailActivationRecord`, `GuardrailTestRequest`, `GuardrailTestResult`, `GuardrailPreset`
  - Built-in presets: `internal_standard`, `customer_facing`, `strict_regulated`
- **`src/models/policy.py`** (UPDATE):
  - Make `ActivateRequest.evaluation_run_id: str | None = None` and `ActivationRecord.evaluation_run_id: str | None = None` so routing policy activation/rollback works directly without held-out regression IDs.
- **`migrations/022_guardrail_policies.sql`** (NEW):
  - Tables: `guardrail_policies` (with unique `application_id`), `guardrail_policy_versions` (immutable snapshot JSONB + `config_hash` + `seq`), `guardrail_active_policy` (1 active version per `application_id`), `guardrail_activations` (activation/rollback history).
  - Also make `f03_activations.evaluation_run_id` nullable (`ALTER TABLE f03_activations ALTER COLUMN evaluation_run_id DROP NOT NULL`) so direct routing activations persist cleanly in Postgres.
- **`src/services/policy_store.py`** & **`src/services/postgres_policy_store.py`** (UPDATE):
  - Add guardrail collections (`guardrail_policies`, `guardrail_versions`, `guardrail_active_versions`, `guardrail_activations`) to `PolicyStore` and load/save them inside `policy_transaction` in `PostgresPolicyStore` plus `read_active_guardrail_snapshot(url, application_id)`.

### 2. Backend Domain Services & Runtime Engine
- **`src/services/activation.py`** (UPDATE):
  - In `ActivationService.activate`, when `req.evaluation_run_id` is `None`, activate/rollback directly after `confirm=True`, `check_snapshot`, and `matches_catalog` (no held-out gate check). When `req.evaluation_run_id` is explicitly provided, retain evidence verification for F05 compatibility.
  - Update `policy_status` to handle direct-mode statuses cleanly (`active`, `superseded`, `draft`).
- **`src/services/policy.py`** (UPDATE):
  - Enforce 1 routing policy per `application_id` when `application_id` is provided (prevent duplicate policy creation for the same app with HTTP 409 `CONFLICT`).
- **`src/services/guardrail.py`** (NEW):
  - `GuardrailPolicyService`: `create_policy` (enforces 1 App = 1 Policy), `update_policy` (creates immutable version), `list_policies`, `list_versions`, `get_version`, `activate` / `rollback` (direct with `confirm=True` + `reason` + audit log), `history`, `get_active_snapshot`, `list_presets`.
- **`src/services/guardrail_engine.py`** (NEW):
  - `evaluate_input(snapshot, messages)` — max_input_chars, prompt injection, PII detection/masking/blocking, blocked keywords, blocked regexes, denied topics.
  - `evaluate_output(snapshot, content)` — output PII mask/block, prompt leakage heuristic, blocked output keywords, safe fallback replacement.
  - `apply_egress_to_policy(routing_policy, guardrail_snapshot)` — intersects `allow_external_providers` and unions `blocked_model_ids`.
- **`src/services/gateway.py`** & **`src/services/active_gateway.py`** (UPDATE):
  - Add optional `guardrail: GuardrailPolicySnapshot | None = None` to `RequestRouting`.
  - Resolve active guardrail snapshot in `ActivePolicyGateway._resolve` (Postgres) or via optional `guardrail_resolver` on `Gateway`.
  - Run `evaluate_input`, egress filtering, and `evaluate_output` inside `Gateway.route`.

### 3. Backend API Endpoints
- **`src/api/admin_guardrail.py`** (NEW) & registered in **`src/main.py`**:
  - `GET /admin/guardrail-policies/presets`
  - `GET /admin/guardrail-policies`
  - `POST /admin/guardrail-policies`
  - `PATCH /admin/guardrail-policies/{policy_id}`
  - `GET /admin/guardrail-policies/{policy_id}/versions`
  - `POST /admin/guardrail-policies/{policy_id}/activate`
  - `POST /admin/guardrail-policies/{policy_id}/rollback`
  - `GET /admin/guardrail-policies/activations`
  - `POST /admin/guardrail-policies/{policy_id}/test` (Guardrail Simulator)
  - `GET /guardrail-policy/active` (authenticated, app-scoped)

### 4. Frontend Routes & UI
- **`client/src/components/AppShell.tsx`** & **`client/src/components/icons.tsx`** (UPDATE):
  - Replace `/policies` nav item with:
    - `Routing Policy` (`/routing-policy`, icon `"policies"`)
    - `Guardrail Policy` (`/guardrail-policy`, icon `"shield"`)
- **`client/src/app/(dashboard)/policies/page.tsx`** (UPDATE):
  - Redirect `/policies` → `/routing-policy`.
- **`client/src/app/(dashboard)/routing-policy/`** (NEW):
  - `page.tsx`, `routing-policies-panel.tsx`, `routing-policy-editor.tsx`
  - App-scoped (1 App = 1 Policy), Clone from another app, NO held-out regression section, NO 6 removed fields, direct Validate + Activate / Rollback with confirmation & reason.
- **`client/src/app/(dashboard)/guardrail-policy/`** (NEW):
  - `page.tsx`, `guardrail-policies-panel.tsx`, `guardrail-policy-editor.tsx`, `guardrail-simulator.tsx`
  - Enterprise dashboard layout: Active guardrails table, Policy list with version badges, Enterprise Presets picker + Clone from app, structured 5-section Guardrail Editor (PII, Prompt Injection, Data Egress & Models, Content/Topic/Keyword DLP, Output Safety), Direct Activate/Rollback modal/panel, Version & Activation history, Interactive Guardrail Simulator.
- **`client/src/lib/f03Api.ts`** (UPDATE) & **`client/src/lib/guardrailApi.ts`** (NEW).

## Verification Plan

1. Backend tests:
   - `tests/test_services/test_guardrail.py` — presets, 1-app-1-policy uniqueness, versioning, direct activate/rollback, regex validation, simulator engine (input PII mask/block, injection flag/block, keywords/regex, output fallback).
   - `tests/test_api/test_admin_guardrail.py` — RBAC, CRUD, versioning, activate/rollback, simulator endpoint, active endpoint.
   - `tests/test_api/test_routing_direct_activation.py` — direct routing policy activation/rollback without `evaluation_run_id`, 1-app uniqueness.
   - `tests/test_services/test_gateway_guardrail.py` — end-to-end Gateway enforcement with mock provider.
2. Frontend checks:
   - `npm run lint` and `npm run build` in `client/`.

## Shared policy rollout

Reuse the version and active assignment tables. Add publication timestamps and allow a guardrail definition without an owner app. Routing snapshots use an explicit `shared` scope to distinguish them from the existing Global Policy. Legacy endpoints keep their existing semantics.

Build in order: migration and readers, atomic publication and assignment APIs with per-app audit, then the shared selection form on the two existing admin screens. Verify the rejected batch leaves state unchanged, two apps can use v1, and a v2 assignment affects only the selected app. In production and the local stack, preserve current active versions through migration and allow admins to move apps explicitly.

## Policies page and multiple guardrail assignments

Migration 025 retains the current rows and keys Guardrail assignments by app and policy. Add a composite foreign key to keep each version under its own policy. The service updates or detaches one assignment within the existing PostgreSQL transaction. The Router assignment key stays scoped to the app.

Load all applied guardrail snapshots at request start. Evaluate the original text for blocking rules, apply all masks together, intersect egress permissions, and include the guardrail hashes in cache identity.

Replace the sidebar entries with one `/policies` page with Routing and Guardrail tabs. Display version, publication status and attached apps on cards. Redirect the old page URLs to their tabs. Reuse editors, version history, Guardrail Simulator and Policy Advisor.
