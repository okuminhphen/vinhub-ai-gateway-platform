from decimal import Decimal

from eval.fit_router_v2 import Sample, cross_validate, grouped_folds, measure, oracle_label
from eval.outcomes import Outcome


def test_oracle_labels_when_strong_has_an_advantage():
    correct, wrong, missing = Outcome("correct"), Outcome("wrong"), Outcome("provider_error")
    assert oracle_label(correct, correct) == 1
    assert oracle_label(correct, wrong) == 1
    assert oracle_label(wrong, correct) == 0
    assert oracle_label(wrong, wrong) == 1
    assert oracle_label(wrong, missing) is None


def test_cv_leaves_out_lineages_prompts_and_templates(monkeypatch):
    correct = Outcome("correct", generator_cost=Decimal(".01"))
    rows = [Sample(str(i), str(i), f"Tình huống {i}", correct, correct) for i in range(6)]
    rows += [
        Sample("copy", "extra", "tình huống  0", correct, correct, "pilot"),
        Sample("lineage", "extra", "Quy đổi đơn vị", correct, correct),
        Sample("template", "other", "Phân tích sự cố", correct, correct, "pilot"),
    ]
    folds = grouped_folds(rows)
    assert any({"0", "copy", "lineage", "template"} <= {sample.case_id for sample in group} for group in folds)
    seen = []

    def train(training, _k):
        return {sample.case_id for sample in training}

    def predict(training, sample):
        assert sample.case_id not in training
        seen.append(sample.case_id)
        return 1

    monkeypatch.setattr("eval.fit_router_v2.train", train)
    monkeypatch.setattr("eval.fit_router_v2.predict", predict)
    cross_validate(folds, None)
    assert sorted(seen) == sorted(sample.case_id for sample in rows)


def test_g_core_counts_embedding_cost_and_requires_cost_coverage():
    cheap = Outcome("correct", generator_cost=Decimal(".006"))
    strong = Outcome("correct", generator_cost=Decimal(".01"))
    row = Sample("x", "x", "x", cheap, strong, embedding_tokens=50_000)
    assert measure([(row, 1.)], .5, knn=True)["g_core"] is True
    sample = Sample("x", "x", "x", cheap, strong, embedding_tokens=50_001)
    assert measure([(sample, 1.)], .5, knn=True)["g_core"] is False
    assert measure([(Sample("x", "x", "x", cheap, strong), 1.)], .5, knn=True)["g_core"] is None
