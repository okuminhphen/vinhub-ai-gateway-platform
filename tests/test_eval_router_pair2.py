import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from eval import heldout_operator as operator
from eval.fit_router_v2 import DIMENSIONS, Sample, write_json
from eval.guarded import BudgetLedger
from eval.heldout_dispatch import ProviderPacer
from eval.outcomes import Outcome
from eval.router_pair2 import (
    CHEAP,
    FAMILIES,
    LOCK_SCHEMA,
    LUNA,
    STRONG,
    _artifact,
    _point,
    candidate_lock,
    generator_terms,
    llm_config,
    load_outcomes,
    sha,
)
from eval.router_pair2_selection import (
    COST_FAILED,
    ELIGIBLE,
    QUALITY_FAILED,
    SELECTION_RULE,
    CurvePoint,
    pareto,
    select,
)
from eval.run_router_heldout_final import evaluate
from eval.run_router_pair2_heldout import summarize
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.services.prompt_routing import ProviderCallError, ProviderOutputError, ProviderTimeoutError


def test_dev_strategy_cost_uses_final_successful_usage_only(tmp_path):
    matrix = tmp_path / CHEAP
    ledger = BudgetLedger(matrix / "budget_ledger.jsonl", Decimal(".1"))
    for case_id, actual in (("retried", None), ("retried", ".005"), ("retried", ".000055"), ("failed", ".004")):
        call_id = ledger.reserve(Decimal(".01"), case_id=case_id, kind="generation")
        if actual is not None:
            ledger.settle(call_id, Decimal(actual))
    records = [
        {"case_id": "retried", "outcome": "success", "answer_pass": True,
         "prompt_tokens": 100, "completion_tokens": 10},
        {"case_id": "failed", "outcome": "provider_error", "calls": 1,
         "prompt_tokens": 200, "completion_tokens": 40},
    ]
    (matrix / f"answers_{CHEAP}.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    cases = [{"case_id": row["case_id"], "grading": "tool"} for row in records]

    outcomes, _, _ = load_outcomes(cases, tmp_path, CHEAP)

    assert outcomes["retried"].generator_cost == Decimal(".000055")
    assert outcomes["failed"].generator_cost == 0
    assert sum(item.generator_cost for item in outcomes.values()) == Decimal(".000055")


def result(case, strategy, status, usd, ms, strong=False, router_ms=0):
    return {"case_number": case, "strategy": strategy, "status": status, "usd": usd,
            "router_usd": "0", "latency_ms": ms, "router_ms": router_ms, "selected_strong": strong}


def test_random_50_uses_expected_measurements_from_fixed_pair():
    rows = [
        result(1, "fixed_cheap", "correct", ".01", 100),
        result(1, "fixed_strong", "wrong", ".10", 300, True),
        result(2, "fixed_cheap", "wrong", ".02", 200),
        result(2, "fixed_strong", "correct", ".20", 400, True),
    ]

    summary = summarize(rows, 2)

    random = summary["random_50"]
    assert random["correct"] == 1
    assert Decimal(random["cost_usd"]) == Decimal(".165")
    assert random["strong_share_pct"] == 50
    assert random["latency"] == {"p50_ms": 200, "p95_ms": 400, "coverage": 2.0}
    assert summary["oracle"]["correct"] == 2
    assert Decimal(summary["oracle"]["cost_usd"]) == Decimal(".21")


def test_random_same_share_uses_each_router_share_and_paired_outcomes():
    rows = [
        result(case, strategy, status, ".10" if strong else ".01", 200 if strong else 100, strong)
        for case in range(1, 5)
        for strategy, status, strong in (
            ("fixed_cheap", "wrong", False), ("fixed_strong", "correct", True),
            ("llm_luna", "correct" if case == 1 else "wrong", case == 1),
        )
    ]

    summary = summarize(rows, 4)

    baseline = summary["random_same_share/llm_luna"]
    assert baseline["strong_share_pct"] == 25
    assert baseline["correct"] == 1
    assert Decimal(baseline["cost_usd"]) == Decimal(".13")
    assert summary["llm_luna"]["bootstrap_vs_random_same_share"] == [-.25, .5]


def test_random_share_one_third_preserves_full_cost_coverage():
    rows = [
        result(case, strategy, "correct", ".10" if strong else ".01", 200 if strong else 100, strong)
        for case in range(1, 4)
        for strategy, strong in (("fixed_cheap", False), ("fixed_strong", True), ("rules_only", case == 1))
    ]

    baseline = summarize(rows, 3)["random_same_share/rules_only"]

    assert baseline["cost_cases"] == 3
    assert Decimal(baseline["cost_usd"]) == Decimal(".12")
    assert baseline["cost_pct_strong"] == 40


def test_router_latency_is_reported_separately_and_absence_is_not_zero():
    rows = [
        result(1, "fixed_cheap", "wrong", ".01", 100),
        result(1, "fixed_strong", "correct", ".10", 200, True),
        result(1, "llm_luna", "correct", ".11", 240, True, 40),
        result(1, "embedding_best", "correct", ".11", None, True, None),
    ]

    summary = summarize(rows, 1)

    assert summary["llm_luna"]["latency"]["p95_ms"] == 240
    assert summary["llm_luna"]["router_latency"]["p95_ms"] == 40
    assert summary["embedding_best"]["latency"] == {"p50_ms": None, "p95_ms": None, "coverage": 0.0}
    assert summary["embedding_best"]["router_latency"]["p95_ms"] is None


def test_dev_selection_uses_inclusive_gates_and_prefers_lower_cost_on_tie():
    strong = CurvePoint(90, 100, 1)
    points = [CurvePoint(90, 66, 1), CurvePoint(90, 50, 0), CurvePoint(86, 40, .2),
              CurvePoint(87, 65, .5), CurvePoint(87, 64, .4)]

    assert select(points[:4], strong, 100) == (3, ELIGIBLE)
    assert select(points, strong, 100) == (4, ELIGIBLE)


def test_router_fees_qualify_cost_and_fallback_prefers_accuracy_inside_cap():
    cheap = Outcome("wrong", CHEAP, Decimal(".30"))
    strong_result = Outcome("correct", STRONG, Decimal("1"))
    samples = [Sample(str(i), str(i), "synthetic", cheap, strong_result) for i in range(2)]
    routes = [True, False]
    strong = _point(samples, [True, True], [Decimal(0)] * 2)
    affordable = _point(samples, routes, [Decimal(0)] * 2)
    over_cap = _point(samples, routes, [Decimal(".01"), Decimal(0)])

    assert select([over_cap, affordable], strong, 2) == (1, QUALITY_FAILED)
    assert select([over_cap], strong, 2) == (0, COST_FAILED)


def test_pareto_marks_equal_points_and_excludes_dominated_and_unknown_cost():
    points = [CurvePoint(10, 1, .1), CurvePoint(10, 2, .2), CurvePoint(11, 2, .3),
              CurvePoint(11, 2, .4), CurvePoint(12, None, .5), CurvePoint(8, 1, .1)]

    assert pareto(points) == [True, False, True, True, False, False]


@pytest.fixture
def pair2_artifacts(tmp_path):
    outcomes = Outcome("correct", CHEAP), Outcome("correct", STRONG)
    samples = [Sample("fixture", "test", "A synthetic development prompt", *outcomes,
                      vector=(1.0,) + (0.0,) * (DIMENSIONS - 1), embedding_tokens=5)]
    configs = ({"kind": "logistic", "threshold": .5, "k": None}, llm_config(LUNA, .65),
               {"kind": "knn", "threshold": .5, "k": 1})
    directory = tmp_path / operator.PAIR2_ARTIFACTS.name
    directory.mkdir()
    selected = {}
    for family, config in zip(FAMILIES, configs, strict=True):
        path = directory / f"{family}.json"
        write_json(path, _artifact(family, config, samples))
        selected[family] = {"config": config, "sha256": sha(path), "selection_status": ELIGIBLE}
    write_json(directory / "report.json", {"cohort": 1, "input_cases": 1, "selected": selected,
                                          "judge": "none", "reference_scorer": "reference-v2",
                                          "selection_rule": SELECTION_RULE})
    return directory


def test_lock_pins_actual_pair_prices_and_disallows_artifact_changes(pair2_artifacts):
    locked = candidate_lock(pair2_artifacts)

    assert locked["schema"] == LOCK_SCHEMA
    assert locked["cheap"] == CHEAP and locked["strong"] == STRONG
    assert locked["generator_prices"][CHEAP] == ["0.30", "2.50"]
    assert locked["judge"] == "none" and locked["reference_scorer"] == "reference-v2"
    assert locked["families"]["llm_luna"]["config"]["model"] == "gpt-6-luna"
    path = pair2_artifacts / "llm_luna.json"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Artifact does not match"):
        candidate_lock(pair2_artifacts)


def test_lock_rejects_incomplete_dev_coverage(pair2_artifacts):
    path = pair2_artifacts / "report.json"
    report = json.loads(path.read_bytes())
    report["input_cases"] = 2
    path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(ValueError, match="full dev cohort"):
        candidate_lock(pair2_artifacts)


def test_lock_records_candidate_outside_margin_for_heldout(pair2_artifacts):
    path = pair2_artifacts / "report.json"
    report = json.loads(path.read_bytes())
    report["selected"]["llm_luna"]["selection_status"] = QUALITY_FAILED
    path.write_text(json.dumps(report), encoding="utf-8")

    locked = candidate_lock(pair2_artifacts)

    assert locked["families"]["llm_luna"]["selection_status"] == QUALITY_FAILED
    assert locked["selection_rule"] == SELECTION_RULE


def test_pair2_lock_rejects_a_report_with_old_selection_rule(pair2_artifacts):
    path = pair2_artifacts / "report.json"
    report = json.loads(path.read_bytes())
    del report["selection_rule"]
    path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(ValueError, match="N1 selection rule"):
        candidate_lock(pair2_artifacts)


def test_preflight_accepts_pair2_lock_and_leaves_fake_file_unopened(pair2_artifacts, monkeypatch):
    root = pair2_artifacts.parent
    worktree = root / "worktree"
    worktree.mkdir()
    lock = root / "heldout-candidate-pair2.json"
    write_json(lock, candidate_lock(pair2_artifacts))
    fake = root.parent / "no-pair2-test-file.jsonl"
    (root / ".env").write_text(
        "OPENAI_API_KEY=fixture-openai\nGEMINI_API_KEY=fixture-gemini\nDATABASE_URL=postgresql://localhost/p135_test\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(worktree)
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk,pilot_cskh")
    monkeypatch.setattr(operator, "require_egress_app", lambda *args: None)
    def probe_only(command, **kwargs):
        assert command[3] == "preflight"
        assert str(fake) not in command and "--sealed-test" not in command
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(operator.subprocess, "run", probe_only)
    assert operator.main(["--main-repo", str(root), "--sealed-path", str(fake), "--expected-sha256", "f" * 64,
                          "--budget-usd", "1", "--candidate-lock", str(lock), "--preflight-only"]) == 0


async def test_pair2_charges_luna_as_classifier_and_keeps_flash_lite_generator(pair2_artifacts, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk")
    usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)
    calls = []

    async def classify(**options):
        calls.append(options["model"])
        response = '{"task_type":"conversion","difficulty":"easy","confidence":0.95}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=response))], usage=usage)

    class Generator:
        async def invoke(self, model, payload):
            calls.append(model)
            return ProviderCompletion('{"result":2}', usage)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=classify)))
    ledger = BudgetLedger(pair2_artifacts / "ledger.jsonl", Decimal(".1"))
    row = {"app_id": "pilot_it_helpdesk", "grading": "json", "prompt": "A synthetic prompt", "answer": {"result": 2}}
    metrics = await evaluate(row, 1, "llm_luna", candidate_lock(pair2_artifacts), None, ledger,
                             Generator(), client, {}, pair2_terms=generator_terms)

    assert calls == ["gpt-6-luna", CHEAP]
    assert metrics["status"] == "correct"
    assert Decimal(metrics["router_usd"]) == Decimal(".000015")
    assert Decimal(metrics["usd"]) == Decimal(".000070")
    assert metrics["latency_ms"] >= metrics["router_ms"] >= 0


@pytest.mark.parametrize("has_usage", [False, True])
async def test_pair2_heldout_excludes_generator_error_and_reservation(pair2_artifacts, monkeypatch, has_usage):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk")
    ledger = BudgetLedger(pair2_artifacts / "ledger.jsonl", Decimal(".1"))
    case = {"app_id": "pilot_it_helpdesk", "grading": "json", "prompt": "Test input", "answer": {"result": 2}}

    class Generator:
        async def invoke(self, model, payload):
            if has_usage:
                usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)
                raise ProviderOutputError("empty_completion", usage)
            raise ProviderTimeoutError

    metrics = await evaluate(case, 1, "fixed_cheap", candidate_lock(pair2_artifacts), None, ledger,
                             Generator(), None, {}, pair2_terms=generator_terms)

    assert metrics["status"] == "provider_error"
    assert Decimal(metrics["usd"]) == 0
    assert Decimal(metrics["error_retry_usd"]) == (Decimal(".000055") if has_usage else 0)
    assert bool(Decimal(metrics["pending_usd"])) is not has_usage
@pytest.mark.parametrize("persistent", [False, True])
async def test_pair2_retries_before_router_can_fall_back(pair2_artifacts, monkeypatch, persistent):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk")
    ledger = BudgetLedger(pair2_artifacts / "retry-ledger.jsonl", Decimal("1"))
    usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)
    calls = []

    async def classify(**options):
        calls.append(options["model"])
        if len(calls) == 1 or persistent:
            raise ProviderCallError("rate_limited", status_code=429)
        response = '{"task_type":"conversion","difficulty":"easy","confidence":0.99}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=response))], usage=usage)

    class Generator:
        async def invoke(self, model, payload):
            calls.append(model)
            return ProviderCompletion('{"result":2}', usage)

    async def sleep(_):
        pass

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=classify)))
    pacer = ProviderPacer({"gemini": 6.5, "openai": .7}, sleep=sleep)
    row = {"app_id": "pilot_it_helpdesk", "grading": "json", "prompt": "Synthetic prompt", "answer": {"result": 2}}
    result = await evaluate(row, 1, "llm_luna", candidate_lock(pair2_artifacts), None, ledger,
                            Generator(), client, {}, pair2_terms=generator_terms, pacer=pacer)
    assert ledger.totals()["pending_calls"] == 0
    if persistent:
        assert calls == ["gpt-6-luna"] * 6
        assert result["status"] == "provider_error" and not result["fallback"] and not result["selected_strong"]
        assert pacer.retries == {"llm_luna": {"openai": 5}}
    else:
        assert calls == ["gpt-6-luna", "gpt-6-luna", CHEAP]
        assert result["status"] == "correct" and not result["fallback"]
        assert pacer.retries == {"llm_luna": {"openai": 1}}
@pytest.mark.parametrize("grading", ["json", "tool", "error"])
async def test_pair2_shares_each_prepared_turn_and_its_measurements(pair2_artifacts, monkeypatch, grading):
    from eval.heldout_dispatch import SharedGeneration

    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk")
    ledger = BudgetLedger(pair2_artifacts / "shared-ledger.jsonl", Decimal(1))
    lock = candidate_lock(pair2_artifacts)
    usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)
    sent = []
    now = 0
    tool_call = {"name": "lookup_record", "arguments": {"record_id": "IT-999"}}

    class Generator:
        async def invoke(self, model, payload):
            nonlocal now
            assert model == CHEAP
            sent.append(payload)
            now += .2
            if grading == "error":
                raise ProviderCallError("server_error", status_code=503, usage=usage)
            content = json.dumps(tool_call) if grading == "tool" and len(sent) == 1 else '{"result":2}'
            return ProviderCompletion(content, usage)

    async def classify(**options):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content='{"task_type":"conversion","difficulty":"easy","confidence":0.99}'))], usage=usage)

    async def sleep(_):
        pass

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=classify)))
    pacer = ProviderPacer({"gemini": 6.5, "openai": .7}, sleep=sleep)
    shared = SharedGeneration(clock=lambda: now)
    row = {"app_id": "pilot_it_helpdesk", "domain": "it-helpdesk", "grading": "tool" if grading == "tool" else "json",
           "prompt": "Fixture", "answer": {"result": 2}, "calls": [tool_call]}
    kwargs = {"pair2_terms": generator_terms, "pacer": pacer, "shared": shared}
    fixed = await evaluate(row, 1, "fixed_cheap", lock, None, ledger, Generator(), client, {}, **kwargs)
    routed = await evaluate(row, 1, "llm_luna", lock, None, ledger, Generator(), client, {}, **kwargs)
    turns = 2 if grading == "tool" else 1
    assert len(sent) == turns and ledger.totals()["calls"] == turns + 1
    assert routed["generation_reuses"] == turns and fixed["generation_reuses"] == 0
    assert fixed["status"] == routed["status"] == ("provider_error" if grading == "error" else "correct")
    assert Decimal(fixed["usd"]) == turns * Decimal(".000055")
    assert Decimal(routed["usd"]) == Decimal(fixed["usd"]) + Decimal(".000015")
    assert fixed["latency_ms"] == turns * 200
    assert routed["latency_ms"] == pytest.approx(turns * 200 + routed["router_ms"], abs=.002)
    assert fixed["attempt_errors"] == routed["attempt_errors"]

@pytest.fixture
def pair2_publication(tmp_path, pair2_artifacts):
    from eval.heldout_rate_preflight import GENERATION_MODE
    from eval.heldout_runs import PAIR2_SCHEMA
    from eval.router_pair2_metrics import STRATEGIES

    digest = "4" * 64
    source = tmp_path / "raw"
    run = source / digest
    run.mkdir(parents=True)
    rows = [
        {"case_number": 1, "strategy": strategy, "status": "correct",
         "usd": None if strategy == "llm_luna" else ".01", "router_usd": "0",
         "latency_ms": 700, "router_ms": 100, "selected_strong": strategy != "fixed_cheap"}
        for strategy in STRATEGIES
    ]
    report = {
        "schema": PAIR2_SCHEMA, "test_sha256": digest, "automatic_cases": 1, "finish_status": "completed",
        "measurements": len(rows), "provider_errors": 0, "generation_mode": GENERATION_MODE,
        "provider_calls_by_model": {CHEAP: 1, STRONG: 1},
        "generation_reuses_by_strategy": dict.fromkeys(STRATEGIES, 1),
        "attempt": 2, "void_record": f"eval/results/heldout-final-void/{digest}-1/VOID.json",
        "candidate_lock_sha256": "9" * 64, "candidate": candidate_lock(pair2_artifacts),
        "metrics": summarize(rows, 1),
        "ledger": {"settled_usd": "0.02", "pending_usd": "0", "pending_calls": "0",
                   "committed_usd": "0.02", "calls": "2"},
        "overhead": {
            "retry_counts": {s: {"gemini": 0, "openai": 0} for s in STRATEGIES},
            "pause_s": {"gemini": 6.5, "openai": .7}, "error_retry_usd": "0E-7", "pending_usd": "0",
        },
    }
    (run / "progress.jsonl").write_text('{"response":"private fixture"}', encoding="utf-8")
    return digest, source, report


def test_publish_pair2_accepts_attempt_two_and_copies_only_aggregate(tmp_path, pair2_publication):
    from eval.run_router_heldout_final import publish_report

    digest, source, report = pair2_publication
    raw = json.dumps(report).encode()
    (source / digest / "report.json").write_bytes(raw)
    output = publish_report(digest, source, tmp_path / "published")
    assert output.read_bytes() == raw
    assert list(output.parent.iterdir()) == [output]
    assert publish_report(digest, source, tmp_path / "published") == output


@pytest.mark.parametrize("invalid", ["path", "strategy", "latency", "candidate", "unfinished", "duplicate"])
def test_publish_pair2_rejects_private_or_incomplete_metadata(tmp_path, pair2_publication, invalid):
    from eval.run_router_heldout_final import publish_report

    digest, source, report = pair2_publication
    if invalid == "path":
        report["void_record"] = "data/private/VOID.json"
    elif invalid == "strategy":
        report["metrics"]["random_same_share/private fixture"] = report["metrics"]["random_50"]
    elif invalid == "latency":
        report["metrics"]["oracle"]["latency"]["response"] = 1
    elif invalid == "candidate":
        report["candidate"]["families"]["rules_best"]["config"]["prompt"] = "private fixture"
    elif invalid == "unfinished":
        report["finish_status"] = "daily_quota_stopped"
    raw = json.dumps(report)
    if invalid == "duplicate":
        raw = raw.replace('"accuracy_pct":', '"accuracy_pct":"private fixture","accuracy_pct":', 1)
    (source / digest / "report.json").write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        publish_report(digest, source, tmp_path / "published")
    assert not (tmp_path / "published").exists()
