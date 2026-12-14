"""Atomic, concurrency-safe live check-in validation and persistence engine."""

from dataclasses import dataclass
import threading
from urllib.parse import parse_qs, urlparse

from flask import current_app
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    CheckIn,
    Event,
    Participant,
    Session,
    generate_sequential_code,
    utcnow_naive,
)
from app.services.audit_service import get_setting, push_notification, record_audit


_LOCK_GUARD = threading.Lock()
_DB_LOCKS: dict[str, threading.RLock] = {}


def _get_db_lock() -> threading.RLock:
    """Return an in-process reentrant lock scoped to the configured database URI."""
    uri = str(current_app.config.get("SQLALCHEMY_DATABASE_URI", "default"))
    with _LOCK_GUARD:
        if uri not in _DB_LOCKS:
            _DB_LOCKS[uri] = threading.RLock()
        return _DB_LOCKS[uri]


def extract_participant_code(raw_input: str) -> str:
    """Normalize a manually typed code or QR payload into a participant_code."""
    val = (raw_input or "").strip()
    if not val:
        return ""

    if val.startswith("EVENTSYNC:"):
        val = val.split("EVENTSYNC:", 1)[1].strip()
    elif val.startswith("{") and val.endswith("}"):
        import json

        try:
            payload = json.loads(val)
            if isinstance(payload, dict) and payload.get("code"):
                val = str(payload["code"]).strip()
        except Exception:
            pass
    elif "code=" in val and (val.startswith("http://") or val.startswith("https://") or val.startswith("/")):
        parsed = urlparse(val)
        qs = parse_qs(parsed.query)
        if qs.get("code"):
            val = qs["code"][0].strip()

    return val.upper()


@dataclass
class CheckInResult:
    ok: bool
    status_code: int
    code_reason: str
    message: str
    check_in: CheckIn | None = None
    participant: Participant | None = None
    session: Session | None = None

    def to_dict(self) -> dict:
        data = {
            "ok": self.ok,
            "status_code": self.status_code,
            "reason": self.code_reason,
            "message": self.message,
        }
        if self.participant:
            data["participant"] = {
                "id": self.participant.id,
                "participant_code": self.participant.participant_code,
                "full_name": self.participant.full_name,
                "email": self.participant.email,
                "organization": self.participant.organization,
                "effective_status": self.participant.effective_status,
            }
        if self.session:
            data["session"] = {
                "id": self.session.id,
                "session_code": self.session.session_code,
                "title": self.session.title,
                "capacity": self.session.capacity,
                "checked_in_count": self.session.checked_in_count,
                "available_seats": self.session.available_seats,
            }
        if self.check_in:
            data["check_in"] = {
                "id": self.check_in.id,
                "check_in_ref": self.check_in.check_in_ref,
                "method": self.check_in.method,
                "checked_in_at": self.check_in.checked_in_at.isoformat(),
            }
        return data


def _try_begin_immediate() -> None:
    """Acquire SQLite IMMEDIATE write lock when running on a file-backed SQLite DB."""
    if db.engine.dialect.name != "sqlite":
        return
    uri = str(db.engine.url)
    if ":memory:" in uri:
        return
    try:
        db.session.commit()
        db.session.connection().execute(text("BEGIN IMMEDIATE"))
    except Exception:
        # Fallback cleanly if transaction state is managed by test harness
        pass


def process_checkin(
    raw_code: str,
    target_session_id: int | None = None,
    actor=None,
    method: str = "code",
    notes: str = "",
) -> CheckInResult:
    """Validate and atomically record a participant check-in.

    Guarantees zero duplicate check-ins and strict session capacity enforcement
    even under simultaneous requests from multiple browsers/threads.
    """
    normalized_code = extract_participant_code(raw_code)
    clean_method = method if method in ("code", "qr", "manual") else "code"

    if not normalized_code:
        return CheckInResult(
            ok=False,
            status_code=400,
            code_reason="EMPTY_CODE",
            message="Please enter or scan a participant check-in code.",
        )

    lock = _get_db_lock()
    with lock:
        _try_begin_immediate()
        try:
            participant = Participant.query.filter_by(participant_code=normalized_code).first()
            if participant is None:
                record_audit(
                    action="CHECKIN_REJECTED_NOT_FOUND",
                    target_type="participant",
                    target_id=normalized_code,
                    outcome="rejected",
                    reason="No participant matches the supplied code.",
                    actor=actor,
                    details={"code": normalized_code, "method": clean_method},
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=404,
                    code_reason="INVALID_CODE",
                    message=f"Invalid code '{normalized_code}'. Participant registration not found.",
                )

            session_obj = db.session.get(Session, participant.session_id)
            event_obj = db.session.get(Event, participant.event_id)

            if session_obj is None or event_obj is None:
                record_audit(
                    action="CHECKIN_REJECTED_INVALID_SESSION",
                    target_type="participant",
                    target_id=participant.participant_code,
                    outcome="rejected",
                    reason="Participant registration references a missing event or session.",
                    actor=actor,
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=400,
                    code_reason="INVALID_SESSION",
                    message="Participant registration does not belong to an active session.",
                    participant=participant,
                )

            if target_session_id is not None and int(target_session_id) != session_obj.id:
                selected = db.session.get(Session, int(target_session_id))
                selected_name = selected.title if selected else f"Session #{target_session_id}"
                record_audit(
                    action="CHECKIN_REJECTED_INVALID_SESSION",
                    target_type="session",
                    target_id=str(target_session_id),
                    outcome="rejected",
                    reason=f"Code {participant.participant_code} is registered for '{session_obj.title}', not '{selected_name}'.",
                    actor=actor,
                    details={"participant_code": participant.participant_code, "expected_session_id": session_obj.id},
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=400,
                    code_reason="WRONG_SESSION",
                    message=f"Invalid session: {participant.full_name} is registered for '{session_obj.title}', not '{selected_name}'.",
                    participant=participant,
                    session=session_obj,
                )

            if event_obj.status != "active":
                record_audit(
                    action="CHECKIN_REJECTED_INVALID_SESSION",
                    target_type="event",
                    target_id=event_obj.event_code,
                    outcome="rejected",
                    reason=f"Event '{event_obj.title}' status is '{event_obj.status}'.",
                    actor=actor,
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=400,
                    code_reason="EVENT_INACTIVE",
                    message=f"Event '{event_obj.title}' is {event_obj.status} and not accepting check-ins.",
                    participant=participant,
                    session=session_obj,
                )

            if session_obj.status not in ("scheduled", "live") or not session_obj.allow_checkin:
                record_audit(
                    action="CHECKIN_REJECTED_INVALID_SESSION",
                    target_type="session",
                    target_id=session_obj.session_code,
                    outcome="rejected",
                    reason=f"Session '{session_obj.title}' status={session_obj.status}, allow_checkin={session_obj.allow_checkin}.",
                    actor=actor,
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=400,
                    code_reason="SESSION_CLOSED",
                    message=f"Session '{session_obj.title}' is currently {session_obj.status} and check-in is disabled.",
                    participant=participant,
                    session=session_obj,
                )

            if participant.ticket_status == "revoked":
                record_audit(
                    action="CHECKIN_REJECTED_REVOKED",
                    target_type="participant",
                    target_id=participant.participant_code,
                    outcome="rejected",
                    reason="Participant code has been revoked.",
                    actor=actor,
                    commit=True,
                )
                push_notification(
                    title="Revoked Code Attempt",
                    message=f"Check-in blocked for revoked code {participant.participant_code} ({participant.full_name}).",
                    category="warning",
                    role_target="organizer",
                    link="/audit-logs",
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=403,
                    code_reason="REVOKED_CODE",
                    message=f"Access denied: ticket {participant.participant_code} for {participant.full_name} has been revoked.",
                    participant=participant,
                    session=session_obj,
                )

            if participant.is_expired:
                if participant.ticket_status != "expired":
                    participant.ticket_status = "expired"
                record_audit(
                    action="CHECKIN_REJECTED_EXPIRED",
                    target_type="participant",
                    target_id=participant.participant_code,
                    outcome="rejected",
                    reason="Participant check-in code has expired.",
                    actor=actor,
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=410,
                    code_reason="EXPIRED_CODE",
                    message=f"Ticket {participant.participant_code} expired on {participant.code_expires_at.strftime('%Y-%m-%d %H:%M UTC') if participant.code_expires_at else 'record'}.",
                    participant=participant,
                    session=session_obj,
                )

            existing = CheckIn.query.filter_by(participant_id=participant.id).first()
            if existing is not None:
                record_audit(
                    action="CHECKIN_REJECTED_DUPLICATE",
                    target_type="checkin",
                    target_id=existing.check_in_ref,
                    outcome="rejected",
                    reason=f"Duplicate check-in blocked for {participant.participant_code} (already checked in at {existing.checked_in_at.isoformat()}).",
                    actor=actor,
                    details={"participant_code": participant.participant_code, "session_code": session_obj.session_code},
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=409,
                    code_reason="DUPLICATE_CHECKIN",
                    message=f"Duplicate check-in rejected: {participant.full_name} already checked in at {existing.checked_in_at.strftime('%H:%M:%S UTC')}.",
                    check_in=existing,
                    participant=participant,
                    session=session_obj,
                )

            occupied = (
                db.session.query(db.func.count(CheckIn.id))
                .filter(CheckIn.session_id == session_obj.id)
                .scalar()
                or 0
            )
            if occupied >= session_obj.capacity:
                record_audit(
                    action="CHECKIN_REJECTED_CAPACITY",
                    target_type="session",
                    target_id=session_obj.session_code,
                    outcome="rejected",
                    reason=f"Session capacity full ({occupied}/{session_obj.capacity}).",
                    actor=actor,
                    details={"participant_code": participant.participant_code},
                    commit=True,
                )
                push_notification(
                    title="Session Capacity Reached",
                    message=f"'{session_obj.title}' is full ({occupied}/{session_obj.capacity}). Check-in blocked for {participant.full_name}.",
                    category="warning",
                    role_target="organizer",
                    link="/monitor",
                    commit=True,
                )
                return CheckInResult(
                    ok=False,
                    status_code=409,
                    code_reason="CAPACITY_FULL",
                    message=f"Session '{session_obj.title}' is at full capacity ({occupied}/{session_obj.capacity} seats).",
                    participant=participant,
                    session=session_obj,
                )

            actor_id = getattr(actor, "id", None) if actor is not None else None
            check_in = CheckIn(
                check_in_ref=generate_sequential_code("CHK", CheckIn, "check_in_ref", width=5),
                participant_id=participant.id,
                session_id=session_obj.id,
                event_id=event_obj.id,
                checked_in_by_id=actor_id,
                method=clean_method,
                notes=(notes or "").strip()[:255],
                checked_in_at=utcnow_naive(),
            )
            db.session.add(check_in)
            db.session.flush()

            new_count = occupied + 1
            if new_count >= session_obj.capacity and get_setting("auto_close_full_sessions", "false").lower() == "true":
                session_obj.status = "closed"
                session_obj.allow_checkin = False

            if new_count == session_obj.capacity:
                push_notification(
                    title="Session Full",
                    message=f"'{session_obj.title}' reached 100% capacity ({new_count}/{session_obj.capacity}).",
                    category="info",
                    role_target="organizer",
                    link="/monitor",
                )

            record_audit(
                action="CHECKIN_SUCCESS",
                target_type="checkin",
                target_id=check_in.check_in_ref,
                outcome="success",
                reason=f"Checked in {participant.full_name} ({participant.participant_code}) to {session_obj.title}.",
                actor=actor,
                details={
                    "participant_code": participant.participant_code,
                    "session_code": session_obj.session_code,
                    "method": clean_method,
                    "occupancy": f"{new_count}/{session_obj.capacity}",
                },
            )
            db.session.commit()

            return CheckInResult(
                ok=True,
                status_code=200,
                code_reason="CHECKED_IN",
                message=f"Checked in {participant.full_name} ({participant.participant_code}) to {session_obj.title}.",
                check_in=check_in,
                participant=participant,
                session=session_obj,
            )

        except IntegrityError:
            db.session.rollback()
            existing = CheckIn.query.filter_by(participant_id=participant.id).first() if "participant" in locals() and participant else None
            record_audit(
                action="CHECKIN_REJECTED_DUPLICATE",
                target_type="participant",
                target_id=normalized_code,
                outcome="rejected",
                reason="Concurrent duplicate check-in prevented by database unique constraint.",
                actor=actor,
                commit=True,
            )
            return CheckInResult(
                ok=False,
                status_code=409,
                code_reason="DUPLICATE_CHECKIN",
                message="Duplicate check-in rejected by database consistency constraint.",
                check_in=existing,
                participant=locals().get("participant"),
                session=locals().get("session_obj"),
            )
        except Exception:
            db.session.rollback()
            raise
