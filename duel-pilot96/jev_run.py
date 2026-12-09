"""Lượt thử 96 câu, phía Jev: gọi SmartRouter production (Jev jev-1.14.0) chọn trong 12 model của sổ IRT.

Chạy bằng python của .venv dự án, PYTHONPATH trỏ tới một checkout có src/services/smart_routing bản Jev.
  python jev_run.py --requests <router/data/test/requests.jsonl> --env-file <.env> [--limit 5] [--budget 0.03]

- Dùng nguyên SmartRouter.route + build_jev_payload + JevClient của production (timeout 5 s, 1 lần thử lại,
  objective mặc định balanced 0,7/0,2/0,1, cắt 6.000 ký tự).
- Che PII từng message bằng redact_pii trước khi gửi.
- Gọi tuần tự để đo độ trễ sạch. Dừng khi tổng phí Jev chạm trần.
- Ghi tiếp vào jev_choices.jsonl (bỏ qua id đã có), không in khóa API.
"""
import argparse
import asyncio
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from src.models.f02 import ChatMessage  # noqa: E402
from src.services.prompt_routing import count_pii_redactions  # noqa: E402
from src.services.smart_routing.contracts import (  # noqa: E402
    ModelCapabilityFlags, ModelCapabilityProfile, ModelPricingInfo, SmartRoutingObjective)
from src.services.smart_routing.decision_builder import MAX_PROMPT_CHARS_FOR_JEV  # noqa: E402
from src.services.smart_routing.jev_client import JevClient  # noqa: E402
from src.services.smart_routing.router import SmartRouter  # noqa: E402

HERE = Path(__file__).resolve().parent
UNKNOWN_COST_GUARD = Decimal("0.0003")     # nếu Jev không trả usage, tính dè dặt vào trần


def read_env_key(path: Path, name: str) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


class StaticRegistry:
    def __init__(self, profiles):
        self._profiles = list(profiles)

    def list_profiles(self, include_disabled=True, at=None):
        return list(self._profiles)


class RecordingJev:
    """Bọc JevClient để giữ lại kết quả thô của lượt gọi gần nhất."""
    def __init__(self, inner: JevClient):
        self.inner = inner
        self.model = inner.model
        self.last = None
        self.last_payload_chars = 0

    async def decide(self, payload):
        self.last_payload_chars = len(json.dumps(payload, ensure_ascii=False))
        self.last = await self.inner.decide(payload)
        return self.last

    async def aclose(self):
        await self.inner.aclose()


def load_profiles(models_file: Path):
    spec = json.loads(models_file.read_text(encoding="utf-8"))
    caps = spec["capabilities_all"]
    return [ModelCapabilityProfile(
        model_id=m["model_id"], model_name=m["model_id"], display_name=m["display_name"],
        provider_id=m["provider"], provider=m["provider"], description=m["description"],
        capabilities=ModelCapabilityFlags(**caps),
        pricing=ModelPricingInfo(input_per_million_tokens=Decimal(str(m["price_in"])),
                                 output_per_million_tokens=Decimal(str(m["price_out"]))),
        metadata_source="duel-pilot96") for m in spec["models"]]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", required=True, type=Path)
    ap.add_argument("--env-file", required=True, type=Path)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--budget", type=float, default=0.03)
    ap.add_argument("--models-file", type=Path, default=HERE / "jev_models.json")
    ap.add_argument("--out", type=Path, default=HERE / "jev_choices.jsonl")
    ap.add_argument("--ids-file", type=Path, default=HERE / "sample_ids.json")
    ap.add_argument("--tag", default="duel96")
    a = ap.parse_args()

    key = read_env_key(a.env_file, "TYPESAFE_API_KEY")
    if not key:
        sys.exit("Thiếu TYPESAFE_API_KEY trong file env")
    ids = json.loads(a.ids_file.read_text(encoding="utf-8"))["ids"]
    reqs = {}
    for line in a.requests.open(encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in set(ids):
            reqs[r["id"]] = r["request"]

    out_path = a.out
    done, spent = set(), Decimal(0)
    if out_path.exists():
        for line in out_path.open(encoding="utf-8"):
            row = json.loads(line)
            done.add(row["id"])
            spent += Decimal(str(row["router_cost_usd"])) if row["router_cost_usd"] is not None else UNKNOWN_COST_GUARD
    todo = [i for i in ids if i not in done]
    if a.limit:
        todo = todo[: a.limit]
    print(f"đã có {len(done)} câu, phí đã ghi {spent:.6f} USD; lượt này chạy {len(todo)} câu, trần {a.budget} USD")

    jev = RecordingJev(JevClient(api_key=key))          # mặc định production: typesafe, jev-1.14.0, 5000 ms, 1 retry
    router = SmartRouter(StaticRegistry(load_profiles(a.models_file)), jev_client=jev)
    objective = SmartRoutingObjective()                 # balanced 0,7/0,2/0,1
    budget = Decimal(str(a.budget))

    with out_path.open("a", encoding="utf-8") as f:
        for n, it in enumerate(todo, 1):
            if spent >= budget:
                print(f"DỪNG: chạm trần {budget} USD sau {n - 1} câu")
                break
            q = reqs[it]
            msgs, n_red, n_chars = [], 0, 0
            for m in q["messages"]:
                text, count = count_pii_redactions(str(m.get("content") or ""))
                n_red += int(count) if isinstance(count, int) else len(count)
                n_chars += len(text)
                msgs.append(ChatMessage(role=m["role"], content=text))
            jev.last = None
            dec = await router.route(request_id=f"{a.tag}-{it}", application_id="duel-pilot96", messages=msgs,
                                     objective=objective, tools=q.get("tools"), response_format=q.get("response_format"))
            j = jev.last
            cost = j.routing_cost_usd if j is not None else None
            spent += cost if cost is not None else UNKNOWN_COST_GUARD
            row = {"id": it, "selected": dec.selected_model, "jev_top": j.selected_model if j else None,
                   "source": dec.decision.source, "jev_status": j.status if j else None, "jev_error": j.error if j else None,
                   "router_latency_ms": dec.routing_latency_ms,
                   "router_cost_usd": float(cost) if cost is not None else None,
                   "jev_input_tokens": j.input_tokens if j else None, "jev_output_tokens": j.output_tokens if j else None,
                   "probabilities": dec.decision.candidate_probabilities, "fallback_models": list(dec.fallback_models),
                   "has_tools": bool(q.get("tools")), "prompt_chars": n_chars,
                   "truncated_for_jev": n_chars > MAX_PROMPT_CHARS_FOR_JEV, "pii_redactions": n_red,
                   "payload_chars": jev.last_payload_chars}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(f"{n:>3}/{len(todo)} {it:<16} → {dec.selected_model:<24} nguồn={dec.decision.source:<22} "
                  f"{dec.routing_latency_ms:>5} ms  phí={row['router_cost_usd']}  tok_in={row['jev_input_tokens']}  lũy kế={spent:.6f}")
    await jev.aclose()
    print(f"tổng phí Jev đã ghi: {spent:.6f} USD")


if __name__ == "__main__":
    asyncio.run(main())
