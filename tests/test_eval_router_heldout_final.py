import hashlib
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from eval.calibrate_router_judge import CALIBRATION_V3, COUNT, SPLIT_SEED, judge_config_sha256
from eval.compare_router_families import CHEAP, FAMILY_SCHEMA, STRONG, llm_profile
from eval.guarded import BudgetLedger
from eval.run_router_heldout_final import (
    REPORT_SCHEMA,
    STRATEGIES,
    candidate,
    claim,
    evaluate,
    load_sealed,
    main,
    publish_report,
    strategy_plan,
    summarize_result,
)
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.services.learned_router import MODEL_SCHEMA, LearnedRouterClassifier


def test_wrong_hash_raises_before_parsing(tmp_path):
    path = tmp_path / "sealed.jsonl"
    path.write_bytes(b"not-json")
    with pytest.raises(ValueError, match="SHA-256 test niêm phong không khớp"):
        load_sealed(path, "0" * 64)


def test_claim_refuses_same_hash_even_without_completed_results(tmp_path):
    digest = "a" * 64
    first = claim(tmp_path, digest, {"threshold": .7}, 1)
    assert json.loads((first / "started.json").read_bytes())["cases"] == 1
    with pytest.raises(FileExistsError):
        claim(tmp_path, digest, {"threshold": .7}, 1)


def test_schema_error_has_no_sealed_prompt_or_id(tmp_path):
    path = tmp_path / "sealed.jsonl"
    payload = b'{"case_id":"sealed-id","prompt":"sealed-prompt","split":"test"}\n'
    path.write_bytes(payload)
    with pytest.raises(ValueError, match="sai schema") as error:
        load_sealed(path, hashlib.sha256(payload).hexdigest())
    assert "sealed-id" not in str(error.value) and "sealed-prompt" not in str(error.value)


def test_g_core_requires_complete_scoring_and_cost_coverage():
    rows = [
        {"case_number": 1, "strategy": strategy, "status": "correct", "usd": ".007" if strategy == "embedding_best" else ".01",
         "selected_strong": False, "fallback": False}
        for strategy in STRATEGIES
    ]
    assert summarize_result(rows, 1)["embedding_best"]["g_core"] is True
    rows[-1]["usd"] = None
    assert summarize_result(rows, 1)["embedding_best"]["g_core"] is None


async def test_fixed_runs_f01_masks_pii_and_keeps_only_safe_measurements(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "test_app")

    class Provider:
        async def invoke(self, model, payload):
            assert model == "gpt54_mini"
            assert "private@example.test" not in payload and "[EMAIL]" in payload
            return ProviderCompletion('{"result":2}', TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110))

    row = {"app_id": "test_app", "case_id": "private-id", "grading": "json",
           "prompt": "Chuyển 2 giờ. Liên hệ private@example.test", "answer": {"result": 2}}
    ledger = BudgetLedger(tmp_path / "ledger.jsonl", Decimal(".1"))
    result = await evaluate(row, 1, "fixed_strong", {"cheap": "oss120", "strong": "gpt54_mini"},
                            None, ledger, Provider(), None, {})
    assert result["status"] == "correct" and Decimal(result["usd"]) == Decimal(".00012")
    combined = json.dumps(result) + ledger.path.read_text(encoding="utf-8")
    assert all(value not in combined for value in ("private-id", "private@example.test", "result"))


def locked_fixture(tmp_path, *, calibrated=False):
    calibration = tmp_path / "calibration.json"
    if calibrated:
        calibration.write_text(json.dumps({
            "schema": CALIBRATION_V3, "items": COUNT, "split_seed": SPLIT_SEED,
            "judge_version": "v3b", "judge_config_sha256": judge_config_sha256("v3b"),
            "splits": {part: {"v3b": {"pairs": pairs, "agreement": .90, "kappa": .70}}
                       for part, pairs in (("tune", 30), ("check", 30), ("all", 60))},
            "passed": True,
        }), encoding="utf-8")
    routes = {"easy": CHEAP, "medium": STRONG, "hard": STRONG}
    estimator = {"schema": MODEL_SCHEMA, "kind": "knn", "threshold": .50,
                 "embedding_model": "text-embedding-3-small", "embedding_dimensions": 2,
                 "parameters": {"k": 1, "vectors": [[0, 1], [1, 0]], "labels": [0, 1]}}
    configs = {
        "rules_best": {"kind": "rules", "routes": dict.fromkeys(routes, STRONG)},
        "llm_best": {"kind": "llm", **llm_profile(CHEAP), "confidence_threshold": .80, "routes": routes},
        "embedding_best": {"kind": "knn", "k": 1, "threshold": .50},
    }
    families = {}
    for family, config in configs.items():
        path = tmp_path / f"{family}.json"
        path.write_text(json.dumps({
            "schema": FAMILY_SCHEMA, "cheap": CHEAP, "strong": STRONG, "family": family, "config": config,
            **(estimator if family == "embedding_best" else {}),
        }), encoding="utf-8")
        families[family] = {"selected": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "config": config}}
    (tmp_path / "report.json").write_text(json.dumps({
        "families": families, "judge_version": "v3b" if calibrated else None,
    }), encoding="utf-8")
    return calibration if calibrated else None


def test_candidate_pins_three_families_prices_and_calibration(tmp_path):
    calibration = locked_fixture(tmp_path, calibrated=True)
    saved = candidate(tmp_path, calibration)
    assert saved["reference_scorer"] == "reference-v2"
    assert saved["generator_models"] == {"gpt6_luna": "gpt-6-luna", "gpt54": "gpt-5.4"}
    prod = saved["classifier_prod"]
    assert (prod["prompt_version"], prod["confidence_threshold"], prod["timeout_ms"],
            prod["max_output_tokens"]) == ("v4", .7, 2500, 64)
    assert saved["calibration_sha256"] == hashlib.sha256(calibration.read_bytes()).hexdigest()
    for name, family in saved["families"].items():
        assert family["sha256"] == hashlib.sha256((tmp_path / f"{name}.json").read_bytes()).hexdigest()


@pytest.mark.parametrize("invalid", ["missing_family", "wrong_artifact", "wrong_locked_digest"])
def test_bad_lock_rejected_before_any_sealed_read(tmp_path, monkeypatch, invalid):
    locked_fixture(tmp_path)
    lock = tmp_path / "lock.json"
    saved = candidate(tmp_path)
    if invalid == "missing_family":
        report_path = tmp_path / "report.json"
        report = json.loads(report_path.read_bytes())
        report["families"].pop("llm_best")
        report_path.write_text(json.dumps(report), encoding="utf-8")
    elif invalid == "wrong_artifact":
        model = tmp_path / "rules_best.json"
        model.write_bytes(model.read_bytes() + b"\n")
    else:
        saved["families"]["llm_best"]["sha256"] = "0" * 64
    lock.write_text(json.dumps(saved), encoding="utf-8")
    monkeypatch.setattr("eval.run_router_heldout_final.load_sealed",
                        lambda *_args: pytest.fail("Không được đọc test khi khóa không khớp"))
    assert main(["--families", str(tmp_path), "--candidate-lock", str(lock),
                 "--sealed-test", "unknown", "--expected-sha256", "1" * 64, "--budget-usd", "1"]) == 1


@pytest.mark.parametrize(
    ("strategy", "selected"),
    tuple(zip(STRATEGIES, (CHEAP, STRONG, CHEAP, CHEAP, STRONG, STRONG, CHEAP), strict=True)),
)
async def test_every_strategy_routes_through_f01(strategy, selected, tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "test_app")
    locked_fixture(tmp_path)
    locked = candidate(tmp_path)
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=10, total_tokens=110)

    class Provider:
        async def invoke(self, model, payload):
            assert model == selected
            assert "private@example.test" not in payload
            return ProviderCompletion('{"result":2}', TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110))

    async def classify(**options):
        assert "private@example.test" not in str(options["messages"])
        labels = {"task_type": "conversion", "difficulty": "medium", "confidence": .85}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(labels)))], usage=usage)

    async def embed(**options):
        assert "private@example.test" not in str(options["input"])
        return SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1, 0])], usage=usage)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=classify)),
                             embeddings=SimpleNamespace(create=embed))
    learned = (LearnedRouterClassifier.from_file(tmp_path / "embedding_best.json", client=client)
               if strategy == "embedding_best" else None)
    row = {"app_id": "test_app", "case_id": "private-id", "grading": "json",
           "prompt": "Chuyển 2 giờ: 2h private@example.test", "answer": {"result": 2}}
    result = await evaluate(row, 1, strategy, locked, learned,
                            BudgetLedger(tmp_path / "ledger.jsonl", Decimal(".1")), Provider(), client, {})
    assert result["status"] == "correct" and result["selected_strong"] == (selected == STRONG)


def test_rules_logistic_uses_estimator_with_cheap_and_strong_routes(tmp_path):
    locked_fixture(tmp_path)
    locked = candidate(tmp_path)
    locked["families"]["rules_best"]["config"] = {"kind": "logistic", "threshold": .55, "k": None}
    fixed, mapping, config = strategy_plan("rules_best", locked)
    assert fixed is None and mapping == {"easy": CHEAP, "medium": CHEAP, "hard": STRONG}
    assert config["kind"] == "logistic"


def test_report_bootstrap_and_publish_only_aggregate(tmp_path):
    calibration = locked_fixture(tmp_path, calibrated=True)
    digest = "e" * 64
    source, destination = tmp_path / "raw", tmp_path / "published"
    directory = source / digest
    directory.mkdir(parents=True)
    rows = [
        {"case_number": i, "strategy": strategy, "status": "wrong" if (i, strategy) == (2, "embedding_best") else "correct",
         "usd": ".006" if strategy == "embedding_best" else ".01", "selected_strong": False, "fallback": False}
        for i in (1, 2) for strategy in STRATEGIES
    ]
    full = summarize_result(rows, 2)
    auto = summarize_result([row for row in rows if row["case_number"] == 1], 1)
    assert full["embedding_best"]["g_core"] is False and auto["embedding_best"]["g_core"] is True
    assert full["embedding_best"]["vs_fixed_strong"] == {
        "pairs": 2, "expected_pairs": 2, "delta": -.5, "bootstrap_95": [-1., 0.],
    }
    report = {"schema": REPORT_SCHEMA, "test_sha256": digest, "cases": 2, "automatic_cases": 1, "metrics": full,
              "automatic_metrics": auto, "candidate": candidate(tmp_path, calibration), "ledger": {"calls": 12}}
    origin = directory / "report.json"
    origin.write_text(json.dumps(report), encoding="utf-8")
    (directory / "progress.jsonl").write_text('{"case_id":"no-publish"}', encoding="utf-8")
    published = publish_report(digest, source, destination)
    assert published.read_bytes() == origin.read_bytes()
    assert list(published.parent.iterdir()) == [published]
    report["metrics"]["embedding_best"]["prompt"] = "no-publish"
    origin.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="whitelist"):
        publish_report(digest, source, tmp_path / "other")
