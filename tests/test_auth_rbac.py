"""Tests for authentication, role-based access control, and unauthorized action rejection."""

from app.models import AuditEntry
from tests.conftest import login_as


def test_unauthenticated_redirects_to_login(client, seeded_data):
    for path in ("/dashboard", "/events", "/sessions", "/participants", "/checkin", "/monitor", "/audit-logs", "/reports", "/settings"):
        resp = client.get(path)
        assert resp.status_code == 302
        assert "/login" in resp.headers["Location"]


def test_first_run_setup_and_login_flow(client, app):
    # Fresh DB should show setup mode on /login
    resp = client.get("/login")
    assert resp.status_code == 200
    assert b"Initialize EventSync Workspace" in resp.data

    resp = client.post(
        "/login",
        data={
            "action": "setup",
            "full_name": "Lead Organizer",
            "username": "lead_org",
            "email": "lead@eventsync.local",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
            "seed_demo": "on",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Workshop Operations Overview" in resp.data


def test_participant_unauthorized_endpoints_rejected(client, app, seeded_data):
    resp = login_as(client, "part_test")
    assert resp.status_code == 302

    # Participant cannot access organizer/volunteer operational pages
    for forbidden_get in ("/events", "/sessions", "/participants", "/checkin", "/monitor", "/audit-logs", "/reports"):
        r = client.get(forbidden_get)
        assert r.status_code == 403

    # Participant cannot call check-in API
    api_resp = client.post("/api/checkin", json={"code": seeded_data["p_valid_code"]})
    assert api_resp.status_code == 403

    # Participant cannot view another participant's QR or certificate
    r_qr = client.get(f"/participants/{seeded_data['p_valid_id']}/qr.png")
    assert r_qr.status_code == 200  # own QR allowed

    # Log in as other_part and try to access p_valid QR
    client.post("/logout")
    login_as(client, "other_part")
    r_other_qr = client.get(f"/participants/{seeded_data['p_valid_id']}/qr.png")
    assert r_other_qr.status_code == 403

    with app.app_context():
        assert AuditEntry.query.filter_by(action="UNAUTHORIZED_ACCESS", outcome="rejected").count() >= 2


def test_volunteer_cannot_perform_organizer_only_mutations(client, app, seeded_data):
    login_as(client, "vol_test")

    # Volunteer CAN view monitor, check-in desk, events, sessions, participants
    assert client.get("/checkin").status_code == 200
    assert client.get("/monitor").status_code == 200
    assert client.get("/events").status_code == 200

    # Volunteer CANNOT create/delete events, revoke tickets, or alter system settings
    assert client.post("/events/create", data={"title": "Rogue Event"}).status_code == 403
    assert client.post(
        f"/participants/{seeded_data['p_valid_id']}/status",
        data={"action": "revoke"},
    ).status_code == 403
    assert client.post(
        "/settings",
        data={"section": "system", "live_poll_interval_ms": "5000"},
    ).status_code == 403
