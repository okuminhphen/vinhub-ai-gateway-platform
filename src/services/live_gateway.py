"""Wire the app-scoped development catalog into the normal F01/F02 Gateway."""

from src.models.f02 import CallerContext, ChatMessage
from src.services.gateway import Gateway
from src.services.live_demo import LiveDemoSettings, validate_input
from src.services.playground import RoutingError


class LocalDemoGateway(Gateway):
    def __init__(self, config: LiveDemoSettings, *args):
        super().__init__(*args)
        self.config = config

    async def route(
        self, caller: CallerContext, messages: list[ChatMessage], temperature: float | None,
        *, model: str = "auto", request_id: str | None = None,
    ) -> dict:
        # Resolve app scope before revealing validation or catalog details.
        self._policy(caller)
        try:
            validate_input(self.config, [m.model_dump() for m in messages])
        except ValueError:
            raise RoutingError(400, "VALIDATION_ERROR", "The local demo input exceeds its limit") from None
        return await super().route(caller, messages, temperature, model=model, request_id=request_id)
