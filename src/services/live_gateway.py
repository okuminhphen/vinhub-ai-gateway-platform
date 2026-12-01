"""Wire the app-scoped development catalog into the normal F01/F02 Gateway."""

from dataclasses import replace

from src.models.f02 import CallerContext, ChatMessage
from src.models.observability import RequestTrace, TokenUsage
from src.services.gateway import Gateway
from src.services.live_demo import FAULT_TAG, LiveDemoSettings, arm_fault, fault_fired, reset_fault, validate_input
from src.services.observability import classifier_model_identifier
from src.services.playground import RoutingError


class LocalDemoGateway(Gateway):
    def __init__(self, config: LiveDemoSettings, *args, **kwargs):
        if config.classifier_model:
            kwargs.setdefault("classifier_model_id", classifier_model_identifier(config.classifier_model))
        super().__init__(*args, **kwargs)
        self.config = config

    def _policy(self, caller: CallerContext):
        return replace(super()._policy(caller), numbered_pii=True)

    async def route(
        self, caller: CallerContext, messages: list[ChatMessage], temperature: float | None,
        *, model: str = "auto", request_id: str | None = None,
    ) -> dict:
        # Resolve app scope before revealing validation or catalog details.
        self._policy(caller)
        armed = False
        if self.config.fault_injection:
            armed = any(FAULT_TAG in m.content for m in messages if m.role == "user")
            # The tag is a demo control, never part of the prompt sent to a model.
            messages = [
                m.model_copy(update={"content": m.content.replace(FAULT_TAG, "").strip()}) if m.role == "user" else m
                for m in messages
            ]
        try:
            validate_input(self.config, [m.model_dump() for m in messages])
        except ValueError:
            raise RoutingError(400, "VALIDATION_ERROR", "The local demo input exceeds its limit") from None
        token = arm_fault(armed)
        try:
            return await super().route(caller, messages, temperature, model=model, request_id=request_id)
        finally:
            reset_fault(token)

    def _annotate(self, record: RequestTrace) -> RequestTrace:
        """Label the injected timeout so the trace never presents it as a real provider failure."""
        if not fault_fired():
            return record
        attempts = list(record.attempts)
        for index, attempt in enumerate(attempts):
            if attempt.status == "timeout":
                # The simulated attempt never reached the provider, so it used no tokens and costs nothing.
                zero = TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
                attempts[index] = attempt.model_copy(update={"error_code": "SIMULATED_TIMEOUT", "usage": zero})
                break
        return record.model_copy(update={"attempts": tuple(attempts)})
