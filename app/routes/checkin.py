"""Live Check-In desk, Live Attendance Monitor, and SSE/Polling real-time telemetry routes."""

import json
import time

from flask import Blueprint, Response, jsonify, render_template, request, stream_with_context
from flask_login import current_user, login_required

from app.extensions import db
from app.models import (
    AuditEntry,
    CheckIn,
    Event,
    Participant,
    ROLE_ORGANIZER,
    ROLE_VOLUNTEER,
    Session,
    utcnow_naive,
)
from app.routes.main import build_dashboard_metrics
from app.services.audit_service import get_all_settings
from app.services.auth_service import role_required
from app.services.checkin_service import process_checkin

checkin_bp = Blueprint("checkin", __name__)


def build_live_snapshot() -> dict:
    """Assemble full real-time attendance snapshot for Monitor and Dashboard."""
    metrics = build_dashboard_metrics()
    sessions = (
        Session.query.join(Event)
        .filter(Event.status == "active", Session.status != "cancelled")
        .order_by(Session.status.desc(), Session.start_time.asc())
        .all()
    )

    session_cards = []
    for s in sessions:
        session_cards.append(
            {
                "id": s.id,
                "session_code": s.session_code,
                "title": s.title,
                "event_title": s.event.title if s.event else "",
                "room": s.room,
                "speaker": s.speaker,
                "status": s.status,
                "allow_checkin": s.allow_checkin,
                "capacity": s.capacity,
                "registered_count": s.registered_count,
                "checked_in_count": s.checked_in_count,
                "available_seats": s.available_seats,
                "capacity_percentage": s.capacity_percentage,
                "attendance_percentage": s.attendance_percentage,
            }
        )

    recent_feed = [
        {
            "ref": c.check_in_ref,
            "participant_name": c.participant.full_name if c.participant else "Participant",
            "participant_code": c.participant.participant_code if c.participant else "",
            "organization": c.participant.organization if c.participant else "",
            "session_title": c.session.title if c.session else "",
            "method": c.method,
            "checked_in_by": c.checked_in_by.username if c.checked_in_by else "system",
            "checked_in_at": c.checked_in_at.strftime("%H:%M:%S UTC"),
        }
        for c in metrics["recent_checkins"]
    ]

    recent_rejections = (
        AuditEntry.query.filter(
            AuditEntry.outcome == "rejected",
            AuditEntry.action.like("CHECKIN_REJECTED%"),
        )
        .order_by(AuditEntry.created_at.desc())
        .limit(6)
        .all()
    )

    return {
        "ok": True,
        "server_timestamp": metrics["server_timestamp"],
        "iso_timestamp": utcnow_naive().isoformat() + "Z",
        "stats": {
            "total_participants": metrics["total_participants"],
            "total_checked_in": metrics["total_checked_in"],
            "available_seats": metrics["available_seats"],
            "total_capacity": metrics["total_capacity"],
            "attendance_percentage": metrics["attendance_percentage"],
            "capacity_percentage": metrics["capacity_percentage"],
        },
        "trend": {
            "labels": metrics["trend_labels"],
            "counts": metrics["trend_counts"],
        },
        "sessions": session_cards,
        "recent_checkins": recent_feed,
        "recent_rejections": [
            {
                "audit_ref": a.audit_ref,
                "action": a.action,
                "target_id": a.target_id,
                "reason": a.reason,
                "created_at": a.created_at.strftime("%H:%M:%S UTC"),
            }
            for a in recent_rejections
        ],
    }


@checkin_bp.route("/checkin")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def live_checkin():
    active_sessions = (
        Session.query.join(Event)
        .filter(Event.status == "active", Session.status != "cancelled")
        .order_by(Session.status.desc(), Session.start_time.asc())
        .all()
    )
    recent_checkins = CheckIn.query.order_by(CheckIn.checked_in_at.desc()).limit(10).all()
    pending_participants = (
        Participant.query.join(Session)
        .join(Event)
        .filter(
            Event.status == "active",
            Participant.ticket_status == "active",
            ~Participant.check_in.has(),
        )
        .order_by(Participant.full_name.asc())
        .limit(40)
        .all()
    )
    return render_template(
        "checkin/live.html",
        sessions=active_sessions,
        recent_checkins=recent_checkins,
        pending_participants=pending_participants,
        snapshot=build_live_snapshot(),
        settings=get_all_settings(),
    )


@checkin_bp.route("/api/checkin", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def api_checkin():
    payload = request.get_json(silent=True) or request.form
    raw_code = payload.get("code", "")
    session_id_raw = payload.get("session_id")
    method = payload.get("method", "code")
    notes = payload.get("notes", "")

    target_session_id = None
    if session_id_raw not in (None, "", "auto"):
        try:
            target_session_id = int(session_id_raw)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "reason": "INVALID_SESSION", "message": "Invalid session ID."}), 400

    result = process_checkin(
        raw_code=raw_code,
        target_session_id=target_session_id,
        actor=current_user,
        method=method,
        notes=notes,
    )
    return jsonify(result.to_dict()), result.status_code


@checkin_bp.route("/monitor")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def live_monitor():
    snapshot = build_live_snapshot()
    return render_template(
        "checkin/monitor.html",
        snapshot=snapshot,
        settings=get_all_settings(),
    )


@checkin_bp.route("/api/live/snapshot", methods=["GET"])
@login_required
def api_live_snapshot():
    return jsonify(build_live_snapshot()), 200


@checkin_bp.route("/api/live/stream", methods=["GET"])
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def api_live_stream():
    """Server-Sent Events stream pushing periodic real-time attendance snapshots."""

    def event_stream():
        # Emit initial snapshot immediately, then refresh every 3 seconds
        # Close after 15 iterations so dev server worker threads stay healthy and EventSource reconnects cleanly.
        for _ in range(15):
            db.session.expire_all()
            data = json.dumps(build_live_snapshot())
            yield f"event: snapshot\ndata: {data}\n\n"
            time.sleep(3)

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
