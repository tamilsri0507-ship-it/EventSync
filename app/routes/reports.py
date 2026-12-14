"""Audit Logs, Reports & Analytics, and CSV/PDF export routes."""

from flask import Blueprint, Response, render_template, request
from flask_login import login_required

from app.models import (
    AuditEntry,
    CheckIn,
    Event,
    Participant,
    ROLE_ORGANIZER,
    ROLE_VOLUNTEER,
    Session,
)
from app.services.audit_service import record_audit
from app.services.auth_service import role_required
from app.services.report_service import generate_attendance_csv, generate_attendance_pdf

reports_bp = Blueprint("reports", __name__)


@reports_bp.route("/audit-logs")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def audit_logs():
    q = request.args.get("q", "").strip()
    outcome = request.args.get("outcome", "").strip()
    action_filter = request.args.get("action", "").strip()

    query = AuditEntry.query
    if outcome in ("success", "rejected", "warning", "error"):
        query = query.filter(AuditEntry.outcome == outcome)
    if action_filter:
        query = query.filter(AuditEntry.action == action_filter)
    if q:
        like = f"%{q}%"
        query = query.filter(
            (AuditEntry.audit_ref.ilike(like))
            | (AuditEntry.actor_username.ilike(like))
            | (AuditEntry.target_id.ilike(like))
            | (AuditEntry.reason.ilike(like))
            | (AuditEntry.action.ilike(like))
        )

    entries = query.order_by(AuditEntry.created_at.desc()).limit(250).all()
    distinct_actions = [
        row[0]
        for row in AuditEntry.query.with_entities(AuditEntry.action).distinct().order_by(AuditEntry.action.asc()).all()
    ]

    return render_template(
        "reports/audit_logs.html",
        entries=entries,
        distinct_actions=distinct_actions,
        q=q,
        outcome=outcome,
        action_filter=action_filter,
    )


@reports_bp.route("/reports")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def analytics():
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)

    events = Event.query.order_by(Event.start_date.desc()).all()
    sessions_query = Session.query.join(Event)
    if event_id:
        sessions_query = sessions_query.filter(Session.event_id == event_id)
    sessions = sessions_query.order_by(Session.start_time.asc()).all()

    p_query = Participant.query
    c_query = CheckIn.query
    if event_id:
        p_query = p_query.filter(Participant.event_id == event_id)
        c_query = c_query.filter(CheckIn.event_id == event_id)
    if session_id:
        p_query = p_query.filter(Participant.session_id == session_id)
        c_query = c_query.filter(CheckIn.session_id == session_id)

    participants = p_query.all()
    check_ins = c_query.all()

    active_reg = len([p for p in participants if p.ticket_status != "revoked"])
    checked_count = len(check_ins)
    revoked_count = len([p for p in participants if p.ticket_status == "revoked"])
    expired_count = len([p for p in participants if p.is_expired and not p.is_checked_in and p.ticket_status != "revoked"])
    pending_count = max(0, active_reg - checked_count - expired_count)

    method_counts = {
        "qr": len([c for c in check_ins if c.method == "qr"]),
        "code": len([c for c in check_ins if c.method == "code"]),
        "manual": len([c for c in check_ins if c.method == "manual"]),
    }

    session_chart = {
        "labels": [s.title[:26] for s in sessions],
        "checked_in": [s.checked_in_count for s in sessions],
        "registered": [s.registered_count for s in sessions],
        "capacity": [s.capacity for s in sessions],
    }

    rejection_stats = {
        "duplicate": AuditEntry.query.filter_by(action="CHECKIN_REJECTED_DUPLICATE").count(),
        "expired": AuditEntry.query.filter_by(action="CHECKIN_REJECTED_EXPIRED").count(),
        "revoked": AuditEntry.query.filter_by(action="CHECKIN_REJECTED_REVOKED").count(),
        "capacity": AuditEntry.query.filter_by(action="CHECKIN_REJECTED_CAPACITY").count(),
        "invalid": AuditEntry.query.filter(
            AuditEntry.action.in_(["CHECKIN_REJECTED_NOT_FOUND", "CHECKIN_REJECTED_INVALID_SESSION"])
        ).count(),
    }

    summary = {
        "active_reg": active_reg,
        "checked_count": checked_count,
        "pending_count": pending_count,
        "revoked_count": revoked_count,
        "expired_count": expired_count,
        "attendance_rate": round((checked_count / active_reg) * 100.0, 1) if active_reg else 0.0,
    }

    return render_template(
        "reports/analytics.html",
        events=events,
        sessions=sessions,
        selected_event_id=event_id,
        selected_session_id=session_id,
        summary=summary,
        method_counts=method_counts,
        session_chart=session_chart,
        rejection_stats=rejection_stats,
    )


@reports_bp.route("/reports/export.csv")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def export_csv():
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)
    data = generate_attendance_csv(event_id=event_id, session_id=session_id)
    record_audit(
        action="REPORT_EXPORTED_CSV",
        target_type="report",
        target_id=f"event={event_id or 'all'},session={session_id or 'all'}",
        outcome="success",
        reason="Downloaded attendance CSV export.",
        commit=True,
    )
    return Response(
        data,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="eventsync_attendance_report.csv"',
            "Cache-Control": "no-store",
        },
    )


@reports_bp.route("/reports/export.pdf")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def export_pdf():
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)
    data = generate_attendance_pdf(event_id=event_id, session_id=session_id)
    record_audit(
        action="REPORT_EXPORTED_PDF",
        target_type="report",
        target_id=f"event={event_id or 'all'},session={session_id or 'all'}",
        outcome="success",
        reason="Downloaded attendance PDF export.",
        commit=True,
    )
    return Response(
        data,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="eventsync_attendance_report.pdf"',
            "Cache-Control": "no-store",
        },
    )
