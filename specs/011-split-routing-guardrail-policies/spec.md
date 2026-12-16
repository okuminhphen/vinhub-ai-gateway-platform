# Feature Specification: Routing and Guardrail Policy Management

**Feature Branch**: `split_policy_screens_routing_guardrail`  
**Feature ID**: `011-split-routing-guardrail-policies`  
**Created**: 2026-12-06  
**Status**: Approved for Implementation  
**Business Mapping**: F01 (Auto Routing & Guardrail Enforcement), F03 (Model, Routing & Guardrail Policy Management)

## Overview

Platform Admin manages Routing Policy and Guardrail Policy in two tabs at `/policies`. Each card shows the policy name, latest version, status and the applications running any of its versions. Existing app-owned policies and the Global Routing Policy keep their current assignments and history.

### Architectural decision

- A shared policy is created independently of applications. Each app applies one Routing Policy at a time. An app can enforce several Guardrail Policies simultaneously, with one version per guardrail policy per app. A version of either policy type can serve many apps.
- Publishing and assigning are separate state. Admin can publish a version alone or publish and apply it to selected apps in one action. Updating or publishing does not move any existing assignment.
- The current active tables continue to store app-to-version bindings. Activation history records previous version, app, actor, and reason per assignment. Existing snapshot hashes and request traces stay readable.
- Gateway pins the routing version and the set of guardrail versions for the authenticated app for the request. An app without a routing assignment uses the Global Routing Policy. At each stage, attached guardrails evaluate the same content before applying their combined masks. Any matching block takes precedence, required masks accumulate, and egress permissions are intersected. Cache keys include the guardrail configuration hashes.

### Deviation Note vs. Earlier AIP-01 Baseline

Earlier `specs/001-aip-01-gateway/spec.md` (F03/F05) required held-out regression evidence (`evaluation_run_id`) before activating a routing policy. Per product decision on 2026-12-06, both tabs at `/policies` support **direct Platform Admin activation and rollback** with explicit confirmation and an audit reason. The dashboard removes the `/evaluations` page. F05 APIs support benchmarking and offline analysis, and existing reports shared with an application remain readable through their scoped links.

## User Scenarios & Testing

### User Story 1 — Publish and assign shared routing policies (P1)

1. Platform Admin creates a Jev routing draft without selecting an app, then confirms publishing and optionally selects applications to apply it to.
2. Apps A and B can both run v1. Applying v2 to App A leaves App B at v1. Assigning v1 back to App A restores its previous version.
3. Publishing alone leaves the active assignments unchanged. An invalid catalog or inaccessible app rejects the entire operation. Repeating the same assignment does not create duplicate history.

### User Story 2 — Publish and assign shared guardrails (P1)

1. Platform Admin configures a reusable guardrail using the existing editor and presets, then publishes or applies it to selected apps.
2. Apps A and B can share Guardrail X, and App A can also apply Guardrail Y. Changing the version of X for A affects only that assignment. Removing Y from App A leaves its other assignments and App B intact.
3. Existing tenant-level egress restrictions still apply. If X requires masking and Y blocks the same input, the request is blocked before routing.

### User Story 3 — Runtime Guardrail Enforcement in Gateway (P1)

When an application sends a chat request through the Gateway, its active Guardrail Policy is enforced on input, model egress selection, and output.

**Acceptance Scenarios**:
1. **Given** App A has an active Guardrail Policy with `prompt_injection.action = "block"`, **When** a prompt injection payload is sent, **Then** Gateway blocks the request with HTTP 400 (`SAFETY_BLOCKED`) and records the trace with safety flags.
2. **Given** App A has `pii.input_action = "block"`, **When** a prompt containing PII (e.g., email/credit card) is sent, **Then** Gateway blocks with HTTP 400 (`GUARDRAIL_BLOCKED`). When `pii.input_action = "mask"`, PII is redacted before provider dispatch.
3. **Given** App A has `egress.allow_external_providers = false` or `blocked_model_ids` configured, **Then** external providers / blocked models are excluded from candidate selection.
4. **Given** App A has `content_filter.enabled = true` with `blocked_keywords` or `blocked_regexes`, **When** input matches and `action = "block"`, **Then** Gateway rejects with HTTP 400 (`GUARDRAIL_BLOCKED`).
5. **Given** App A has `output_guard.enabled = true` with `blocked_keywords`, **When** provider output matches, **Then** Gateway replaces output with `fallback_response` and flags the trace.

## Functional Requirements

- **FR-011-01**: Sidebar navigation exposes **Policies** (`/policies`) for Platform Admins, with **Routing Policies** and **Guardrail Policies** tabs. The old URLs redirect to the matching tabs.
- **FR-011-02**: Routing and guardrail libraries publish and assign shared versions using Platform Admin confirmation and an audit reason. The request identifies the exact version and a set of application IDs.
- **FR-011-03**: Guardrail Policy management, versioning, assignment, detachment, history, presets, and simulator endpoints exist under `/admin/guardrail-policies` (Platform Admin only). Read-only active lookup `/guardrail-policy/active` returns all assigned versions and requires app read access.
- **FR-011-04**: Guardrail policies persist in the in-memory `PolicyStore` and PostgreSQL. Migration `025_guardrail_policy_assignments.sql` preserves existing assignments and keys each one by app and policy.
- **FR-011-05**: Invalid regex patterns in `content_filter.blocked_regexes` are rejected at schema validation time (HTTP 422).
- **FR-011-06**: Gateway evaluates the application's active Guardrail Policy (if present) on input, egress/model filtering, and output.

## Success Criteria

- **SC-011-01**: Platform Admin can create, clone, version, validate, activate, and roll back a Routing Policy from the Routing tab with zero held-out regression steps.
- **SC-011-02**: Platform Admin can create, version, assign, remove, and restore a Guardrail Policy from the Guardrail tab. The dashboard no longer shows a Simulate button in the policy list or version history. Platform Admin can still test a policy via `POST /api/v1/admin/guardrail-policies/{id}/test`. Multiple guardrail assignments on one app are enforced together.
- **SC-011-03**: Unit and API tests cover publication without assignments, two apps sharing v1, an isolated v2 rollout and rollback, mixed valid and invalid app IDs, RBAC, and Gateway resolution.
- **SC-011-04**: `npm run lint` and `npm run build` succeed in `client/`.
