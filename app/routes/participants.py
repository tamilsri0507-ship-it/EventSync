"""Participant Registration, Management, QR Pass, and Certificate routes."""

from datetime import timedelta

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    Event,
    Participant,
    ROLE_ORGANIZER,
    ROLE_PARTICIPANT,
    ROLE_VOLUNTEER,
    Session,
    generate_participant_code,
    utcnow_naive,
)
from app.services.audit_service import get_setting, push_notification, record_audit
from app.services.auth_service import role_required
from app.services.qr_service import generate_qr_data_uri, generate_qr_png_bytes
from app.services.report_service import generate_certificate_pdf

participants_bp = Blueprint("participants", __name__)


def _can_access_participant(participant: Participant) -> bool:
    if current_user.role in (ROLE_ORGANIZER, ROLE_VOLUNTEER):
        return True
    if current_user.role == ROLE_PARTICIPANT:
        return (
            participant.user_id == current_user.id
            or participant.email.lower() == current_user.email.lower()
        )
    return False


@participants_bp.route("/participants/register", methods=["GET", "POST"])
@login_required
def register_participant():
    open_sessions = (
        Session.query.join(Event)
        .filter(
            Event.status == "active",
            Session.status.in_(["live", "scheduled"]),
        )
        .order_by(Event.title.asc(), Session.start_time.asc())
        .all()
    )

    if request.method == "POST":
        try:
            session_id = int(request.form.get("session_id", "0"))
            sess = db.get_or_404(Session, session_id)
            if sess.event.status != "active" or sess.status in ("closed", "cancelled"):
                raise ValueError("Selected session is not open for registration.")

            if current_user.is_participant:
                full_name = current_user.full_name
                email = current_user.email.lower()
                organization = request.form.get("organization", current_user.organization or "").strip()
                phone = request.form.get("phone", "").strip()
                user_id = current_user.id
            else:
                full_name = request.form.get("full_name", "").strip()
                email = request.form.get("email", "").strip().lower()
                organization = request.form.get("organization", "").strip()
                phone = request.form.get("phone", "").strip()
                user_id = None

            if not full_name or not email or "@" not in email:
                raise ValueError("Valid full name and email address are required.")

            default_hours = int(get_setting("default_code_expiry_hours", "48"))
            expiry_hours_raw = request.form.get("expiry_hours", "").strip()
            expiry_hours = int(expiry_hours_raw) if (expiry_hours_raw and current_user.is_organizer) else default_hours
            if expiry_hours < 1:
                raise ValueError("Code validity hours must be at least 1.")

            code = generate_participant_code()
            participant = Participant(
                participant_code=code,
                user_id=user_id,
                event_id=sess.event_id,
                session_id=sess.id,
                full_name=full_name,
                email=email,
                phone=phone,
                organization=organization,
                ticket_status="active",
                code_expires_at=utcnow_naive() + timedelta(hours=expiry_hours),
                registered_by_id=current_user.id,
            )
            db.session.add(participant)
            db.session.flush()

            record_audit(
                action="PARTICIPANT_REGISTERED",
                target_type="participant",
                target_id=participant.participant_code,
                outcome="success",
                reason=f"Registered {participant.full_name} for '{sess.title}'.",
            )
            push_notification(
                title="New Participant Registered",
                message=f"{participant.full_name} ({participant.participant_code}) registered for {sess.title}.",
                category="info",
                role_target="organizer",
                link="/participants",
            )
            db.session.commit()

            flash(
                f"Registration confirmed! Unique code: {participant.participant_code}",
                "success",
            )
            if current_user.is_participant:
                return redirect(url_for("main.dashboard"))
            return redirect(url_for("participants.list_participants", q=participant.participant_code))

        except IntegrityError:
            db.session.rollback()
            flash("This email is already registered for the selected session.", "warning")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    return render_template(
        "participants/register.html",
        open_sessions=open_sessions,
        default_expiry_hours=get_setting("default_code_expiry_hours", "48"),
    )


@participants_bp.route("/participants")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def list_participants():
    q = request.args.get("q", "").strip()
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)
    status_filter = request.args.get("status", "").strip()

    query = Participant.query.join(Session).join(Event)
    if event_id:
        query = query.filter(Participant.event_id == event_id)
    if session_id:
        query = query.filter(Participant.session_id == session_id)
    if q:
        like = f"%{q}%"
        query = query.filter(
            (Participant.full_name.ilike(like))
            | (Participant.email.ilike(like))
            | (Participant.participant_code.ilike(like))
            | (Participant.organization.ilike(like))
        )

    rows = query.order_by(Participant.registered_at.desc()).all()
    if status_filter in ("active", "checked_in", "revoked", "expired"):
        rows = [p for p in rows if p.effective_status == status_filter]

    events = Event.query.order_by(Event.title.asc()).all()
    sessions = Session.query.order_by(Session.start_time.asc()).all()
    qr_previews = {p.id: generate_qr_data_uri(p.participant_code) for p in rows[:60]}

    return render_template(
        "participants/index.html",
        participants=rows,
        events=events,
        sessions=sessions,
        qr_previews=qr_previews,
        q=q,
        selected_event_id=event_id,
        selected_session_id=session_id,
        status_filter=status_filter,
    )


@participants_bp.route("/participants/<int:participant_id>/status", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def update_participant_status(participant_id: int):
    participant = db.get_or_404(Participant, participant_id)
    action = request.form.get("action", "").strip()

    if action == "revoke":
        participant.ticket_status = "revoked"
        record_audit(
            action="PARTICIPANT_REVOKED",
            target_type="participant",
            target_id=participant.participant_code,
            outcome="warning",
            reason=f"Revoked ticket for {participant.full_name}.",
        )
        flash(f"Ticket {participant.participant_code} revoked.", "warning")
    elif action == "activate":
        participant.ticket_status = "active"
        if participant.code_expires_at and participant.code_expires_at < utcnow_naive():
            participant.code_expires_at = utcnow_naive() + timedelta(hours=24)
        record_audit(
            action="PARTICIPANT_REACTIVATED",
            target_type="participant",
            target_id=participant.participant_code,
            outcome="success",
            reason=f"Reactivated ticket for {participant.full_name}.",
        )
        flash(f"Ticket {participant.participant_code} reactivated.", "success")
    elif action == "expire":
        participant.ticket_status = "expired"
        participant.code_expires_at = utcnow_naive() - timedelta(minutes=1)
        record_audit(
            action="PARTICIPANT_EXPIRED",
            target_type="participant",
            target_id=participant.participant_code,
            outcome="warning",
            reason=f"Marked ticket {participant.participant_code} expired.",
        )
        flash(f"Ticket {participant.participant_code} marked expired.", "info")
    elif action == "regenerate":
        if participant.is_checked_in:
            flash("Cannot regenerate code after participant has already checked in.", "warning")
            return redirect(url_for("participants.list_participants"))
        old_code = participant.participant_code
        participant.participant_code = generate_participant_code()
        participant.ticket_status = "active"
        participant.code_expires_at = utcnow_naive() + timedelta(
            hours=int(get_setting("default_code_expiry_hours", "48"))
        )
        record_audit(
            action="PARTICIPANT_CODE_REGENERATED",
            target_type="participant",
            target_id=participant.participant_code,
            outcome="success",
            reason=f"Rotated code from {old_code} to {participant.participant_code}.",
        )
        flash(f"Generated new pass code: {participant.participant_code}", "success")
    else:
        flash("Unknown action.", "danger")
        return redirect(url_for("participants.list_participants"))

    db.session.commit()
    return redirect(url_for("participants.list_participants"))


@participants_bp.route("/participants/<int:participant_id>/delete", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def delete_participant(participant_id: int):
    participant = db.get_or_404(Participant, participant_id)
    code = participant.participant_code
    name = participant.full_name
    db.session.delete(participant)
    record_audit(
        action="PARTICIPANT_DELETED",
        target_type="participant",
        target_id=code,
        outcome="warning",
        reason=f"Deleted participant record for {name}.",
    )
    db.session.commit()
    flash(f"Removed participant {name} ({code}).", "info")
    return redirect(url_for("participants.list_participants"))


@participants_bp.route("/participants/<int:participant_id>/qr.png")
@login_required
def participant_qr_png(participant_id: int):
    participant = db.get_or_404(Participant, participant_id)
    if not _can_access_participant(participant):
        record_audit(
            action="UNAUTHORIZED_ACCESS",
            target_type="participant_qr",
            target_id=participant.participant_code,
            outcome="rejected",
            reason="Unauthorized attempt to access another participant's QR code.",
            commit=True,
        )
        abort(403)

    png_bytes = generate_qr_png_bytes(participant.participant_code)
    return Response(
        png_bytes,
        mimetype="image/png",
        headers={
            "Content-Disposition": f'inline; filename="{participant.participant_code}_qr.png"',
            "Cache-Control": "no-store",
        },
    )


@participants_bp.route("/participants/<int:participant_id>/certificate.pdf")
@login_required
def participant_certificate_pdf(participant_id: int):
    participant = db.get_or_404(Participant, participant_id)
    if not _can_access_participant(participant):
        record_audit(
            action="UNAUTHORIZED_ACCESS",
            target_type="certificate",
            target_id=participant.participant_code,
            outcome="rejected",
            reason="Unauthorized attempt to download another participant's certificate.",
            commit=True,
        )
        abort(403)

    if not participant.is_checked_in:
        flash("Digital Participation Certificate is unlocked only after verified check-in.", "warning")
        return redirect(url_for("main.dashboard") if current_user.is_participant else url_for("participants.list_participants"))

    pdf_bytes = generate_certificate_pdf(participant)
    record_audit(
        action="CERTIFICATE_DOWNLOADED",
        target_type="participant",
        target_id=participant.participant_code,
        outcome="success",
        reason=f"Generated participation certificate PDF for {participant.full_name}.",
        commit=True,
    )
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{participant.participant_code}_certificate.pdf"',
            "Cache-Control": "no-store",
        },
    )
