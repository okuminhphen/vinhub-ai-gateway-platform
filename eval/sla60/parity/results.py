"""Join temporary client, edge, Gateway and F04 evidence. Only publish aggregates."""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import mean


def lines(f):
    return [json.loads(line) for line in f.read_text().splitlines() if line.strip()]


def stats(a):
    a = sorted(a)
    return dict(
        n=len(a),
        avg=round(mean(a), 4) if a else None,
        **{
            k: round(a[ceil(len(a) * q) - 1], 4) if a else None
            for k, q in [("p50", 0.5), ("p95", 0.95), ("p99", 0.99), ("max", 1)]
        },
    )


def host(rows, start, end):
    win = [x for x in rows if start <= x["t"] < end]
    assert len(win) >= max(1, end - start - 3)
    return dict(
        cpu=stats(x["cpu"] for x in win),
        ram_mib=stats(x["ram"] for x in win),
        prod=stats(x["prod"] for x in win),
        driver_host_pct=stats(x["containers"].get("vhpar-driver", [0])[0] / 6 for x in win),
        driver_samples=sum("vhpar-driver" in x["containers"] for x in win),
        oom=win[-1]["oom"] - win[0]["oom"],
        health=Counter(x["health"] for x in win if "health" in x),
    )


def edge(f):
    out = {}
    for line in f.read_text().splitlines():
        s = line.split()
        if s[0] == "-":
            continue
        key = s[0], int(s[1])
        assert key not in out
        out[key] = (int(s[2]), float(s[3]), float(s[4]) if s[4] != "-" and len(s) == 6 else None, s[-1])
    return out


def breakdown(rows):
    t = defaultdict(Counter)
    for model, attempts, status in rows:
        v = t[model]
        v["n"] += 1
        v["fallback"] += int(len(attempts) > 1)
        v["timeout1"] += int(not attempts[0][7])
        v["ok"] += int(status == 200)
    return {k: dict(v, pct=round(100 * v["fallback"] / v["n"], 3)) for k, v in t.items()}


def meets(x):
    return (
        not (x["late"] or x["network"] or x["oom"] or x["app429"] or x["other4xx"])
        and x["errors"] <= x["accepted"] * 0.001
        and set(x["ec"]["health"]) == {"200"}
        and x["ok"] > 0
    )


def qualifies(waves, nominal):
    return (
        bool(waves)
        and all(meets(w) and w["nginx429"] == 0 for w in waves)
        and meets(nominal)
        and nominal["irt_pct"] >= 99
        and not nominal["nginx429"]
    )


def rolling(events):
    q = defaultdict(list)
    for ts, app in sorted(events):
        q[app].append(ts)
    best = 0
    for times in q.values():
        lo = 0
        for hi, t in enumerate(times):
            while times[lo] <= t - 60:
                lo += 1
            best = max(best, hi - lo + 1)
    return best


def analyze(root):
    ec = root / "ec"
    gc = root / "gc"
    db = {k: v for k, *v in [r.split("|") for r in (ec / "db.txt").read_text().splitlines()]}
    ends = {(k, row["index"]): (rid, row) for t, k, rid, row in lines(ec / "end.jsonl")}
    mock = defaultdict(list)
    for x in lines(ec / "mock.jsonl"):
        mock[x[3]].append(x)
    pub, inner = edge(ec / "public.log"), edge(ec / "internal.log")
    e, g = lines(ec / "host.jsonl"), lines(gc / "host.jsonl")
    pg = [list(map(float, s.split())) for s in (ec / "pg.txt").read_text().splitlines()]
    pool = [s.split() for s in (ec / "pool").read_text().splitlines()]
    pool = [(float(t), float(ms), int(n), h, c) for t, ms, n, pid, h, c in pool]
    held = {}
    spans = []
    for t, ms, n, h, c in pool:
        if ms >= 0:
            held[h, c] = t
        elif (h, c) in held:
            spans.append((held.pop((h, c)), t))
    out = {}
    events = []
    for line in (ec / "cases").read_text().splitlines():
        name, b, r, n, hz, chain = line.strip().split(",")
        x = json.loads((gc / (name + ".json")).read_text())
        rows = x["rows"]
        start, end = x["start"], x["end"]
        assert len(rows) == int(n) == len(set(i["i"] for i in rows))
        events.extend((a["t"], a["app"]) for a in rows)
        http = Counter(i["http"] for i in rows)
        success = [a for a in rows if a["http"] == 200]
        assert all(a.get("ok") for a in success)
        cpu, router = host(e, start, end), host(g, start, end)
        v = dict(
            burst=int(b),
            rate=int(r),
            chain=int(chain),
            sent=int(n),
            offered=int(hz),
            start=start,
            end=end,
            seconds=round(end - start, 4),
            http=http,
            ok=len(success),
            network=http[0],
            errors=sum(x["http"] >= 500 for x in rows),
            other4xx=sum(400 <= x["http"] < 500 and x["http"] != 429 for x in rows),
            codes=Counter(i.get("code") for i in rows if i.get("code")),
            rps=round(len(success) / (end - start), 4),
            ec=cpu,
            gcp=router,
            oom=cpu["oom"] + router["oom"],
            latency=stats(a["ms"] / 1000 for a in success),
            all_latency=stats(a["ms"] / 1000 for a in rows if a["http"] != 429),
            late=sum(i["ms"] > 60000 and i["http"] != 429 for i in rows),
            late_ok=sum(i["ms"] > 60000 for i in success),
            raw_client_sha256=hashlib.sha256((gc / (name + ".json")).read_bytes()).hexdigest(),
            pii_sent=sum(i["i"] % 10 == 0 for i in rows),
        )
        ng = app = hits = irt_ok = masked = pii_mock = leak = trace = fb = 0
        gw = []
        up = []
        wait = []
        by_model = []
        by_sim = []
        choices = Counter()
        why = Counter()
        miss = Counter()
        for a in rows:
            key = name, a["i"]
            if key not in pub:
                miss["edge"] += 1
                continue
            status, t, u, lim = pub[key]
            assert status == a["http"] or not a["http"]
            status = a["http"]
            if status == 429:
                if lim == "REJECTED" or inner.get(key, [None] * 4)[3] == "REJECTED":
                    ng += 1
                else:
                    app += 1
                continue
            if key not in ends:
                miss["gateway"] += 1
                continue
            rid, details = ends[key]
            if rid not in db:
                miss["db"] += 1
                miss["db_after_dispatch"] += int(bool(details.get("calls")))
                continue
            d = db[rid]
            trace += 1
            assert d[7] == "policy_v45" or (not d[7] and d[3] == "error")
            if not d[7]:
                miss["no_policy_in_error_trace"] += 1
            hits += int(d[2] == "hit")
            fb += int(d[1] == "t")
            why[d[5] or d[4] or d[8]] += 1
            if details.get("pick"):
                choices[details["pick"].removeprefix("chat-")] += 1
            if not mock.get(rid):
                miss["no_dispatch"] += 1
                continue
            calls = mock[rid]
            leak += int(details.get("leak", False))
            if a["i"] % 10 == 0:
                pii_mock += 1
                masked += int(int(d[6] or 0) > 0)
            by_model.append((calls[0][4], calls, status))
            by_sim.append((details["simulated"].removeprefix("chat-"), calls, status))
            if status == 200:
                assert rid == a["id"]
                irt_ok += int(d[4] == "irt_router")
                sleep = sum(m[1] - m[0] for m in calls)
                gw.append(float(d[0]) / 1000 - sleep)
                if u is not None:
                    up.append(u - sleep)
                    wait.append(
                        t - u + ((inner[key][1] - inner[key][2]) if int(chain) and inner[key][2] is not None else 0)
                    )
        assert ng + app == http[429]
        w = [a for a in pg if start <= a[0] < end]
        v.update(
            irt_all_pct=round(100 * irt_ok / max(1, int(n) - ng), 3),
            trace=trace,
            cache_hits=hits,
            nginx429=ng,
            app429=app,
            accepted=int(n) - ng,
            irt_ok=irt_ok,
            irt_pct=round(100 * irt_ok / len(success), 3) if success else 0,
            irt_choices=choices,
            source=why,
            missing=miss,
            db_fallback=fb,
            pii_mock=pii_mock,
            pii_masked=masked,
            leaks=leak,
            fallback_by_model=breakdown(by_model),
            fallback_by_delay=breakdown(by_sim),
            calls2=sum(len(c) > 1 for _, c, _ in by_model),
            f04_s=stats(gw),
            upstream_s=stats(up),
            queue_s=stats(wait),
            pg_active=stats(a[1] for a in w),
            pg_idle=stats(a[2] for a in w),
            stream=max(a[4] for a in w),
            spool=max(a[5] for a in w),
            pool_wait_ms=stats(ms for t, ms, *_ in pool if start <= t < end and ms >= 0),
            pool_hold_s=stats(z - t for t, z in spans if start <= t < end),
        )
        v["admission_pass"] = meets(v)
        v["edge_status"] = Counter(s[0] for (case, _), s in pub.items() if case == name)
        v["inner_count"] = sum(case == name for case, _ in inner)
        v["client_timeout"] = sum(a.get("exception") == "TimeoutError" for a in rows)
        if int(hz) > 0:
            v["minutes"] = [
                dict(
                    minute=j + 1,
                    latency=stats(a["ms"] / 1000 for a in success if j * 60 <= a["t"] - start < (j + 1) * 60),
                    ec=host(e, start + j * 60, start + (j + 1) * 60),
                    gcp=host(g, start + j * 60, start + (j + 1) * 60),
                )
                for j in range(int(n) // int(hz) // 60)
            ]
        out[name] = v
    return dict(
        runs=out,
        parity=json.loads((ec / "parity.json").read_text()),
        rolling_max=rolling(events),
        health=Counter(x["health"] for x in e),
        aborts=sum(x["abort"] for x in e + g),
        monitors={
            side: dict(
                samples=len(xs),
                prod_peak=max(x["prod"] for x in xs),
                gap_s=round(max(y["t"] - x["t"] for x, y in zip(xs, xs[1:])), 3),
            )
            for side, xs in [("ec", e), ("gc", g)]
        },
        audit=dict(
            db=len(db),
            mock_ids=len(mock),
            attempts=sum(len(a) for a in mock.values()),
            db_attempts=sum(int(a[9]) for a in db.values()),
            missing_db=len(set(mock) - db.keys()),
            missing_mock=len(set(db) - mock.keys()),
            stream_end=int((ec / "stream.txt").read_text()),
            cache=Counter(a[2] for a in db.values()),
            mock_digest=hashlib.sha256("\n".join(sorted(mock)).encode()).hexdigest(),
        ),
        reference=Counter(json.loads((gc / "mix.json").read_text())),
        forced=Counter(json.loads((gc / "forced.json").read_text())),
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    data = analyze(root)
    (root / "report.json").write_text(json.dumps(data, indent=2))
    for k, x in data["runs"].items():
        print(k, x["http"], x["rps"], x["late"], x["latency"]["max"], x["irt_pct"], x["missing"])
