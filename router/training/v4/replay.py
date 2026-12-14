"""Replay local JSON requests from stdin using the trial. No provider calls or network."""

import json
import pickle
import sys
from pathlib import Path

from irt_router.policy.arithmetic import decide
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.predictor.runtime import PredictorRuntime


def replay(directory, *, published=False):
    with (directory / "predictor/arithmetic.pkl").open("rb") as stream:
        classifier = pickle.load(stream)
    if published:
        runtime = PredictorRuntime()
    else:
        runtime = PredictorRuntime(directory / "predictor", directory / "models.json")
    tokens = {
        k: v.get("mean_out_tokens_by_group") or v["median_out_tokens_by_group"]
        for k, v in runtime.state["by_name"].items()
    }
    engine = PolicyEngine(load_policies(), runtime.state, tokens)
    for line in sys.stdin:
        if not line.strip():
            continue
        req = json.loads(line)
        pred = runtime.predict(req)
        baseline = engine.decide(req, pred["P"], pred["p_group"])
        result = decide(engine, req, pred, classifier)
        print(
            json.dumps(
                {"before": baseline["model"], "after": result["model"], "reason": result["reason"]}, ensure_ascii=False
            ),
            flush=True,
        )


if __name__ == "__main__":
    replay(Path("/trial"), published="--published" in sys.argv)
