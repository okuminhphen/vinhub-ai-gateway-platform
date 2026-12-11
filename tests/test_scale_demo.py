"""Script demo scale ngang (scripts/scale_demo.py), chạy với Gateway giả lập bằng httpx.MockTransport."""

import argparse
import itertools
from collections import Counter

import httpx
import pytest

from scripts import scale_demo
from scripts.scale_demo import Reply


def gateway(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://lb.test")


def test_upstream_of_reports_the_replica_that_answered_after_a_retry():
    assert scale_demo.upstream_of({"x-upstream": "172.18.0.5:8000, 172.18.0.6:8000"}) == "172.18.0.6:8000"
    assert scale_demo.upstream_of({}) == "không rõ"


@pytest.mark.parametrize(("values", "fraction", "expected"), [
    ([], 0.95, 0.0),
    ([7.0], 0.95, 7.0),
    ([float(n) for n in range(1, 101)], 0.50, 50.0),
    ([float(n) for n in range(1, 101)], 0.95, 95.0),
    ([3.0, 1.0, 2.0], 0.95, 3.0),
])
def test_percentile_uses_nearest_rank(values, fraction, expected):
    assert scale_demo.percentile(values, fraction) == expected


def test_model_digest_ignores_order_and_changes_with_the_catalog():
    first = scale_demo.model_digest({"data": [{"id": "auto"}, {"id": "mini"}]})
    assert first == scale_demo.model_digest({"data": [{"id": "mini"}, {"id": "auto"}]})
    assert first != scale_demo.model_digest({"data": [{"id": "auto"}]})
    assert first.startswith("2 model/")


def test_tally_separates_served_replicas_from_errors():
    replies = [
        Reply(200, "a", 0.1, {}), Reply(200, "a", 0.1, {}), Reply(200, "b", 0.1, {}),
        Reply(429, "b", 0.1, {}, "RATE_LIMIT_EXCEEDED"), Reply(0, "không rõ", 0.1, {}, "ConnectError"),
    ]
    served, failed = scale_demo.tally(replies)
    assert served == Counter(a=2, b=1)
    assert failed == Counter(RATE_LIMIT_EXCEEDED=1, ConnectError=1)


def test_parse_levels_rejects_empty_and_non_positive_values():
    assert scale_demo.parse_levels("1,10, 50") == [1, 10, 50]
    for bad in ("", "0,5"):
        with pytest.raises(argparse.ArgumentTypeError):
            scale_demo.parse_levels(bad)


async def test_run_refuses_to_start_without_a_gateway_key(monkeypatch, capsys):
    monkeypatch.delenv(scale_demo.KEY_ENV, raising=False)

    assert await scale_demo.run(scale_demo.build_parser().parse_args(["balance"])) == 2
    assert scale_demo.KEY_ENV in capsys.readouterr().err


async def test_balance_counts_requests_per_replica(capsys):
    replicas = itertools.cycle(["10.0.0.1:8000", "10.0.0.2:8000", "10.0.0.3:8000"])

    def handler(request):
        assert (request.method, request.url.path) == ("GET", "/v1/models")
        return httpx.Response(200, json={"data": []}, headers={"X-Upstream": next(replicas)})

    args = argparse.Namespace(requests=30, base_url="http://lb.test")
    async with gateway(handler) as client:
        assert await scale_demo.scene_balance(client, args) == 0

    output = capsys.readouterr().out
    assert output.count("10 lượt") == 3
    assert "3 bản backend" in output
