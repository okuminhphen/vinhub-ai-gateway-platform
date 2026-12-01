"""F02 — nhật ký audit cho thao tác quản trị: ai, lúc nào, hành động, đối tượng.

Sự kiện không bao giờ chứa key Gateway (kể cả tiền tố), mật khẩu, provider key hay secret.
`details` chỉ giữ metadata đã lọc như tên app, tên key, trường đã đổi hoặc trạng thái mới.
"""

from __future__ import annotations

import base64
import uuid
from datetime import datetime

from src.models.f02 import AuditEvent, AuditTarget, User

CLI_ACTOR = "cli:manage_user"


def audit_event(
    actor: User | None, action: str, target_type: AuditTarget, target_id: str, *,
    application_id: str | None = None, details: dict | None = None, actor_label: str = CLI_ACTOR,
) -> AuditEvent:
    return AuditEvent(
        id=f"aud_{uuid.uuid4().hex}",
        actor_id=actor.id if actor else None,
        actor_label=actor.email if actor else actor_label,
        action=action,
        target_type=target_type,
        target_id=target_id,
        application_id=application_id,
        details=details or {},
    )


def encode_cursor(event: AuditEvent) -> str:
    raw = f"{event.occurred_at.isoformat()}|{event.id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str] | None:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        moment, event_id = raw.split("|", 1)
        parsed = datetime.fromisoformat(moment)
    except (ValueError, UnicodeError):
        return None
    if parsed.tzinfo is None or not event_id.startswith("aud_"):
        return None
    return parsed, event_id
