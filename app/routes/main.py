"""Core dashboard, settings, user administration, and notification routes."""

from datetime import timedelta

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from app.extensions import db
from app.models import (
    CheckIn,
    Event,
    Notification,
    Participant,
    ROLE_ORGANIZER,
    ROLE_PARTICIPANT,
    ROLE_VOLUNTEER,
    Session,
    User,
    VALID_ROLES,
    utcnow_naive,
)
from app.services.audit_service import get_all_settings, get_setting, push_notification, record_audit, set_setting
from app.services.auth_service import create_user, role_required

main_bp = Blueprint("main", __name__)


def resolve_event_image(event: Event | None) -> str:
    """Map an Event category/title to a dedicated local workshop photograph."""
    if event is None:
        return "images/hero-workshop.jpg"
    haystack = f"{event.category or ''} {event.title or ''}".lower()
    if any(k in haystack for k in ("ai", "machine learning", "ml", "neural", "llm")):
        return "images/track-ai-ml.jpg"
    if any(k in haystack for k in ("web", "frontend", "full-stack", "fullstack", "javascript", "api", "devsecops")):
        return "images/track-web-dev.jpg"
    if any(k in haystack for k in ("data", "analytics", "science", "telemetry", "statistics")):
        return "images/track-data-science.jpg"
    return "images/hero-workshop.jpg"


def _build_track_cards(active_events: list[Event]) -> list[dict]:
    """Build the 3 featured workshop track cards backed strictly by database events."""
    track_specs = [
        {
            "track_title": "AI and Machine Learning Workshops",
            "image": "images/track-ai-ml.jpg",
            "keywords": ("ai", "machine learning", "ml", "neural", "llm"),
            "default_category": "AI & Machine Learning",
        },
        {
            "track_title": "Web Development Workshops",
            "image": "images/track-web-dev.jpg",
            "keywords": ("web", "frontend", "full-stack", "fullstack", "api", "devsecops"),
            "default_category": "Web Development",
        },
        {
            "track_title": "Data Science Workshops",
            "image": "images/track-data-science.jpg",
            "keywords": ("data", "science", "analytics", "telemetry", "statistics"),
            "default_category": "Data Science",
        },
    ]

    used_ids: set[int] = set()
    cards: list[dict] = []
    for spec in track_specs:
        matched = None
        for evt in active_events:
            if evt.id in used_ids:
                continue
            hay = f"{evt.category or ''} {evt.title or ''}".lower()
            if any(kw in hay for kw in spec["keywords"]):
                matched = evt
                used_ids.add(evt.id)
                break
        cards.append(
            {
                "track_title": spec["track_title"],
                "image": spec["image"],
                "default_category": spec["default_category"],
                "event": matched,
            }
        )
    return cards


def build_dashboard_metrics() -> dict:
    """Compute real-time database metrics for dashboard & live endpoints."""
    active_participants = Participant.query.filter(Participant.ticket_status != "revoked").count()
    total_checked_in = CheckIn.query.count()

    sessions = Session.query.join(Event).filter(Event.status == "active", Session.status != "cancelled").all()
    total_capacity = sum(s.capacity for s in sessions)
    occupied_in_active = sum(s.checked_in_count for s in sessions)
    available_seats = max(0, total_capacity - occupied_in_active)

    attendance_pct = round((total_checked_in / active_participants) * 100.0, 1) if active_participants > 0 else 0.0
    capacity_pct = round((occupied_in_active / total_capacity) * 100.0, 1) if total_capacity > 0 else 0.0

    now = utcnow_naive()
    # Build 6-bucket hourly/30-min check-in trend for Chart.js
    trend_labels = []
    trend_counts = []
    start_window = now - timedelta(hours=5)
    for idx in range(6):
        bucket_start = start_window + timedelta(hours=idx)
        bucket_end = bucket_start + timedelta(hours=1)
        count = (
            CheckIn.query.filter(
                CheckIn.checked_in_at >= bucket_start,
                CheckIn.checked_in_at < bucket_end,
            ).count()
        )
        trend_labels.append(bucket_end.strftime("%H:00"))
        trend_counts.append(count)

    upcoming_sessions = (
        Session.query.join(Event)
        .filter(Event.status == "active", Session.status.in_(["live", "scheduled"]))
        .order_by(Session.status.desc(), Session.start_time.asc())
        .limit(6)
        .all()
    )

    recent_checkins = (
        CheckIn.query.order_by(CheckIn.checked_in_at.desc())
        .limit(8)
        .all()
    )

    return {
        "total_participants": active_participants,
        "total_checked_in": total_checked_in,
        "available_seats": available_seats,
        "total_capacity": total_capacity,
        "attendance_percentage": attendance_pct,
        "capacity_percentage": capacity_pct,
        "trend_labels": trend_labels,
        "trend_counts": trend_counts,
        "upcoming_sessions": upcoming_sessions,
        "recent_checkins": recent_checkins,
        "server_timestamp": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
    }


@main_bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("auth.login"))


@main_bp.route("/dashboard")
@login_required
def dashboard():
    metrics = build_dashboard_metrics()
    settings = get_all_settings()

    my_passes = []
    if current_user.is_participant:
        my_passes = (
            Participant.query.filter(
                (Participant.user_id == current_user.id) | (Participant.email == current_user.email)
            )
            .order_by(Participant.registered_at.desc())
            .all()
        )

    active_events = (
        Event.query.filter(Event.status == "active")
        .order_by(Event.start_date.asc())
        .all()
    )
    featured_event = active_events[0] if active_events else Event.query.order_by(Event.start_date.desc()).first()
    featured_session = None
    if featured_event and featured_event.sessions:
        live_ses = [s for s in featured_event.sessions if s.status == "live"]
        featured_session = live_ses[0] if live_ses else featured_event.sessions[0]

    track_cards = _build_track_cards(active_events)

    all_participants = Participant.query.all()
    revoked_count = sum(1 for p in all_participants if p.ticket_status == "revoked")
    expired_count = sum(1 for p in all_participants if p.is_expired and not p.is_checked_in and p.ticket_status != "revoked")
    pending_count = sum(1 for p in all_participants if p.effective_status == "active")

    qr_count = CheckIn.query.filter_by(method="qr").count()
    code_count = CheckIn.query.filter_by(method="code").count()
    manual_count = CheckIn.query.filter_by(method="manual").count()

    top_orgs = (
        db.session.query(Participant.organization, func.count(Participant.id))
        .filter(Participant.organization != "", Participant.ticket_status != "revoked")
        .group_by(Participant.organization)
        .order_by(func.count(Participant.id).desc())
        .limit(4)
        .all()
    )

    participant_insights = {
        "pending_count": pending_count,
        "revoked_count": revoked_count,
        "expired_count": expired_count,
        "qr_count": qr_count,
        "code_count": code_count,
        "manual_count": manual_count,
        "top_orgs": [{"name": org, "count": cnt} for org, cnt in top_orgs],
    }

    if current_user.is_participant:
        certificate_preview = next((p for p in my_passes if p.is_checked_in), None)
    else:
        latest_chk = CheckIn.query.order_by(CheckIn.checked_in_at.desc()).first()
        certificate_preview = latest_chk.participant if latest_chk else None

    workshop_stats = {
        "total_events": Event.query.count(),
        "active_events": len(active_events),
        "total_sessions": Session.query.count(),
        "live_sessions": Session.query.filter_by(status="live").count(),
        "issuer_name": get_setting("certificate_issuer", "EventSync Workshop Operations"),
    }

    return render_template(
        "dashboard/index.html",
        metrics=metrics,
        settings=settings,
        my_passes=my_passes,
        featured_event=featured_event,
        featured_session=featured_session,
        track_cards=track_cards,
        participant_insights=participant_insights,
        certificate_preview=certificate_preview,
        workshop_stats=workshop_stats,
    )


@main_bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        section = request.form.get("section", "profile")

        if section == "profile":
            full_name = request.form.get("full_name", "").strip()
            organization = request.form.get("organization", "").strip()
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")

            if not full_name:
                flash("Full name cannot be empty.", "danger")
                return redirect(url_for("main.settings"))

            current_user.full_name = full_name
            current_user.organization = organization

            if new_pw:
                if not current_user.check_password(current_pw):
                    flash("Current password is incorrect.", "danger")
                    return redirect(url_for("main.settings"))
                try:
                    current_user.set_password(new_pw)
                except ValueError as exc:
                    flash(str(exc), "danger")
                    return redirect(url_for("main.settings"))

            record_audit(
                action="PROFILE_UPDATED",
                target_type="user",
                target_id=current_user.user_uid,
                outcome="success",
                reason="Updated account profile/password settings.",
            )
            db.session.commit()
            flash("Profile settings updated.", "success")
            return redirect(url_for("main.settings"))

        if section == "system":
            if not current_user.is_organizer:
                record_audit(
                    action="UNAUTHORIZED_ACCESS",
                    target_type="settings",
                    target_id="system",
                    outcome="rejected",
                    reason="Non-organizer attempted to modify system settings.",
                    commit=True,
                )
                flash("Only Organizers can update workspace system settings.", "danger")
                return redirect(url_for("main.settings")), 403

            poll_ms = request.form.get("live_poll_interval_ms", "3000").strip()
            stale_ms = request.form.get("stale_threshold_ms", "10000").strip()
            expiry_hrs = request.form.get("default_code_expiry_hours", "48").strip()
            issuer = request.form.get("certificate_issuer", "EventSync Workshop Operations").strip()
            auto_close = "true" if request.form.get("auto_close_full_sessions") == "on" else "false"
            allow_reg = "true" if request.form.get("allow_self_registration") == "on" else "false"

            try:
                poll_val = max(1000, min(60000, int(poll_ms)))
                stale_val = max(3000, min(120000, int(stale_ms)))
                expiry_val = max(1, min(720, int(expiry_hrs)))
            except ValueError:
                flash("Polling, stale threshold, and expiry hours must be valid integers.", "danger")
                return redirect(url_for("main.settings"))

            set_setting("live_poll_interval_ms", str(poll_val))
            set_setting("stale_threshold_ms", str(stale_val))
            set_setting("default_code_expiry_hours", str(expiry_val))
            set_setting("certificate_issuer", issuer or "EventSync Workshop Operations")
            set_setting("auto_close_full_sessions", auto_close)
            set_setting("allow_self_registration", allow_reg)

            record_audit(
                action="SYSTEM_SETTINGS_UPDATED",
                target_type="settings",
                target_id="workspace",
                outcome="success",
                reason="Updated live monitoring, expiry, and certificate issuer settings.",
            )
            db.session.commit()
            flash("Workspace settings saved.", "success")
            return redirect(url_for("main.settings"))

        if section == "create_user":
            if not current_user.is_organizer:
                record_audit(
                    action="UNAUTHORIZED_ACCESS",
                    target_type="user",
                    target_id="create",
                    outcome="rejected",
                    reason="Non-organizer attempted to create team account.",
                    commit=True,
                )
                return jsonify({"ok": False, "error": "Forbidden"}), 403

            username = request.form.get("username", "")
            email = request.form.get("email", "")
            full_name = request.form.get("full_name", "")
            role = request.form.get("role", ROLE_VOLUNTEER)
            organization = request.form.get("organization", "")
            password = request.form.get("password", "")

            if role not in VALID_ROLES:
                flash("Invalid role selected.", "danger")
                return redirect(url_for("main.settings"))

            try:
                new_user = create_user(
                    username=username,
                    email=email,
                    full_name=full_name,
                    password=password,
                    role=role,
                    organization=organization,
                )
                record_audit(
                    action="TEAM_USER_CREATED",
                    target_type="user",
                    target_id=new_user.user_uid,
                    outcome="success",
                    reason=f"Created {new_user.role_label} account '{new_user.username}'.",
                )
                push_notification(
                    title="New Team Member",
                    message=f"{new_user.full_name} added as {new_user.role_label}.",
                    category="info",
                    role_target="organizer",
                    link="/settings",
                )
                db.session.commit()
                flash(f"Created {new_user.role_label} account '{new_user.username}'.", "success")
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
            return redirect(url_for("main.settings"))

    team_users = User.query.order_by(User.created_at.desc()).all() if current_user.is_organizer else []
    return render_template(
        "settings/index.html",
        settings=get_all_settings(),
        team_users=team_users,
    )


@main_bp.route("/settings/users/<int:user_id>/toggle", methods=["POST"])
@login_required
@role_required(ROLE_ORGANIZER)
def toggle_user_active(user_id: int):
    target = db.get_or_404(User, user_id)
    if target.id == current_user.id:
        flash("You cannot deactivate your own active Organizer session.", "warning")
        return redirect(url_for("main.settings"))

    target.is_active = not target.is_active
    state = "activated" if target.is_active else "deactivated"
    record_audit(
        action="USER_STATUS_CHANGED",
        target_type="user",
        target_id=target.user_uid,
        outcome="success",
        reason=f"Account {target.username} {state}.",
    )
    db.session.commit()
    flash(f"User {target.username} {state}.", "success")
    return redirect(url_for("main.settings"))


@main_bp.route("/api/notifications", methods=["GET"])
@login_required
def list_notifications():
    notifs = (
        Notification.query.filter(
            (Notification.user_id == current_user.id)
            | (Notification.role_target == current_user.role)
            | (Notification.role_target == "all")
        )
        .order_by(Notification.created_at.desc())
        .limit(15)
        .all()
    )
    unread_count = sum(1 for n in notifs if not n.is_read)
    return jsonify(
        {
            "ok": True,
            "unread_count": unread_count,
            "notifications": [
                {
                    "id": n.id,
                    "title": n.title,
                    "message": n.message,
                    "category": n.category,
                    "is_read": n.is_read,
                    "link": n.link,
                    "created_at": n.created_at.strftime("%H:%M UTC"),
                }
                for n in notifs
            ],
        }
    )


@main_bp.route("/api/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    notifs = Notification.query.filter(
        (Notification.user_id == current_user.id)
        | (Notification.role_target == current_user.role)
        | (Notification.role_target == "all"),
        Notification.is_read.is_(False),
    ).all()
    for n in notifs:
        n.is_read = True
    db.session.commit()
    return jsonify({"ok": True, "marked": len(notifs)})
