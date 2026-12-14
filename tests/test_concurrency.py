"""Concurrency tests simulating two browsers checking in simultaneously."""

from concurrent.futures import ThreadPoolExecutor
import threading

from app.models import CheckIn
from app.services.checkin_service import process_checkin
from tests.conftest import login_as


def test_simultaneous_two_browser_duplicate_checkin_zero_double_count(app, seeded_data):
    """Two browsers/clients submit the same participant code simultaneously."""
    barrier = threading.Barrier(2)

    def browser_worker(username: str):
        client = app.test_client()
        login_as(client, username)
        barrier.wait(timeout=5)
        resp = client.post(
            "/api/checkin",
            json={"code": seeded_data["p_valid_code"], "method": "code"},
        )
        return resp.status_code, resp.get_json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(browser_worker, "org_test")
        f2 = pool.submit(browser_worker, "vol_test")
        r1 = f1.result(timeout=10)
        r2 = f2.result(timeout=10)

    statuses = sorted([r1[0], r2[0]])
    assert statuses == [200, 409]

    with app.app_context():
        assert CheckIn.query.filter_by(participant_id=seeded_data["p_valid_id"]).count() == 1


def test_simultaneous_two_browsers_competing_for_last_seat(app, seeded_data):
    """Two browsers check in two different participants simultaneously for a 1-seat session."""
    barrier = threading.Barrier(2)

    def browser_worker(username: str, code: str):
        client = app.test_client()
        login_as(client, username)
        barrier.wait(timeout=5)
        resp = client.post(
            "/api/checkin",
            json={"code": code, "method": "qr"},
        )
        return resp.status_code, resp.get_json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(browser_worker, "org_test", seeded_data["p_cap1_code"])
        f2 = pool.submit(browser_worker, "vol_test", seeded_data["p_cap2_code"])
        r1 = f1.result(timeout=10)
        r2 = f2.result(timeout=10)

    statuses = sorted([r1[0], r2[0]])
    assert statuses == [200, 409]
    reasons = sorted([r1[1]["reason"], r2[1]["reason"]])
    assert reasons == ["CAPACITY_FULL", "CHECKED_IN"]

    with app.app_context():
        assert CheckIn.query.filter_by(session_id=seeded_data["full_session_id"]).count() == 1
