"""Tool-calling with bounded context, server-owned candidates and grounded replies."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from time import perf_counter
from typing import Literal, Protocol

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from psycopg import Error as DatabaseError
from pydantic import Field, ValidationError
from pydantic.json_schema import SkipJsonSchema

from src.models.observability import Identifier
from src.models.policy_optimization import ChatOutcome, ChatStatus, Mode, PreferenceOverrides, ScopedInput
from src.services.playground import RoutingError
from src.services.policy_store import PolicyError
from src.services.prompt_routing import redact_pii


class read_policy_context(ScopedInput):  # noqa: N801
    """Read the active strategy, weights, authorized models, fallback order and measured usage of a named model."""

    model_ref: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._ /-]*$")


class read_routing_metrics(ScopedInput):  # noqa: N801
    """Read app-scoped routing counts, latency and cost coverage."""

    days: int = Field(default=7, ge=1, le=30)
    difficulty: SkipJsonSchema[str | None] = Field(default=None, pattern="^(easy|medium|hard)$")
    model_id: Identifier | None = None


class read_trace_metadata(ScopedInput):  # noqa: N801
    """Read safe metadata for a request ID returned by a tool during this turn."""

    request_id: Identifier


class prepare_policy_proposal(ScopedInput):  # noqa: N801
    """Compute and validate a proposal for the current app. This does not create a policy version."""

    mode: Mode
    preferences: PreferenceOverrides | None = None


class read_guardrail_context(ScopedInput):  # noqa: N801
    """Summarize guardrail policies currently assigned to the selected application."""


class read_guardrail_metrics(ScopedInput):  # noqa: N801
    """Read aggregate blocking and PII masking history for the selected app without making changes."""


class prepare_guardrail_proposal(ScopedInput):  # noqa: N801
    """Create an unpublished guardrail draft from aggregate signals for the selected application."""


class explain_policy_recommendation(ScopedInput):  # noqa: N801
    """Explain the last recommendation in this chat, or the current routing configuration if none exists."""


class decline_off_topic(ScopedInput):  # noqa: N801
    """Decline messages unrelated to routing policies or guardrail policies, including requests for secrets."""


SCHEMAS = {schema.__name__: schema for schema in (
    read_policy_context, read_routing_metrics, read_trace_metadata, prepare_policy_proposal,
    read_guardrail_context, read_guardrail_metrics, prepare_guardrail_proposal,
    explain_policy_recommendation, decline_off_topic,
)}


def advisor_model_options(model: str) -> dict:
    if model.startswith(("o1", "o3", "o4")):
        effort = "low"
    elif model.startswith("gpt-5.") or model == "gpt-6-luna":
        effort = "none"
    elif model == "gpt-5" or model.startswith("gpt-5-"):
        effort = "minimal"
    else:
        return {"max_tokens": 450}
    return {"max_tokens": 1024, "reasoning_effort": effort, "use_temperature": False}


class ChatModel(Protocol):
    def invoke(self, messages, *, tool_choice: str) -> AIMessage: ...


@dataclass
class ChatModelCall:
    dispatched_at: datetime
    status: Literal["success", "error"]
    latency_ms: int
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    tools: list[str] = field(default_factory=list)


def _token_count(value) -> int | None:
    return value if type(value) is int and 0 <= value <= 2_147_483_647 else None


@dataclass
class ChatResult:
    answer: str
    status: ChatStatus
    tools: list[str]
    outcome: ChatOutcome
    proposal_id: str | None = None
    reason: str | None = None
    calls: list[ChatModelCall] = field(default_factory=list)


@cache
def load_policy_advisor_prompt() -> str:
    return (Path(__file__).resolve().parents[2] / "prompts" / "policy_advisor.md").read_text(encoding="utf-8").strip()


def run_policy_chat(model: ChatModel, history: list[dict], message: str, tools: dict) -> ChatResult:
    messages = [SystemMessage(content=load_policy_advisor_prompt())]
    context = []
    left = 8000
    for entry in reversed(history[-12:]):
        cls = HumanMessage if entry["role"] == "user" else AIMessage
        content = entry.get("content", entry.get("answer", ""))[:left]
        context.append(cls(content=content))
        left -= len(content)
        if not left:
            break
    messages.extend(reversed(context))
    messages.append(HumanMessage(content=redact_pii(message)))
    used = []
    calls = []
    result = {}
    proposal_id = None
    tool_failed = False

    def finish(status: ChatStatus) -> ChatResult:
        if tool_failed:
            return ChatResult(
                "Một công cụ của trợ lý gặp lỗi. Bạn có thể gửi lại câu hỏi.", "tool_error", used, "tool_error", calls=calls,
            )
        if not result:
            return ChatResult("Trợ lý chưa đọc được dữ liệu cho câu hỏi này.", "no_tool", used, "no_tool", calls=calls)
        reason = (result.get("prepare_guardrail_proposal") or result.get("prepare_policy_proposal", {})).get("reason")
        outcome: ChatOutcome = "answered"
        if proposal_id:
            outcome = "proposal_ready"
        elif reason in {"no_supported_signal", "insufficient_samples"}:
            outcome = "no_signal"
        elif reason:
            outcome = "blocked"
        return ChatResult(_grounded_answer(result), status, used, outcome, proposal_id, reason, calls)

    for step in range(3):
        dispatched_at, started = datetime.now(UTC), perf_counter()
        try:
            reply = model.invoke(messages, tool_choice="required" if step == 0 else "auto")
        except Exception:  # Provider exceptions can contain request content.
            calls.append(ChatModelCall(dispatched_at, "error", round((perf_counter() - started) * 1000)))
            if tool_failed or result:
                return finish("ok")
            return ChatResult("Mô hình hỗ trợ đang không khả dụng.", "model_unavailable", used, "model_unavailable", calls=calls)
        latency = round((perf_counter() - started) * 1000)
        if not isinstance(reply, AIMessage):
            calls.append(ChatModelCall(dispatched_at, "error", latency))
            return finish("ok")
        usage = reply.usage_metadata or {}
        reason = reply.response_metadata.get("finish_reason")
        call_record = ChatModelCall(
            dispatched_at, "success", latency,
            finish_reason=reason if reason in ("stop", "length", "tool_calls", "content_filter", "function_call") else None,
            prompt_tokens=_token_count(usage.get("input_tokens")),
            completion_tokens=_token_count(usage.get("output_tokens")),
            reasoning_tokens=_token_count((usage.get("output_token_details") or {}).get("reasoning")),
        )
        calls.append(call_record)
        if not reply.tool_calls:
            return finish("ok")
        if any(call["name"] == "decline_off_topic" and not call["args"] for call in reply.tool_calls):
            name = "decline_off_topic"
            call_record.tools.append(name)
            return ChatResult(
                "Mình chỉ hỗ trợ câu hỏi về Routing Policy và Guardrail Policy.",
                "ok", [name], "answered", calls=calls,
            )
        if len(reply.tool_calls) > 4:
            break
        messages.append(reply.model_copy(update={"content": ""}))
        for call in reply.tool_calls:
            name, args = call["name"], call["args"]
            try:
                schema = SCHEMAS[name]
                handler = tools[name]
                params = schema.model_validate(args).model_dump()
            except (KeyError, ValidationError):
                data = {"error": "tool_or_input_not_allowed"}
            else:
                used.append(name)
                call_record.tools.append(name)
                try:
                    data = handler(**params)
                    serialized = json.dumps(data, ensure_ascii=False)
                except (PolicyError, RoutingError):
                    tool_failed, data = True, {"error": "tool_operation_failed"}
                except DatabaseError:
                    tool_failed, data = True, {"error": "tool_data_unavailable"}
                except Exception:  # A tool boundary must never export its exception contents.
                    tool_failed, data = True, {"error": "tool_failed"}
                else:
                    if "error" in data:
                        tool_failed = True
                    else:
                        result[name] = data
                        if name == "prepare_policy_proposal" and data.get("proposal_id"):
                            proposal_id = data["proposal_id"]
                    messages.append(ToolMessage(content=serialized, tool_call_id=call["id"]))
                    continue
            messages.append(ToolMessage(content=json.dumps(data, ensure_ascii=False), tool_call_id=call["id"]))
    return finish("tool_limit")


_PROPOSAL_SUMMARIES = {
    "fallback": "Đề xuất ưu tiên model dự phòng đã chạy thành công ở nhà cung cấp khác.",
    "latency": "Đề xuất ưu tiên độ trễ vì ứng viên có p95 quan sát thấp hơn.",
    "cost": "Đề xuất ưu tiên chi phí vì ứng viên có chi phí trung bình quan sát thấp hơn.",
    "reliability": "Đề xuất chuyển về Cân bằng vì tỷ lệ lỗi đã chạm ngưỡng.",
}


def _explain_recommendation(context: dict) -> str:
    previous = context.get("previous_proposal")
    if not previous:
        models = context.get("smart_routing", {}).get("allowed_models", [])
        if len(models) == 1:
            return f"Policy hiện tại chỉ cho phép {models[0]}, nên router không có model khác để chọn."
        return "Phiên này chưa có đề xuất để giải thích. Bạn có thể yêu cầu đánh giá policy hiện tại."
    if previous.get("status") == "stale":
        return "Đề xuất trước không còn cập nhật vì cấu hình đã thay đổi. Bạn có thể yêu cầu đánh giá lại."
    if previous.get("mode") == "bootstrap":
        return "Đề xuất kế thừa policy toàn hệ thống để ứng dụng có cấu hình khởi đầu cần kiểm thử."
    evidence = previous.get("evidence", {})
    if signal := evidence.get("smart_routing_signal"):
        summary = _PROPOSAL_SUMMARIES[signal["signal"]]
        samples = f" Mẫu phân tích gồm {signal['sample_count']} request."
        if signal["signal"] == "latency":
            if signal.get("irt_candidate_pool_changed"):
                summary = "Đề xuất bỏ các model chậm đã đo khỏi danh sách model của IRT."
            return (f"{summary}{samples} p95 quan sát là {signal['observed_p95_ms']} ms. "
                    f"p95 lịch sử của model nhanh nhất là {signal['candidate_p95_ms']} ms.")
        if signal["signal"] == "cost":
            return (f"{summary}{samples} Trung bình mỗi request là {signal['observed_mean_cost_usd']} USD, "
                    f"ứng viên là {signal['candidate_mean_cost_usd']} USD.")
        if signal["signal"] == "reliability":
            return f"{summary}{samples} Tỷ lệ lỗi quan sát là {float(signal['error_rate']):.1%}."
        return summary + samples
    if estimates := evidence.get("estimates"):
        return (f"Sau khoản dự trù cho model chính, ngân sách còn {estimates['remaining_budget_usd']} USD. "
                f"Fallback hiện tại cần {estimates['current_fallback_reservation_usd']} USD, "
                f"ứng viên cần {estimates['proposed_fallback_reservation_usd']} USD.")
    return "Bằng chứng đã lưu chưa đủ để giải thích thêm cho đề xuất này."


def _guardrail_answer(guardrail: dict) -> str:
    if not guardrail["policies"]:
        return "Ứng dụng chưa có Guardrail Policy được gán."
    policies = []
    for item in guardrail["policies"]:
        protections = ", ".join(item["protections"]) or "chưa bật biện pháp bảo vệ"
        policies.append(f"{item['name']} ({item['version']}) · {protections}")
    return f"Guardrail đang áp dụng: {'; '.join(policies)}."


def _grounded_answer(outputs: dict) -> str:
    guardrail = outputs.get("prepare_guardrail_proposal") or outputs.get("read_guardrail_metrics")
    if guardrail:
        observed = (f"{guardrail['sample_count']} request trong {guardrail['days']} ngày, "
                    f"{guardrail['blocked_requests']} lượt chặn đầu vào và "
                    f"{guardrail['pii_masked_requests']} request có lượt che PII.")
        reason = guardrail.get("reason")
        if reason == "insufficient_samples":
            return f"{observed} Cần ít nhất {guardrail['minimum_samples']} request để đề xuất Guardrail Policy."
        if reason == "no_supported_signal":
            return f"{observed} Chưa có số liệu cho thấy cần bổ sung biện pháp bảo vệ vào Guardrail Policy."
        if reason == "pending_guardrail_draft":
            return f"Ứng dụng đã có bản nháp {guardrail['version']}. Mở Guardrail Policy để mô phỏng và xem xét duyệt."
        if guardrail.get("version"):
            protections = ", ".join(guardrail["protections"])
            return (f"{observed} Đã tạo bản nháp {guardrail['version']} để {protections}. "
                    "Mở Guardrail Policy và chọn Kiểm thử trước khi duyệt và áp dụng.")
        return observed
    if "explain_policy_recommendation" in outputs:
        return _explain_recommendation(outputs["explain_policy_recommendation"])
    if "read_guardrail_context" in outputs:
        return _guardrail_answer(outputs["read_guardrail_context"])
    proposal = outputs.get("prepare_policy_proposal", {})
    if proposal.get("proposal_id"):
        if proposal["mode"] == "bootstrap":
            return "Mình đã chuẩn bị policy riêng kế thừa policy toàn hệ thống. Bạn có thể kiểm tra và xác nhận tạo bản nháp."
        if signal := proposal.get("evidence", {}).get("smart_routing_signal"):
            if signal.get("irt_candidate_pool_changed"):
                return "Đề xuất giới hạn danh sách model IRT để thử giảm độ trễ. Cần kiểm tra chất lượng và độ trễ của bản nháp."
            return _PROPOSAL_SUMMARIES[signal["signal"]]
        return "Đề xuất đổi model dự phòng vì ứng viên đã từng thành công và phù hợp với ngân sách còn lại."
    if proposal:
        if proposal.get("reason") == "insufficient_samples":
            return (f"Chưa đủ mẫu để đề xuất thay đổi. Có "
                    f"{proposal['sample_count']}/{proposal['minimum_samples']} request đủ điều kiện trong 7 ngày.")
        reasons = {
            "proposal_context_changed": "Policy, catalog hoặc preference vừa đổi. Hãy gửi lại câu hỏi để tính lại.",
            "pending_draft_exists": (
                "Ứng dụng đã có phiên bản chờ duyệt. Mở draft mới nhất trong bảng Routing Policies "
                "để kiểm tra và xử lý trước khi tạo đề xuất tối ưu tiếp theo."
            ),
            "no_app_policy": "Ứng dụng chưa có policy riêng. Bạn có thể hỏi về việc tạo policy đầu tiên.",
            "app_policy_exists": "Ứng dụng đã có policy riêng. Bạn có thể yêu cầu tối ưu policy đang chạy.",
            "no_approved_template": "Chưa có mẫu policy đã duyệt để tạo đề xuất cho ứng dụng này.",
            "app_gateway_unavailable": "Ứng dụng chưa có cấu hình Gateway phù hợp để lập đề xuất.",
        }
        return reasons.get(proposal.get("reason"), "Lịch sử hiện tại chưa đủ bằng chứng để thay đổi cấu hình định tuyến.")
    metrics = outputs.get("read_routing_metrics")
    context = outputs.get("read_policy_context")
    if context and ("model_evidence" in context or metrics is None):
        return _context_answer(context)
    if metrics is not None:
        filters = metrics["filters"]
        labels = [f"{filters['days']} ngày"]
        if filters.get("difficulty"):
            labels.append(f"độ khó {filters['difficulty']}")
        if filters.get("model_id"):
            labels.append(f"model {filters['model_id']}")
        scope = ", ".join(labels)
        count = metrics["requests"]
        if not count:
            return f"Chưa có request đủ điều kiện trong mẫu ({scope}). Chưa có tỷ lệ lỗi, chi phí hoặc độ trễ để báo cáo."
        errors = sum(metrics["error_counts"].values())
        cost, latency = metrics.get("cost_usd"), metrics.get("p95_ms")
        cost_label = f"{cost} USD" if cost is not None else "chưa có số đo"
        latency_label = f"{latency} ms" if latency is not None else "chưa có số đo"
        return (f"{count} request ({scope}), tỷ lệ lỗi {errors / count:.1%} ({errors}/{count}). "
                f"Chi phí ghi nhận {cost_label} ({metrics['cost_coverage']}/{count}). "
                f"Độ trễ p95 {latency_label} ({metrics['latency_coverage']}/{count}).")
    trace = outputs.get("read_trace_metadata")
    if trace:
        return f"Trace {trace['id']} có trạng thái {trace['status']}."
    return "Trợ lý chưa đọc được dữ liệu cho câu hỏi này."



def _context_answer(context: dict) -> str:
    if objective := context.get("smart_routing"):
        labels = {
            "balanced": "Cân bằng", "cost_optimized": "Ưu tiên chi phí",
            "latency_optimized": "Ưu tiên độ trễ", "quality_optimized": "Ưu tiên chất lượng", "custom": "Tùy chỉnh",
        }
        strategy = objective["strategy"]
        models = ", ".join(objective["allowed_models"]) or "chưa có model khả dụng"
        statements = [f"Chiến lược {labels.get(strategy, strategy)}. Model cho phép: {models}."]
        if fallbacks := objective["explicit_fallback_models"]:
            statements.append(f"Dự phòng ưu tiên: {' → '.join(fallbacks)}.")
        if evidence := context.get("model_evidence"):
            if evidence["model"] is None:
                statements.append("Tên model được hỏi chưa khớp catalog.")
            else:
                statements.append(
                    f"Trong mẫu 7 ngày, {evidence['model']} có {evidence['requests']} trace ghi nhận lượt thử, "
                    f"được chọn trước {evidence['selected_requests']} lần và phục vụ thành công "
                    f"{evidence['successful_requests']} lần."
                )
            if evidence.get("truncated"):
                statements.append("Mẫu đã chạm giới hạn.")
        return " ".join(statements)
    rules = [rule for rule in context.get("active_rules", []) if rule["difficulty"] == "hard"]
    rules.sort(key=lambda rule: rule["task_type"] != "default")
    statements = []
    for rule in rules:
        fallbacks = ", ".join(rule["fallback_models"]) or "chưa cấu hình"
        task = f" ({rule['task_type']})" if rule["task_type"] != "default" else ""
        statements.append(f"Tuyến hard{task} dùng {rule['primary_model']} làm model chính, dự phòng: {fallbacks}.")
    if rules and context.get("fallback_on"):
        statements.append(f"Điều kiện fallback: {', '.join(context['fallback_on'])}.")
    if evidence := context.get("model_evidence"):
        model, count = evidence["model"], evidence["requests"]
        if model is None:
            statements.append("Chưa xác định được model được hỏi trong catalog có thể đối chiếu.")
        elif count:
            statements.append(f"Có {count} trace hard trong mẫu 7 ngày ghi nhận lượt thử {model}.")
        else:
            statements.append(f"Chưa thấy trace hard đủ điều kiện trong mẫu 7 ngày có lượt thử {model}.")
        if evidence.get("truncated"):
            statements.append("Mẫu đã chạm giới hạn, nên số trên chỉ phản ánh phần đã đọc.")
    previous = context.get("previous_proposal", {})
    estimates = previous.get("evidence", {}).get("estimates")
    if estimates and previous.get("status") != "stale":
        statements.append(
            f"Trong đề xuất đang xem, sau khi dự trù cho model chính, F01 còn "
            f"{estimates['remaining_budget_usd']} USD. Fallback hiện tại cần dự trù "
            f"{estimates['current_fallback_reservation_usd']} USD, ứng viên cần "
            f"{estimates['proposed_fallback_reservation_usd']} USD."
        )
    return " ".join(statements) or "Chưa có tuyến hard trong policy đang áp dụng."
