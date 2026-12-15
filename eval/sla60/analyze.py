"""Summarise a private measurement directory. Never export request IDs."""

import gzip
import hashlib
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

if __package__:
    from .experiment import classify, delay
else:
    from experiment import classify, delay


def quant(v, p=0.95):
    v = sorted(v)
    return round(v[math.ceil(len(v) * p) - 1], 4) if v else None


def summary(v):
    v = list(v)
    return dict(
        n=len(v),
        p50=quant(v, 0.5),
        p95=quant(v),
        p99=quant(v, 0.99),
        peak=quant(v, 1),
        mean=round(statistics.mean(v), 4) if v else None,
    )


def read(f):
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()]


def counts(v):
    return Counter(str(x) for x in v)


def digest(ids):
    return hashlib.sha256("".join(i + "\n" for i in sorted(ids)).encode()).hexdigest()


def peak(intervals):
    n = best = 0
    for _, delta in sorted([(a, 1) for a, b in intervals] + [(b, -1) for a, b in intervals]):
        n += delta
        best = max(n, best)
    return best


def host(samples, start, end):
    win = [x for x in samples if start <= x["t"] < end]
    assert len(win) >= max(1, end - start - 3)
    names = set().union(*(x["containers"].keys() for x in win))
    detail = {}
    for k in sorted(names):
        if not k.startswith(("vhzero-sla", "smartroute-gcp-router")):
            continue
        data = [x["containers"][k] for x in win if k in x["containers"]]
        detail[k] = {
            "cpu_mean": round(statistics.mean(v[0] for v in data), 2),
            "cpu_peak": max(v[0] for v in data),
            "ram_peak": max(v[1] for v in data),
            "oom": max(v[2] for v in data),
        }
        if len(data[0]) > 3:
            detail[k].update(fd=max(x[3] for x in data), sockets=max(x[4] for x in data))
    return dict(
        cpu=summary(x["cpu"] for x in win),
        max_gap_s=round(
            max([y["t"] - x["t"] for x, y in zip(win, win[1:])] + [win[0]["t"] - start, end - win[-1]["t"]]), 3
        ),
        ram=summary(x["ram"] for x in win),
        containers=detail,
        oom_delta=win[-1]["oom"] - win[0]["oom"],
    )


def merge_nginx(v):
    return float(v[-3]), float(v[-2]) if v[-2] != "-" else None, int(v[-1])


def per_model(rows, db, mocks, server):
    by_index = {row["index"]: rid for rid, row in server}
    stats = defaultdict(Counter)
    for x in rows:
        rid = by_index.get(x["i"]) or x.get("id")
        if rid not in mocks:
            continue
        calls = sorted(mocks[rid], key=lambda c: c[8])
        first = calls[0]
        for c in calls:
            t = stats[c[4]]
            t["attempts"] += 1
            t["predicted_ge25"] += int(c[5] >= 25)
            t["actual_ge25"] += int(c[1] - c[0] >= 25)
            t["cancelled"] += int(not c[7])
            t["at_cap"] += int(not c[7] and c[1] - c[0] >= c[6] - 0.1)
        v = stats[first[4]]
        v["primary"] += 1
        v["irt_primary"] += int(rid in db and db[rid][6] == "irt_router")
        v["primary_at_cap"] += int(not first[7] and first[1] - first[0] >= first[6] - 0.1)
        v["primary_predicted_ge25"] += int(first[5] >= 25)
        v["fallback"] += int(len(calls) > 1)
        v["db_fallback"] += int(rid in db and db[rid][2] == "t")
        v["primary_actual_ge25"] += int(first[1] - first[0] >= 25)
        v["fallback_ok"] += int(len(calls) > 1 and x["http"] == 200)
        v["ok"] += int(x["http"] == 200)
    return {
        k: dict(v, fallback_pct=round(100 * v["fallback"] / v["primary"], 3) if v["primary"] else None)
        for k, v in stats.items()
    }


def scenarios(count):
    """Counterfactual only. No HTTP calls, no assumption about actual router choices."""
    estimates = json.loads(Path(__file__).with_name("estimates.json").read_text())
    out = {}
    for model, base in estimates.items():
        values = [delay("Variable", model, index, 1) for index in range(count)]
        out[model] = dict(
            base_s=base,
            n=count,
            ge24=sum(v >= 24 for v in values),
            ge25=sum(v >= 25 for v in values),
            planned_s=summary(values),
        )
    return out


def run(d, phases):
    ec = read(d / "health.jsonl")
    gc = read(d / "gcp.jsonl")
    result = dict(
        runs={},
        health=counts(x["health"] for x in ec),
        monitoring={
            h: dict(
                samples=len(v),
                abort=sum(x.get("abort", False) for x in v),
                max_gap_s=round(max(y["t"] - x["t"] for x, y in zip(v, v[1:])), 3),
                prod_peak=max(x.get("prod", 0) for x in v),
            )
            for h, v in [("ec2", ec), ("gcp", gc)]
        },
        audit={},
        per_model={},
        soak=[],
        cache_hits=0,
    )
    for mode in phases:
        folder = d / mode
        db = {k: v for k, *v in [x.split("|") for x in (folder / "db.txt").read_text().splitlines()]}
        pg = [list(map(float, x.split())) for x in (folder / "pg.txt").read_text().splitlines()]
        ends = defaultdict(list)
        for t, k, i, row in read(folder / "end.jsonl"):
            ends[k].append((i, row))
        mocks = defaultdict(list)
        for x in read(folder / "mock.jsonl"):
            mocks[x[3]].append(x)
        pool = []
        timing = {}
        rejected = Counter()
        reject_time = defaultdict(list)
        edge_errors = defaultdict(list)
        if mode == "B":
            pool = [
                (float(a), float(b), int(c), host_id, conn)
                for a, b, c, pid, host_id, conn in (x.split() for x in (folder / "pool").read_text().splitlines())
            ]
            for line in (folder / "timing.log").read_text().splitlines():
                fields = line.split()
                if not fields or fields[0] == "-":
                    continue
                k, index, code = fields[:3]
                if code == "429":
                    rejected[k] += 1
                    reject_time[k].append(float(fields[3]) * 1000)
                if code.startswith("5"):
                    edge_errors[k].append(float(fields[3]) * 1000)
                if len(fields) == 6:
                    timing[k, int(index)] = merge_nginx(fields)
        result["audit"][mode] = dict(
            db=len(db),
            mock_ids=len(mocks),
            completed=sum(x[7] for a in mocks.values() for x in a),
            attempts=sum(len(a) for a in mocks.values()),
            db_hash=digest(db),
            mock_hash=digest(mocks),
            missing=len(set(mocks) - db.keys()),
            extra=len(set(db) - mocks.keys()),
            cache=counts(v[4] for v in db.values()),
            priced=sum(bool(v[3]) for v in db.values()),
            db_attempts=sum(int(v[8]) for v in db.values()),
            db_status=counts(v[5] for v in db.values()),
            cap_seconds=counts(c[6] for a in mocks.values() for c in a),
            routes=counts(v[6] for v in db.values()),
            states=(folder / "states").read_text().splitlines() if (folder / "states").exists() else [],
            oom=len(read(folder / "oom.jsonl")),
            nginx429=sum(rejected.values()),
        )
        if mode == "B" and (folder / "stream.txt").exists():
            result["audit"][mode]["stream_end"] = (folder / "stream.txt").read_text().splitlines()
        result["cache_hits"] += result["audit"][mode]["cache"].get("hit", 0)
        checkout = {}
        spans = defaultdict(list)
        for t, wait, _, replica, conn in pool:
            key = (replica, conn)
            if wait >= 0:
                checkout[key] = t
            elif key in checkout:
                spans[replica].append((checkout.pop(key), t))
        for f in sorted(folder.glob("*.time"), key=lambda x: json.loads(x.read_text())[0]):
            name = f.stem
            start, end = json.loads(f.read_text())
            gz = f.with_suffix(".jsonl.gz")
            with gzip.open(gz, "rt", encoding="utf8") as stream:
                rows = [json.loads(x) for x in stream]
            n = len(rows)
            assert n == len(set(x["i"] for x in rows))
            http = counts(x["http"] for x in rows)
            ok = [x for x in rows if x["http"] == 200]
            assert all(x.get("ok") for x in ok)
            timeouts = sum(bool(x.get("timeout")) for x in rows)
            ms = [x["ms"] / 1000 for x in ok]
            late = sum(x["ms"] > 60000 for x in rows)
            errors = sum(x["http"] >= 500 for x in rows)
            user_ids = [x["id"] for x in ok]
            traced = [rid for rid in user_ids if rid in db]
            ai = sum(db[rid][6] == "irt_router" for rid in traced)
            server = ends[name]
            active = [
                (x["irt_start"], x["irt_start"] + x["irt_ms"] / 1000) for _, x in server if x.get("irt_ms") is not None
            ]
            mock = {rid: sum(c[1] - c[0] for c in mocks.get(rid, [])) for rid in user_ids}
            ng = [
                (timing[name, x["i"]], mock[x["id"]])
                for x in ok
                if (name, x["i"]) in timing and timing[name, x["i"]][1] is not None
            ]
            pgwin = [x for x in pg if start <= x[0] < end]
            pw = [v for v in pool if start <= v[0] < end and v[1] >= 0]
            cpu = host(ec, start, end)
            gcp = host(gc, start, end)
            oom = sum(x["oom_delta"] for x in (cpu, gcp))
            state = classify(n - len(ok) - http["429"], late, http["429"], oom)
            pending = [(x["t"], x["t"] + x["ms"] / 1000) for x in rows]
            perf = dict(
                n=n,
                sent=sum("sent" in x for x in rows),
                start_utc_s=start,
                end_utc_s=end,
                sent_first60=sum(x.get("sent", end) < start + 60 for x in rows),
                exceptions=counts(x["exception"] for x in rows if "exception" in x),
                irt_all_traces=sum(db[i][6] == "irt_router" for i, _ in server if i in db),
                workers=len({x.get("worker") for _, x in server if x.get("worker")}),
                mock_peak=peak([(a[0], a[1]) for i, _ in server for a in mocks.get(i, [])]),
                mock_elapsed_s=summary(mock.values()),
                http=http,
                ok=len(ok),
                timeouts=timeouts,
                errors=errors,
                late=late,
                late_ok=sum(v > 60 for v in ms),
                irt=ai,
                irt_pct=round(100 * ai / n, 3),
                irt_pct_ok=round(100 * ai / len(ok), 3) if ok else None,
                seconds=round(end - start, 4),
                rps=round(len(ok) / (end - start), 4),
                e2e_s=summary(ms),
                all_s=summary(x["ms"] / 1000 for x in rows),
                reject_ms=summary(x["ms"] for x in rows if x["http"] == 429),
                status=state,
                threshold_001=not late and errors / n <= 0.001 and not oom and not http["0"],
                nginx_wait_s=summary(t - u for (t, u, _), m in ng),
                nginx_overhead_s=summary(u - m for (_, u, _), m in ng),
                nginx_reuse=sum(v[2] > 1 for v, _ in ng),
                nginx429=rejected[name],
                edge_reject_ms=summary(reject_time[name]),
                edge_5xx_ms=summary(edge_errors[name]),
                f04_overhead_s=summary(float(db[i][0]) / 1000 - mock[i] for i in traced),
                irt_rpc_ms=summary(x["irt_ms"] for _, x in server if "irt_ms" in x),
                irt_service_ms=summary(x["irt_server_ms"] for _, x in server if x.get("irt_server_ms") is not None),
                irt_outstanding_peak=peak(active),
                pg_active=summary(x[1] for x in pgwin),
                pg_idle=summary(x[2] for x in pgwin),
                pg_total=summary(x[3] for x in pgwin),
                redis_stream_max=max(x[4] for x in pgwin),
                spool_max=max(x[5] for x in pgwin),
                pool_wait_ms=summary(x[1] for x in pw),
                pool_borrowed_max=max([x[2] for x in pw] or [0]),
                ec2=cpu,
                gcp=gcp,
                oom=oom,
                outstanding_peak=peak(pending),
                outstanding_at_60=sum(a <= start + 60 < b for a, b in pending),
                server_finished=len(server),
                trace_reasons=counts(db[i][7] for i, _ in server if i in db),
                http200_missing_db=len(set(user_ids) - db.keys()),
                http200_missing_mock=len(set(user_ids) - mocks.keys()),
                sha256=hashlib.sha256(gz.read_bytes()).hexdigest(),
            )
            if mode == "B":
                # Thread ownership is not implied. Count simultaneous borrows while mock sleeps.
                concurrency = []
                for replica, windows in spans.items():
                    concurrency.append(peak([(lo, hi) for lo, hi in windows if start <= lo < end]))
                perf["pool_checkout_over_15s"] = sum(
                    hi - lo >= 15 for windows in spans.values() for lo, hi in windows if start <= lo < end
                )
                perf["observed_peak_pool_per_replica"] = max(concurrency, default=0)
                perf["pool_hold_s"] = summary(
                    hi - lo for windows in spans.values() for lo, hi in windows if start <= lo < end
                )
            if name == "Saturation":
                perf["first60_ec2"] = host(ec, start, start + 60)
                perf["first60_gcp"] = host(gc, start, start + 60)
                perf["backlog_by_10s"] = [sum(a <= start + t < b for a, b in pending) for t in range(10, 61, 10)]
            if mode == "B" and name == "Variable":
                perf["chosen_matches_mock"] = sum(
                    bool(x.get("pick"))
                    and bool(mocks[i])
                    and x["pick"].removeprefix("chat-") == mocks[i][0][4].removeprefix("chat-")
                    for i, x in server
                )
            if perf["nginx429"] != http["429"]:
                raise ValueError(f"429 mismatch for {name}")
            result["runs"][name] = perf
            if name == "Variable":
                result["per_model"] = per_model(rows, db, mocks, server)
                result["counterfactual_only"] = scenarios(n)
            if name == "Soak":
                for k in range(15):
                    a = start + k * 60
                    b = a + 60
                    batch = [x for x in rows if a <= x["t"] < (b if k < 14 else end)]
                    result["soak"].append(
                        dict(
                            minute=k + 1,
                            n=len(batch),
                            ok=sum(x["http"] == 200 for x in batch),
                            e2e_s=summary(x["ms"] / 1000 for x in batch if x["http"] == 200),
                            ec2=host(ec, a, b),
                            gcp=host(gc, a, b),
                        )
                    )
    # finish.sh refuses to export if the socket guard recorded a blocked connection.
    # Report zero only for this instrumented mock run with every success accounted for.
    complete = all(
        a["attempts"] and not a["missing"] and not a["extra"] and a["attempts"] == a["db_attempts"]
        for a in result["audit"].values()
    )
    if complete and all(not r["http200_missing_mock"] and not r["http200_missing_db"] for r in result["runs"].values()):
        result.update(external_llm_calls=0, real_llm_cost_usd=0)
    return result


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    data = run(folder, sys.argv[2] if len(sys.argv) > 2 else "AB")
    (folder / "summary.json").write_text(json.dumps(data, indent=2))
    for name, v in data["runs"].items():
        print(name, v["http"], v["late"], v["irt_pct_ok"], v["rps"], v["e2e_s"]["p95"], v["status"])
