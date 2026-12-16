"""Metadata-only email/Slack delivery with an outbox and bounded retries."""

import json
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from os import getenv
from time import time
from typing import Literal
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb
from pydantic import EmailStr, TypeAdapter, ValidationError

from src.core.db import open_postgres

Channel = Literal["email", "slack"]


@dataclass(frozen=True)
class Outcome:
    status: Literal["sent", "retry_wait", "ambiguous", "failed"]
    code: str | None = None
    retry_seconds: int = 0


def configured_destinations(channel: Channel) -> dict[str, str]:
    try:
        values = json.loads(getenv(f"F04_ALERT_{channel.upper()}_DESTINATIONS", "{}"))
    except ValueError:
        return {}
    if not isinstance(values, dict):
        return {}
    return {k: v for k, v in values.items() if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", k)}


def _retry_after(value: str) -> int:
    try:
        return min(86400, max(0, int(value)))
    except ValueError:
        try:
            at = parsedate_to_datetime(value)
            return min(86400, max(0, int(at.timestamp() - time())))
        except (ValueError, OverflowError, TypeError):
            return 0


def slack_delivery(url: str, text: str) -> Outcome:
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc != "hooks.slack.com"
                or not parsed.path.startswith("/services/") or parsed.query or parsed.fragment):
            return Outcome("failed", "INVALID_DESTINATION")
        with httpx.Client(follow_redirects=False, timeout=8, trust_env=False) as client:
            response = client.post(url, json={"text": text, "unfurl_links": False, "unfurl_media": False})
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return Outcome("retry_wait", "CONNECT_FAILED")
    except httpx.HTTPError:
        return Outcome("ambiguous", "DELIVERY_UNCONFIRMED")
    except ValueError:
        return Outcome("failed", "INVALID_DESTINATION")
    if response.status_code == 429:
        return Outcome("retry_wait", "RATE_LIMITED", _retry_after(response.headers.get("Retry-After", "")))
    if 200 <= response.status_code < 300:
        return Outcome("sent")
    if response.status_code >= 500:
        return Outcome("ambiguous", "DELIVERY_UNCONFIRMED")
    return Outcome("failed", "DELIVERY_REJECTED")


def email_delivery(address: str, text: str) -> Outcome:
    host, sender = getenv("F04_ALERT_SMTP_HOST"), getenv("F04_ALERT_SMTP_FROM", "")
    username = getenv("F04_ALERT_SMTP_USERNAME")
    if not host:
        return Outcome("failed", "SMTP_UNCONFIGURED")
    try:
        port = int(getenv("F04_ALERT_SMTP_PORT", "465"))
        validator = TypeAdapter(EmailStr)
        message = EmailMessage()
        message["From"] = validator.validate_python(sender)
        message["To"] = validator.validate_python(address)
        message["Subject"] = "P-135 application budget alert"
        message.set_content(text)
    except (ValidationError, ValueError):
        return Outcome("failed", "INVALID_DESTINATION")
    submitting = False
    accepted = False
    try:
        with smtplib.SMTP_SSL(host, port, timeout=8, context=ssl.create_default_context()) as smtp:
            if username:
                smtp.login(username, getenv("F04_ALERT_SMTP_PASSWORD", ""))
            submitting = True
            smtp.send_message(message)
            accepted = True
    except smtplib.SMTPResponseException as exc:
        if accepted:
            return Outcome("sent")
        return Outcome("retry_wait" if 400 <= exc.smtp_code < 500 else "failed", "DELIVERY_REJECTED")
    except smtplib.SMTPRecipientsRefused:
        return Outcome("failed", "DELIVERY_REJECTED")
    except (OSError, smtplib.SMTPException):
        if accepted:
            return Outcome("sent")
        return Outcome("ambiguous", "DELIVERY_UNCONFIRMED") if submitting else Outcome("retry_wait", "CONNECT_FAILED")
    return Outcome("sent")


def enqueue_alert(conn, alert) -> None:
    if alert.application_id is None or alert.metric != "total_cost_usd":
        return
    metadata = {
        "application_id": alert.application_id, "metric": alert.metric, "value_usd": str(alert.measured_value),
        "threshold_usd": str(alert.threshold), "start": alert.window_start.isoformat(), "end": alert.window_end.isoformat(),
    }
    conn.execute("""
        INSERT INTO f04_alert_deliveries (alert_id, application_id, channel, destination_ref, metadata)
        SELECT %s, application_id, channel, destination_ref, %s
        FROM f04_alert_destinations WHERE application_id = %s ON CONFLICT DO NOTHING
    """, (alert.id, Jsonb(metadata), alert.application_id))


def _message(metadata: dict) -> str:
    try:
        dashboard = urlsplit(getenv("F04_ALERT_DASHBOARD_URL", ""))
        link = (dashboard.geturl().rstrip("/") + "/overview?" + urlencode({"application_id": metadata["application_id"]})
                if dashboard.scheme == "https" and dashboard.hostname and not dashboard.username
                and not dashboard.query and not dashboard.fragment else "")
    except ValueError:
        link = ""
    return (
        f"Ứng dụng {metadata['application_id']} vượt ngưỡng chi phí. "
        f"Tổng chi phí {metadata['value_usd']} USD, ngưỡng {metadata['threshold_usd']} USD. "
        f"Cửa sổ UTC {metadata['start']} – {metadata['end']}. Xem Alerts trong P-135 Overview."
    ) + (f" {link}" if link else "")


def deliver_pending(url: str, *, limit: int = 50, adapters: dict | None = None) -> int:
    if adapters is None:
        adapters = {"slack": slack_delivery, "email": email_delivery}
    owner = uuid4().hex
    count = 0
    for _ in range(limit):
        with open_postgres(url) as conn:
            row = conn.execute("""
                WITH candidate AS (
                    SELECT alert_id, channel, destination_ref FROM f04_alert_deliveries
                    WHERE status IN ('pending', 'retry_wait') AND next_at <= statement_timestamp()
                    ORDER BY next_at, alert_id, channel FOR UPDATE SKIP LOCKED LIMIT 1
                )
                UPDATE f04_alert_deliveries d SET status = 'sending', attempts = attempts + 1,
                    lease_owner = %s, lease_until = statement_timestamp() + interval '2 minutes'
                FROM candidate c WHERE (d.alert_id, d.channel, d.destination_ref) =
                    (c.alert_id, c.channel, c.destination_ref) RETURNING d.*
            """, (owner,)).fetchone()
            conn.execute("""
                UPDATE f04_alert_deliveries SET status = 'ambiguous', error_code = 'LEASE_EXPIRED'
                WHERE status = 'sending' AND lease_until <= statement_timestamp()
            """)
        if row is None:
            break
        destination = configured_destinations(row["channel"]).get(row["destination_ref"])
        if not destination:
            result = Outcome("failed", "DESTINATION_UNAVAILABLE")
        else:
            try:
                result = adapters[row["channel"]](destination, _message(row["metadata"]))
            except Exception:  # An adapter may have sent before losing acknowledgement.
                result = Outcome("ambiguous", "DELIVERY_UNCONFIRMED")
        status = "failed" if result.status == "retry_wait" and row["attempts"] == 3 else result.status
        retry = max(60 * (2 ** (row["attempts"] - 1)), result.retry_seconds)
        with open_postgres(url) as conn:
            conn.execute("""
                UPDATE f04_alert_deliveries SET status = %s, error_code = %s, lease_owner = NULL,
                    lease_until = NULL, next_at = statement_timestamp() + make_interval(secs => %s)
                WHERE (alert_id, channel, destination_ref) = (%s, %s, %s) AND status = 'sending'
                    AND lease_owner = %s AND lease_until > statement_timestamp()
            """, (status, result.code, retry, row["alert_id"], row["channel"], row["destination_ref"], owner))
        count += 1
    return count

