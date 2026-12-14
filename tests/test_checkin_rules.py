"""Tests for all mandatory check-in validation and rejection rules."""

from app.models import AuditEntry, CheckIn
from tests.conftest import login_as


def test_valid_checkin_and_duplicate_rejection(client, app, seeded_data):
    login_as(client, "vol_test")

    # 1. Valid check-in (using QR prefix payload too)
    resp = client.post(
        "/api/checkin",
        json={
            "code": f"EVENTSYNC:{seeded_data['p_valid_code']}",
            "session_id": seeded_data["live_session_id"],
            "method": "qr",
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert data["reason"] == "CHECKED_IN"
    assert data["session"]["checked_in_count"] == 1

    # 2. Duplicate check-in rejection
    dup = client.post(
        "/api/checkin",
        json={
            "code": seeded_data["p_valid_code"],
            "session_id": seeded_data["live_session_id"],
            "method": "code",
        },
    )
    assert dup.status_code == 409
    dup_data = dup.get_json()
    assert dup_data["ok"] is False
    assert dup_data["reason"] == "DUPLICATE_CHECKIN"

    with app.app_context():
        assert CheckIn.query.filter_by(participant_id=seeded_data["p_valid_id"]).count() == 1
        assert AuditEntry.query.filter_by(action="CHECKIN_REJECTED_DUPLICATE").count() == 1


def test_expired_code_rejection(client, app, seeded_data):
    login_as(client, "vol_test")
    resp = client.post("/api/checkin", json={"code": seeded_data["p_expired_code"]})
    assert resp.status_code == 410
    data = resp.get_json()
    assert data["ok"] is False
    assert data["reason"] == "EXPIRED_CODE"


def test_revoked_code_rejection(client, app, seeded_data):
    login_as(client, "vol_test")
    resp = client.post("/api/checkin", json={"code": seeded_data["p_revoked_code"]})
    assert resp.status_code == 403
    data = resp.get_json()
    assert data["ok"] is False
    assert data["reason"] == "REVOKED_CODE"


def test_invalid_session_and_closed_session_rejection(client, app, seeded_data):
    login_as(client, "vol_test")

    # Wrong target session selected at check-in desk
    wrong = client.post(
        "/api/checkin",
        json={
            "code": seeded_data["p_valid_code"],
            "session_id": seeded_data["full_session_id"],
        },
    )
    assert wrong.status_code == 400
    assert wrong.get_json()["reason"] == "WRONG_SESSION"

    # Closed session check-in disabled
    closed = client.post("/api/checkin", json={"code": seeded_data["p_closed_code"]})
    assert closed.status_code == 400
    assert closed.get_json()["reason"] == "SESSION_CLOSED"

    # Non-existent code
    unknown = client.post("/api/checkin", json={"code": "ES-0000-XXXXXX"})
    assert unknown.status_code == 404
    assert unknown.get_json()["reason"] == "INVALID_CODE"


def test_full_capacity_rejection(client, app, seeded_data):
    login_as(client, "vol_test")

    # Session capacity is 1; Seat One succeeds
    first = client.post("/api/checkin", json={"code": seeded_data["p_cap1_code"]})
    assert first.status_code == 200

    # Seat Two must be rejected with CAPACITY_FULL
    second = client.post("/api/checkin", json={"code": seeded_data["p_cap2_code"]})
    assert second.status_code == 409
    assert second.get_json()["reason"] == "CAPACITY_FULL"

    with app.app_context():
        assert CheckIn.query.filter_by(session_id=seeded_data["full_session_id"]).count() == 1
