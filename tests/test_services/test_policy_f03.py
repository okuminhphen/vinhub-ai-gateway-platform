"""Nghiệm thu F03 ở tầng service: catalog, validate, kích hoạt/khôi phục, đồng thời."""

import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.models.policy import (
    ActivateRequest,
    Actor,
    GateReport,
    ModelCreate,
    ModelUpdate,
    PolicyConstraints,
    PolicyDraft,
    PolicySnapshot,
    PolicyUpdate,
    PriceInput,
    ProviderCreate,
    ProviderUpdate,
    RoutingRule,
    SharedPolicyDeployRequest,
)
from src.services.activation import ActivationService, FixtureGateProvider
from src.services.catalog import CatalogService, catalog_revision
from src.services.policy import PolicyService
from src.services.policy_bootstrap import bootstrap_candidate
from src.services.policy_store import PolicyError, PolicyStore
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier, pre_jev_catalog_revision

NOW = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
ADMIN = Actor(id="admin_1", role="platform_admin")
ADMIN2 = Actor(id="admin_2", role="platform_admin")
ENGINEER = Actor(id="eng_1", role="ai_engineer")


class Env:
    def __init__(self):
        self.store = PolicyStore(clock=lambda: NOW)
        self.catalog = CatalogService.for_store(self.store, SuccessfulCatalogVerifier())
        self.policies = PolicyService(self.store, self.catalog)
        self.gate = FixtureGateProvider()
        self.activation = ActivationService(self.store, self.policies, self.gate)
        prov = self.catalog.create_provider(
            ADMIN, ProviderCreate(name="P1", base_url="https://p1", secret_ref="P1_KEY")
        )
        self.prov_id = prov.id
        price = PriceInput(price_in=Decimal("1"), price_out=Decimal("2"))
        self.fast = self._model("fast", price)
        self.balanced = self._model("balanced", price)
        self.strong = self._model("strong", price)

    def _model(self, name: str, price: PriceInput | None) -> str:
        return self.catalog.create_model(
            ADMIN, ModelCreate(provider_id=self.prov_id, model_name=name, price=price)
        ).id

    def draft(self, name: str = "Default") -> PolicyDraft:
        return PolicyDraft(
            name=name,
            rules=[
                RoutingRule(difficulty="easy", primary_model=self.fast, fallback_models=(self.balanced,)),
                RoutingRule(difficulty="medium", primary_model=self.balanced, fallback_models=(self.strong,)),
                RoutingRule(difficulty="hard", primary_model=self.strong, fallback_models=(self.balanced,)),
            ],
        )

    def passing_report(self, version, **overrides) -> GateReport:
        fields = dict(
            evaluation_run_id=f"eval_{version.version}",
            kind="regression",
            run_status="completed",
            status="pass",
            policy_version=version.version,
            config_hash=version.snapshot.config_hash,
            dataset_version="heldout_v1",
            held_out=True,
            criteria_version="criteria_v1",
            valid_until=NOW + timedelta(days=1),
        )
        fields.update(overrides)
        report = GateReport(**fields)
        self.gate.add(report)
        return report

    def activate(self, actor, version, run_id=None, confirm=True):
        return self.activation.activate(
            actor, version.policy_id,
            ActivateRequest(version=version.version, evaluation_run_id=run_id or f"eval_{version.version}", confirm=confirm, reason="Xác nhận cấu hình fixture"),
        )


@pytest.fixture
def env():
    return Env()


def reason(excinfo) -> str:
    return excinfo.value.details["reason"]


# ── Story 1: catalog ──


@pytest.mark.parametrize("value", [None, 128, 131072])
def test_policy_input_limit_accepts_null_and_positive_integers(value):
    assert PolicyConstraints(max_input_tokens=value).max_input_tokens == value


@pytest.mark.parametrize("value", [0, -1, 127, "4096", 128.0, True])
def test_policy_input_limit_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="max_input_tokens"):
        PolicyConstraints(max_input_tokens=value)


def test_cloning_and_versioning_preserve_the_input_limit(env):
    original = env.policies.create_policy(
        ADMIN, env.draft().model_copy(update={"constraints": PolicyConstraints(max_input_tokens=4096)}),
    )
    app_draft = bootstrap_candidate("app_limits", original)
    assert app_draft.application_id == "app_limits"
    assert app_draft.constraints.max_input_tokens == 4096
    copy = env.policies.create_policy(ADMIN, app_draft)
    revised = env.policies.update_policy(ADMIN, copy.policy_id, PolicyUpdate(name="Renamed"))
    assert revised.snapshot.constraints.max_input_tokens == 4096


def test_input_limit_keeps_legacy_snapshot_hash_and_hashes_explicit_limit(env):
    draft = PolicyDraft(
        name="Input limit hash fixture", rules=[RoutingRule(difficulty="easy", primary_model="fixture_model")],
    )
    legacy_hash = "c368ab869c90aef7fa4e403e213a9e10c5256c4c61b4d4b4833bed5a56cb6258"
    snapshot = env.policies.preview_draft(draft)
    assert snapshot.config_hash == legacy_hash
    saved = snapshot.model_dump(mode="json")
    assert "max_input_tokens" not in saved["constraints"]
    restored = PolicySnapshot.model_validate(saved)
    assert restored.config_hash == legacy_hash
    assert restored.constraints.max_input_tokens is None
    explicit = draft.model_copy(update={"constraints": PolicyConstraints(max_input_tokens=4096)})
    assert env.policies.preview_draft(explicit).config_hash != legacy_hash


def test_disabled_or_misconfigured_models_are_not_candidates(env):
    no_price = env._model("no_price", None)
    env.catalog.update_model(ADMIN, env.balanced, ModelUpdate(enabled=False))
    candidates = env.catalog.routing_candidates()
    assert env.fast in candidates and env.strong in candidates
    assert env.balanced not in candidates  # bị tắt
    assert no_price not in candidates  # thiếu giá → cấu hình không hợp lệ
    assert env.catalog.model_issue("missing") == "MODEL_NOT_FOUND"


def test_provider_disable_removes_its_models(env):
    env.catalog.update_provider(ADMIN, env.prov_id, ProviderUpdate(status="disabled"))
    assert env.catalog.routing_candidates() == []


def test_price_lookup_uses_effective_from(env):
    later = NOW + timedelta(days=1)
    env.catalog.update_model(
        ADMIN, env.fast,
        ModelUpdate(price=PriceInput(price_in=Decimal("9"), price_out=Decimal("9"), effective_from=later)),
    )
    model = env.store.models[env.fast]
    assert env.catalog.current_price(model, NOW).price_in == Decimal("1")
    assert env.catalog.current_price(model, later).price_in == Decimal("9")


def test_catalog_revision_with_pinned_prices_still_checks_provider_binding(env):
    provider = env.store.providers[env.prov_id]
    original = env.store.models[env.fast]
    snapshot = env.policies.create_policy(ADMIN, env.draft()).snapshot
    pinned = next(model for model in snapshot.models if model.id == env.fast)
    assert pinned.catalog_revision == catalog_revision(provider, original)
    updated = env.catalog.update_model(ADMIN, env.fast, ModelUpdate(
        price=PriceInput(price_in=Decimal("9"), price_out=Decimal("9"), effective_from=NOW + timedelta(days=1)),
    ))
    assert pinned.catalog_revision != catalog_revision(provider, updated)
    assert pinned.catalog_revision == catalog_revision(provider, updated, prices=pinned.prices)

    rebound = env.catalog.update_provider(ADMIN, provider.id, ProviderUpdate(base_url="https://new-provider.test"))
    assert pinned.catalog_revision != catalog_revision(rebound, updated, prices=pinned.prices)


def test_policy_validation_accepts_pre_jev_revision_for_unchanged_catalog(env):
    model = env.store.models[env.fast].model_copy(update={
        "display_name": None, "description": None, "metadata_source": None, "metadata_updated_at": None,
    })
    env.store.models[model.id] = model
    provider = env.store.providers[model.provider_id]
    record = env.policies.create_policy(ADMIN, env.draft())
    legacy_models = tuple(
        pinned.model_copy(update={"catalog_revision": pre_jev_catalog_revision(provider, model)})
        if pinned.id == model.id else pinned
        for pinned in record.snapshot.models
    )
    env.store.versions[record.version] = record.model_copy(update={
        "snapshot": record.snapshot.model_copy(update={"models": legacy_models}),
    })

    assert env.policies.validate(ADMIN, record.policy_id).valid

    env.store.models[model.id] = model.model_copy(update={"context_limit": 8192})
    result = env.policies.validate(ADMIN, record.policy_id)
    assert not result.valid
    assert {issue.code for issue in result.issues} == {"CATALOG_REVISION_CHANGED"}


def test_shared_routing_catalog_failure_keeps_draft_and_all_app_assignments(env):
    draft = PolicyDraft(
        name="Shared routing", scope="shared", smart_routing={"allowed_model_ids": [env.fast]},
    )
    record = env.policies.create_policy(ADMIN, draft)
    env.catalog.update_model(ADMIN, env.fast, ModelUpdate(enabled=False))
    request = SharedPolicyDeployRequest(
        version=record.version, application_ids=["app_a", "app_b"], confirm=True,
        reason="Apply shared routing to both applications",
    )
    with pytest.raises(PolicyError) as error:
        env.activation.deploy(ADMIN, record.policy_id, request, frozenset(request.application_ids))
    assert error.value.code == "VALIDATION_ERROR"
    assert env.store.versions[record.version].published_at is None
    assert env.store.app_active_versions == {}
    assert env.store.activations == []


def test_secret_never_exposed_to_engineer_and_raw_keys_rejected(env):
    public = env.catalog.list_public_models()
    dumped = " ".join(m.model_dump_json() for m in public)
    assert "P1_KEY" not in dumped and "https://p1" not in dumped
    with pytest.raises(ValueError):
        ProviderCreate(name="X", base_url="u", secret_ref="sk-live-abc123")
    with pytest.raises(PolicyError) as exc:
        env.catalog.list_providers(ENGINEER)
    assert exc.value.status == 403


# ── Story 2: policy + validate ──


def test_valid_policy_passes_and_active_policy_untouched_by_edits(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    assert env.policies.validate(ADMIN, v1.policy_id).valid
    env.passing_report(v1)
    env.activate(ADMIN, v1)

    v2 = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(name="Edited"))
    assert v2.version != v1.version
    assert env.policies.validate(ADMIN, v1.policy_id, v2.version).valid
    assert env.activation.get_active_snapshot().version == v1.version


@pytest.mark.parametrize(
    "setup,code",
    [
        ("missing", "MODEL_NOT_FOUND"),
        ("disabled", "MODEL_DISABLED"),
    ],
)
def test_validate_reports_bad_model_refs_with_path(env, setup, code):
    draft = env.draft()
    if setup == "missing":
        draft.rules[0] = RoutingRule(difficulty="easy", primary_model="ghost", fallback_models=(env.balanced,))
    else:
        env.catalog.update_model(ADMIN, env.fast, ModelUpdate(enabled=False))
    v = env.policies.create_policy(ADMIN, draft)
    result = env.policies.validate(ADMIN, v.policy_id)
    assert not result.valid
    issue = next(i for i in result.issues if i.code == code)
    assert issue.path == "rules[0].primary_model"


def test_validate_reports_missing_route_and_no_fallback(env):
    draft = PolicyDraft(
        name="Thin",
        rules=[
            RoutingRule(difficulty="easy", primary_model=env.fast),
            RoutingRule(difficulty="medium", primary_model=env.balanced, fallback_models=(env.strong,)),
        ],
    )
    result = env.policies.validate(ADMIN, env.policies.create_policy(ADMIN, draft).policy_id)
    codes = {(i.code, i.path) for i in result.issues}
    assert ("NO_FALLBACK_AVAILABLE", "rules[0].fallback_models") in codes
    assert ("ROUTE_MISSING", "rules[default/hard]") in codes


def test_global_fallback_unavailable_is_reported(env):
    draft = env.draft()
    draft.on_exhausted = "global_fallback"
    result = env.policies.validate(ADMIN, env.policies.create_policy(ADMIN, draft).policy_id)
    assert "GLOBAL_FALLBACK_UNAVAILABLE" in {i.code for i in result.issues}


def test_rule_rejects_duplicate_models():
    with pytest.raises(ValueError):
        RoutingRule(difficulty="easy", primary_model="a", fallback_models=("a",))


def test_engineer_cannot_write_policy(env):
    with pytest.raises(PolicyError) as exc:
        env.policies.create_policy(ENGINEER, env.draft())
    assert exc.value.status == 403


# ── Story 3: activate / rollback ──


def test_activation_rejections(env):
    v = env.policies.create_policy(ADMIN, env.draft())
    pid = v.policy_id

    with pytest.raises(PolicyError) as e:  # ngoài quyền
        env.activation.activate(ENGINEER, pid, ActivateRequest(version=v.version, evaluation_run_id="x", confirm=True, reason="Xác nhận cấu hình fixture"))
    assert e.value.status == 403

    with pytest.raises(PolicyError) as e:  # thiếu bằng chứng
        env.activate(ADMIN, v, run_id="nope")
    assert reason(e) == "EVIDENCE_MISSING"

    env.passing_report(v, status="fail")
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v)
    assert reason(e) == "EVIDENCE_FAILED"

    env.passing_report(v, status="insufficient_data")
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v)
    assert reason(e) == "EVIDENCE_INSUFFICIENT"

    env.passing_report(v, run_status="running")
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v)
    assert reason(e) == "EVIDENCE_RUN_INCOMPLETE"

    env.passing_report(v, valid_until=NOW - timedelta(seconds=1))
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v)
    assert reason(e) == "EVIDENCE_EXPIRED"

    env.passing_report(v, held_out=False)
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v)
    assert reason(e) == "EVIDENCE_NOT_HELD_OUT"

    env.passing_report(v, kind="benchmark")
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v)
    assert reason(e) == "EVIDENCE_NOT_REGRESSION"

    env.passing_report(v)
    with pytest.raises(PolicyError) as e:  # thiếu xác nhận
        env.activate(ADMIN, v, confirm=False)
    assert reason(e) == "CONFIRMATION_REQUIRED"
    assert env.activation.get_active_snapshot() is None  # chưa gì được áp dụng


def test_evidence_for_other_version_or_edited_config_is_rejected(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    env.passing_report(v1)
    v2 = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(uncertain_difficulty="hard"))
    assert v1.snapshot.config_hash != v2.snapshot.config_hash

    with pytest.raises(PolicyError) as e:  # sửa sau khi chạy gate → báo cáo v1 không dùng cho v2
        env.activation.activate(
            ADMIN, v1.policy_id,
            ActivateRequest(version=v2.version, evaluation_run_id=f"eval_{v1.version}", confirm=True, reason="Xác nhận cấu hình fixture"),
        )
    assert reason(e) == "EVIDENCE_VERSION_MISMATCH"

    env.passing_report(v2, config_hash="0" * 64)  # đúng version, sai hash cấu hình
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v2)
    assert reason(e) == "EVIDENCE_VERSION_MISMATCH"


def test_activate_then_rollback_records_version_and_actor(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    v2 = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(name="v2"))
    env.passing_report(v1)
    env.passing_report(v2)

    first = env.activate(ADMIN, v1)
    assert (first.action, first.version, first.previous_version, first.actor_id) == ("activate", v1.version, None, "admin_1")
    second = env.activate(ADMIN2, v2)
    assert (second.action, second.previous_version, second.actor_id) == ("activate", v1.version, "admin_2")

    back = env.activate(ADMIN, v1)  # khôi phục = cùng luồng, cần bằng chứng hợp lệ
    assert (back.action, back.previous_version) == ("rollback", v2.version)
    assert env.activation.get_active_snapshot().version == v1.version
    assert [a.action for a in env.store.audit if a.action.startswith("policy.") and "." in a.action][-3:] == [
        "policy.activate", "policy.activate", "policy.rollback",
    ]

    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v1)
    assert reason(e) == "ALREADY_ACTIVE"


def test_rollback_blocked_when_catalog_no_longer_supports_version(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    env.passing_report(v1)
    env.catalog.update_model(ADMIN, env.strong, ModelUpdate(enabled=False))
    with pytest.raises(PolicyError) as e:
        env.activate(ADMIN, v1)
    assert e.value.code == "VALIDATION_ERROR"
    assert e.value.details["issues"]


def test_in_flight_request_keeps_snapshot_after_activation_change(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    v2 = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(name="v2"))
    env.passing_report(v1)
    env.passing_report(v2)
    env.activate(ADMIN, v1)
    held = env.activation.get_active_snapshot()  # F01 chụp ở đầu request
    env.activate(ADMIN, v2)
    assert held.version == v1.version
    assert env.activation.get_active_snapshot().version == v2.version
    assert env.activation.get_candidate_snapshot(v1.version).config_hash == held.config_hash


def test_concurrent_activations_leave_one_consistent_state(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    v2 = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(name="v2"))
    env.passing_report(v1)
    env.passing_report(v2)

    outcomes: list = []

    def go(actor, version):
        try:
            outcomes.append(env.activate(actor, version))
        except PolicyError as exc:  # pragma: no cover - không kỳ vọng xảy ra
            outcomes.append(exc)

    threads = [threading.Thread(target=go, args=(ADMIN, v1)), threading.Thread(target=go, args=(ADMIN2, v2))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    history = env.store.activations
    assert len(history) == 2
    assert history[0].previous_version is None
    assert history[1].previous_version == history[0].version  # chuỗi lịch sử liền mạch
    assert env.store.active_version == history[1].version


# ── F01-07: loại lỗi được fallback ──


def test_fallback_errors_default_persist_across_versions_and_change_the_hash(env):
    v1 = env.policies.create_policy(ADMIN, env.draft())
    assert v1.snapshot.fallback_on == ("timeout", "rate_limited", "server_error", "connection", "auth")

    v2 = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(fallback_on=("connection", "timeout")))
    assert v2.snapshot.fallback_on == ("timeout", "connection")
    assert v2.snapshot.config_hash != v1.snapshot.config_hash
    assert env.policies.validate(ADMIN, v1.policy_id, v2.version).valid

    # PATCH bỏ trống thì kế thừa; đổi thứ tự khai báo không đổi cấu hình.
    renamed = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(name="renamed"))
    assert renamed.snapshot.fallback_on == v2.snapshot.fallback_on
    assert renamed.snapshot.config_hash == v2.snapshot.config_hash
    reordered = env.policies.update_policy(ADMIN, v1.policy_id, PolicyUpdate(fallback_on=("timeout", "connection")))
    assert reordered.snapshot.config_hash == v2.snapshot.config_hash
    assert env.policies.matches_catalog(reordered.snapshot)


@pytest.mark.parametrize(("fallback_on", "code"), [
    ((), "FALLBACK_ERRORS_EMPTY"), (("timeout", "timeout"), "DUPLICATE_FALLBACK_ERROR"),
])
def test_validate_reports_unusable_fallback_error_list(env, fallback_on, code):
    version = env.policies.create_policy(ADMIN, env.draft().model_copy(update={"fallback_on": fallback_on}))
    result = env.policies.validate(ADMIN, version.policy_id, version.version)
    assert not result.valid
    assert [(issue.code, issue.path) for issue in result.issues] == [(code, "fallback_on")]


@pytest.mark.parametrize("kind", ["bad_request", "content", "unknown"])
def test_terminal_error_kinds_cannot_be_configured(env, kind):
    with pytest.raises(ValueError, match="fallback_on"):
        PolicyDraft.model_validate(env.draft().model_dump() | {"fallback_on": [kind]})


def test_snapshot_saved_before_the_field_reads_the_default(env):
    version = env.policies.create_policy(ADMIN, env.draft())
    saved = version.snapshot.model_dump(mode="json", exclude={"fallback_on"})
    loaded = PolicySnapshot.model_validate(saved)
    assert loaded.fallback_on == version.snapshot.fallback_on
    assert loaded.config_hash == version.snapshot.config_hash
