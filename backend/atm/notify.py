"""In-app notifications and optional delivery to webhooks, Telegram and e-mail."""

import json
import logging
import smtplib
import uuid
from email.message import EmailMessage
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from atm import events
from atm.models import Job, Notification, NotificationChannel, Role, User, utcnow
from atm.security import decrypt_secret

log = logging.getLogger(__name__)
SEVERITIES = ["info", "warning", "error"]


def notify(
    db: Session,
    kind: str,
    title: str,
    *,
    body: str = "",
    severity: str = "info",
    user_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
) -> None:
    """Record a notification and queue its delivery. With no user, administrators receive it."""
    notification = Notification(
        id=uuid.uuid4(), kind=kind, title=title, body=body, severity=severity, user_id=user_id,
        device_id=device_id,
    )  # fmt: skip
    db.add(notification)
    recipients = (
        [user_id]
        if user_id
        else list(db.scalars(select(User.id).where(User.role == Role.ADMIN, User.active)))
    )
    for channel in db.scalars(
        select(NotificationChannel).where(
            NotificationChannel.user_id.in_(recipients), NotificationChannel.enabled
        )
    ):
        if SEVERITIES.index(severity) >= SEVERITIES.index(channel.min_severity):
            db.add(
                Job(
                    kind="deliver_notification",
                    payload={"channel_id": str(channel.id), "notification_id": str(notification.id)},
                    max_attempts=4,
                )
            )
    events.publish("notification", user_id=user_id, title=title, severity=severity)


def deliver(channel: NotificationChannel, notification: Notification) -> None:
    config: dict[str, Any] = json.loads(decrypt_secret(channel.config_encrypted))
    if channel.kind == "webhook":
        payload = {
            "id": str(notification.id),
            "kind": notification.kind,
            "severity": notification.severity,
            "title": notification.title,
            "body": notification.body,
            "device_id": str(notification.device_id) if notification.device_id else None,
            "at": (notification.created_at or utcnow()).isoformat(),
        }
        headers = {"Authorization": f"Bearer {config['token']}"} if config.get("token") else {}
        httpx.post(config["url"], json=payload, headers=headers, timeout=15).raise_for_status()
    elif channel.kind == "telegram":
        response = httpx.post(
            f"https://api.telegram.org/bot{config['bot_token']}/sendMessage",
            json={"chat_id": config["chat_id"], "text": f"{notification.title}\n{notification.body}".strip()},
            timeout=15,
        )
        if response.is_error:
            # raise_for_status() would put the URL, and so the bot token, into the logs.
            raise RuntimeError(f"Telegram answered HTTP {response.status_code}")
    elif channel.kind == "smtp":
        message = EmailMessage()
        message["Subject"] = f"[Android Time Machine] {notification.title}"
        message["From"], message["To"] = config["sender"], config["recipient"]
        message.set_content(notification.body or notification.title)
        with smtplib.SMTP(config["host"], int(config.get("port", 587)), timeout=20) as server:
            if config.get("starttls", True):
                server.starttls()
            if config.get("username"):
                server.login(config["username"], config["password"])
            server.send_message(message)
    else:
        raise ValueError(f"unknown channel kind {channel.kind}")
