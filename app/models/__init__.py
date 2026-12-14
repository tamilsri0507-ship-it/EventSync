"""SQLAlchemy database models for EventSync – Live Workshop Check-In."""

from datetime import datetime, timezone
import secrets

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, UniqueConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db, login_manager


def utcnow_naive() -> datetime:
    """Return current UTC datetime without tzinfo for consistent SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


ROLE_ORGANIZER = "organizer"
ROLE_VOLUNTEER = "volunteer"
ROLE_PARTICIPANT = "participant"
VALID_ROLES = (ROLE_ORGANIZER, ROLE_VOLUNTEER, ROLE_PARTICIPANT)

EVENT_STATUSES = ("draft", "active", "completed", "archived")
SESSION_STATUSES = ("scheduled", "live", "closed", "cancelled")
TICKET_STATUSES = ("active", "revoked", "expired")


class User(UserMixin, db.Model):
    """Application user supporting Organizer, Volunteer Checker, and Participant roles."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('organizer', 'volunteer', 'participant')", name="ck_user_role"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_uid = db.Column(db.String(24), unique=True, nullable=False, index=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(24), nullable=False, default=ROLE_PARTICIPANT)
    organization = db.Column(db.String(120), default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive)
    last_login_at = db.Column(db.DateTime, nullable=True)

    organized_events = db.relationship(
        "Event",
        back_populates="organizer",
        foreign_keys="Event.organizer_id",
        lazy="dynamic",
    )
    participant_records = db.relationship(
        "Participant",
        back_populates="user",
        foreign_keys="Participant.user_id",
        lazy="dynamic",
    )
    check_ins_performed = db.relationship(
        "CheckIn",
        back_populates="checked_in_by",
        foreign_keys="CheckIn.checked_in_by_id",
        lazy="dynamic",
    )

    def set_password(self, raw_password: str) -> None:
        if not raw_password or len(raw_password) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_organizer(self) -> bool:
        return self.role == ROLE_ORGANIZER

    @property
    def is_volunteer(self) -> bool:
        return self.role == ROLE_VOLUNTEER

    @property
    def is_participant(self) -> bool:
        return self.role == ROLE_PARTICIPANT

    @property
    def role_label(self) -> str:
        return {
            ROLE_ORGANIZER: "Organizer",
            ROLE_VOLUNTEER: "Volunteer Checker",
            ROLE_PARTICIPANT: "Participant",
        }.get(self.role, self.role.title())

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_uid": self.user_uid,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "role_label": self.role_label,
            "organization": self.organization or "",
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
        }


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    user = db.session.get(User, uid)
    if user and user.is_active:
        return user
    return None


class Event(db.Model):
    """Workshop or conference event containing one or more live sessions."""

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("capacity >= 1", name="ck_event_capacity_positive"),
        CheckConstraint("status IN ('draft', 'active', 'completed', 'archived')", name="ck_event_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    event_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, default="")
    venue = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(64), nullable=False, default="Workshop")
    start_date = db.Column(db.DateTime, nullable=False)
    end_date = db.Column(db.DateTime, nullable=False)
    capacity = db.Column(db.Integer, nullable=False, default=100)
    status = db.Column(db.String(24), nullable=False, default="active")
    organizer_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)

    organizer = db.relationship("User", back_populates="organized_events", foreign_keys=[organizer_id])
    sessions = db.relationship(
        "Session",
        back_populates="event",
        cascade="all, delete-orphan",
        order_by="Session.start_time.asc()",
    )
    participants = db.relationship(
        "Participant",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    check_ins = db.relationship(
        "CheckIn",
        back_populates="event",
        cascade="all, delete-orphan",
    )

    @property
    def total_registered(self) -> int:
        return len([p for p in self.participants if p.ticket_status != "revoked"])

    @property
    def total_checked_in(self) -> int:
        return len(self.check_ins)

    @property
    def total_session_capacity(self) -> int:
        if self.sessions:
            return sum(s.capacity for s in self.sessions if s.status != "cancelled")
        return self.capacity

    @property
    def available_seats(self) -> int:
        cap = self.total_session_capacity or self.capacity
        return max(0, cap - self.total_checked_in)

    @property
    def attendance_rate(self) -> float:
        reg = self.total_registered
        if reg <= 0:
            return 0.0
        return round((self.total_checked_in / reg) * 100.0, 1)


class Session(db.Model):
    """Individual workshop session within an Event with strict seat capacity."""

    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("capacity >= 1", name="ck_session_capacity_positive"),
        CheckConstraint("status IN ('scheduled', 'live', 'closed', 'cancelled')", name="ck_session_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    session_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, default="")
    speaker = db.Column(db.String(120), default="")
    room = db.Column(db.String(80), default="Main Hall")
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime, nullable=False)
    capacity = db.Column(db.Integer, nullable=False, default=40)
    status = db.Column(db.String(24), nullable=False, default="live")
    allow_checkin = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)

    event = db.relationship("Event", back_populates="sessions")
    participants = db.relationship(
        "Participant",
        back_populates="session",
        cascade="all, delete-orphan",
    )
    check_ins = db.relationship(
        "CheckIn",
        back_populates="session",
        cascade="all, delete-orphan",
    )

    @property
    def registered_count(self) -> int:
        return len([p for p in self.participants if p.ticket_status != "revoked"])

    @property
    def checked_in_count(self) -> int:
        return len(self.check_ins)

    @property
    def available_seats(self) -> int:
        return max(0, self.capacity - self.checked_in_count)

    @property
    def is_full(self) -> bool:
        return self.checked_in_count >= self.capacity

    @property
    def attendance_percentage(self) -> float:
        if self.registered_count <= 0:
            return 0.0
        return round((self.checked_in_count / self.registered_count) * 100.0, 1)

    @property
    def capacity_percentage(self) -> float:
        if self.capacity <= 0:
            return 0.0
        return min(100.0, round((self.checked_in_count / self.capacity) * 100.0, 1))


class Participant(db.Model):
    """Registered workshop participant with unique pass code and QR payload."""

    __tablename__ = "participants"
    __table_args__ = (
        CheckConstraint("ticket_status IN ('active', 'revoked', 'expired')", name="ck_participant_status"),
        UniqueConstraint("event_id", "session_id", "email", name="uq_participant_session_email"),
    )

    id = db.Column(db.Integer, primary_key=True)
    participant_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), nullable=False, index=True)
    phone = db.Column(db.String(32), default="")
    organization = db.Column(db.String(120), default="")
    ticket_status = db.Column(db.String(24), nullable=False, default="active")
    code_expires_at = db.Column(db.DateTime, nullable=True)
    registered_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive)
    registered_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    user = db.relationship("User", back_populates="participant_records", foreign_keys=[user_id])
    registered_by = db.relationship("User", foreign_keys=[registered_by_id])
    event = db.relationship("Event", back_populates="participants")
    session = db.relationship("Session", back_populates="participants")
    check_in = db.relationship(
        "CheckIn",
        back_populates="participant",
        uselist=False,
        cascade="all, delete-orphan",
    )

    @property
    def is_checked_in(self) -> bool:
        return self.check_in is not None

    @property
    def is_expired(self) -> bool:
        if self.ticket_status == "expired":
            return True
        if self.code_expires_at is not None and self.code_expires_at < utcnow_naive():
            return True
        return False

    @property
    def effective_status(self) -> str:
        if self.ticket_status == "revoked":
            return "revoked"
        if self.is_checked_in:
            return "checked_in"
        if self.is_expired:
            return "expired"
        return "active"


class CheckIn(db.Model):
    """Atomic check-in record constrained to prevent duplicate attendance."""

    __tablename__ = "check_ins"
    __table_args__ = (
        UniqueConstraint("participant_id", "session_id", name="uq_checkin_participant_session"),
        UniqueConstraint("participant_id", name="uq_checkin_participant_once"),
        CheckConstraint("method IN ('code', 'qr', 'manual')", name="ck_checkin_method"),
    )

    id = db.Column(db.Integer, primary_key=True)
    check_in_ref = db.Column(db.String(32), unique=True, nullable=False, index=True)
    participant_id = db.Column(db.Integer, db.ForeignKey("participants.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    checked_in_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    method = db.Column(db.String(16), nullable=False, default="code")
    notes = db.Column(db.String(255), default="")
    checked_in_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive, index=True)

    participant = db.relationship("Participant", back_populates="check_in")
    session = db.relationship("Session", back_populates="check_ins")
    event = db.relationship("Event", back_populates="check_ins")
    checked_in_by = db.relationship("User", back_populates="check_ins_performed", foreign_keys=[checked_in_by_id])


class AuditEntry(db.Model):
    """Immutable audit trail for security, check-ins, rejections, and admin mutations."""

    __tablename__ = "audit_entries"

    id = db.Column(db.Integer, primary_key=True)
    audit_ref = db.Column(db.String(32), unique=True, nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_username = db.Column(db.String(64), nullable=False, default="system")
    actor_role = db.Column(db.String(24), nullable=False, default="system")
    action = db.Column(db.String(64), nullable=False, index=True)
    target_type = db.Column(db.String(32), nullable=False, default="system")
    target_id = db.Column(db.String(64), nullable=False, default="")
    outcome = db.Column(db.String(24), nullable=False, default="success", index=True)
    reason = db.Column(db.Text, default="")
    ip_address = db.Column(db.String(64), default="")
    details_json = db.Column(db.Text, default="{}")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive, index=True)

    actor = db.relationship("User", foreign_keys=[actor_id])


class Notification(db.Model):
    """In-app notification center entries."""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    role_target = db.Column(db.String(24), nullable=True, index=True)
    title = db.Column(db.String(120), nullable=False)
    message = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(24), nullable=False, default="info")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    link = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive, index=True)


class AppSetting(db.Model):
    """Key-value persisted runtime configuration controlled on the Settings page."""

    __tablename__ = "app_settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)


def generate_sequential_code(prefix: str, model_cls, column_name: str, width: int = 4) -> str:
    """Generate a predictable, unique human-readable identifier like EVT-2026-0001."""
    year = utcnow_naive().year
    last_id = db.session.query(db.func.max(model_cls.id)).scalar() or 0
    pending_codes = {
        getattr(obj, column_name)
        for obj in db.session.new
        if isinstance(obj, model_cls) and getattr(obj, column_name, None)
    }
    seq = last_id + 1
    while True:
        candidate = f"{prefix}-{year}-{seq:0{width}d}"
        if candidate not in pending_codes:
            exists = db.session.query(model_cls.id).filter(getattr(model_cls, column_name) == candidate).first()
            if not exists:
                return candidate
        seq += 1


def generate_participant_code() -> str:
    """Generate a predictable yet unguessable participant pass code (ES-YYMM-XXXX)."""
    now = utcnow_naive()
    stamp = now.strftime("%y%m")
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    pending_codes = {
        obj.participant_code
        for obj in db.session.new
        if isinstance(obj, Participant) and obj.participant_code
    }
    for _ in range(25):
        token = "".join(secrets.choice(alphabet) for _ in range(6))
        code = f"ES-{stamp}-{token}"
        if code not in pending_codes and not Participant.query.filter_by(participant_code=code).first():
            return code
    return f"ES-{stamp}-{secrets.token_hex(4).upper()}"
