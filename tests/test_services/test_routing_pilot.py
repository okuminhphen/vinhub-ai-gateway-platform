import json

import pytest

from eval import run_routing_eval
from eval.pilot_data import Pilot, generate_cases, score_answer
from eval.run_pilot import run_smoke, run_tool_case
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_repository import InMemoryEvaluationRepository


@pytest.mark.parametrize("domain", ["it-helpdesk", "cskh"])
def test_pilot_splits_are_balanced_unique_and_importable(domain):
    pilot = Pilot(domain)
    dev = pilot.cases("dev")
    test = pilot.cases("test")
    assert (len(dev), len(test)) == (160, 40)
    assert (sum(bool(case.calls) for case in dev), sum(bool(case.calls) for case in test)) == (64, 16)
    assert {case.lineage for case in dev}.isdisjoint(case.lineage for case in test)
    assert {case.topic for case in dev} == {case.topic for case in test}
    assert len({case.prompt for case in (*dev, *test)}) == 200
    for split, recorded in (("dev", dev), ("test", test)):
        generated = tuple(case for index, row in enumerate(pilot.records.values()) if row["split"] == split
                          for case in generate_cases(row, index))
        assert recorded == generated
    service = DatasetService(InMemoryEvaluationRepository())
    for split in ("dev", "test"):
        payload = pilot.f05_payload(split, "app_pilot_example")
        dataset = service.create(payload)
        service.publish(dataset.dataset_id, dataset.version)
        assert len(dataset.cases) == (96 if split == "dev" else 24)
        assert {case.application_id for case in dataset.cases} == {"app_pilot_example"}


@pytest.mark.parametrize("domain", ["it-helpdesk", "cskh"])
def test_tool_goldens_resolve_against_app_database(domain):
    pilot = Pilot(domain)
    cases = [case for case in (*pilot.cases("dev"), *pilot.cases("test")) if case.calls]
    for case in cases:
        assert pilot.verify_tool_results(case)
        assert score_answer(json.dumps(case.answer, ensure_ascii=False), case.answer)
        assert not score_answer(json.dumps(case.answer, ensure_ascii=False) + " giải thích", case.answer)
    assert any(case.answer.get("found") is False for case in cases)
    assert any(len(case.calls) > 1 for case in cases)


def test_tools_validate_arguments_and_keep_app_scope():
    helpdesk = Pilot("it-helpdesk")
    support = Pilot("cskh")
    record_id = next(iter(support.records))
    assert helpdesk.call_tool("lookup_record", {"record_id": record_id}) == {"found": False}
    with pytest.raises(ValueError):
        helpdesk.call_tool("lookup_record", {"record_id": record_id, "application_id": support.app_id})
    with pytest.raises(ValueError):
        helpdesk.call_tool("close_ticket", {"record_id": record_id})


def test_score_requires_valid_json_and_exact_types():
    assert score_answer('{"b":2,"a":true}', {"a": True, "b": 2})
    assert score_answer('```json\n{"ket_qua":"Đã nhận"}\n```', {"ket_qua": "Đã nhận"})
    assert not score_answer('{"a":1}', {"a": True})
    assert not score_answer('{"a":true,"a":false}', {"a": False})
    assert not score_answer('{"a":true,"extra":null}', {"a": True})


@pytest.mark.asyncio
async def test_tool_case_requires_observed_calls_even_for_correct_answer():
    pilot = Pilot("it-helpdesk")
    case = next(case for case in pilot.cases("dev") if len(case.calls) == 2)

    async def bypass(_messages):
        return json.dumps(case.answer)

    async def wrong(messages):
        if len(messages) == 2:
            return '{"name":"lookup_record","arguments":{"record_id":"CS-201"}}'
        return json.dumps(case.answer)

    assert (await run_tool_case(pilot, case, bypass))["outcome"] == "tool_mismatch"
    assert (await run_tool_case(pilot, case, wrong))["outcome"] == "tool_mismatch"


@pytest.mark.asyncio
async def test_smoke_runs_all_four_arms_and_creates_two_isolated_apps():
    report, rows = await run_smoke("dev", 3, 2)
    assert len(report["applications"]) == 2
    assert len({app["application_id"] for app in report["applications"]}) == 2
    assert len(rows) == 40
    assert {row["strategy"] for row in rows} == {"fixed-cheap", "fixed-strong", "rules-only", "llm-router"}
    assert {row["outcome"] for row in rows} == {"pass"}
    assert all(row["classifier_status"] == "success" for row in rows if row["strategy"] == "llm-router")
    assert all(row["classifier_status"] == "skipped" for row in rows if row["strategy"] != "llm-router")
    assert all(row["model"] == report["models"][row["strategy"]] for row in rows if row["strategy"].startswith("fixed"))
    fallback = [row for row in rows if row["fallback_used"]]
    assert len(fallback) == 4
    assert all([attempt["outcome"] for attempt in row["attempts"]] == ["timeout", "success"] for row in fallback)
    assert all(summary["total_cost_usd"] is None for summary in report["results"])


def test_live_cli_checks_pilot_selection_before_provider_dispatch(monkeypatch, tmp_path):
    invoked = []
    monkeypatch.setattr(run_routing_eval, "_run_live", lambda args: invoked.append(args) or 0)
    base = ["--mode", "live", "--kind", "benchmark", "--pilot-domain", "cskh", "--router-mode", "llm",
            "--dataset-version", "dev_v1", "--baseline-model-id", "gemini-3.5-flash", "--policy-version", "f03_v1",
            "--rubric-version", "pilot_json_v1", "--output-dir", str(tmp_path)]
    with pytest.raises(SystemExit, match="2"):
        run_routing_eval.main([*base, "--dataset-id", "pilot_it_helpdesk"])
    assert not invoked
    assert run_routing_eval.main([*base, "--dataset-id", "pilot_cskh", "--pilot-limit", "3"]) == 0
    assert invoked[0].pilot_limit == 3
