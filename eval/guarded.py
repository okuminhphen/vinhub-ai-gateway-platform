"""Lớp bảo vệ chung cho runner eval gọi provider thật: egress theo app, che PII và trần ngân sách.

Mọi lượt gọi đi qua đường F01 dùng chung (`PromptRouter` + `LiteLLMProvider` / `OpenAIPromptClassifier`).
Router quyết định egress theo app và che PII trên payload của từng lượt, kể cả retry và fallback.
Hai wrapper ở đây giữ trước chi phí tối đa cho đúng payload sắp gửi. HTTP 429/503 thiếu usage
quyết toán 0 theo F01-07. Lượt khác thiếu usage giữ nguyên khoản dự phòng để chờ đối soát.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from src.evaluation.live_execution import parse_external_egress_apps
from src.gateway.adapters.litellm_provider import input_token_bound
from src.gateway.prompt_classifier import ClassifierOutputError, LLMClassification
from src.gateway.prompt_routing import ProviderOutputError, ProviderTimeoutError
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion

EGRESS_ENV = "F01_EXTERNAL_EGRESS_APP_IDS"
_MILLION = Decimal(1_000_000)
# Đệm cho delimiter, response schema và khung message của classifier (cùng mức với ActivePolicyGateway).
CLASSIFIER_FRAMING_TOKENS = 512


def egress_apps() -> frozenset[str]:
    """App được gửi dữ liệu ra provider ngoài, theo đúng quy tắc của Gateway."""
    return parse_external_egress_apps(os.environ.get(EGRESS_ENV, ""))


def usage_cost(usage: TokenUsage, price: tuple[Decimal, Decimal]) -> Decimal:
    return (usage.prompt_tokens * price[0] + usage.completion_tokens * price[1]) / _MILLION


def max_cost(input_bound: int, max_output: int, price: tuple[Decimal, Decimal]) -> Decimal:
    return (input_bound * price[0] + max_output * price[1]) / _MILLION


def settle_failed_call(ledger: BudgetLedger, call_id: str, error: Exception, price: tuple[Decimal, Decimal]) -> None:
    usage = getattr(error, "usage", None)
    if isinstance(usage, TokenUsage):
        ledger.settle(call_id, usage_cost(usage, price))
    elif getattr(error, "status_code", None) in (429, 503):
        ledger.settle(call_id, Decimal(0))


class BudgetExceededError(RuntimeError):
    """Khoản dự phòng của lượt sắp gửi có thể vượt trần: không được dispatch."""


class BudgetStateError(RuntimeError):
    """Trạng thái đã lưu không đủ để bảo đảm trần."""


class BudgetLedger:
    """Sổ chi phí ghi nối tiếp xuống đĩa, nên resume khôi phục được cả khoản đang chờ đối soát.

    `reserve` ghi trước khi gọi. `settle` thay khoản dự phòng bằng chi phí theo usage.
    Khoản không được quyết toán vẫn tính đủ mức dự phòng. Khóa file cho phép hai tiến trình dùng chung sổ.
    """

    def __init__(self, path: Path, limit: Decimal | None) -> None:
        if limit is not None and limit <= 0:
            raise ValueError("Trần ngân sách phải dương")
        self.path = path
        self.exhausted = False
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._locked():
            approved = self._approved_limit()
            if approved is None:
                if limit is None:
                    raise BudgetStateError("Cần trần đã ghi khi mở sổ ngân sách hiện có")
                self._append({"event": "limit", "amount": str(limit)})
                approved = limit
        if limit is None:
            limit = approved
        if limit > approved:
            raise BudgetStateError(
                f"{path} được mở với trần {approved} USD; resume không được nâng lên {limit} USD")
        self.limit = limit

    @contextmanager
    def _locked(self) -> Iterator[None]:
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        deadline = time.monotonic() + 10
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except (FileExistsError, PermissionError):
                if time.monotonic() > deadline:
                    raise BudgetStateError(f"Sổ ngân sách đang bị khóa: xóa {lock} nếu không còn tiến trình nào chạy") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            os.close(handle)
            lock.unlink(missing_ok=True)

    def _events(self) -> Iterator[tuple[int, dict]]:
        if not self.path.exists():
            return
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                event = json.loads(line)
                event["event"]
            except (ValueError, KeyError, TypeError):
                raise BudgetStateError(f"Sổ ngân sách hỏng ở dòng {number}: không thể bảo đảm trần") from None
            yield number, event

    def _approved_limit(self) -> Decimal | None:
        """Trần thấp nhất đã ghi trong sổ. Sổ có lượt gọi mà không có trần là sổ hỏng."""
        limits, calls = [], 0
        for _, event in self._events():
            if event["event"] == "limit":
                limits.append(Decimal(event["amount"]))
            else:
                calls += 1
        if calls and not limits:
            raise BudgetStateError("Sổ ngân sách thiếu trần đã duyệt: không thể bảo đảm trần")
        return min(limits) if limits else None

    def _entries(self) -> dict[str, dict]:
        entries: dict[str, dict] = {}
        for number, event in self._events():
            try:
                if event["event"] == "reserve":
                    entries[event["call_id"]] = {**event, "actual": None}
                elif event["event"] == "settle":
                    entries[event["call_id"]]["actual"] = event["actual"]
            except KeyError:
                raise BudgetStateError(f"Sổ ngân sách hỏng ở dòng {number}: không thể bảo đảm trần") from None
        return entries

    def call_entries(self) -> tuple[dict, ...]:
        """Snapshot dự phòng và quyết toán từng lượt cho báo cáo eval."""
        with self._locked():
            return tuple(self._entries().values())

    def _append(self, event: dict) -> None:
        with self.path.open("a", encoding="utf-8") as saved:
            saved.write(json.dumps(event) + "\n")
            saved.flush()
            os.fsync(saved.fileno())

    def totals(self) -> dict[str, Decimal | int]:
        entries = self._entries().values()
        settled = sum((Decimal(e["actual"]) for e in entries if e["actual"] is not None), Decimal(0))
        pending = [Decimal(e["amount"]) for e in entries if e["actual"] is None]
        return {"settled_usd": settled, "pending_usd": sum(pending, Decimal(0)), "pending_calls": len(pending),
                "committed_usd": settled + sum(pending, Decimal(0)), "calls": len(entries)}

    def reserve(self, amount: Decimal, **detail: str) -> str:
        with self._locked():
            committed = self.totals()["committed_usd"]
            # Đã từ chối một lượt thì không gửi thêm: lượt rẻ hơn sau đó chỉ tạo kết quả dở dang.
            if self.exhausted or committed + amount > self.limit:
                self.exhausted = True
                raise BudgetExceededError(f"Đã giữ {committed} USD, lượt này cần tối đa {amount} USD, trần {self.limit} USD")
            call_id = uuid.uuid4().hex
            self._append({"event": "reserve", "call_id": call_id, "amount": str(amount), **detail})
            return call_id

    def settle(self, call_id: str, actual: Decimal) -> None:
        with self._locked():
            reserved = Decimal(self._entries()[call_id]["amount"])
            self._append({"event": "settle", "call_id": call_id, "actual": str(actual)})
            if actual > reserved:
                # Cận trên đã sai nên không còn bảo đảm được trần cho lượt kế tiếp.
                self.exhausted = True


def open_ledger(directory: Path, limit: Decimal | None) -> BudgetLedger:
    """Mở sổ của một thư mục kết quả. Có dòng đã gọi mà không có sổ thì dừng."""
    path = directory / "budget_ledger.jsonl"
    if not path.exists():
        patterns = ("answers_*.jsonl", "labels_*.jsonl", "calibration_*.jsonl", "gateway_*.jsonl", "*/cases.jsonl")
        legacy = [p.relative_to(directory).as_posix() for pattern in patterns
                  for p in directory.glob(pattern) if p.stat().st_size]
        if legacy:
            raise BudgetStateError(
                f"{directory} có kết quả đã gọi ({', '.join(sorted(legacy))}) nhưng không có budget_ledger.jsonl, "
                "không thể khôi phục chi phí. Dùng --output-dir mới cho lượt gọi tiếp.")
    return BudgetLedger(path, limit)


class BudgetedProvider:
    """ModelProvider bọc adapter thật. Mỗi dispatch (gồm retry và fallback) giữ tiền riêng."""

    def __init__(
        self, inner, ledger: BudgetLedger,
        terms: Callable[[str], tuple[tuple[Decimal, Decimal], int]], **detail: str,
    ) -> None:
        self.inner = inner
        self.ledger = ledger
        self.terms = terms  # model_id -> (giá input/output, trần token đầu ra)
        self.detail = detail
        self.last_error: int | str | None = None
        self.last_rate_limit: dict = {}
        self.dispatched = 0

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        price, output_cap = self.terms(model_id)
        bound = input_token_bound(json.loads(payload)["messages"])
        call_id = self.ledger.reserve(max_cost(bound, output_cap, price), kind="generation", model=model_id, **self.detail)
        self.last_error = None
        self.last_rate_limit = {}
        self.dispatched += 1
        try:
            completion = await self.inner.invoke(model_id, payload)
        except (ProviderOutputError, ProviderTimeoutError) as error:
            self.last_error = error.code if isinstance(error, ProviderOutputError) else "ProviderTimeoutError"
            settle_failed_call(self.ledger, call_id, error, price)
            raise
        except Exception as error:
            self.last_error = getattr(error, "status_code", None) or type(error).__name__
            self.last_rate_limit = getattr(error, "eval_rate_limit", {})
            settle_failed_call(self.ledger, call_id, error, price)
            raise
        if completion.usage is not None:
            self.ledger.settle(call_id, usage_cost(completion.usage, price))
        return completion


class BudgetedClassifier:
    """PromptClassifier bọc classifier thật, giữ tiền cho đúng payload đã che mà router đưa vào."""

    def __init__(
        self, inner, ledger: BudgetLedger, price: tuple[Decimal, Decimal], **detail: str,
    ) -> None:
        self.inner = inner
        self.ledger = ledger
        self.price = price
        self.detail = detail
        self.model = inner.model
        self.result: LLMClassification | None = None
        self.error: int | str | None = None
        self.calls = 0

    def reservation(self, prompt: str) -> Decimal:
        bound = input_token_bound([{"content": self.inner.system_prompt}, {"content": prompt}]) + CLASSIFIER_FRAMING_TOKENS
        return max_cost(bound, self.inner.max_output_tokens, self.price)

    async def classify(self, prompt: str) -> LLMClassification:
        # Bị từ chối ngân sách thì giữ nguyên kết quả của lượt đã gửi trước đó.
        call_id = self.ledger.reserve(self.reservation(prompt), kind="classifier", model=self.model, **self.detail)
        self.result = self.error = None
        self.calls += 1
        try:
            result = await self.inner.classify(prompt)
        except Exception as error:
            settle_failed_call(self.ledger, call_id, error, self.price)
            self.error = ("invalid_json_or_labels" if isinstance(error, ClassifierOutputError)
                          else getattr(error, "status_code", None) or type(error).__name__)
            raise
        self.result = result
        if result.usage is not None:
            self.ledger.settle(call_id, usage_cost(result.usage, self.price))
        return result
