"""Những phần Gateway Python và Gateway Go phải viết giống hệt nhau vì cùng nói chuyện với một hệ thống (specs/013)."""

import re
from pathlib import Path
from typing import get_args

from src.models.observability import RoutingMetadata
from src.models.routing import _ATTEMPT_ERRORS
from src.services import internal_auth, rate_limit, trace_pipeline

INTERNAL = Path(__file__).resolve().parents[2] / "gateway" / "internal"
AUTH = INTERNAL / "auth"


def test_both_gateways_count_requests_with_the_same_script() -> None:
    assert (AUTH / "sliding_window.lua").read_text(encoding="utf-8").strip() == rate_limit._SLIDING_WINDOW.strip()


def test_both_gateways_count_under_the_same_key() -> None:
    assert f'"{rate_limit.REDIS_KEY_PREFIX}:" + environment + ":"' in (AUTH / "ratelimit.go").read_text(encoding="utf-8")


def test_go_signs_tokens_for_the_names_the_services_expect() -> None:
    source = (AUTH / "token.go").read_text(encoding="utf-8")
    assert dict(re.findall(r'^\t(AIService|Router|InternalTokenHeader) = "(.+)"$', source, re.MULTILINE)) == {
        "AIService": internal_auth.AI_SERVICE, "Router": internal_auth.ROUTER, "InternalTokenHeader": internal_auth.HEADER,
    }


def test_go_writes_traces_that_python_can_read() -> None:
    """Trace có lý do hoặc mã lỗi lạ bị RequestTrace từ chối, nên không bao giờ hiện trên dashboard."""
    record = (INTERNAL / "completion" / "record.go").read_text(encoding="utf-8")
    reasons = set(re.findall(r'^\treason\w+\s+= "(.+)"$', record, re.MULTILINE))
    codes = set(re.findall(r'^\tprovider\.\w+:\s+"(\w+)",$', record, re.MULTILINE))

    assert len(reasons) == 5 and reasons <= set(get_args(get_args(RoutingMetadata.model_fields["reason"].annotation)[0]))
    assert codes == set(_ATTEMPT_ERRORS.values())
    writer = (INTERNAL / "trace" / "writer.go").read_text(encoding="utf-8")
    assert f'const stream = "{trace_pipeline.STREAM}"' in writer
    # FastAPI dựa vào dấu này để gửi trace của Go sang Langfuse.
    assert f'"payload", payload, "source", "{trace_pipeline.GO}"' in writer
