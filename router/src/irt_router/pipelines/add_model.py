"""Thêm một model LLM mới vào router: chỉ cần θ (6 nhóm) và chi phí, KHÔNG train lại bộ đoán.

Vì bộ đoán chỉ đoán (nhóm, a, b) của CÂU, còn P(m) = Σ_g p(g)·σ(a(θ[m,g] − b)) chỉ phụ thuộc model qua θ,
nên thêm model = cho model làm vài trăm câu mốc (a, b đã biết) → ước lượng θ với a, b cố định → ghi vào sổ.

Mọi file trung gian nằm trong data/work/<tên model>/:
    plan.json, anchor_ids.txt, anchor_requests.jsonl      (plan)
    responses.jsonl                                        (run)      ← tốn tiền
    graded.jsonl                                           (grade)    ← llm_judge tốn tiền
    fit.json                                               (fit)
    gate.json                                              (gate)
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from .. import paths
from ..core.irt import Fit, fit_new_model
from ..registry.models import (
    read_registry,
    set_enabled,
    upsert_model,
    validate_registry,
    write_registry_atomic,
)

SEED = 42
SD_FLAG = 0.35  # θ nhóm có SD lớn hơn mức này thì cảnh báo (ước lượng còn mơ hồ)

# Số câu mốc mỗi nhóm. SD hậu nghiệm đo bằng mô phỏng 4 model API × 5 seed (bản thiết kế gốc):
MODES = {
    "quick": {"per_group": 20, "sd_expected": 0.44},
    "full": {"per_group": 55, "sd_expected": 0.33},
    "precise": {"per_group": 100, "sd_expected": 0.27},
}
API_TOKEN_REF_MODELS = ["gpt-5.6-luna", "gemini-3.1-flash-lite", "deepseek-v4-flash", "qwen-flash"]


def work_dir(name: str) -> Path:
    d = paths.WORK / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load_anchor_pool() -> dict[str, dict[str, Any]]:
    p = paths.ANCHORS / "anchor_pool.jsonl"
    if not p.exists():
        raise FileNotFoundError(f"thiếu {p}; chạy scripts/build_anchor_pool.py trước")
    pool = {}
    with p.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            pool[r["id"]] = r
    return pool


def load_requests(ids: set[str] | None = None, split: str | None = None) -> dict[str, dict[str, Any]]:
    out = {}
    files = {"train": paths.TRAIN / "requests.jsonl", "test": paths.TEST / "requests.jsonl"}
    for s, p in files.items():
        if split is not None and s != split:
            continue
        with p.open(encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if ids is not None and r["id"] not in ids:
                    continue
                out[r["id"]] = r
    return out


# ---------------------------------------------------------------- chọn câu mốc
def _vdc(k: int) -> float:
    """Dãy van der Corput cơ số 2: thứ tự lấy tầng sao cho dừng giữa chừng vẫn phủ đều dải b."""
    x, denom = 0.0, 1.0
    while k:
        denom *= 2
        x += (k & 1) / denom
        k >>= 1
    return x


def select_stratified(pool: dict[str, dict[str, Any]], per_group: int, seed: int = SEED,
                      exclude: set[str] = frozenset()) -> dict[str, Any]:
    """Mỗi nhóm: xếp câu theo b, chia `per_group` tầng bằng nhau, lấy NGẪU NHIÊN 1 câu mỗi tầng.

    Tập câu mốc giữ đúng phân bố b của tập train, nên θ ước lượng khớp θ của IRT đầy đủ. (Chọn theo thông tin
    Fisher cao nhất tuy "tối ưu" trên lý thuyết nhưng mô phỏng cho thấy kéo θ thấp 0,3 đến 1,5 vì 2PL không
    khớp hoàn toàn trên cả dải b.) Thứ tự ưu tiên: tầng theo van der Corput, xen kẽ các nhóm.
    """
    rng = random.Random(seed)
    groups = sorted({it["group"] for it in pool.values()})
    keyed: list[tuple[float, int, str]] = []
    per_group_info = {}
    for gk, g in enumerate(groups):
        cand = sorted((i for i in pool if pool[i]["group"] == g and i not in exclude),
                      key=lambda i: (pool[i]["b"], i))
        n = min(len(cand), per_group)
        edges = [round(k * len(cand) / n) for k in range(n + 1)] if n else [0]
        perm = sorted(range(n), key=lambda k: (_vdc(k), k))
        rank = {k: r for r, k in enumerate(perm)}
        for k in range(n):
            i = rng.choice(cand[edges[k]:edges[k + 1]])
            keyed.append(((rank[k] + 0.5) / n, gk, i))
        per_group_info[g] = {"n": n, "candidates": len(cand),
                             "b_range": [round(pool[cand[0]]["b"], 2), round(pool[cand[-1]]["b"], 2)] if cand else None}
    keyed.sort()
    return {"ids": [i for _, _, i in keyed], "per_group": per_group_info, "strategy": "stratified", "seed": seed}


# ---------------------------------------------------------------- ước tính chi phí
def estimate_run_cost(ids: list[str], price_in: float, price_out: float,
                      like_models: list[str] | None = None) -> dict[str, Any]:
    """Token vào/ra THẬT của các model API tương đương trên đúng các câu này × giá model mới."""
    z = np.load(paths.ANCHORS / "anchor_tokens.npz", allow_pickle=True)
    all_ids = [str(x) for x in z["item_ids"]]
    models = [str(m) for m in z["models"]]
    like = [m for m in (like_models or API_TOKEN_REF_MODELS) if m in models]
    pos = {it: k for k, it in enumerate(all_ids)}
    cols = [models.index(m) for m in like]
    rows = np.array([pos[i] for i in ids if i in pos])
    mask = z["has_api_tokens"][rows][:, cols]
    tin = np.where(mask, z["in_tok"][rows][:, cols], np.nan)
    tout = np.where(mask, z["out_tok"][rows][:, cols], np.nan)
    item_in = np.nanmean(tin, axis=1)
    item_out = np.nanmean(tout, axis=1)
    fb_in = float(np.nanmean(item_in)) if np.isfinite(item_in).any() else 700.0
    fb_out = float(np.nanmean(item_out)) if np.isfinite(item_out).any() else 500.0
    item_in = np.where(np.isfinite(item_in), item_in, fb_in)
    item_out = np.where(np.isfinite(item_out), item_out, fb_out)
    usd = float((item_in.sum() * price_in + item_out.sum() * price_out) / 1e6)
    by_model = {}
    for j, m in enumerate(like):
        mi, mo = tin[:, j], tout[:, j]
        if np.isfinite(mi).any():
            by_model[m] = {"mean_in": round(float(np.nanmean(mi)), 1), "mean_out": round(float(np.nanmean(mo)), 1),
                           "usd_if_like_this_model": round(float(len(ids) * (np.nanmean(mi) * price_in + np.nanmean(mo) * price_out) / 1e6), 4)}
    rng = [v["usd_if_like_this_model"] for v in by_model.values()] or [usd]
    return {"n_items": len(ids), "n_items_with_token_data": int(np.isfinite(np.nanmean(tin, axis=1)).sum()),
            "tokens_in_total": int(item_in.sum()), "tokens_out_total": int(item_out.sum()),
            "model_usd": round(usd, 4), "model_usd_range": [round(min(rng), 4), round(max(rng), 4)],
            "note": "token thật của 4 model API trên cùng câu × giá model mới; CHƯA gồm giám khảo llm_judge/ifeval "
                    "và token suy luận ẩn (model reasoning có thể gấp 2-5 lần token ra)",
            "by_like_model": by_model}


def estimate_judge_calls(ids: list[str], pool: dict[str, dict[str, Any]]) -> dict[str, int]:
    c = defaultdict(int)
    for i in ids:
        g = pool[i]["grading"]
        if g in ("llm_judge", "ifeval"):
            c["judge_calls"] += 1
        elif g == "code_tests":
            c["code_sandbox_runs"] += 1
        elif g == "sql_exec":
            c["sql_runs"] += 1
    return dict(c)


# ---------------------------------------------------------------- plan
def plan(name: str, api_model: str, vendor: str, price_in: float, price_out: float, mode: str = "full",
         per_group: int | None = None, seed: int = SEED) -> dict[str, Any]:
    pool = load_anchor_pool()
    n_per = per_group or MODES[mode]["per_group"]
    sel = select_stratified(pool, n_per, seed=seed)
    ids = sel["ids"]
    cost = estimate_run_cost(ids, price_in, price_out)
    extra = estimate_judge_calls(ids, pool)
    wd = work_dir(name)
    p = {
        "created_at": _now(), "name": name, "api_model": api_model, "vendor": vendor,
        "price_in_per_1m": price_in, "price_out_per_1m": price_out,
        "mode": mode if per_group is None else f"custom({per_group}/nhóm)",
        "expected_theta_sd": MODES[mode]["sd_expected"] if per_group is None else None,
        "n_items": len(ids), "per_group": sel["per_group"], "strategy": sel["strategy"], "seed": seed,
        "split_used": "train only", "cost_estimate": cost, "extra_grading": extra,
        "grading_mix": dict(sorted(defaultdict(int, {g: sum(1 for i in ids if pool[i]["grading"] == g)
                                                     for g in {pool[i]["grading"] for i in ids}}).items())),
        "files": {"anchor_ids": str(wd / "anchor_ids.txt"), "anchor_requests": str(wd / "anchor_requests.jsonl")},
    }
    (wd / "anchor_ids.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
    reqs = load_requests(set(ids))
    with (wd / "anchor_requests.jsonl").open("w", encoding="utf-8") as f:
        for i in ids:
            f.write(json.dumps(reqs[i], ensure_ascii=False) + "\n")
    (wd / "plan.json").write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


# ---------------------------------------------------------------- run (gọi model, tốn tiền)
def run(name: str, approved: bool = False, limit: int | None = None, concurrency: int = 4,
        split_file: str = "anchor_requests.jsonl", out_file: str = "responses.jsonl",
        stream: bool = True, max_tokens: int = 4096) -> dict[str, Any]:
    """Gọi model mới trên các câu mốc. KHÔNG chạy nếu approved=False (chỉ in ước tính)."""
    wd = work_dir(name)
    p = json.loads((wd / "plan.json").read_text(encoding="utf-8"))
    if not approved:
        return {"dry_run": True, "would_call": p["n_items"] if limit is None else min(limit, p["n_items"]),
                "cost_estimate": p["cost_estimate"], "extra_grading": p["extra_grading"],
                "hint": "thêm --i-have-approval để chạy thật"}
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from ..providers.client import ChatClient

    reqs = [json.loads(l) for l in (wd / split_file).open(encoding="utf-8") if l.strip()]
    if limit:
        reqs = reqs[:limit]
    out_path = wd / out_file
    done = set()
    if out_path.exists():
        for l in out_path.open(encoding="utf-8"):
            if l.strip():
                d = json.loads(l)
                if not d.get("error"):
                    done.add(d["item_id"])
    todo = [r for r in reqs if r["id"] not in done]
    client = ChatClient(p["vendor"])

    def one(r: dict[str, Any]) -> dict[str, Any]:
        rq = r["request"]
        res = client.chat(p["api_model"], rq["messages"], tools=rq.get("tools"),
                          response_format=rq.get("response_format"), max_tokens=max_tokens, stream=stream)
        return {"item_id": r["id"], "model": name, "api_model": p["api_model"], "ts": _now(),
                "response": res.response_for_grading(), "text": res.text, "tool_calls": res.tool_calls,
                "finish_reason": res.finish_reason, "prompt_tokens": res.prompt_tokens,
                "completion_tokens": res.completion_tokens, "reasoning_tokens": res.reasoning_tokens,
                "ttfat_s": res.ttfat_s, "latency_s": res.latency_s, "error": res.error}

    n_ok = n_err = 0
    with out_path.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = [ex.submit(one, r) for r in todo]
        for fu in as_completed(futs):
            d = fu.result()
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
            f.flush()
            if d["error"]:
                n_err += 1
            else:
                n_ok += 1
    client.close()
    return {"dry_run": False, "requested": len(todo), "ok": n_ok, "errors": n_err, "skipped_done": len(done),
            "out": str(out_path)}


# ---------------------------------------------------------------- grade
def grade(name: str, judge: bool = False, approved_judge: bool = False,
          responses_file: str = "responses.jsonl", out_file: str = "graded.jsonl") -> dict[str, Any]:
    """Chấm responses.jsonl bằng gói graders. llm_judge / ifeval cần giám khảo (tốn tiền) → chỉ chạy khi
    judge=True và approved_judge=True; không thì ghi needs_judge và bỏ khỏi fit."""
    from ..graders import flatten_record, grade as grade_one  # noqa: PLC0415

    wd = work_dir(name)
    p = json.loads((wd / "plan.json").read_text(encoding="utf-8"))
    resp = {}
    for l in (wd / responses_file).open(encoding="utf-8"):
        if l.strip():
            d = json.loads(l)
            resp[d["item_id"]] = d
    reqs = load_requests(set(resp))
    judge_fn = None
    if judge:
        if not approved_judge:
            n_j = sum(1 for i in resp if reqs[i]["eval"]["grading"] in ("llm_judge", "ifeval"))
            return {"dry_run": True, "judge_calls": n_j, "hint": "thêm --i-have-approval để gọi giám khảo"}
        judge_fn = _make_judge_fn(p["vendor"])
    counts: dict[str, int] = defaultdict(int)
    with (wd / out_file).open("w", encoding="utf-8") as f:
        for item_id, d in sorted(resp.items()):
            rec = reqs[item_id]
            if d.get("error") or not (d.get("response") or "").strip():
                row = {"item_id": item_id, "passed": (False if d.get("finish_reason") == "length" else None),
                       "kind": rec["eval"]["grading"], "detail": {"error": d.get("error"), "finish_reason": d.get("finish_reason")}}
            else:
                try:
                    g = grade_one(d["response"], rec, judge_fn=judge_fn)
                    row = {"item_id": item_id, "passed": g.passed, "kind": g.kind, "detail": g.detail}
                except Exception as e:  # noqa: BLE001  (GraderUnavailable: thiếu Docker/DB...)
                    row = {"item_id": item_id, "passed": None, "kind": rec["eval"]["grading"],
                           "detail": {"grader_error": f"{type(e).__name__}: {e}"}}
            counts["pass" if row["passed"] is True else ("fail" if row["passed"] is False else "unknown")] += 1
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"dry_run": False, **counts, "out": str(wd / out_file)}


def _make_judge_fn(answer_vendor: str):
    from ..graders.llm_judge import pick_judges  # noqa: PLC0415
    from ..providers.client import ChatClient  # noqa: PLC0415
    from ..registry.models import read_registry  # noqa: PLC0415

    reg = read_registry(paths.REGISTRY_PATH)
    api_to_vendor = {m["api_model"]: m.get("vendor") for m in reg["models"] if m.get("api_model")}
    judges = pick_judges(answer_vendor)
    clients: dict[str, ChatClient] = {}

    def judge_fn(system: str, user: str) -> str:
        last_err = None
        for jm in judges:
            v = api_to_vendor.get(jm)
            if v is None:
                continue
            c = clients.setdefault(v, ChatClient(v))
            res = c.chat(jm, [{"role": "system", "content": system}, {"role": "user", "content": user}],
                         max_tokens=400, stream=False)
            if not res.error:
                return res.text
            last_err = res.error
        raise RuntimeError(f"không giám khảo nào trả lời: {last_err}")

    return judge_fn


# ---------------------------------------------------------------- fit θ
def fit(name: str, graded_file: str = "graded.jsonl") -> dict[str, Any]:
    wd = work_dir(name)
    pool = load_anchor_pool()
    params = json.loads((paths.PREDICTOR_DIR / "irt_params.json").read_text(encoding="utf-8"))
    base = Fit.from_params(params)
    cells, dropped, raw = [], defaultdict(int), defaultdict(lambda: [0, 0])
    for l in (wd / graded_file).open(encoding="utf-8"):
        if not l.strip():
            continue
        g = json.loads(l)
        i = g["item_id"]
        if i not in pool:
            dropped["not_in_anchor_pool"] += 1
            continue
        if g["passed"] is None:
            dropped["unknown_" + g["kind"]] += 1
            continue
        grp = pool[i]["group"]
        y = 1 if g["passed"] else 0
        cells.append((i, grp, name, y, 1))
        raw[grp][0] += y
        raw[grp][1] += 1
    if not cells:
        raise ValueError("không có ô hợp lệ nào để ước lượng θ")
    res = fit_new_model(base, cells)
    per_group = {g: {"theta": res["theta"][g], "sd": res["theta_sd"][g], "n": raw[g][1],
                     "raw_pass_rate": (raw[g][0] / raw[g][1]) if raw[g][1] else None,
                     "flag_sd_high": res["theta_sd"][g] > SD_FLAG} for g in base.groups}
    out = {"model": name, "fitted_at": _now(),
           "theta": {"chung": res["theta_chung"], **res["theta"]},
           "theta_sd": {"chung": res["theta_chung_sd"], **res["theta_sd"]},
           "n_items": res["n_items"], "per_group": per_group,
           "flagged_groups": [g for g in base.groups if res["theta_sd"][g] > SD_FLAG],
           "dropped": dict(dropped),
           "method": "MAP với a, b CỐ ĐỊNH từ irt_params.json; prior θ_chung~N(0,1), δ~N(0,0,5); SD Laplace"}
    (wd / "fit.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# ---------------------------------------------------------------- chi phí mỗi request
def cost_per_request(price_in: float, price_out: float, responses_file: Path | None = None,
                     ref_model: str = "gpt-5.6-luna", min_shared: int = 20) -> dict[str, Any]:
    """Chi phí TB mỗi request theo cùng phương pháp của sổ: token TB (train) × giá / 1e6.
    Token TB lấy từ model mốc; nếu có token thật của model mới, nhân thêm tỉ lệ token mới/mốc trên câu chung."""
    ct = json.loads(paths.COST_LATENCY_TABLE.read_text(encoding="utf-8"))
    info = ct["models"][ref_model]
    mean_in, mean_out = float(info["mean_prompt_tokens_train"]), float(info["mean_completion_tokens_train"])
    r_in = r_out = 1.0
    n_shared = 0
    note = f"token TB của {ref_model} trên train (chưa có token thật của model mới)"
    if responses_file and Path(responses_file).exists():
        z = np.load(paths.ANCHORS / "anchor_tokens.npz", allow_pickle=True)
        ids = [str(x) for x in z["item_ids"]]
        pos = {it: k for k, it in enumerate(ids)}
        mj = [str(m) for m in z["models"]].index(ref_model)
        a_in = a_out = b_in = b_out = 0.0
        for l in Path(responses_file).open(encoding="utf-8"):
            if not l.strip():
                continue
            d = json.loads(l)
            if d.get("error") or d.get("prompt_tokens") is None or d.get("completion_tokens") is None:
                continue
            k = pos.get(d["item_id"])
            if k is None or not z["has_api_tokens"][k, mj]:
                continue
            a_in += float(d["prompt_tokens"])
            a_out += float(d["completion_tokens"]) + float(d.get("reasoning_tokens") or 0)
            b_in += float(z["in_tok"][k, mj])
            b_out += float(z["out_tok"][k, mj])
            n_shared += 1
        if n_shared >= min_shared and b_in > 0 and b_out > 0:
            r_in, r_out = a_in / b_in, a_out / b_out
            note = f"token TB của {ref_model} × tỉ lệ token model mới/mốc trên {n_shared} câu chung"
    usd = (mean_in * r_in * price_in + mean_out * r_out * price_out) / 1e6
    return {"cost_per_request_usd": usd, "method": note, "ratio_in": round(r_in, 4), "ratio_out": round(r_out, 4),
            "n_shared_items": n_shared}


# ---------------------------------------------------------------- register / enable
def register(name: str, enable: bool = False, registry_path: Path | None = None) -> dict[str, Any]:
    """Ghi model mới vào sổ với enabled=False (mặc định). Bật bằng `enable`, sau khi người duyệt xem gate.json."""
    wd = work_dir(name)
    p = json.loads((wd / "plan.json").read_text(encoding="utf-8"))
    ft = json.loads((wd / "fit.json").read_text(encoding="utf-8"))
    rp = Path(registry_path or paths.REGISTRY_PATH)
    reg = read_registry(rp)
    cost = cost_per_request(p["price_in_per_1m"], p["price_out_per_1m"], wd / "responses.jsonl")
    lat = _latency_from_responses(wd / "responses.jsonl")
    gate_p = wd / "gate.json"
    gate = json.loads(gate_p.read_text(encoding="utf-8")) if gate_p.exists() else None
    entry = {
        "name": name, "api_model": p["api_model"], "vendor": p["vendor"],
        "theta": ft["theta"], "theta_sd": ft["theta_sd"],
        "cost_per_request_usd": float(cost["cost_per_request_usd"]),
        "price_in_per_1m": float(p["price_in_per_1m"]), "price_out_per_1m": float(p["price_out_per_1m"]),
        "median_out_tokens": lat.get("median_out_tokens"),
        "median_out_tokens_by_group": None,
        "latency": ({"ttfat_s": lat["ttfat_s"], "tok_s": lat["tok_s"], "source": "measured",
                     "note": f"đo trên {lat['n']} câu mốc khi thêm model"} if lat.get("ttfat_s") else None),
        "capabilities": {"supports_tools": True, "supports_structured_output": True, "context_window": None},
        "enabled": bool(enable), "source": "added", "added_at": dt.date.today().isoformat(),
        "cost_basis": cost,
        "gate": ({"passed": gate.get("passed"), "checked_at": gate.get("checked_at")} if gate else None),
        "notes": f"θ ước lượng với a, b cố định trên {ft['n_items']} câu mốc; nhóm SD cao: {ft['flagged_groups'] or 'không'}",
    }
    new_reg = upsert_model(reg, entry)
    new_reg["updated_at"] = _now()
    validate_registry(new_reg, groups=reg["groups"])
    v = write_registry_atomic(rp, new_reg, groups=reg["groups"])
    return {"registry": str(rp), "registry_version": v, "model": name, "enabled": bool(enable),
            "cost_per_request_usd": entry["cost_per_request_usd"], "latency": entry["latency"]}


def set_model_enabled(name: str, enabled: bool, registry_path: Path | None = None) -> dict[str, Any]:
    rp = Path(registry_path or paths.REGISTRY_PATH)
    reg = set_enabled(read_registry(rp), name, enabled)
    reg["updated_at"] = _now()
    v = write_registry_atomic(rp, reg, groups=reg["groups"])
    return {"registry": str(rp), "registry_version": v, "model": name, "enabled": enabled}


def _latency_from_responses(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    ttf, tot, outs = [], [], []
    for l in path.open(encoding="utf-8"):
        if not l.strip():
            continue
        d = json.loads(l)
        if d.get("error"):
            continue
        if d.get("ttfat_s"):
            ttf.append(float(d["ttfat_s"]))
        ct = d.get("completion_tokens")
        if ct and d.get("latency_s") and d.get("ttfat_s") and d["latency_s"] > d["ttfat_s"]:
            tot.append(float(ct) / (d["latency_s"] - d["ttfat_s"]))
        if ct is not None:
            outs.append(float(ct))
    out: dict[str, Any] = {"n": len(ttf)}
    if ttf:
        out["ttfat_s"] = round(statistics.median(ttf), 3)
    if tot:
        out["tok_s"] = round(statistics.median(tot), 1)
    if outs:
        out["median_out_tokens"] = round(statistics.median(outs), 1)
    return out
