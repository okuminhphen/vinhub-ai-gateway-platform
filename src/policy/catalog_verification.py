"""F03 uses bounded probes against official provider APIs."""

from time import sleep
from typing import Any

import httpx

from src.core.config import get_settings
from src.gateway.adapters.litellm_provider import (
    OPENAI_LUNA_MODEL,
    Vendor,
    groq_reasoning_effort,
    input_token_bound,
    official_vendor,
    openai_reasoning_model,
)
from src.gateway.adapters.provider_credentials import resolve_provider_key
from src.models.policy import Model, Provider
from src.policy.store import PolicyError

_PROBE_MESSAGES = [{"role": "user", "content": "Reply with OK only."}]
_PROBE_OUTPUT_LIMIT = 1536
_TIMEOUT = httpx.Timeout(8.0, connect=3.0)
_RETRYABLE = frozenset({"PROVIDER_RATE_LIMITED", "PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE", "PROVIDER_OVERLOADED"})
_ERRORS = {
    "PROVIDER_NOT_SUPPORTED": (422, "Chọn OpenAI, Gemini hoặc Groq với tham chiếu cấu hình tương ứng."),
    "CREDENTIAL_MISSING": (422, "Backend chưa cấu hình key của provider này."),
    "CREDENTIAL_INVALID": (422, "Provider từ chối key đã cấu hình."),
    "PROVIDER_PERMISSION_DENIED": (422, "Key chưa được cấp quyền cho thao tác này tại provider."),
    "PROVIDER_QUOTA_EXCEEDED": (429, "Provider đã hết quota hoặc hạn mức thanh toán."),
    "PROVIDER_RATE_LIMITED": (429, "Provider đang giới hạn tần suất. Hãy thử lại sau."),
    "PROVIDER_TIMEOUT": (504, "Provider phản hồi quá thời gian. Hãy thử lại."),
    "PROVIDER_UNAVAILABLE": (502, "Chưa nhận được phản hồi hợp lệ từ provider. Hãy thử lại."),
    "PROVIDER_OVERLOADED": (503, "Gemini báo model đang quá tải (HTTP 503). Hãy thử lại sau."),
    "MODEL_CHAT_UNSUPPORTED": (422, "Model không hỗ trợ tuyến chat. Sửa capabilities.chat trước khi gọi thử."),
    "MODEL_UNAVAILABLE": (422, "Provider không tìm thấy model ID hoặc key chưa được cấp quyền gọi model này."),
    "MODEL_PROBE_FAILED": (422, "Model chưa trả được văn bản. Kiểm tra model ID và giới hạn token."),
    "MODEL_CONFIG_REQUIRED": (422, "Cần cấu hình giới hạn token và giá trước khi gọi thử model."),
    "PROVIDER_NOT_VERIFIED": (422, "Hãy chọn provider đang bật và đã xác minh kết nối."),
}
_QUOTA_CODES = {"insufficient_quota", "billing_hard_limit_reached", "quota_exceeded"}


def verification_error(code: str, field: str) -> PolicyError:
    status, message = _ERRORS[code]
    return PolicyError(status, code, message, {"field": field, "retryable": code in _RETRYABLE})


def _object(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _objects(value: Any) -> list[dict]:
    return [_object(item) for item in value] if isinstance(value, list) else []


def _upstream_error(status: int, payload: dict, field: str, vendor: Vendor) -> PolicyError:
    error = _object(payload.get("error"))
    codes = tuple(str(error.get(key, "")) for key in ("code", "type", "status"))
    details = _objects(error.get("details"))
    reasons = tuple(str(detail.get("reason", "")) for detail in details)
    if status == 401 or any(code in {"invalid_api_key", "API_KEY_INVALID", "API_KEY_EXPIRED"}
                            for code in (*codes, *reasons)):
        code = "CREDENTIAL_INVALID"
    elif status == 403:
        code = "PROVIDER_PERMISSION_DENIED"
    elif status == 429:
        hard_quota = any(code in _QUOTA_CODES for code in codes)
        google_quota = vendor == "gemini" and not any(
            detail.get("@type") == "type.googleapis.com/google.rpc.RetryInfo" for detail in details
        )
        code = "PROVIDER_QUOTA_EXCEEDED" if hard_quota or google_quota else "PROVIDER_RATE_LIMITED"
    elif status in (408, 504):
        code = "PROVIDER_TIMEOUT"
    elif status == 503 and vendor == "gemini" and "high demand" in str(error.get("message", "")).lower():
        code = "PROVIDER_OVERLOADED"
    elif status == 404 and field == "model_name":
        code = "MODEL_UNAVAILABLE"
    elif status in (400, 422) and field == "model_name":
        code = "MODEL_PROBE_FAILED"
    else:
        code = "PROVIDER_UNAVAILABLE"
    return verification_error(code, field)


class CatalogVerifier:
    """Validate access without retaining credentials, provider errors or generated content."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._transport = transport

    def verify_provider(self, provider: Provider, *, api_key: str | None = None) -> None:
        self._model_page(provider, self._vendor(provider), api_key=api_key)

    def available_model_ids(self, provider: Provider) -> list[str]:
        vendor = self._vendor(provider)
        if vendor != "gemini":
            models, _ = self._model_page(provider, vendor)
            names = [row.get("id") for row in models]
        else:
            names, seen_tokens = [], set()
            token = None
            for _ in range(8):
                params = {"pageSize": "100"}
                if token is not None:
                    params["pageToken"] = token
                models, token = self._model_page(provider, vendor, params=params)
                for row in models:
                    name, methods = row.get("name"), row.get("supportedGenerationMethods")
                    if isinstance(name, str) and isinstance(methods, list) and "generateContent" in methods:
                        names.append(name.removeprefix("models/"))
                if not token:
                    break
                if not isinstance(token, str) or token in seen_tokens:
                    raise verification_error("PROVIDER_UNAVAILABLE", "secret_ref")
                seen_tokens.add(token)
            else:
                raise verification_error("PROVIDER_UNAVAILABLE", "secret_ref")
        return sorted({
            name for name in names
            if isinstance(name, str) and official_vendor(provider.base_url, provider.secret_ref, name) == vendor
        })

    def _model_page(
        self, provider: Provider, vendor: Vendor, *, params: dict[str, str] | None = None, api_key: str | None = None,
    ) -> tuple[list[dict], object]:
        response = self._request(provider, vendor, "GET", "/models", "api_key" if api_key else "secret_ref",
                                 params=params, api_key=api_key)
        rows = response.get("models" if vendor == "gemini" else "data")
        if not isinstance(rows, list):
            raise verification_error("PROVIDER_UNAVAILABLE", "secret_ref")
        return _objects(rows), response.get("nextPageToken")

    def verify_model(self, provider: Provider, model: Model) -> None:
        field = "model_name"
        vendor = self._vendor(provider)
        if official_vendor(provider.base_url, provider.secret_ref, model.model_name) is None:
            raise verification_error("MODEL_UNAVAILABLE", field)
        output = model.capabilities.get("max_output_tokens")
        if type(output) is not int or output < 1:
            raise verification_error("MODEL_CONFIG_REQUIRED", "capabilities.max_output_tokens")
        input_bound = input_token_bound(_PROBE_MESSAGES)
        if model.context_limit is None or model.context_limit <= input_bound:
            raise verification_error("MODEL_CONFIG_REQUIRED", "context_limit")
        if not any(price.price_in is not None and price.price_out is not None for price in model.prices):
            raise verification_error("MODEL_CONFIG_REQUIRED", "price")
        limit = min(output, model.context_limit - input_bound, _PROBE_OUTPUT_LIMIT)
        if vendor != "gemini":
            reasoning = vendor == "openai" and openai_reasoning_model(model.model_name)
            # API chính thức của OpenAI nhận max_completion_tokens với mọi model chat; model mới (gpt-6.2-*)
            # từ chối max_tokens (HTTP 400), nên không suy theo tên model.
            token_parameter = "max_completion_tokens" if vendor in {"openai", "groq"} else "max_tokens"
            body: dict[str, Any] = {
                "model": model.model_name, "messages": _PROBE_MESSAGES,
                token_parameter: limit,
            }
            family = model.model_name.split("-20", 1)[0]
            if reasoning and family in {"gpt-5", "gpt-5-nano", "gpt-5-mini"}:
                body["reasoning_effort"] = "minimal"
            elif reasoning and (family == OPENAI_LUNA_MODEL or family.startswith("gpt-5.4")):
                body["reasoning_effort"] = "none"
            elif vendor == "groq" and (effort := groq_reasoning_effort(model.model_name)) is not None:
                body["reasoning_effort"] = effort
            payload = self._request(provider, vendor, "POST", "/chat/completions", field, json=body)
            texts = [_object(choice.get("message")).get("content") for choice in _objects(payload.get("choices"))]
        else:
            config: dict[str, Any] = {"maxOutputTokens": limit}
            if model.model_name.startswith(("gemini-3", "gemini-4")):
                # Gemini 4 không giới hạn suy luận thì nghĩ hàng chục giây, quá _TIMEOUT 8 s; đo 10/12 Hydrogen
                # LOW 2,4 s, MINIMAL 7,9 s.
                level = "LOW" if "pro" in model.model_name or model.model_name.startswith("gemini-4") else "MINIMAL"
                config["thinkingConfig"] = {"thinkingLevel": level}
            path = f"/models/{model.model_name}:generateContent"
            body = {
                "contents": [{"role": "user", "parts": [{"text": _PROBE_MESSAGES[0]["content"]}]}],
                "generationConfig": config,
            }
            try:
                payload = self._request(provider, vendor, "POST", path, field, json=body)
            except PolicyError as exc:
                if exc.code != "PROVIDER_OVERLOADED":
                    raise
                sleep(1)
                payload = self._request(provider, vendor, "POST", path, field, json=body)
            texts = [
                part.get("text")
                for candidate in _objects(payload.get("candidates"))
                for part in _objects(_object(candidate.get("content")).get("parts"))
                if not part.get("thought")
            ]
        if not any(isinstance(value, str) and value.strip() for value in texts):
            raise verification_error("MODEL_PROBE_FAILED", field)

    @staticmethod
    def _vendor(provider: Provider) -> Vendor:
        vendor = official_vendor(provider.base_url, provider.secret_ref, "catalog")
        if provider.kind != "external" or vendor is None:
            raise verification_error("PROVIDER_NOT_SUPPORTED", "base_url")
        return vendor

    def _request(
        self, provider: Provider, vendor: Vendor, method: str, path: str, field: str, *,
        json: dict | None = None, params: dict[str, str] | None = None, api_key: str | None = None,
    ) -> dict:
        key = api_key if api_key is not None else resolve_provider_key(provider, get_settings())
        if vendor == "gemini":
            headers = {"x-goog-api-key": key}
        elif vendor == "anthropic":
            # API danh sách model của Anthropic đọc x-api-key; chat/completions tương thích OpenAI đọc Bearer.
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "Authorization": f"Bearer {key}"}
        else:
            headers = {"Authorization": f"Bearer {key}"}
        if not key:
            raise verification_error("CREDENTIAL_MISSING", field)
        try:
            with httpx.Client(
                transport=self._transport, timeout=_TIMEOUT, follow_redirects=False, trust_env=False,
            ) as client:
                response = client.request(method, provider.base_url + path, headers=headers, json=json, params=params)
                try:
                    payload = _object(response.json())
                except ValueError:
                    payload = {}
        except httpx.TimeoutException:
            raise verification_error("PROVIDER_TIMEOUT", field) from None
        except (httpx.RequestError, ValueError):
            raise verification_error("PROVIDER_UNAVAILABLE", field) from None
        if not response.is_success:
            raise _upstream_error(response.status_code, payload, field, vendor)
        return payload
