"""Event Management and Session Management routes."""

from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import (
    EVENT_STATUSES,
    Event,
    ROLE_ORGANIZER,
    ROLE_VOLUNTEER,
    SESSION_STATUSES,
    Session,
    generate_sequential_code,
)
from app.services.audit_service import push_notification, record_audit
from app.services.auth_service import role_required

events_bp = Blueprint("events", __name__)


def _parse_datetime(raw: str, field_name: str) -> datetime:
    val = (raw or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(val, fmt)
        except ValueError:
            continue
    raise ValueError(f"Invalid date/time format for {field_name}.")


@events_bp.route("/events")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def list_events():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    query = Event.query
    if q:
        like = f"%{q}%"
        query = query.filter(
            (Event.title.ilike(like))
            | (Event.event_code.ilike(like))
            | (Event.venue.ilike(like))
            | (Event.category.ilike(like))
        )
    if status_filter in EVENT_STATUSES:
        query = query.filter(Event.status == status_filter)

    events = query.order_by(Event.start_date.desc()).all()
    return render_template(
        "events/index.html",
        events=events,
        q=q,
        status_filter=status_filter,
        event_statuses=EVENT_STATUSES,
    )


@events_bp.route("/events/create", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def create_event():
    try:
        title = request.form.get("title", "").strip()
        venue = request.form.get("venue", "").strip()
        category = request.form.get("category", "Workshop").strip() or "Workshop"
        description = request.form.get("description", "").strip()
        status = request.form.get("status", "active").strip()
        capacity = int(request.form.get("capacity", "100"))
        start_date = _parse_datetime(request.form.get("start_date", ""), "Start Date")
        end_date = _parse_datetime(request.form.get("end_date", ""), "End Date")

        if not title or not venue:
            raise ValueError("Event title and venue are required.")
        if capacity < 1:
            raise ValueError("Event capacity must be at least 1.")
        if end_date < start_date:
            raise ValueError("End date must be on or after start date.")
        if status not in EVENT_STATUSES:
            raise ValueError("Invalid event status.")

        evt = Event(
            event_code=generate_sequential_code("EVT", Event, "event_code", width=3),
            title=title,
            description=description,
            venue=venue,
            category=category,
            start_date=start_date,
            end_date=end_date,
            capacity=capacity,
            status=status,
            organizer_id=current_user.id,
        )
        db.session.add(evt)
        db.session.flush()
        record_audit(
            action="EVENT_CREATED",
            target_type="event",
            target_id=evt.event_code,
            outcome="success",
            reason=f"Created event '{evt.title}'.",
        )
        push_notification(
            title="New Event Published",
            message=f"{evt.title} ({evt.event_code}) created at {evt.venue}.",
            category="info",
            role_target="all",
            link="/events",
        )
        db.session.commit()
        flash(f"Event '{evt.title}' ({evt.event_code}) created.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("events.list_events"))


@events_bp.route("/events/<int:event_id>/update", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def update_event(event_id: int):
    evt = db.get_or_404(Event, event_id)
    try:
        title = request.form.get("title", "").strip()
        venue = request.form.get("venue", "").strip()
        category = request.form.get("category", "Workshop").strip() or "Workshop"
        description = request.form.get("description", "").strip()
        status = request.form.get("status", evt.status).strip()
        capacity = int(request.form.get("capacity", evt.capacity))
        start_date = _parse_datetime(request.form.get("start_date", ""), "Start Date")
        end_date = _parse_datetime(request.form.get("end_date", ""), "End Date")

        if not title or not venue:
            raise ValueError("Event title and venue are required.")
        if capacity < 1:
            raise ValueError("Capacity must be at least 1.")
        if end_date < start_date:
            raise ValueError("End date must be on or after start date.")
        if status not in EVENT_STATUSES:
            raise ValueError("Invalid event status.")

        evt.title = title
        evt.venue = venue
        evt.category = category
        evt.description = description
        evt.status = status
        evt.capacity = capacity
        evt.start_date = start_date
        evt.end_date = end_date

        record_audit(
            action="EVENT_UPDATED",
            target_type="event",
            target_id=evt.event_code,
            outcome="success",
            reason=f"Updated event '{evt.title}' (status={evt.status}, capacity={evt.capacity}).",
        )
        db.session.commit()
        flash(f"Event '{evt.title}' updated.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("events.list_events"))


@events_bp.route("/events/<int:event_id>/delete", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def delete_event(event_id: int):
    evt = db.get_or_404(Event, event_id)
    code = evt.event_code
    title = evt.title
    db.session.delete(evt)
    record_audit(
        action="EVENT_DELETED",
        target_type="event",
        target_id=code,
        outcome="warning",
        reason=f"Deleted event '{title}'.",
    )
    db.session.commit()
    flash(f"Event '{title}' ({code}) removed.", "info")
    return redirect(url_for("events.list_events"))


@events_bp.route("/sessions")
@login_required
@role_required(ROLE_ORGANIZER, ROLE_VOLUNTEER)
def list_sessions():
    event_id = request.args.get("event_id", type=int)
    status_filter = request.args.get("status", "").strip()
    q = request.args.get("q", "").strip()

    query = Session.query.join(Event)
    if event_id:
        query = query.filter(Session.event_id == event_id)
    if status_filter in SESSION_STATUSES:
        query = query.filter(Session.status == status_filter)
    if q:
        like = f"%{q}%"
        query = query.filter(
            (Session.title.ilike(like))
            | (Session.session_code.ilike(like))
            | (Session.speaker.ilike(like))
            | (Session.room.ilike(like))
        )

    sessions = query.order_by(Session.start_time.asc()).all()
    events = Event.query.order_by(Event.start_date.desc()).all()
    return render_template(
        "events/sessions.html",
        sessions=sessions,
        events=events,
        selected_event_id=event_id,
        status_filter=status_filter,
        q=q,
        session_statuses=SESSION_STATUSES,
    )


@events_bp.route("/sessions/create", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def create_session():
    try:
        event_id = int(request.form.get("event_id", "0"))
        evt = db.get_or_404(Event, event_id)
        title = request.form.get("title", "").strip()
        speaker = request.form.get("speaker", "").strip()
        room = request.form.get("room", "Main Hall").strip() or "Main Hall"
        description = request.form.get("description", "").strip()
        capacity = int(request.form.get("capacity", "30"))
        status = request.form.get("status", "live").strip()
        allow_checkin = request.form.get("allow_checkin") == "on"
        start_time = _parse_datetime(request.form.get("start_time", ""), "Start Time")
        end_time = _parse_datetime(request.form.get("end_time", ""), "End Time")

        if not title:
            raise ValueError("Session title is required.")
        if capacity < 1:
            raise ValueError("Session capacity must be at least 1.")
        if end_time < start_time:
            raise ValueError("Session end time must be after start time.")
        if status not in SESSION_STATUSES:
            raise ValueError("Invalid session status.")

        sess = Session(
            session_code=generate_sequential_code("SES", Session, "session_code", width=3),
            event_id=evt.id,
            title=title,
            description=description,
            speaker=speaker,
            room=room,
            start_time=start_time,
            end_time=end_time,
            capacity=capacity,
            status=status,
            allow_checkin=allow_checkin,
        )
        db.session.add(sess)
        db.session.flush()
        record_audit(
            action="SESSION_CREATED",
            target_type="session",
            target_id=sess.session_code,
            outcome="success",
            reason=f"Created session '{sess.title}' under {evt.event_code} (cap={sess.capacity}).",
        )
        db.session.commit()
        flash(f"Session '{sess.title}' ({sess.session_code}) created.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("events.list_sessions"))


@events_bp.route("/sessions/<int:session_id>/update", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def update_session(session_id: int):
    sess = db.get_or_404(Session, session_id)
    try:
        title = request.form.get("title", "").strip()
        speaker = request.form.get("speaker", "").strip()
        room = request.form.get("room", "Main Hall").strip() or "Main Hall"
        description = request.form.get("description", "").strip()
        capacity = int(request.form.get("capacity", sess.capacity))
        status = request.form.get("status", sess.status).strip()
        allow_checkin = request.form.get("allow_checkin") == "on"
        start_time = _parse_datetime(request.form.get("start_time", ""), "Start Time")
        end_time = _parse_datetime(request.form.get("end_time", ""), "End Time")

        if not title:
            raise ValueError("Session title is required.")
        if capacity < sess.checked_in_count:
            raise ValueError(
                f"Capacity cannot be set below current checked-in count ({sess.checked_in_count})."
            )
        if end_time < start_time:
            raise ValueError("End time must be after start time.")
        if status not in SESSION_STATUSES:
            raise ValueError("Invalid session status.")

        sess.title = title
        sess.speaker = speaker
        sess.room = room
        sess.description = description
        sess.capacity = capacity
        sess.status = status
        sess.allow_checkin = allow_checkin
        sess.start_time = start_time
        sess.end_time = end_time

        record_audit(
            action="SESSION_UPDATED",
            target_type="session",
            target_id=sess.session_code,
            outcome="success",
            reason=f"Updated session '{sess.title}' (status={sess.status}, cap={sess.capacity}).",
        )
        db.session.commit()
        flash(f"Session '{sess.title}' updated.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("events.list_sessions"))


@events_bp.route("/sessions/<int:session_id>/toggle-checkin", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def toggle_session_checkin(session_id: int):
    sess = db.get_or_404(Session, session_id)
    sess.allow_checkin = not sess.allow_checkin
    state = "enabled" if sess.allow_checkin else "paused"
    record_audit(
        action="SESSION_CHECKIN_TOGGLED",
        target_type="session",
        target_id=sess.session_code,
        outcome="success",
        reason=f"Check-in {state} for session '{sess.title}'.",
    )
    db.session.commit()
    flash(f"Check-in {state} for '{sess.title}'.", "info")
    return redirect(url_for("events.list_sessions"))


@events_bp.route("/sessions/<int:session_id>/delete", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def delete_session(session_id: int):
    sess = db.get_or_404(Session, session_id)
    code = sess.session_code
    title = sess.title
    db.session.delete(sess)
    record_audit(
        action="SESSION_DELETED",
        target_type="session",
        target_id=code,
        outcome="warning",
        reason=f"Deleted session '{title}'.",
    )
    db.session.commit()
    flash(f"Session '{title}' ({code}) deleted.", "info")
    return redirect(url_for("events.list_sessions"))
