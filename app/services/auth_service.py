"""Authentication, RBAC decorators, and synthetic demo workspace seeding."""

from datetime import timedelta
from functools import wraps

from flask import abort, jsonify, request
from flask_login import current_user

from app.extensions import db
from app.models import (
    CheckIn,
    Event,
    Participant,
    ROLE_ORGANIZER,
    ROLE_PARTICIPANT,
    ROLE_VOLUNTEER,
    Session,
    User,
    VALID_ROLES,
    generate_participant_code,
    generate_sequential_code,
    utcnow_naive,
)
from app.services.audit_service import push_notification, record_audit


def role_required(*allowed_roles: str):
    """Enforce server-side role authorization and audit rejected access attempts."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return abort(401)
            if current_user.role not in allowed_roles:
                record_audit(
                    action="UNAUTHORIZED_ACCESS",
                    target_type="route",
                    target_id=request.path,
                    outcome="rejected",
                    reason=f"Role '{current_user.role}' attempted to access endpoint requiring {allowed_roles}.",
                    commit=True,
                )
                if request.is_json or request.path.startswith("/api/"):
                    return jsonify({"ok": False, "error": "Forbidden: insufficient role permissions."}), 403
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def create_user(
    username: str,
    email: str,
    full_name: str,
    password: str,
    role: str = ROLE_PARTICIPANT,
    organization: str = "",
) -> User:
    """Validate and create a new User account."""
    clean_username = (username or "").strip().lower()
    clean_email = (email or "").strip().lower()
    clean_name = (full_name or "").strip()

    if not clean_username or len(clean_username) < 3:
        raise ValueError("Username must be at least 3 characters long.")
    if not clean_email or "@" not in clean_email:
        raise ValueError("A valid email address is required.")
    if not clean_name:
        raise ValueError("Full name is required.")
    if role not in VALID_ROLES:
        raise ValueError("Invalid user role specified.")
    if User.query.filter_by(username=clean_username).first():
        raise ValueError("Username is already taken.")
    if User.query.filter_by(email=clean_email).first():
        raise ValueError("Email address is already registered.")

    user = User(
        user_uid=generate_sequential_code("USR", User, "user_uid", width=4),
        username=clean_username,
        email=clean_email,
        full_name=clean_name,
        role=role,
        organization=(organization or "").strip(),
    )
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    return user


def seed_synthetic_workspace(organizer: User, demo_password: str) -> dict:
    """Populate synthetic sample events, sessions, users, and check-ins on request.

    Uses the caller-provided password (never a hardcoded password in source code).
    """
    now = utcnow_naive()

    volunteer = User.query.filter_by(username="checker.maya").first()
    if not volunteer:
        volunteer = create_user(
            username="checker.maya",
            email="maya.checker@eventsync.local",
            full_name="Maya Lin (Volunteer Checker)",
            password=demo_password,
            role=ROLE_VOLUNTEER,
            organization="EventSync Ops Crew",
        )

    participant_user = User.query.filter_by(username="alex.rivera").first()
    if not participant_user:
        participant_user = create_user(
            username="alex.rivera",
            email="alex.rivera@example.org",
            full_name="Alex Rivera",
            password=demo_password,
            role=ROLE_PARTICIPANT,
            organization="Northstar Labs",
        )

    evt1 = Event(
        event_code=generate_sequential_code("EVT", Event, "event_code", width=3),
        title="Applied AI & Machine Learning Summit",
        description="Hands-on engineering workshops covering applied LLM pipelines, neural architectures, and inference scaling.",
        venue="Graphite Innovation Hub – Hall A",
        category="AI & Machine Learning",
        start_date=now - timedelta(hours=2),
        end_date=now + timedelta(days=1),
        capacity=120,
        status="active",
        organizer_id=organizer.id,
    )
    db.session.add(evt1)
    db.session.flush()

    evt2 = Event(
        event_code=generate_sequential_code("EVT", Event, "event_code", width=3),
        title="Full-Stack Web Development Workshop",
        description="Practical lab sessions on modern frontend architecture, real-time APIs, and production security.",
        venue="Silverline Tech Center – Studio 3",
        category="Web Development",
        start_date=now + timedelta(days=1),
        end_date=now + timedelta(days=2),
        capacity=60,
        status="active",
        organizer_id=organizer.id,
    )
    db.session.add(evt2)
    db.session.flush()

    evt3 = Event(
        event_code=generate_sequential_code("EVT", Event, "event_code", width=3),
        title="Data Science & Analytics Lab",
        description="Interactive workshop on statistical modeling, real-time telemetry analytics, and visualization pipelines.",
        venue="Obsidian Research Wing – Lab 2",
        category="Data Science",
        start_date=now + timedelta(hours=6),
        end_date=now + timedelta(days=2),
        capacity=45,
        status="active",
        organizer_id=organizer.id,
    )
    db.session.add(evt3)
    db.session.flush()

    ses1 = Session(
        session_code=generate_sequential_code("SES", Session, "session_code", width=3),
        event_id=evt1.id,
        title="Realtime Telemetry & SSE Pipelines",
        description="Building low-latency observability dashboards with Python and WebSockets/SSE.",
        speaker="Dr. Priya Nair",
        room="Room 101",
        start_time=now - timedelta(hours=1),
        end_time=now + timedelta(hours=2),
        capacity=25,
        status="live",
        allow_checkin=True,
    )
    db.session.add(ses1)
    db.session.flush()

    ses2 = Session(
        session_code=generate_sequential_code("SES", Session, "session_code", width=3),
        event_id=evt1.id,
        title="SQLite Concurrency & Transactional Safety",
        description="Deep dive into WAL mode, immediate locks, and zero-duplicate check-in patterns.",
        speaker="Marcus Vance",
        room="Room 204",
        start_time=now + timedelta(minutes=30),
        end_time=now + timedelta(hours=3),
        capacity=20,
        status="live",
        allow_checkin=True,
    )
    db.session.add(ses2)
    db.session.flush()

    ses3 = Session(
        session_code=generate_sequential_code("SES", Session, "session_code", width=3),
        event_id=evt1.id,
        title="Micro-Capacity VIP Design Review",
        description="Small-group architecture clinic with limited seats.",
        speaker="Elena Rostova",
        room="Boardroom B",
        start_time=now + timedelta(hours=4),
        end_time=now + timedelta(hours=6),
        capacity=3,
        status="scheduled",
        allow_checkin=True,
    )
    db.session.add(ses3)
    db.session.flush()

    ses4 = Session(
        session_code=generate_sequential_code("SES", Session, "session_code", width=3),
        event_id=evt2.id,
        title="Modern APIs & Runtime Hardening",
        description="Hands-on web engineering and security checklist for production workloads.",
        speaker="Devon Brooks",
        room="Lab 3A",
        start_time=now + timedelta(days=1, hours=2),
        end_time=now + timedelta(days=1, hours=5),
        capacity=30,
        status="scheduled",
        allow_checkin=True,
    )
    db.session.add(ses4)
    db.session.flush()

    ses5 = Session(
        session_code=generate_sequential_code("SES", Session, "session_code", width=3),
        event_id=evt3.id,
        title="Predictive Telemetry & Data Modeling",
        description="Exploratory analytics and live cohort monitoring with Python.",
        speaker="Dr. Ananya Rao",
        room="Data Studio 2",
        start_time=now + timedelta(hours=6),
        end_time=now + timedelta(hours=9),
        capacity=35,
        status="live",
        allow_checkin=True,
    )
    db.session.add(ses5)
    db.session.flush()

    sample_people = [
        ("Alex Rivera", "alex.rivera@example.org", "Northstar Labs", ses1, "active", now + timedelta(days=2), participant_user.id, True),
        ("Jordan Patel", "jordan.patel@example.org", "Vertex Studio", ses1, "active", now + timedelta(days=2), None, True),
        ("Sana Takahashi", "sana.takahashi@example.org", "Kuroda Cloud", ses1, "active", now + timedelta(days=2), None, True),
        ("Liam O'Connor", "liam.oconnor@example.org", "Emerald Systems", ses1, "active", now + timedelta(days=2), None, False),
        ("Nadia Al-Mansoor", "nadia.almansoor@example.org", "Horizon Data", ses1, "revoked", now + timedelta(days=2), None, False),
        ("Ethan Chen", "ethan.chen@example.org", "Civic Grid", ses2, "active", now + timedelta(days=2), None, True),
        ("Chloe Dubois", "chloe.dubois@example.org", "Atelier Code", ses2, "active", now - timedelta(hours=2), None, False),
        ("Mateo Silva", "mateo.silva@example.org", "Andes Tech", ses2, "active", now + timedelta(days=2), None, False),
        ("Hannah Kim", "hannah.kim@example.org", "Seoul Robotics", ses3, "active", now + timedelta(days=2), None, False),
        ("Noah Brooks", "noah.brooks@example.org", "Beacon AI", ses4, "active", now + timedelta(days=3), None, False),
        ("Aria Menon", "aria.menon@example.org", "Vector Analytics", ses5, "active", now + timedelta(days=3), None, True),
        ("Lucas Meyer", "lucas.meyer@example.org", "MetricWorks", ses5, "active", now + timedelta(days=3), None, False),
    ]

    created_participants = []
    for idx, (name, email, org, sess, status, exp, uid, auto_checkin) in enumerate(sample_people):
        p = Participant(
            participant_code=generate_participant_code(),
            user_id=uid,
            event_id=sess.event_id,
            session_id=sess.id,
            full_name=name,
            email=email,
            phone=f"+1-555-01{10 + idx:02d}",
            organization=org,
            ticket_status=status,
            code_expires_at=exp,
            registered_by_id=organizer.id,
        )
        db.session.add(p)
        db.session.flush()
        created_participants.append((p, auto_checkin, idx))

    for p, auto_checkin, idx in created_participants:
        if auto_checkin:
            chk = CheckIn(
                check_in_ref=generate_sequential_code("CHK", CheckIn, "check_in_ref", width=5),
                participant_id=p.id,
                session_id=p.session_id,
                event_id=p.event_id,
                checked_in_by_id=volunteer.id,
                method="qr" if idx % 2 == 0 else "code",
                checked_in_at=now - timedelta(minutes=45 - idx * 7),
            )
            db.session.add(chk)
            db.session.flush()

    record_audit(
        action="WORKSPACE_SEEDED",
        target_type="system",
        target_id="demo-workspace",
        outcome="success",
        reason="Initialized synthetic workshop events, sessions, participants, and sample check-ins.",
        actor=organizer,
    )
    push_notification(
        title="Workspace Ready",
        message="Synthetic demo events and live workshop sessions have been initialized.",
        category="success",
        role_target="all",
        link="/dashboard",
    )
    db.session.commit()

    return {
        "organizer": organizer.username,
        "volunteer": volunteer.username,
        "participant": participant_user.username,
        "events": 3,
        "sessions": 5,
        "participants": len(created_participants),
    }
