"""F05 routing benchmark CLI. Fixture mode is explicit and fully offline."""

import argparse
import json
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="F05 paired routing benchmark")
    parser.add_argument("--mode", choices=["fixture"], required=True)
    parser.add_argument("--kind", choices=["benchmark", "regression"], required=True)
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--baseline-model-id", required=True)
    parser.add_argument("--policy-id", default="policy_001")
    parser.add_argument("--policy-version", required=True)
    parser.add_argument("--rubric-version", required=True)
    parser.add_argument("--criteria-version")
    parser.add_argument("--strict", action="store_true", help="Exit 1 unless the regression gate passes")
    parser.add_argument("--fixture-scenario", choices=["pass", "fail", "insufficient_data"], default="pass")
    parser.add_argument("--execution-profile", default="fixture_v1")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.strict and args.kind != "regression":
        parser.error("--strict requires --kind regression")
    # Import the offline dependency graph only after parsing, keeping --help side-effect free.
    from pydantic import ValidationError

    from src.models.evaluation import RunRequest
    from src.services.evaluation_repository import EvaluationValidationError
    from src.services.observability_access import NotFoundError
    from tests.fixtures.f05.runtime import build_runtime

    try:
        runtime = build_runtime(scenario=args.fixture_scenario)
        body = {key: value for key, value in vars(args).items() if key not in {"mode", "output_dir", "strict", "fixture_scenario"}}
        run = runtime.runner.submit(RunRequest.model_validate(body), actor_id="fixture_admin")
        runtime.runner.work(run.run_id)
        completed = runtime.repository.run(run.run_id)
        if completed.status != "completed":
            print("Fixture benchmark failed", file=sys.stderr)
            return 2
        output = args.output_dir / run.run_id
        output.mkdir(parents=True, exist_ok=False)
        (output / "report.json").write_text(completed.report.model_dump_json(indent=2), encoding="utf-8")
        exclude = {"response"} if completed.dataset.kind == "held_out" else set()
        rows = [row.model_dump(mode="json", exclude=exclude) for row in runtime.repository.results(run.run_id)]
        (output / "cases.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"run_id": run.run_id, "status": completed.status, "report_path": str(output / "report.json"),
                          "results": completed.report.model_dump(mode="json")["results"],
                          "regression": completed.report.regression.model_dump(mode="json") if completed.report.regression else None},
                         ensure_ascii=True, indent=2))
        return int(args.strict and completed.report.regression.status != "pass")
    except (ValidationError, EvaluationValidationError, NotFoundError, OSError):
        print("Unable to run fixture benchmark or write artifacts", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
