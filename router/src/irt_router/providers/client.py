"""Gọi model qua điểm cuối tương thích OpenAI (chat/completions), có đo thời gian.

Khóa API đọc từ biến môi trường (hoặc file .env ở gốc project). Mỗi hãng một base_url trong configs/providers.yaml;
có GATEWAY_BASE_URL thì mọi model đi qua gateway đó. Không bao giờ ghi khóa ra log hay file.

Đo thời gian khi stream=True: ttfat_s = thời gian tới mẩu nội dung đầu tiên; latency_s = tới khi xong.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml

from .. import paths


def load_dotenv(path: Path | None = None) -> None:
    """Đọc .env dạng KEY=VALUE vào os.environ (không ghi đè biến đã có)."""
    p = Path(path or (paths.ROOT / ".env"))
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def load_providers(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load(Path(path or (paths.CONFIGS / "providers.yaml")).read_text(encoding="utf-8"))


def resolve_endpoint(vendor: str, providers: dict[str, Any] | None = None) -> tuple[str, str]:
    """(base_url, api_key) cho một hãng; ưu tiên gateway chung nếu có."""
    load_dotenv()
    pv = providers or load_providers()
    gw = pv.get("gateway") or {}
    gw_url = os.environ.get(gw.get("base_url_env", "GATEWAY_BASE_URL"), "")
    if gw_url:
        key = os.environ.get(gw.get("api_key_env", "GATEWAY_API_KEY"), "")
        if not key:
            raise RuntimeError(f"thiếu khóa {gw.get('api_key_env')} cho gateway")
        return gw_url.rstrip("/"), key
    spec = pv["providers"].get(vendor)
    if spec is None:
        raise RuntimeError(f"hãng '{vendor}' không có trong configs/providers.yaml")
    key = os.environ.get(spec["api_key_env"], "")
    if not key:
        raise RuntimeError(f"thiếu khóa {spec['api_key_env']} (đặt trong .env hoặc biến môi trường)")
    return spec["base_url"].rstrip("/"), key


@dataclass
class ChatResult:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    ttfat_s: float | None = None
    latency_s: float | None = None
    error: str | None = None
    raw_model: str | None = None

    def response_for_grading(self) -> str:
        """Chuỗi đưa cho bộ chấm: có tool_calls thì xuất JSON native {"tool_calls": [...], "text": ...}."""
        if self.tool_calls:
            return json.dumps({"tool_calls": self.tool_calls, "text": self.text}, ensure_ascii=False)
        return self.text


class ChatClient:
    def __init__(self, vendor: str, timeout_s: float = 180.0, providers: dict[str, Any] | None = None) -> None:
        self.vendor = vendor
        self.base_url, self._key = resolve_endpoint(vendor, providers)
        self.timeout_s = float(timeout_s)
        self._http = httpx.Client(timeout=httpx.Timeout(self.timeout_s, connect=20.0))

    def close(self) -> None:
        self._http.close()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

    def chat(self, api_model: str, messages: list[dict[str, Any]], tools: list | None = None,
             response_format: dict | None = None, max_tokens: int = 4096, temperature: float = 0.0,
             stream: bool = True, extra: dict | None = None) -> ChatResult:
        body: dict[str, Any] = {"model": api_model, "messages": messages, "max_tokens": max_tokens,
                                "temperature": temperature}
        if tools:
            body["tools"] = tools
        if response_format:
            body["response_format"] = response_format
        if extra:
            body.update(extra)
        url = f"{self.base_url}/chat/completions"
        t0 = time.perf_counter()
        res = ChatResult(raw_model=api_model)
        try:
            if stream:
                body["stream"] = True
                body["stream_options"] = {"include_usage": True}
                self._stream(url, body, res, t0)
            else:
                r = self._http.post(url, headers=self._headers(), json=body)
                r.raise_for_status()
                self._parse_full(r.json(), res)
                res.ttfat_s = res.latency_s = time.perf_counter() - t0
        except httpx.HTTPStatusError as e:
            res.error = f"http_{e.response.status_code}: {e.response.text[:300]}"
        except (httpx.HTTPError, json.JSONDecodeError, KeyError, ValueError) as e:
            res.error = f"{type(e).__name__}: {str(e)[:300]}"
        if res.latency_s is None:
            res.latency_s = time.perf_counter() - t0
        return res

    def _parse_full(self, data: dict[str, Any], res: ChatResult) -> None:
        ch = data["choices"][0]
        msg = ch.get("message") or {}
        res.text = msg.get("content") or ""
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            res.tool_calls.append({"name": fn.get("name"), "arguments": fn.get("arguments")})
        res.finish_reason = ch.get("finish_reason")
        self._usage(data.get("usage"), res)

    @staticmethod
    def _usage(u: dict | None, res: ChatResult) -> None:
        if not u:
            return
        res.prompt_tokens = u.get("prompt_tokens")
        res.completion_tokens = u.get("completion_tokens")
        det = u.get("completion_tokens_details") or {}
        res.reasoning_tokens = det.get("reasoning_tokens")

    def _stream(self, url: str, body: dict[str, Any], res: ChatResult, t0: float) -> None:
        tool_acc: dict[int, dict[str, Any]] = {}
        parts: list[str] = []
        with self._http.stream("POST", url, headers=self._headers(), json=body) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                ev = json.loads(payload)
                if ev.get("usage"):
                    self._usage(ev["usage"], res)
                for ch in ev.get("choices") or []:
                    d = ch.get("delta") or {}
                    if d.get("content"):
                        if res.ttfat_s is None:
                            res.ttfat_s = time.perf_counter() - t0
                        parts.append(d["content"])
                    for tc in d.get("tool_calls") or []:
                        if res.ttfat_s is None:
                            res.ttfat_s = time.perf_counter() - t0
                        idx = int(tc.get("index", 0))
                        slot = tool_acc.setdefault(idx, {"name": None, "arguments": ""})
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                    if ch.get("finish_reason"):
                        res.finish_reason = ch["finish_reason"]
        res.latency_s = time.perf_counter() - t0
        res.text = "".join(parts)
        res.tool_calls = [tool_acc[k] for k in sorted(tool_acc)]
