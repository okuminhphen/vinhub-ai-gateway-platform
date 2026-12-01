"""T025–T026: runner so sánh rule, embedding và LLM routing chạy offline với classifier giả lập."""

from contextlib import AsyncExitStack
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from eval import run_router_comparison as comparison
from eval.guarded import BudgetExceededError, BudgetLedger
from eval.routing_suite import _normalized
from src.services.prompt_classifier import LLMClassification


class FakeClassifier:
    model = "fake"

    def __init__(self, difficulty="hard", *, confidence=0.9, fail_every=0):
        self.difficulty = difficulty
        self.confidence = confidence
        self.fail_every = fail_every
        self.calls = 0

    async def classify(self, prompt):
        self.calls += 1
        if self.fail_every and self.calls % self.fail_every == 0:
            error = RuntimeError("rate limited")
            error.status_code = 429
            raise error
        return LLMClassification("reasoning", self.difficulty, self.confidence)


def _row(expected, routed, model, *, raw=None, confident=True, task=None, expected_task="reasoning", conf=None):
    return {"id": "x", "expected_difficulty": expected, "difficulty": routed, "model": model,
            "raw_difficulty": raw or routed, "raw_task": task, "expected_task": expected_task,
            "raw_confidence": conf, "confident": confident, "classifier_status": "success", "classifier_ms": 10}


def test_datasets_have_the_documented_sizes():
    sizes = {name: len([c for c in comparison.evaluated_cases() if c.dataset == name]) for name in "ABC"}
    assert sizes == {"A": 131, "B": 80, "C": 48}
    assert len(comparison.exemplar_pool()) == 636


@pytest.mark.parametrize("fold", range(5))
def test_fold_exemplars_never_share_a_template_or_prompt_with_scored_cases(fold):
    pool, evaluated = comparison.exemplar_pool(), comparison.evaluated_cases()
    held = [case for case in evaluated if comparison.fold_of(case, 5) == fold]
    exemplars = comparison.fold_exemplars(pool, evaluated, fold, 5)
    assert held and exemplars
    assert {case.group for case in exemplars}.isdisjoint({case.group for case in held})
    assert {_normalized(c.prompt) for c in exemplars}.isdisjoint({_normalized(c.prompt) for c in held})


def test_every_pilot_template_stays_in_one_fold():
    pool = comparison.exemplar_pool()
    folds_by_template = {}
    for case in pool:
        if case.group.startswith("template:"):
            folds_by_template.setdefault(case.group, set()).add(comparison.fold_of(case, 5))
    assert len(folds_by_template) == 8 and all(len(folds) == 1 for folds in folds_by_template.values())


def test_mode_and_classifier_must_agree():
    with pytest.raises(ValueError):
        comparison.make_router("rules", FakeClassifier())
    with pytest.raises(ValueError):
        comparison.make_router("llm", None)


async def test_rules_mode_keeps_raw_rubric_label():
    router = comparison.make_router("rules", None)
    hard = comparison.Case("c1", "c1", "So sánh hai phương án và đánh giá rủi ro", "hard", "reasoning", "unit", "A")
    unsure = comparison.Case("c2", "c2", "Xin chào", "easy", "general", "unit", "A")
    first = await comparison.label_case(router, None, hard)
    second = await comparison.label_case(router, None, unsure)
    assert (first["raw_difficulty"], first["confident"], first["model"]) == ("hard", True, comparison.STRONG)
    assert (second["raw_difficulty"], second["confident"], second["difficulty"]) == (None, False, "hard")


async def test_low_confidence_label_is_kept_raw_but_routed_safely():
    recorder = comparison.Recorder(FakeClassifier("easy", confidence=0.4))
    router = comparison.make_router("llm", recorder)
    case = comparison.Case("c1", "c1", "Đổi 2 giờ ra phút", "easy", "conversion", "unit", "A")
    row = await comparison.label_case(router, recorder, case)
    assert (row["raw_difficulty"], row["raw_confidence"], row["confident"]) == ("easy", 0.4, False)
    assert (row["difficulty"], row["model"]) == ("hard", comparison.STRONG)


async def test_classifier_errors_are_counted_and_routed_to_strong():
    recorder = comparison.Recorder(FakeClassifier("easy", fail_every=2))
    router = comparison.make_router("llm", recorder)
    case = comparison.Case("c1", "c1", "Đổi 2 giờ ra phút", "easy", "conversion", "unit", "A")
    await comparison.label_case(router, recorder, case)
    second = await comparison.label_case(router, recorder, case)
    assert (second["model"], second["classifier_status"], second["raw_difficulty"]) == (comparison.STRONG, "error", None)
    assert recorder.errors == {"429": 1}


def test_label_metrics_cover_every_class_and_routing_direction():
    rows = [
        _row("easy", "easy", comparison.CHEAP, task="reasoning", conf=0.95),
        _row("easy", "hard", comparison.STRONG, raw="easy", confident=False, conf=0.5),
        _row("medium", "medium", comparison.CHEAP, conf=0.85),
        _row("hard", "medium", comparison.CHEAP, conf=0.7),
    ]
    m = comparison.label_metrics(rows)
    assert (m["correct"], m["accuracy"]) == (2, 0.5)
    assert m["per_class"]["easy"] == {"actual": 2, "predicted": 1, "correct": 1, "precision": 1.0, "recall": 0.5,
                                      "f1": 0.6667}
    assert m["per_class"]["hard"]["recall"] == 0.0 and m["per_class"]["medium"]["precision"] == 0.5
    assert m["confusion"]["easy"] == {"easy": 1, "medium": 0, "hard": 1}
    assert (m["unsure"], m["confident_correct"], m["confident_accuracy"]) == (1, 2, 0.6667)
    assert (m["hard_sent_to_cheap"], m["easy_medium_sent_to_strong"], m["easy_medium_cases"]) == (1, 1, 3)
    assert m["task_correct"] == 1
    assert [b["cases"] for b in m["calibration"]] == [1, 1, 1, 1]


def test_answer_metrics_separate_under_and_over_routing():
    matrix = {
        ("a", "oss120_fixed"): {"answer_pass": False, "usd": "0.001", "latency_ms": 100},
        ("a", "mini54_quality_fixed"): {"answer_pass": True, "usd": "0.004", "latency_ms": 900},
        ("b", "oss120_fixed"): {"answer_pass": True, "usd": "0.001", "latency_ms": 100},
        ("b", "mini54_quality_fixed"): {"answer_pass": True, "usd": "0.004", "latency_ms": 900},
    }
    rows = [{"id": "a", "model": comparison.CHEAP, "classifier_ms": 50},
            {"id": "b", "model": comparison.STRONG, "classifier_ms": 50}]
    m = comparison.answer_metrics(rows, matrix, strong_passes=2)
    assert (m["selected_model_passes"], m["under_routed"], m["over_routed"]) == (1, 1, 1)
    assert (m["cheapest_passing_model_chosen"], m["quality_retained_vs_strong"]) == (0, 0.5)
    assert m["generator_usd"] == "0.005" and m["end_to_end_p95_ms"] == 950


def test_mcnemar_and_bootstrap():
    assert comparison.mcnemar([True] * 10, [True] * 10)["p_value"] == 1.0
    result = comparison.mcnemar([True] * 10 + [False] * 10, [False] * 10 + [True] * 10)
    assert result == {"only_first_correct": 10, "only_second_correct": 10, "p_value": 1.0}
    assert comparison.mcnemar([True] * 8, [False] * 8)["p_value"] == pytest.approx(0.0078, abs=1e-4)
    low, high = comparison.bootstrap_ci([True] * 80 + [False] * 20)
    assert low < 0.8 < high


def test_stability_counts_label_changes_and_failures():
    run = [{"id": "a", "difficulty": "easy", "classifier_status": "success"},
           {"id": "b", "difficulty": "hard", "classifier_status": "error"}]
    changed = [{"id": "a", "difficulty": "medium", "classifier_status": "success"},
               {"id": "b", "difficulty": "hard", "classifier_status": "success"}]
    s = comparison.stability([run, changed])
    assert (s["same_label_every_run"], s["consistency"], s["failed_calls"]) == (1, 0.5, 1)


async def test_load_level_counts_rate_limits_under_concurrency():
    recorder = comparison.Recorder(FakeClassifier(fail_every=3))
    router = comparison.make_router("embedding", recorder)
    cases = comparison.dataset_a()[:12]
    result = await comparison.load_level(router, cases, 4, recorder)
    assert result["requests"] == 12 and result["rate_limited"] == 4
    assert result["statuses"] == {"success": 8, "error": 4}


def test_load_summary_keeps_medians_and_sums_errors():
    runs = [
        {"concurrency": 10, "requests": 5, "p50_ms": p50, "p95_ms": p50 * 2, "p99_ms": p50 * 3,
         "requests_per_s": rps, "statuses": {"success": 4, "error": 1}, "errors": errors}
        for p50, rps, errors in ((100, 9, {}), (300, 3, {"429": 2}), (200, 6, {"429": 1}))
    ]
    summary = comparison.summarize_runs(runs)
    assert (summary["median_p50_ms"], summary["median_p95_ms"], summary["median_requests_per_s"]) == (200, 400, 6)
    assert (summary["requests"], summary["rate_limited"], summary["error_rate"]) == (15, 3, 0.2)


def test_live_mode_requires_opt_in_app_and_budget(capsys):
    with pytest.raises(SystemExit, match="2"):
        comparison.main(["load", "--modes", "llm"])
    assert "--live" in capsys.readouterr().err


async def test_default_comparison_load_does_not_build_provider(monkeypatch, tmp_path):
    def unexpected(**_kwargs):
        pytest.fail("Chế độ mặc định phải chạy offline")

    monkeypatch.setattr(comparison, "AsyncOpenAI", unexpected)
    args = SimpleNamespace(modes=["rules"], requests=1, repeat=1, concurrency=[1], output=tmp_path)
    result = await comparison.run_load(args)
    assert list(result["modes"]) == ["rules"]


@pytest.mark.parametrize("allowlist,status", [("", "active"), ("app_research", "disabled")])
async def test_live_method_checks_app_before_creating_client(monkeypatch, tmp_path, allowlist, status):
    class Store:
        def __init__(self, _url):
            pass

        def get_app(self, _app_id):
            return SimpleNamespace(status=status)

    monkeypatch.setattr(comparison, "get_settings", lambda: SimpleNamespace(database_url="postgresql://test/test"))
    monkeypatch.setattr(comparison, "PostgresApplicationStore", Store)
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", allowlist)
    monkeypatch.setattr(comparison, "AsyncOpenAI", lambda **_kwargs: pytest.fail("App bị chặn vẫn tạo client"))
    args = SimpleNamespace(modes=["embedding"], live=True, app_id="app_research", budget_usd=Decimal("0.01"),
                           output=tmp_path)

    async with AsyncExitStack() as stack:
        with pytest.raises(SystemExit, match="egress|đang hoạt động"):
            await comparison.setup_methods(args, stack, [], [])


async def test_embedding_redacts_pii_before_dispatch_and_retains_timeout_reservation(tmp_path):
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal("0.001"))
    create = AsyncMock(side_effect=TimeoutError)
    client = comparison.BudgetedEmbeddings(create, ledger, Decimal("1"))
    with pytest.raises(TimeoutError):
        await client.create(model="fake", input=["Liên hệ research@example.test"])
    assert create.call_args.kwargs["input"] == ["Liên hệ [EMAIL]"]
    assert ledger.totals()["pending_usd"] > 0
    with pytest.raises(BudgetExceededError):
        await client.create(model="fake", input=["a" * 2000])
    assert create.await_count == 1


async def test_embedding_blocks_payload_if_pii_survives_redaction(monkeypatch, tmp_path):
    monkeypatch.setattr(comparison, "redact_pii", lambda value: value)
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal("0.01"))
    create = AsyncMock()
    client = comparison.BudgetedEmbeddings(create, ledger, Decimal("1"))
    with pytest.raises(ValueError, match="PII"):
        await client.create(model="fake", input=["research@example.test"])
    create.assert_not_awaited()
    assert ledger.totals()["calls"] == 0


async def test_live_llm_routes_redacted_prompt_with_budget_and_app_scope(monkeypatch, tmp_path):
    usage = SimpleNamespace(prompt_tokens=20, completion_tokens=10, total_tokens=30)
    message = SimpleNamespace(content='{"task_type":"reasoning","difficulty":"hard","confidence":0.9}')
    completion = SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=message)])
    create = AsyncMock(return_value=completion)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)), close=AsyncMock())

    def build_client(**options):
        assert options["max_retries"] == 0
        return client

    monkeypatch.setattr(comparison, "AsyncOpenAI", build_client)
    monkeypatch.setattr(comparison, "get_settings", lambda: SimpleNamespace(openai_api_key="test"))
    monkeypatch.setattr(comparison, "require_egress_app", lambda app_id, _settings, _config: None)
    args = SimpleNamespace(modes=["llm"], live=True, app_id="app_research", budget_usd=Decimal("0.005312"),
                           output=tmp_path, llm_model="gpt-4o-mini", llm_price_in=Decimal("1"),
                           llm_price_out=Decimal("1"), folds=1)
    case = comparison.Case("c1", "c1", "Liên hệ research@example.test", "hard", "reasoning", "unit", "A")

    async with AsyncExitStack() as stack:
        method, = await comparison.setup_methods(args, stack, [], [case])
        rows = await comparison.evaluate(method, [case], 1)
        assert rows[0]["classifier_status"] == "success"
        method.ledger.reserve(Decimal("0.0052"), kind="test")
        with pytest.raises(BudgetExceededError):
            await comparison.evaluate(method, [case], 1)

    assert create.await_count == 1
    assert "[EMAIL]" in create.call_args.kwargs["messages"][1]["content"]
    assert "research@example.test" not in create.call_args.kwargs["messages"][1]["content"]
    client.close.assert_awaited_once()
