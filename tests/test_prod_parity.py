"""No live SSH, compose or external API access."""

import json

from eval.sla60.parity.inputs import mix
from eval.sla60.parity.prepare import prepare
from eval.sla60.parity.results import analyze, breakdown, edge, meets, qualifies, rolling


def example(**kw):
    return dict(
        dict(
            late=0,
            network=0,
            oom=0,
            app429=0,
            other4xx=0,
            errors=0,
            accepted=1000,
            ok=1000,
            ec=dict(health={"200": 10}),
            irt_pct=100,
            nginx429=0,
        ),
        **kw,
    )


def test_threshold_one_per_thousand_and_worst_repeat():
    assert meets(example(errors=1, ok=999))
    for flag in ["late", "network", "oom", "app429", "other4xx", "errors"]:
        assert not meets(example(**{flag: 2}))
    assert qualifies([example()] * 3, example(irt_pct=99))
    assert not qualifies([example(), example(late=1)], example())
    assert not qualifies([example()], example(irt_pct=98.99))
    assert not meets(example(ec=dict(health={"503": 1})))


def test_rejection_source_and_app_rolling_minute(tmp_path):
    f = tmp_path / "edge"
    f.write_text("A 1 429 0.001 - REJECTED\nA 2 429 0.25 0.05 DELAYED\n")
    a = edge(f)
    assert a["A", 1][3] == "REJECTED" and a["A", 2][2] == 0.05
    assert rolling([(i, i % 2) for i in range(120)]) == 30


def test_sensitivity_and_observed_retries():
    original = ["deepseek-v4-flash"] * 125 + ["claude-haiku-5-5"] * 179
    forced = mix(original)
    assert forced.count("deepseek-v4-flash") == 127 and original != forced
    calls = [[0] * 8, [1] * 8]
    assert breakdown([("a", calls, 200), ("a", calls[1:], 200)])["a"]["pct"] == 50


def test_isolated_entrypoint(tmp_path):
    prepare(tmp_path)
    code = (tmp_path / "entry.py").read_text()
    compile(code, "entry.py", "exec")
    assert "sys.addaudithook(guard)" in code and "litellm.acompletion = mock" in code
    assert 'if group.startswith("F")' in code and 'row["calls"]==1' in code


def test_f04_https_and_client_join(tmp_path):
    ec = tmp_path / "ec"
    gc = tmp_path / "gc"
    ec.mkdir()
    gc.mkdir()
    for root in (ec, gc):
        (root / "host.jsonl").write_text(
            "".join(
                json.dumps(dict(t=i, health="200", cpu=40, prod=4, ram=123, containers={}, oom=0, abort=False)) + "\n"
                for i in range(20)
            )
        )
    (gc / "mix.json").write_text("[]")
    (gc / "forced.json").write_text("[]")
    (ec / "parity.json").write_text("{}")
    (ec / "stream.txt").write_text("0")
    (ec / "cases").write_text("F,800,80,1,0,0")
    (ec / "db.txt").write_text("id|15100|f|bypass|success|irt_router||1|policy_v45||1")
    (ec / "end.jsonl").write_text(json.dumps([17, "F", "id", dict(index=0, simulated="a", calls=1, pick="a")]))
    (ec / "mock.jsonl").write_text(json.dumps([1, 16, "F", "id", "a", 15, 24, True, 1]))
    (ec / "public.log").write_text("F 0 200 17.0 15.2 DELAYED")
    (ec / "internal.log").write_text("")
    (ec / "pg.txt").write_text("1 0 3 3 1 0")
    (ec / "pool").write_text("1 0.1 1 1 host conn\n2 -1 0 1 host conn")
    (gc / "F.json").write_text(
        json.dumps(dict(start=0, end=18, rows=[dict(i=0, http=200, ok=True, app=0, id="id", ms=17500, t=0)]))
    )
    row = analyze(tmp_path)["runs"]["F"]
    assert row["queue_s"]["p95"] == 1.8 and row["f04_s"]["p95"] == 0.1
    assert row["irt_pct"] == 100 and row["pii_masked"] == 1
