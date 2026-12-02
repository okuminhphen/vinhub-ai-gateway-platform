"""Thử LLM nhỏ + vector search (pgvector) cho phân loại độ khó, so với kNN thuần và cascade.

Với mỗi prompt val/test: lấy 8 láng giềng gần nhất trong tập train (kèm nhãn) và thống kê
kNN k=61; gọi LLM nhỏ trả JSON {"difficulty", "p_cheap_ok"}. Kết quả LLM lưu vào .jsonl để
chạy lại không tốn thêm. Sau đó so sánh: knn, llm, trung bình, cascade (chỉ gọi LLM khi kNN
không chắc), với ngưỡng/băng chọn trên VALIDATION, đo TEST một lần.

Chạy: python -I cascade_eval.py <pkl> <labeled.csv> <embeddings.npy> <embedding_ids.json> <thư_mục_ra> <file_env> [model] [giới_hạn_mỗi_tập]
Chỉ gửi prompt benchmark công khai tới OpenAI. Key đọc từ file env, không in.
"""
import csv
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from cheap_route_eval import CHEAP, STRONG, auc, pick_threshold, route_metrics  # noqa: E402
from embed_prompts import read_key  # noqa: E402
from label_difficulty_demo import SafeUnpickler  # noqa: E402
from pgvector_knn import psql  # noqa: E402

LABELS = ["easy", "medium", "hard"]
K_LLM, K_STAT = 8, 61
SYSTEM = (
    "Bạn phân loại độ khó của prompt để quyết định dùng model rẻ hay model mạnh. "
    "Bạn được cho prompt cần đánh giá và các prompt tương tự đã có nhãn. "
    "Nhãn của ví dụ: difficulty (easy/medium/hard, hard = ít model trả lời đúng) và "
    "cheap_ok (1 nếu model rẻ trả lời đúng). Chỉ trả JSON: "
    '{"difficulty": "easy|medium|hard", "p_cheap_ok": số từ 0 đến 1}. '
    "p_cheap_ok là xác suất model rẻ trả lời đúng prompt cần đánh giá."
)


def llm_call(model, key, user):
    body = json.dumps({
        "model": model, "temperature": 0, "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
    }).encode()
    for attempt in range(6):
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions", body,
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                d = json.load(r)
            return json.loads(d["choices"][0]["message"]["content"]), d["usage"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 5:
                time.sleep(2 ** attempt)
                continue
            return {"error": f"http {e.code}"}, {"prompt_tokens": 0, "completion_tokens": 0}
        except (OSError, json.JSONDecodeError, KeyError):  # gồm URLError, ConnectionResetError, timeout
            time.sleep(2 ** attempt)
    return {"error": "retries"}, {"prompt_tokens": 0, "completion_tokens": 0}


def valid(o):
    try:
        return o["difficulty"] in LABELS and 0 <= float(o["p_cheap_ok"]) <= 1
    except (KeyError, TypeError, ValueError):
        return False


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    pkl, csv_path, emb_path, ids_path, out, env = sys.argv[1:7]
    model = sys.argv[7] if len(sys.argv) > 7 else "gpt-4o-mini"
    limit = int(sys.argv[8]) if len(sys.argv) > 8 else None
    ct = "p135-infra-postgres-1"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    key = read_key(env)
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    ids = [r["sample_id"] for r in rows]
    assert json.loads(Path(ids_path).read_text(encoding="utf-8")) == ids
    idx = {s: i for i, s in enumerate(ids)}
    with open(pkl, "rb") as fh:
        df = SafeUnpickler(fh).load().set_index("sample_id")
    df = df[~df.index.duplicated()].loc[ids]
    cs, ss = df[CHEAP].astype(float).to_numpy(), df[STRONG].astype(float).to_numpy()
    cc, sc = df[f"{CHEAP}|total_cost"].astype(float).to_numpy(), df[f"{STRONG}|total_cost"].astype(float).to_numpy()
    y = (cs >= 0.5).astype(int)
    yd = np.array([LABELS.index(r["difficulty"]) for r in rows])
    split = np.array([r["split"] for r in rows])
    text = [r["prompt_text"] for r in rows]

    # láng giềng từ pgvector (chỉ train)
    knn_p = np.zeros(len(rows))
    knn_conf = np.zeros(len(rows))
    knn_vote = np.zeros(len(rows), dtype=int)
    neigh = {}
    for sp in ("val", "test"):
        sql = (f"select q.sample_id, n.rk, n.sample_id, n.difficulty, n.cheap_ok, n.sim from prompt_embeddings q "
               f"cross join lateral (select t.sample_id, t.difficulty, t.cheap_ok, 1-(t.embedding <=> q.embedding) sim, "
               f"row_number() over (order by t.embedding <=> q.embedding) rk from prompt_embeddings t "
               f"where t.split='train' order by t.embedding <=> q.embedding limit {K_STAT}) n where q.split='{sp}'")
        by = {}
        for line in psql(ct, sql).strip().splitlines():
            q, rk, nid, dif, ok, sim = line.split("|")
            by.setdefault(q, []).append((int(rk), nid, dif, int(ok), float(sim)))
        for q, lst in by.items():
            lst.sort()
            i = idx[q]
            sims = np.array([t[4] for t in lst])
            knn_p[i] = float((sims * np.array([t[3] for t in lst])).sum() / sims.sum())
            votes = {lab: 0.0 for lab in LABELS}
            for t in lst:
                votes[t[2]] += t[4]
            knn_vote[i] = LABELS.index(max(votes, key=votes.get))
            knn_conf[i] = max(votes.values()) / sum(votes.values())
            neigh[i] = lst[:K_LLM]

    target = [i for sp in ("val", "test") for i in np.where(split == sp)[0][:limit]]
    cache_path = out / f"llm_{model}.jsonl"
    cache = {}
    if cache_path.exists():
        for line in cache_path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            cache[r["sample_id"]] = r

    def job(i):
        sid = ids[i]
        if sid in cache and valid(cache[sid]["out"]):
            return cache[sid]
        ex = "\n\n".join(
            f"Ví dụ {n + 1} (difficulty={t[2]}, cheap_ok={t[3]}):\n{text[idx[t[1]]][:600]}"
            for n, t in enumerate(neigh[i]))
        user = f"{ex}\n\nPrompt cần đánh giá:\n{text[i][:1500]}"
        o, u = llm_call(model, key, user)
        return {"sample_id": sid, "out": o, "usage": u}

    todo = [i for i in target if not (ids[i] in cache and valid(cache[ids[i]]["out"]))]
    print(f"Cần gọi LLM cho {len(todo)}/{len(target)} prompt (model {model})", flush=True)
    with ThreadPoolExecutor(8) as ex, cache_path.open("a", encoding="utf-8") as fh:
        for n, r in enumerate(ex.map(job, todo), 1):
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            cache[r["sample_id"]] = r
            if n % 200 == 0:
                print(n, "/", len(todo), flush=True)

    p_llm = np.full(len(rows), np.nan)
    d_llm = np.full(len(rows), -1)
    tok_in = tok_out = bad = 0
    for i in target:
        r = cache[ids[i]]
        tok_in += r["usage"].get("prompt_tokens", 0)
        tok_out += r["usage"].get("completion_tokens", 0)
        if valid(r["out"]):
            p_llm[i] = float(r["out"]["p_cheap_ok"])
            d_llm[i] = LABELS.index(r["out"]["difficulty"])
        else:
            bad += 1
    # JSON lỗi: lùi về kết quả kNN (đúng như thiết kế cascade)
    fallback = np.isnan(p_llm)
    p_llm = np.where(fallback, knn_p, p_llm)
    d_llm = np.where(fallback, knn_vote, d_llm)

    va = np.zeros(len(rows), bool)
    te = np.zeros(len(rows), bool)
    for i in target:
        (va if split[i] == "val" else te)[i] = True

    def macro_f1(t, p):
        f = []
        for c in range(3):
            tp = ((p == c) & (t == c)).sum()
            f.append(2 * tp / max(1, 2 * tp + ((p == c) & (t != c)).sum() + ((p != c) & (t == c)).sum()))
        return float(np.mean(f))

    # cascade cho cheap_ok: dùng kNN nếu xa 0,5 đủ (băng chọn trên val), ngược lại dùng LLM
    best_band = max((b for b in (0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3)),
                    key=lambda b: auc(y[va], np.where(np.abs(knn_p[va] - 0.5) >= b, knn_p[va], p_llm[va])))
    use_llm = np.abs(knn_p - 0.5) < best_band
    cands = {
        "knn": knn_p, "llm": p_llm, "knn+llm_trung_binh": (knn_p + p_llm) / 2,
        "cascade": np.where(use_llm, p_llm, knn_p),
    }
    res = {"model": model, "n_val": int(va.sum()), "n_test": int(te.sum()), "llm_invalid_json": bad,
           "tokens": {"prompt": tok_in, "completion": tok_out}, "cascade_band_from_val": best_band,
           "cascade_llm_call_share": {"val": round(float(use_llm[va].mean()), 3), "test": round(float(use_llm[te].mean()), 3)},
           "cheap_ok": {}, "difficulty_3class": {}}
    for name, p in cands.items():
        thr, mv = pick_threshold(p[va], cs[va], ss[va], cc[va], sc[va])
        mt = route_metrics(p[te], thr, cs[te], ss[te], cc[te], sc[te])
        res["cheap_ok"][name] = {
            "val_auc": round(auc(y[va], p[va]), 4), "test_auc": round(auc(y[te], p[te]), 4),
            "threshold_from_val": round(thr, 4),
            "test_quality": round(mt["quality"], 4), "test_cost_usd_per_1k": round(mt["cost_usd_per_1k"], 4),
            "test_cheap_share": round(mt["cheap_share"], 4)}
    base = route_metrics(np.zeros(te.sum()), 2, cs[te], ss[te], cc[te], sc[te])
    res["always_strong_test"] = {k: round(v, 4) for k, v in base.items()}
    # 3 mức: kNN vote, LLM, cascade theo độ đồng thuận kNN (băng chọn trên val)
    best_c = max((c for c in (0.4, 0.5, 0.6, 0.7, 0.8)), key=lambda c: macro_f1(
        yd[va], np.where(knn_conf[va] >= c, knn_vote[va], d_llm[va])))
    d_cas = np.where(knn_conf >= best_c, knn_vote, d_llm)
    for name, d in (("knn_vote", knn_vote), ("llm", d_llm), ("cascade", d_cas)):
        res["difficulty_3class"][name] = {
            "val_acc": round(float((d[va] == yd[va]).mean()), 4), "val_macro_f1": round(macro_f1(yd[va], d[va]), 4),
            "test_acc": round(float((d[te] == yd[te]).mean()), 4), "test_macro_f1": round(macro_f1(yd[te], d[te]), 4)}
    res["cascade_vote_conf_from_val"] = best_c
    (out / f"cascade_result_{model}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
