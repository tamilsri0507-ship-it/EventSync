"""Audit trail, notification center, and runtime settings service."""

import json
import threading
from flask import has_request_context, request
from flask_login import current_user

_AUDIT_REF_LOCK = threading.Lock()

from app.extensions import db
from app.models import (
    AppSetting,
    AuditEntry,
    Notification,
    generate_sequential_code,
    utcnow_naive,
)

DEFAULT_SETTINGS = {
    "live_poll_interval_ms": "3000",
    "stale_threshold_ms": "10000",
    "default_code_expiry_hours": "48",
    "certificate_issuer": "EventSync Workshop Operations",
    "auto_close_full_sessions": "false",
    "allow_self_registration": "true",
}


def get_setting(key: str, default: str | None = None) -> str:
    """Retrieve a persisted application setting with fallback defaults."""
    row = db.session.get(AppSetting, key)
    if row is not None:
        return row.value
    if default is not None:
        return default
    return DEFAULT_SETTINGS.get(key, "")


def set_setting(key: str, value: str) -> AppSetting:
    """Persist an application setting key/value pair."""
    row = db.session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=str(value))
        db.session.add(row)
    else:
        row.value = str(value)
        row.updated_at = utcnow_naive()
    return row


def get_all_settings() -> dict[str, str]:
    """Return merged default and persisted settings."""
    merged = dict(DEFAULT_SETTINGS)
    for row in AppSetting.query.all():
        merged[row.key] = row.value
    return merged


def _resolve_actor(actor=None) -> tuple[int | None, str, str]:
    if actor is not None:
        return getattr(actor, "id", None), getattr(actor, "username", "system"), getattr(actor, "role", "system")
    if has_request_context() and current_user and current_user.is_authenticated:
        return current_user.id, current_user.username, current_user.role
    return None, "system", "system"


def record_audit(
    action: str,
    target_type: str,
    target_id: str = "",
    outcome: str = "success",
    reason: str = "",
    actor=None,
    details: dict | None = None,
    commit: bool = False,
) -> AuditEntry:
    """Append an immutable AuditEntry to the session."""
    actor_id, actor_username, actor_role = _resolve_actor(actor)
    ip_addr = ""
    if has_request_context():
        ip_addr = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()

    with _AUDIT_REF_LOCK:
        entry = AuditEntry(
            audit_ref=generate_sequential_code("AUD", AuditEntry, "audit_ref", width=5),
            actor_id=actor_id,
            actor_username=actor_username,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            outcome=outcome,
            reason=reason,
            ip_address=ip_addr[:64],
            details_json=json.dumps(details or {}, default=str),
        )
        db.session.add(entry)
        if commit:
            db.session.commit()
    return entry


def push_notification(
    title: str,
    message: str,
    category: str = "info",
    user_id: int | None = None,
    role_target: str | None = None,
    link: str = "",
    commit: bool = False,
) -> Notification:
    """Create a notification for a specific user or target role."""
    notif = Notification(
        user_id=user_id,
        role_target=role_target,
        title=title[:120],
        message=message,
        category=category,
        link=link[:255],
    )
    db.session.add(notif)
    if commit:
        db.session.commit()
    return notif
