"""Pytest fixtures for EventSync – Live Workshop Check-In."""

from datetime import timedelta
import pytest

from app import create_app
from app.extensions import db
from app.models import (
    Event,
    Participant,
    ROLE_ORGANIZER,
    ROLE_PARTICIPANT,
    ROLE_VOLUNTEER,
    Session,
    generate_participant_code,
    generate_sequential_code,
    utcnow_naive,
)
from app.services.auth_service import create_user


@pytest.fixture()
def app(tmp_path):
    """Create a fresh file-backed SQLite app per test for true multi-thread concurrency testing."""
    db_file = tmp_path / "test_eventsync.db"
    application = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "WTF_CSRF_ENABLED": False,
        },
    )
    with application.app_context():
        db.drop_all()
        db.create_all()
        yield application
        db.session.remove()
        db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def seeded_data(app):
    """Populate synthetic test organizer, volunteer, participants, events, and sessions."""
    with app.app_context():
        now = utcnow_naive()
        organizer = create_user(
            username="org_test",
            email="org@test.local",
            full_name="Test Organizer",
            password="TestPassword123!",
            role=ROLE_ORGANIZER,
        )
        volunteer = create_user(
            username="vol_test",
            email="vol@test.local",
            full_name="Test Volunteer",
            password="TestPassword123!",
            role=ROLE_VOLUNTEER,
        )
        part_user = create_user(
            username="part_test",
            email="part@test.local",
            full_name="Test Participant",
            password="TestPassword123!",
            role=ROLE_PARTICIPANT,
        )
        other_part_user = create_user(
            username="other_part",
            email="other@test.local",
            full_name="Other Participant",
            password="TestPassword123!",
            role=ROLE_PARTICIPANT,
        )
        db.session.flush()

        evt = Event(
            event_code=generate_sequential_code("EVT", Event, "event_code", width=3),
            title="Test Summit",
            venue="Hall A",
            category="Workshop",
            start_date=now - timedelta(hours=1),
            end_date=now + timedelta(days=1),
            capacity=50,
            status="active",
            organizer_id=organizer.id,
        )
        db.session.add(evt)
        db.session.flush()

        live_session = Session(
            session_code=generate_sequential_code("SES", Session, "session_code", width=3),
            event_id=evt.id,
            title="Live Lab 1",
            room="R101",
            start_time=now - timedelta(minutes=30),
            end_time=now + timedelta(hours=2),
            capacity=5,
            status="live",
            allow_checkin=True,
        )
        db.session.add(live_session)
        db.session.flush()

        full_session = Session(
            session_code=generate_sequential_code("SES", Session, "session_code", width=3),
            event_id=evt.id,
            title="Single Seat Lab",
            room="R102",
            start_time=now,
            end_time=now + timedelta(hours=2),
            capacity=1,
            status="live",
            allow_checkin=True,
        )
        db.session.add(full_session)
        db.session.flush()

        closed_session = Session(
            session_code=generate_sequential_code("SES", Session, "session_code", width=3),
            event_id=evt.id,
            title="Closed Lab",
            room="R103",
            start_time=now,
            end_time=now + timedelta(hours=2),
            capacity=10,
            status="closed",
            allow_checkin=False,
        )
        db.session.add(closed_session)
        db.session.flush()

        p_valid = Participant(
            participant_code=generate_participant_code(),
            user_id=part_user.id,
            event_id=evt.id,
            session_id=live_session.id,
            full_name="Test Participant",
            email="part@test.local",
            ticket_status="active",
            code_expires_at=now + timedelta(hours=24),
            registered_by_id=organizer.id,
        )
        db.session.add(p_valid)
        db.session.flush()

        p_expired = Participant(
            participant_code=generate_participant_code(),
            event_id=evt.id,
            session_id=live_session.id,
            full_name="Expired User",
            email="expired@test.local",
            ticket_status="active",
            code_expires_at=now - timedelta(hours=2),
            registered_by_id=organizer.id,
        )
        db.session.add(p_expired)
        db.session.flush()

        p_revoked = Participant(
            participant_code=generate_participant_code(),
            event_id=evt.id,
            session_id=live_session.id,
            full_name="Revoked User",
            email="revoked@test.local",
            ticket_status="revoked",
            code_expires_at=now + timedelta(hours=24),
            registered_by_id=organizer.id,
        )
        db.session.add(p_revoked)
        db.session.flush()

        p_closed = Participant(
            participant_code=generate_participant_code(),
            event_id=evt.id,
            session_id=closed_session.id,
            full_name="Closed Session User",
            email="closed@test.local",
            ticket_status="active",
            code_expires_at=now + timedelta(hours=24),
            registered_by_id=organizer.id,
        )
        db.session.add(p_closed)
        db.session.flush()

        p_cap1 = Participant(
            participant_code=generate_participant_code(),
            event_id=evt.id,
            session_id=full_session.id,
            full_name="Seat One",
            email="seat1@test.local",
            ticket_status="active",
            code_expires_at=now + timedelta(hours=24),
            registered_by_id=organizer.id,
        )
        db.session.add(p_cap1)
        db.session.flush()

        p_cap2 = Participant(
            participant_code=generate_participant_code(),
            event_id=evt.id,
            session_id=full_session.id,
            full_name="Seat Two",
            email="seat2@test.local",
            ticket_status="active",
            code_expires_at=now + timedelta(hours=24),
            registered_by_id=organizer.id,
        )
        db.session.add(p_cap2)
        db.session.commit()

        return {
            "organizer_id": organizer.id,
            "volunteer_id": volunteer.id,
            "part_user_id": part_user.id,
            "other_part_user_id": other_part_user.id,
            "event_id": evt.id,
            "live_session_id": live_session.id,
            "full_session_id": full_session.id,
            "closed_session_id": closed_session.id,
            "p_valid_id": p_valid.id,
            "p_valid_code": p_valid.participant_code,
            "p_expired_code": p_expired.participant_code,
            "p_revoked_code": p_revoked.participant_code,
            "p_closed_code": p_closed.participant_code,
            "p_cap1_code": p_cap1.participant_code,
            "p_cap2_code": p_cap2.participant_code,
        }


def login_as(client, username: str, password: str = "TestPassword123!"):
    return client.post(
        "/login",
        data={"action": "login", "identifier": username, "password": password},
        follow_redirects=False,
    )
