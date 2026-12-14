"""Tests for Event/Session CRUD, Participant lifecycle, CSRF protection, and SSE stream."""

from datetime import timedelta

from app import create_app
from app.extensions import db
from app.models import Event, Participant, Session, utcnow_naive
from tests.conftest import login_as


def test_event_session_and_participant_crud_lifecycle(client, app, seeded_data):
    login_as(client, "org_test")
    now = utcnow_naive()
    start_str = now.strftime("%Y-%m-%dT%H:%M")
    end_str = (now + timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M")

    # Create Event
    r_evt = client.post(
        "/events/create",
        data={
            "title": "CRUD Summit",
            "venue": "Auditorium X",
            "category": "Seminar",
            "start_date": start_str,
            "end_date": end_str,
            "capacity": "80",
            "status": "active",
            "description": "End-to-end CRUD event.",
        },
        follow_redirects=True,
    )
    assert r_evt.status_code == 200
    assert b"CRUD Summit" in r_evt.data

    with app.app_context():
        evt = Event.query.filter_by(title="CRUD Summit").first()
        assert evt is not None
        evt_id = evt.id

    # Create Session
    r_ses = client.post(
        "/sessions/create",
        data={
            "event_id": str(evt_id),
            "title": "CRUD Session 1",
            "speaker": "Ada Lovelace",
            "room": "Lab 1",
            "start_time": start_str,
            "end_time": end_str,
            "capacity": "20",
            "status": "live",
            "allow_checkin": "on",
        },
        follow_redirects=True,
    )
    assert r_ses.status_code == 200
    assert b"CRUD Session 1" in r_ses.data

    with app.app_context():
        ses = Session.query.filter_by(title="CRUD Session 1").first()
        assert ses is not None
        ses_id = ses.id

    # Register Participant
    r_reg = client.post(
        "/participants/register",
        data={
            "session_id": str(ses_id),
            "full_name": "Grace Hopper",
            "email": "grace@example.org",
            "organization": "Compiler Lab",
            "expiry_hours": "24",
        },
        follow_redirects=True,
    )
    assert r_reg.status_code == 200
    assert b"Grace Hopper" in r_reg.data

    with app.app_context():
        part = Participant.query.filter_by(email="grace@example.org").first()
        assert part is not None
        part_id = part.id
        orig_code = part.participant_code

    # Rotate Code, Revoke, Reactivate
    client.post(f"/participants/{part_id}/status", data={"action": "regenerate"})
    with app.app_context():
        part = db.session.get(Participant, part_id)
        assert part.participant_code != orig_code

    client.post(f"/participants/{part_id}/status", data={"action": "revoke"})
    with app.app_context():
        assert db.session.get(Participant, part_id).ticket_status == "revoked"

    client.post(f"/participants/{part_id}/status", data={"action": "activate"})
    with app.app_context():
        assert db.session.get(Participant, part_id).ticket_status == "active"

    # Toggle session gate & delete event (cascades cleanly)
    assert client.post(f"/sessions/{ses_id}/toggle-checkin").status_code == 302
    assert client.post(f"/events/{evt_id}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(Event, evt_id) is None
        assert db.session.get(Session, ses_id) is None
        assert db.session.get(Participant, part_id) is None


def test_csrf_enforced_when_enabled(tmp_path):
    db_file = tmp_path / "csrf_test.db"
    csrf_app = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "WTF_CSRF_ENABLED": True,
        },
    )
    c = csrf_app.test_client()
    resp = c.post("/login", data={"identifier": "nobody", "password": "pw"})
    assert resp.status_code == 400
    with csrf_app.app_context():
        db.engine.dispose()
