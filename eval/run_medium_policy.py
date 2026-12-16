"""Kiểm tra draft `medium -> ưu tiên model mạnh` so với policy cũ và fixed model mạnh.

  draft    tạo ba draft F03 trong bộ nhớ trên app test. Không validate, không kích hoạt.
  offline  tính lại từ ma trận câu trả lời và nhãn đã lưu. Không gọi API.
  live     chạy cùng câu hỏi qua Gateway-LiteLLM (F01) với draft trên app test, lưu request ID và trace.
           Thiếu quyền egress, key, ngân sách hoặc chi phí tối đa vượt trần thì chỉ ghi trạng thái chờ.
           Có P135_F05_EVAL_POSTGRES_URL (database test) thì draft và trace được lưu ở PostgreSQL.
  report   tổng hợp kết quả live đã lưu, kể cả khi chạy chưa hết.
Live dùng đúng logic ràng buộc của ActivePolicyGateway; chỉ nguồn snapshot và catalog là draft trong bộ nhớ.
"""
import argparse
import asyncio
import json
import os
import secrets
import uuid
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from openai import AsyncOpenAI

from eval.guarded import (
    EGRESS_ENV,
    BudgetedClassifier,
    BudgetedProvider,
    BudgetLedger,
    egress_apps,
    max_cost,
    open_ledger,
    usage_cost,
)
from eval.outcomes import Outcome, append_row, build_report, label_state, read_rows
from eval.run_heldout_e2e import OUT as HELDOUT_OUT
from eval.run_heldout_e2e import answer_arms, heldout_cases, score
from eval.run_route_quality import EVIDENCE, load_cases, matrix_arms
from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.applications.playground import RoutingError
from src.core.config import Settings, get_settings
from src.core.db import migrate, open_postgres
from src.gateway.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.gateway.adapters.litellm_provider import GROQ_ENDPOINT, OPENAI_ENDPOINT, input_token_bound
from src.gateway.prompt_classifier import OpenAIPromptClassifier, classifier_reasoning_effort
from src.gateway.prompt_routing import redact_pii
from src.gateway.service import RequestRouting
from src.models.f02 import CallerContext, ChatMessage
from src.models.policy import Actor, ModelCreate, PolicyDraft, PriceInput, ProviderCreate, RoutingRule
from src.observability.adapters.postgres_store import PostgresTraceStore
from src.observability.service import InMemoryTraceStore
from src.policy.adapters.postgres_store import policy_transaction, read_candidate_snapshot
from src.policy.catalog import CatalogService
from src.policy.catalog_verification import CatalogVerifier
from src.policy.service import PolicyService
from src.policy.store import PolicyStore

APP_ID = "app_f05_medium_draft_test"
OUT = Path("eval/results/f05-medium-draft")
DATABASE_ENV = "P135_F05_EVAL_POSTGRES_URL"
CLASSIFIER_MODEL = "gpt-5.4-nano-2026-03-17"
CLASSIFIER_PRICE = (Decimal("0.20"), Decimal("1.25"))
CHEAP_MODEL, STRONG_MODEL = "openai/gpt-oss-120b", "gpt-5.4-mini"
MODEL_TERMS = {CHEAP_MODEL: ("groq", Decimal("0.15"), Decimal("0.60")),
               STRONG_MODEL: ("openai", Decimal("0.75"), Decimal("4.50"))}
MAX_OUTPUT = 1024
STRATEGIES = ("old_policy", "draft_medium_strong", "fixed_strong")
# Thứ tự ưu tiên theo độ khó: (model chính, model dự phòng).
ROUTES = {
    "old_policy": {"easy": (CHEAP_MODEL, STRONG_MODEL), "medium": (CHEAP_MODEL, STRONG_MODEL),
                   "hard": (STRONG_MODEL, CHEAP_MODEL)},
    "draft_medium_strong": {"easy": (CHEAP_MODEL, STRONG_MODEL), "medium": (STRONG_MODEL, CHEAP_MODEL),
                            "hard": (STRONG_MODEL, CHEAP_MODEL)},
    "fixed_strong": {level: (STRONG_MODEL,) for level in ("easy", "medium", "hard")},
}


class DraftOnlyVerifier(CatalogVerifier):
    """Chỉ cho catalog trong bộ nhớ của draft eval. Không xác minh provider và không dùng để kích hoạt."""

    def verify_provider(self, provider) -> None:
        pass

    def verify_model(self, provider, model) -> None:
        pass


def _create_drafts(store: PolicyStore, actor: Actor, suffix: str):
    catalog = CatalogService(lambda _write: nullcontext(store), DraftOnlyVerifier())
    policies = PolicyService(store, catalog)
    providers = {
        vendor: catalog.create_provider(actor, ProviderCreate(
            name=f"eval-{vendor}{suffix}", base_url=url, secret_ref=secret))
        for vendor, url, secret in (("openai", OPENAI_ENDPOINT, "OPENAI_API_KEY"), ("groq", GROQ_ENDPOINT, "GROQ_API_KEY"))
    }
    ids = {
        name: catalog.create_model(actor, ModelCreate(
            provider_id=providers[vendor].id, model_name=name, context_limit=128_000,
            capabilities={"max_output_tokens": MAX_OUTPUT}, price=PriceInput(price_in=price_in, price_out=price_out),
        )).id
        for name, (vendor, price_in, price_out) in MODEL_TERMS.items()
    }
    versions = {}
    for strategy in STRATEGIES:
        rules = [RoutingRule(difficulty=level, primary_model=ids[chain[0]],
                             fallback_models=tuple(ids[name] for name in chain[1:]))
                 for level, chain in ROUTES[strategy].items()]
        versions[strategy] = policies.create_policy(actor, PolicyDraft(
            name=f"{strategy}{suffix}", application_id=APP_ID, rules=rules, uncertain_difficulty="hard",
            constraints={"max_latency_ms": 40_000, "max_cost_per_request_usd": Decimal("0.02")},
        ))
    return versions, ids


def build_drafts():
    """Ba PolicyVersion trên app test trong bộ nhớ, cùng catalog. Không bản nào được kích hoạt."""
    store = PolicyStore()
    versions, ids = _create_drafts(store, Actor(id="usr_eval_admin", role="platform_admin"), "")
    return store, versions, ids


def require_test_database(url: str) -> None:
    name = urlsplit(url).path.lstrip("/")
    if not name.endswith(("_test", "_smoke")):
        raise SystemExit(f"{DATABASE_ENV} phải trỏ database test (tên kết thúc _test hoặc _smoke)")


def build_postgres_drafts(url: str):
    """Lưu app test, catalog và ba draft F03 vào PostgreSQL test. Không validate và không kích hoạt."""
    require_test_database(url)
    migrate(url)
    suffix = f"-{uuid.uuid4().hex[:8]}"
    # Tài khoản chỉ để làm chủ sở hữu dữ liệu test; mật khẩu ngẫu nhiên và không được lưu lại.
    user = PostgresApplicationStore(url).add_user(
        f"f05-eval{suffix}@example.test", secrets.token_urlsafe(24), "platform_admin")
    with open_postgres(url) as connection:
        connection.execute("""
            INSERT INTO applications (id, owner_id, name, description, status)
            VALUES (%s, %s, %s, %s, 'active') ON CONFLICT (id) DO NOTHING
        """, (APP_ID, user.id, "F05 medium draft test", "Synthetic eval application"))
    with policy_transaction(url, write=True) as store:
        versions, ids = _create_drafts(store, Actor(id=user.id, role="platform_admin"), suffix)
    # Đọc lại từ database đúng bản ứng viên đã lưu, như F05 làm với candidate.
    saved = {strategy: read_candidate_snapshot(url, version.policy_id, version.version)
             for strategy, version in versions.items()}
    return saved, ids


def describe(versions: dict, ids: dict[str, str], activated: bool, storage: str) -> dict:
    names = {model_id: name for name, model_id in ids.items()}
    return {
        "application_id": APP_ID, "activated": activated, "storage": storage,
        "policies": {
            strategy: {"policy_id": version.policy_id, "version": version.version,
                       "config_hash": version.snapshot.config_hash,
                       "uncertain_difficulty": version.snapshot.uncertain_difficulty,
                       "rules": {rule.difficulty: [names[rule.primary_model], *(names[m] for m in rule.fallback_models)]
                                 for rule in version.snapshot.rules}}
            for strategy, version in versions.items()
        },
    }


def describe_drafts() -> dict:
    store, versions, ids = build_drafts()
    activated = bool(store.activations or store.active_version or store.app_active_versions)
    return describe(versions, ids, activated, "memory")


# ── offline ──


def routed_model(version, ids: dict[str, str], row: dict) -> str:
    """Tên model chính theo draft F03: nhãn đủ confidence, ngược lại nhãn an toàn của policy."""
    snapshot = version.snapshot
    difficulty = row["difficulty"] if row["status"] == "success" else snapshot.uncertain_difficulty
    primary = snapshot.route("default", difficulty).primary_model
    return next(name for name, model_id in ids.items() if model_id == primary)


def recompute(
    labels: dict[str, dict], arms: dict[str, dict[str, Outcome]], ids_list: list[str], expected: dict[str, str],
) -> dict:
    """`arms` khóa theo tên model. Ca thiếu nhãn là not_run, kể cả với policy cũ và draft."""
    _, versions, ids = build_drafts()
    strategies = {"fixed_strong": arms[STRONG_MODEL]}
    for strategy in ("old_policy", "draft_medium_strong"):
        outcomes = {}
        for case_id in ids_list:
            row = labels.get(case_id)
            state = label_state(row)
            if state in ("not_run", "egress_denied"):
                outcomes[case_id] = Outcome(state, uses_classifier=True)
                continue
            model = routed_model(versions[strategy], ids, row)
            answer = arms[model][case_id]
            cost = Decimal(row["cost_usd"]) if row.get("cost_usd") and row.get("task") is not None else None
            latency = (answer.latency_ms + row["latency_ms"]
                       if answer.latency_ms is not None and row.get("latency_ms") is not None else None)
            outcomes[case_id] = Outcome(answer.status, model, answer.generator_cost, cost, latency,
                                        uses_classifier=True, classifier_fallback=state == "failed")
        strategies[strategy] = outcomes
    labelled_medium = [i for i in ids_list
                       if i in labels and labels[i].get("status") == "success" and labels[i]["difficulty"] == "medium"]
    return build_report(
        strategies, ids_list, bases=("old_policy", "fixed_strong"),
        groups={"expected_medium": [i for i in ids_list if expected[i] == "medium"],
                "classifier_medium": labelled_medium},
        cheap=arms[CHEAP_MODEL], strong=arms[STRONG_MODEL],
    )


def offline(out: Path, heldout_dir: Path = HELDOUT_OUT, cohort_dir: Path = Path("eval/results/f05-route-quality")) -> dict:
    held = heldout_cases()
    held_ids = [case["case_id"] for case in held]
    held_arms = answer_arms(heldout_dir, held_ids)
    matrix = json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))
    cohort_ids = [case["case_id"] for case in load_cases()]
    cohort_arms = matrix_arms(matrix, cohort_ids)
    report = {
        "source": "recomputed_from_stored_answer_matrices; không phải lượt chạy qua Gateway; fallback không được mô phỏng",
        "classifier_model": CLASSIFIER_MODEL,
        "caveat": "Hai tập này đã được xem trước khi viết draft, nên không còn là bằng chứng held-out cho draft.",
        "drafts": describe_drafts(),
        "heldout64": recompute(
            read_rows(heldout_dir / "labels_nano54.jsonl"),
            {CHEAP_MODEL: held_arms["oss120"], STRONG_MODEL: held_arms["mini54"]},
            held_ids, {case["case_id"]: case["difficulty"] for case in held}),
        "confirm48": recompute(
            read_rows(cohort_dir / "labels_nano54.jsonl"),
            {CHEAP_MODEL: cohort_arms["oss120_fixed"], STRONG_MODEL: cohort_arms["mini54_quality_fixed"]},
            cohort_ids, {row["case_id"]: row["expected_difficulty"] for row in matrix["results"]}),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "offline_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


# ── live ──


class RecordingTraceStore:
    """Ghi qua kho trace F04 (PostgreSQL hoặc bộ nhớ) và giữ bản đã lưu để đối chiếu."""

    def __init__(self, inner=None) -> None:
        self.inner = inner or InMemoryTraceStore()
        self.saved: dict = {}

    def save(self, trace):
        record = self.inner.save(trace)
        self.saved[record.id] = record
        return record


class DraftPolicyGateway(ActivePolicyGateway):
    """ActivePolicyGateway đọc draft trong bộ nhớ và giữ tiền cho từng lượt gọi."""

    def __init__(self, settings: Settings, config: ActiveRoutingSettings, traces, *, record,
                 store: PolicyStore | None, ledger: BudgetLedger, classifier=None) -> None:
        super().__init__(settings, config, traces, classifier=classifier)
        self._record = record
        self._store = store
        self._ledger = ledger
        self.last_providers: tuple[BudgetedProvider, ...] = ()

    def _read_snapshot(self, app_id: str):
        return self._record if app_id == self._record.snapshot.application_id else None

    def _read_catalog(self, model_ids: list[str]):
        if self._store is None:  # PostgreSQL: dùng đúng đường đọc catalog của Gateway
            return super()._read_catalog(model_ids)
        models = [self._store.models[model_id] for model_id in model_ids if model_id in self._store.models]
        return [(self._store.providers[m.provider_id], m.model_copy(update={"prices": []})) for m in models]

    async def _resolve(self, caller, messages, at) -> RequestRouting:
        routing = await super()._resolve(caller, messages, at)
        pinned = {model.id: model for model in self._record.snapshot.models}

        def wrap(adapter):
            def terms(model_id: str):
                model = pinned[model_id]
                return (model.price_in, model.price_out), adapter._bindings[model_id].max_output_tokens
            return BudgetedProvider(adapter, self._ledger, terms, app_id=caller.application_id)

        providers = {pid: wrap(adapter) for pid, adapter in routing.providers.items()}
        self.last_providers = tuple(providers.values())
        return RequestRouting(routing.policy, providers, routing.pricing)


def worst_case_cost(cases: list[dict], strategies: tuple[str, ...] = STRATEGIES) -> dict:
    """Chi phí tối đa trước khi chạy: classifier, model chính và fallback đều bị giữ đủ mức dự phòng.

    Gateway không tự retry. Chạy lại ca lỗi (`--retry-errors`) được tính tiếp trên cùng sổ ngân sách.
    """
    probe = BudgetedClassifier(
        OpenAIPromptClassifier(None, CLASSIFIER_MODEL, max_output_tokens=gateway_config(frozenset()).classifier_max_output),
        None, CLASSIFIER_PRICE)
    detail = []
    for case in cases:
        prompt = redact_pii(case["prompt"])
        bound = input_token_bound([{"content": prompt}])
        reserve = {name: max_cost(bound, MAX_OUTPUT, (price_in, price_out))
                   for name, (_, price_in, price_out) in MODEL_TERMS.items()}
        for strategy in strategies:
            classifier = Decimal(0) if strategy == "fixed_strong" else probe.reservation(prompt)
            # Nhãn chưa biết trước nên lấy chuỗi model đắt nhất; fixed gọi đúng một model được chỉ định.
            chains = [ROUTES[strategy]["hard"][:1]] if strategy == "fixed_strong" else ROUTES[strategy].values()
            generation = max(sum(reserve[name] for name in chain) for chain in chains)
            detail.append({"case_id": case["case_id"], "strategy": strategy, "classifier_usd": str(classifier),
                           "generation_and_fallback_usd": str(generation), "total_usd": str(classifier + generation)})
    return {"max_cost_usd": str(sum((Decimal(row["total_usd"]) for row in detail), Decimal(0))), "calls": detail}


def gateway_config(allowed: frozenset[str]) -> ActiveRoutingSettings:
    return ActiveRoutingSettings(
        external_egress_app_ids=",".join(sorted(allowed)), max_input_tokens=2048, default_output_tokens=MAX_OUTPUT,
        max_output_tokens=MAX_OUTPUT, attempt_timeout_ms=15_000, request_timeout_ms=40_000, max_cost_usd=Decimal("0.02"),
        classifier_model=CLASSIFIER_MODEL, classifier_timeout_ms=4000, confidence_threshold=0.6,
        classifier_price_in=CLASSIFIER_PRICE[0], classifier_price_out=CLASSIFIER_PRICE[1],
    )


async def run_live(
    cases: list[dict], out: Path, ledger: BudgetLedger, settings: Settings, client: AsyncOpenAI, *,
    retry_errors: bool = False, pause: float = 1.0, database_url: str | None = None,
) -> str:
    """Chạy xen kẽ ba chiến lược trên từng ca để quota hết giữa chừng vẫn còn cặp đủ dữ liệu."""
    if database_url:
        versions, ids = build_postgres_drafts(database_url)
        store, storage = None, "postgresql"
        settings = settings.model_copy(update={"database_url": database_url})
    else:
        store, versions, ids = build_drafts()
        storage = "memory"
    names = {model_id: name for name, model_id in ids.items()}
    allowed = egress_apps()
    config = gateway_config(allowed)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "drafts_live.jsonl").open("a", encoding="utf-8") as saved:  # mỗi lượt giữ phiên bản của nó
        saved.write(json.dumps(describe(versions, ids, False, storage)) + "\n")
    inner = OpenAIPromptClassifier(client, CLASSIFIER_MODEL, max_output_tokens=config.classifier_max_output,
                                   reasoning_effort=classifier_reasoning_effort(CLASSIFIER_MODEL))
    done = {}
    for strategy in STRATEGIES:
        done[strategy] = {
            case_id for case_id, row in read_rows(out / f"gateway_{strategy}.jsonl").items()
            if row["outcome"] == "success"
            or (row["outcome"] not in ("egress_denied", "budget_stopped") and not retry_errors)}
    consecutive_429 = 0
    for case in cases:
        for strategy in STRATEGIES:
            if case["case_id"] in done[strategy]:
                continue
            classifier = BudgetedClassifier(inner, ledger, CLASSIFIER_PRICE, case_id=case["case_id"], app_id=APP_ID)
            traces = RecordingTraceStore(PostgresTraceStore(database_url) if database_url else None)
            gateway = DraftPolicyGateway(settings, config, traces, record=versions[strategy], store=store,
                                         ledger=ledger, classifier=classifier)
            caller = CallerContext(user_id="usr_eval", role="ai_engineer", application_id=APP_ID, source="dashboard")
            answer, request_id, error = None, None, None
            try:
                response = await gateway.route(
                    caller, [ChatMessage(role="user", content=case["prompt"])], None,
                    model=ids[STRONG_MODEL] if strategy == "fixed_strong" else "auto")
                answer = response["choices"][0]["message"]["content"]
                request_id = response["gateway_metadata"]["request_id"]
            except RoutingError as failure:
                request_id, error = failure.request_id, failure.code
            record = traces.saved.get(request_id)
            usage = classifier.result.usage if classifier.result else None
            attempts = record.attempts if record else ()
            if APP_ID not in allowed:
                outcome = "egress_denied"
            elif answer is not None:
                outcome = "success"
            else:  # hết trần giữa chuỗi retry/fallback: ca chưa hoàn tất, không tính là lỗi provider
                outcome = "budget_stopped" if ledger.exhausted else "provider_error"
            persisted = None
            if database_url and record:
                persisted = traces.inner.find(frozenset({APP_ID}), record.id) == record
            row = {
                "case_id": case["case_id"], "strategy": strategy, "request_id": request_id, "outcome": outcome,
                "error": error, "answer_pass": score(case, answer) if outcome == "success" else None,
                "expected_difficulty": case["difficulty"],
                "difficulty": record.classification.difficulty if record and record.classification else None,
                "confidence": record.classification.confidence if record and record.classification else None,
                "classifier_calls": classifier.calls, "classifier_error": classifier.error,
                "policy_version": record.routing.policy_version if record and record.routing else None,
                "expected_policy_version": versions[strategy].version,
                "config_hash": versions[strategy].snapshot.config_hash,
                "trace_storage": storage, "trace_read_back": persisted,
                "fallback_used": record.fallback_used if record else None,
                "selected_model": names.get(record.routing.selected_model) if record and record.routing else None,
                "actual_model": names.get(record.routing.actual_model) if record and record.routing else None,
                "attempts": [{"model": names.get(a.model_id), "status": a.status} for a in attempts],
                "latency_ms": record.latency_ms if record else None,
                "generator_cost_usd": str(record.estimated_cost_usd)
                if record and record.estimated_cost_usd is not None else None,
                "classifier_cost_usd": str(usage_cost(usage, CLASSIFIER_PRICE)) if usage else None,
            }
            append_row(out / f"gateway_{strategy}.jsonl", row)
            if record:  # metadata của trace F04, không có prompt hay câu trả lời
                with (out / "traces.jsonl").open("a", encoding="utf-8") as saved:
                    saved.write(record.model_dump_json() + "\n")
            if ledger.exhausted:
                print(f"Dừng ở trần chi phí tại ca {case['case_id']} / {strategy}", flush=True)
                return "budget_stopped"
            statuses = {getattr(provider, "last_error", None) for provider in gateway.last_providers}
            consecutive_429 = consecutive_429 + 1 if 429 in statuses or classifier.error == 429 else 0
            if consecutive_429 >= 8 or classifier.error in (401, 403, 404) or statuses & {401, 403, 404}:
                print("Dừng sớm do lỗi provider lặp lại; các ca còn lại chưa chạy", flush=True)
                return "provider_stopped"
            if record:
                await asyncio.sleep(pause)
    return "completed"


def live_report(out: Path, cases: list[dict], heldout_dir: Path = HELDOUT_OUT) -> dict:
    ids = [case["case_id"] for case in cases]
    rows = {strategy: read_rows(out / f"gateway_{strategy}.jsonl") for strategy in STRATEGIES}
    strategies = {}
    for strategy in STRATEGIES:
        outcomes = {}
        uses_classifier = strategy != "fixed_strong"
        for case_id in ids:
            row = rows[strategy].get(case_id)
            if row is None or row["outcome"] == "budget_stopped":
                outcomes[case_id] = Outcome("not_run", uses_classifier=uses_classifier)
                continue
            if row["outcome"] == "success":
                status = "correct" if row["answer_pass"] else "wrong"
            else:
                status = row["outcome"]
            outcomes[case_id] = Outcome(
                status, row["actual_model"] or row["selected_model"],
                Decimal(row["generator_cost_usd"]) if row["generator_cost_usd"] else None,
                Decimal(row["classifier_cost_usd"]) if row["classifier_cost_usd"] else None,
                row["latency_ms"], uses_classifier=uses_classifier,
                classifier_fallback=uses_classifier and row["classifier_error"] is not None)
        strategies[strategy] = outcomes
    # Nhóm strong-only lấy từ ma trận đã lưu: lượt live không gọi model rẻ cho mọi ca.
    stored = answer_arms(heldout_dir, ids)
    report = build_report(
        strategies, ids, bases=("old_policy", "fixed_strong"),
        groups={"expected_medium": [case["case_id"] for case in cases if case["difficulty"] == "medium"]},
        cheap=stored["oss120"], strong=stored["mini54"],
    )
    storage = sorted({row.get("trace_storage", "memory") for by_case in rows.values() for row in by_case.values()})
    report["source"] = "live_gateway_litellm_in_process, không qua HTTP API"
    report["trace_storage"] = storage
    report["strong_only"]["source"] = "stored_heldout_matrix"
    report["verified_medium_requests"] = [
        {key: row.get(key) for key in (
            "case_id", "strategy", "request_id", "difficulty", "confidence", "policy_version", "expected_policy_version",
            "config_hash", "selected_model", "actual_model", "outcome", "fallback_used", "attempts", "trace_storage",
            "trace_read_back", "latency_ms", "generator_cost_usd", "classifier_cost_usd")}
        for strategy in STRATEGIES for row in rows[strategy].values()
        if row["difficulty"] == "medium" and row["request_id"] and row["actual_model"]
    ]
    (out / "live_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def missing_conditions(settings: Settings, budget: Decimal | None) -> list[str]:
    missing = []
    if APP_ID not in egress_apps():
        missing.append(f"quyền egress: {EGRESS_ENV} chưa gồm {APP_ID}")
    for vendor in ("openai", "groq"):
        if not getattr(settings, f"{vendor}_api_key").strip():
            missing.append(f"key provider: thiếu {vendor.upper()}_API_KEY")
    if budget is None:
        missing.append("ngân sách: chưa truyền --budget-usd đã được duyệt")
    return missing


def live_cases(limit: int | None, case_ids: list[str] | None = None) -> list[dict]:
    # Ca medium chạy trước để lượt dừng sớm vẫn có trace medium.
    cases = sorted(heldout_cases(), key=lambda case: (case["difficulty"] != "medium", case["case_id"]))
    if case_ids:
        unknown = set(case_ids) - {case["case_id"] for case in cases}
        if unknown:
            raise SystemExit(f"Không có ca: {sorted(unknown)}")
        cases = [case for case in cases if case["case_id"] in case_ids]
    return cases[:limit]


def preflight(out: Path, cases: list[dict], budget: Decimal) -> tuple[dict, list[str]]:
    """Chi phí tối đa của các lượt còn lại so với phần trần chưa dùng. Không gọi provider."""
    plan = worst_case_cost(cases)
    committed = Decimal(0)
    if (out / "budget_ledger.jsonl").exists():
        committed = open_ledger(out, budget).totals()["committed_usd"]
    done = {(row["case_id"], strategy) for strategy in STRATEGIES
            for row in read_rows(out / f"gateway_{strategy}.jsonl").values() if row["outcome"] == "success"}
    needed = sum((Decimal(call["total_usd"]) for call in plan["calls"]
                  if (call["case_id"], call["strategy"]) not in done), Decimal(0))
    remaining = budget - committed
    plan |= {"budget_usd": str(budget), "committed_usd": str(committed), "remaining_usd": str(remaining),
             "max_cost_of_pending_calls_usd": str(needed), "within_budget": needed <= remaining}
    missing = [] if needed <= remaining else [f"mức dự phòng {needed} USD vượt phần trần còn lại {remaining} USD"]
    return plan, missing


async def _live(args, settings: Settings, cases: list[dict]) -> str:
    ledger = open_ledger(args.output_dir, args.budget_usd)
    async with AsyncOpenAI(api_key=settings.openai_api_key, base_url=OPENAI_ENDPOINT, max_retries=0, timeout=4) as client:
        status = await run_live(cases, args.output_dir, ledger, settings, client, retry_errors=args.retry_errors,
                                database_url=os.environ.get(DATABASE_ENV) or None)
    print(json.dumps({key: str(value) for key, value in ledger.totals().items()}))
    return status


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    live = sub.add_parser("live")
    live.add_argument("--budget-usd", type=Decimal)
    live.add_argument("--retry-errors", action="store_true")
    live.add_argument("--plan-only", action="store_true", help="Chỉ tính chi phí tối đa, không gọi provider")
    report = sub.add_parser("report")
    commands = [sub.add_parser("draft"), sub.add_parser("offline"), live, report]
    for command in commands:
        command.add_argument("--output-dir", type=Path, default=OUT)
    for command in (live, report):
        command.add_argument("--limit", type=int)
        command.add_argument("--case-id", action="append", help="Lặp lại để chọn nhiều ca")
    args = parser.parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.cmd == "draft":
        result = describe_drafts()
        (args.output_dir / "drafts.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    elif args.cmd == "offline":
        result = offline(args.output_dir)
    elif args.cmd == "report":
        result = live_report(args.output_dir, live_cases(args.limit, args.case_id))
    else:
        settings = get_settings()
        cases = live_cases(args.limit, args.case_id)
        missing = missing_conditions(settings, args.budget_usd)
        if args.budget_usd is not None:
            plan, over = preflight(args.output_dir, cases, args.budget_usd)
            (args.output_dir / "preflight.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
            missing += over
            if args.plan_only:
                print(json.dumps({key: value for key, value in plan.items() if key != "calls"}, indent=2))
                return 0 if plan["within_budget"] else 2
        if missing:
            result = {"status": "pending_live_acceptance", "missing": missing, "provider_calls": 0}
        else:
            status = asyncio.run(_live(args, settings, cases))
            live_report(args.output_dir, cases)
            result = {"status": status, "cases": [case["case_id"] for case in cases]}
        (args.output_dir / "live_status.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["status"] == "completed" else 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
