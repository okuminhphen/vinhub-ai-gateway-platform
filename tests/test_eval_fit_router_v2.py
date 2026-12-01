import io
import json
from decimal import Decimal

from eval.fit_router_v2 import Sample, cross_validate, fit, grouped_folds, main, measure, oracle_label, select_candidate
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


def test_selection_prefers_quality_then_cost_then_k_and_excludes_all_cheap():
    base = {"g_core": True, "passes_dev_quality_margin": True, "strong_share": .20, "threshold": .5}
    candidates = [base | row for row in (
        {"correct": 97, "cost_usd": ".10", "k": 1},
        {"correct": 98, "cost_usd": ".30", "k": 3},
        {"correct": 98, "cost_usd": ".25", "k": 5},
        {"correct": 98, "cost_usd": ".25", "k": 3},
        {"correct": 99, "cost_usd": ".20", "k": 1, "strong_share": 0.},
        {"correct": 100, "cost_usd": ".20", "k": 1, "passes_dev_quality_margin": False},
    )]
    assert select_candidate(candidates) == candidates[3]


def test_three_point_dev_margin_and_fixed_cheap_flag():
    strong = Outcome("correct", generator_cost=Decimal(".01"))
    wrong = Outcome("wrong", generator_cost=Decimal(".002"))
    right = Outcome("correct", generator_cost=Decimal(".002"))
    rows = [Sample(str(i), str(i), f"case {i}", wrong if i < 4 else right, strong) for i in range(100)]
    all_cheap = measure([(row, 1.) for row in rows], .5, knn=False)
    safe = measure([(row, 0. if i == 0 else 1.) for i, row in enumerate(rows)], .5, knn=False)
    assert all_cheap["g_core"] is True and all_cheap["passes_dev_quality_margin"] is False
    assert safe["passes_dev_quality_margin"] is True
    report, _ = fit(rows, compare_embeddings=False)
    assert report["dev_quality_margin"] == .03
    assert report["fixed_cheap_passes_g_core"] is True


def test_main_warns_when_fixed_cheap_passes_and_survives_ascii_console(tmp_path, monkeypatch, capsys):
    dataset = tmp_path / "dev.jsonl"
    dataset.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("eval.fit_router_v2.load_dev", lambda _path: [])
    monkeypatch.setattr("eval.fit_router_v2.load_samples", lambda *_args: [])
    monkeypatch.setattr("eval.fit_router_v2.fit", lambda *_args, **_kwargs: (
        {"fixed_cheap_passes_g_core": True}, {"threshold": .5},
    ))

    def run(out):
        return main(["fit", "--dataset", str(dataset), "--matrix", str(tmp_path), "--cheap", "c", "--strong", "s",
                     "--logistic-only", "--output-dir", str(out)])

    assert run(tmp_path / "normal") == 0
    assert "app này có thể không cần router" in capsys.readouterr().out

    class AsciiConsole(io.StringIO):
        def reconfigure(self, **_options):
            raise OSError("console is locked")

        def write(self, text):
            text.encode("ascii")
            return super().write(text)

    monkeypatch.setattr("sys.stdout", AsciiConsole())
    out = tmp_path / "ascii"
    assert run(out) == 0
    assert json.loads((out / "fit.json").read_text(encoding="utf-8"))["fixed_cheap_passes_g_core"] is True
    assert (out / "model.json").is_file()
