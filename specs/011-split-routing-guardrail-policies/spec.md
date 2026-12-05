# Feature Specification: Split Policy Management into `/routing-policy` and `/guardrail-policy`

**Feature Branch**: `split_policy_screens_routing_guardrail`  
**Feature ID**: `011-split-routing-guardrail-policies`  
**Created**: 2026-12-06  
**Status**: Approved for Implementation  
**Business Mapping**: F01 (Auto Routing & Guardrail Enforcement), F03 (Model, Routing & Guardrail Policy Management)

## Overview

Refactor the monolithic `/policies` management experience into two focused, application-scoped (1 App = 1 Policy) policy screens with independent versioning and direct administrative activation/rollback:

1. **`/routing-policy`** — Simplified, app-scoped routing policy management. Removes the F05 held-out regression gate requirement and removes 6 advanced/misplaced editor fields (cost ceiling, latency limit, quality floor, uncertain difficulty, prompt injection action, exhausted fallback mode).
2. **`/guardrail-policy`** — Enterprise-grade, app-scoped AI guardrail policy management covering PII protection, prompt injection defense, data egress/model boundaries, content/topic/keyword DLP filters, output safety, enterprise presets, cloning, and an interactive guardrail test simulator.

### Architectural Decision: 1 App = 1 Policy

Both Routing Policy and Guardrail Policy follow a strict **1 App = 1 Policy** model:
- Each application has at most one Routing Policy (with immutable versions `v1`, `v2`, ...) and at most one Guardrail Policy (with immutable versions `v1`, `v2`, ...).
- Version upgrades and rollbacks are isolated to a single application (zero cross-app blast radius).
- Audit traces resolve cleanly to `(application_id, routing_policy_version, guardrail_policy_version)`.
- To onboard additional applications quickly, admins use **Clone from another app** (both screens) and **Enterprise Presets** (`/guardrail-policy`).

### Deviation Note vs. Earlier AIP-01 Baseline

Earlier `specs/001-aip-01-gateway/spec.md` (F03/F05) required held-out regression evidence (`evaluation_run_id`) before activating a routing policy. Per product decision on 2026-12-06, `/routing-policy` and `/guardrail-policy` now support **direct Platform Admin activation and rollback** (requiring explicit confirmation + audit reason, without held-out regression evidence). F05 evaluation APIs remain intact for benchmarking and offline analysis.

## User Scenarios & Testing

### User Story 1 — Simplified App-Scoped Routing Policy (`/routing-policy`) (P1)

Platform Admin manages routing policies scoped to a single application without held-out regression gates or unused constraint fields.

**Acceptance Scenarios**:
1. **Given** an authenticated Platform Admin on `/routing-policy`, **When** creating a routing policy, **Then** they must select exactly one application (no "Whole system" option), configure difficulty routes (`easy`, `medium`, `hard`), fallback error triggers, and optional Gateway response cache. The 6 removed fields (cost ceiling, latency limit, quality threshold, uncertain difficulty, prompt injection action, on-exhausted mode) are not displayed.
2. **Given** an existing routing policy for App A, **When** the Admin clicks "Clone from app" while creating a policy for App B, **Then** the route and fallback configuration is pre-filled from App A's latest version for App B.
3. **Given** a valid routing policy version (draft or superseded), **When** the Admin validates, enters a reason (≥ 10 chars), confirms, and clicks Activate (or Restore), **Then** the version becomes active immediately for that application without requiring a held-out regression run ID, and an activation + audit record is persisted.
4. **Given** an attempt to create a second routing policy for an application that already has one, **Then** the backend rejects with HTTP 409 (`CONFLICT`) instructing the Admin to create a new version on the existing policy.
5. **Given** a user visiting legacy `/policies`, **Then** they are redirected to `/routing-policy`.

### User Story 2 — Enterprise Guardrail Policy Management (`/guardrail-policy`) (P1)

Platform Admin creates, versions, activates, rolls back, and tests enterprise guardrail policies scoped to individual applications.

**Acceptance Scenarios**:
1. **Given** an authenticated Platform Admin on `/guardrail-policy`, **When** creating a guardrail policy for an application, **Then** they can start from an Enterprise Preset (*Internal Standard*, *Customer-Facing*, *Strict Regulated / PII*) or clone an existing app's guardrail policy.
2. **Given** a guardrail policy form, **When** configuring rules, **Then** the Admin can configure:
   - **PII Protection**: enable/disable, input action (`off` / `mask` / `block`), output action (`off` / `mask` / `block`), entity types (`email`, `phone`, `credit_card`, `national_id`, `api_key_secret`, `ip_address`).
   - **Prompt Injection Defense**: enable/disable, action (`flag` / `block`), sensitivity (`low` / `medium` / `high`), custom refusal message.
   - **Data Egress & Model Boundary**: allow/deny external providers, explicitly blocked model IDs, optional max input characters.
   - **Content, Topic & Keyword DLP**: enable/disable, action (`flag` / `block`), denied topics, blocked keywords, blocked regex patterns (validated on save).
   - **Output Safety**: enable/disable, prompt leakage detection, blocked output keywords, safe fallback response.
3. **Given** a guardrail policy with multiple versions, **When** the Admin activates a draft or rolls back to a prior version with confirmation and reason, **Then** the selected version immediately becomes active for that application and audit/activation history is recorded.
4. **Given** any saved guardrail policy version, **When** the Admin runs the built-in **Guardrail Simulator** with a sample input (and optional sample output), **Then** the backend evaluates the exact snapshot and returns the decision (`allow`, `flag`, `block`), triggered rules, safety flags, and masked preview without calling an external LLM.

### User Story 3 — Runtime Guardrail Enforcement in Gateway (P1)

When an application sends a chat request through the Gateway, its active Guardrail Policy is enforced on input, model egress selection, and output.

**Acceptance Scenarios**:
1. **Given** App A has an active Guardrail Policy with `prompt_injection.action = "block"`, **When** a prompt injection payload is sent, **Then** Gateway blocks the request with HTTP 400 (`SAFETY_BLOCKED`) and records the trace with safety flags.
2. **Given** App A has `pii.input_action = "block"`, **When** a prompt containing PII (e.g., email/credit card) is sent, **Then** Gateway blocks with HTTP 400 (`GUARDRAIL_BLOCKED`). When `pii.input_action = "mask"`, PII is redacted before provider dispatch.
3. **Given** App A has `egress.allow_external_providers = false` or `blocked_model_ids` configured, **Then** external providers / blocked models are excluded from candidate selection.
4. **Given** App A has `content_filter.enabled = true` with `blocked_keywords` or `blocked_regexes`, **When** input matches and `action = "block"`, **Then** Gateway rejects with HTTP 400 (`GUARDRAIL_BLOCKED`).
5. **Given** App A has `output_guard.enabled = true` with `blocked_keywords`, **When** provider output matches, **Then** Gateway replaces output with `fallback_response` and flags the trace.

## Functional Requirements

- **FR-011-01**: Sidebar navigation exposes **Routing Policy** (`/routing-policy`) and **Guardrail Policy** (`/guardrail-policy`) for Platform Admins. `/policies` redirects to `/routing-policy`.
- **FR-011-02**: Routing Policy creation in `/routing-policy` requires `application_id` (1 App = 1 Policy). Activation and rollback succeed directly with `confirm: true` and `reason` (min 10 chars) without `evaluation_run_id`.
- **FR-011-03**: Guardrail Policy CRUD, versioning, validation, direct activation, rollback, history, presets, and simulator endpoints exist under `/admin/guardrail-policies` (Platform Admin only) plus read-only active lookup `/guardrail-policy/active` (role/app-scoped).
- **FR-011-04**: Guardrail policies persist in both in-memory `PolicyStore` (for unit/offline tests) and PostgreSQL via migration `022_guardrail_policies.sql`.
- **FR-011-05**: Invalid regex patterns in `content_filter.blocked_regexes` are rejected at schema validation time (HTTP 422).
- **FR-011-06**: Gateway evaluates the application's active Guardrail Policy (if present) on input, egress/model filtering, and output.

## Success Criteria

- **SC-011-01**: Platform Admin can create, clone, version, validate, activate, and roll back a Routing Policy on `/routing-policy` with zero held-out regression steps and none of the 6 removed fields visible.
- **SC-011-02**: Platform Admin can create (from preset or clone), version, activate, roll back, and simulate a Guardrail Policy on `/guardrail-policy`.
- **SC-011-03**: Backend unit & API tests cover routing direct activation/rollback, guardrail CRUD/versioning/activation/rollback/simulator, RBAC (AI Engineer denied on admin routes), and Gateway runtime guardrail enforcement.
- **SC-011-04**: `npm run lint` and `npm run build` succeed in `client/`.
