"""Wire the app-scoped development catalog into the normal F01/F02 Gateway."""

from dataclasses import replace

from src.applications.playground import RoutingError
from src.gateway.live_demo import LiveDemoSettings, validate_input
from src.gateway.service import Gateway
from src.models.f02 import CallerContext, ChatMessage, CompletionOptions
from src.observability.service import classifier_model_identifier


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
        *, model: str = "auto", request_id: str | None = None, max_output_tokens: int | None = None,
        options: CompletionOptions | None = None,
    ) -> dict:
        # Resolve app scope before revealing validation or catalog details.
        self._policy(caller)
        if options is not None or any(message.tool_calls or message.tool_call_id for message in messages):
            raise RoutingError(400, "VALIDATION_ERROR", "The local demo catalog supports text chat only")
        try:
            validate_input(self.config, [m.model_dump() for m in self._strip_fault_tag(messages)])
        except ValueError:
            raise RoutingError(400, "VALIDATION_ERROR", "The local demo input exceeds its limit") from None
        return await super().route(
            caller, messages, temperature, model=model, request_id=request_id, max_output_tokens=max_output_tokens,
        )

    def _fault_delay_ms(self, caller: CallerContext) -> int | None:
        return self.config.fault_delay_ms if self.config.fault_injection else None
