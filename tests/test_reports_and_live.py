"""Tests for live dashboard updates, SSE stream, CSV/PDF reports, and certificates."""

from tests.conftest import login_as


def test_live_snapshot_reflects_new_checkin_immediately(client, seeded_data):
    login_as(client, "org_test")

    before = client.get("/api/live/snapshot").get_json()
    assert before["stats"]["total_checked_in"] == 0

    chk = client.post("/api/checkin", json={"code": seeded_data["p_valid_code"]})
    assert chk.status_code == 200

    after = client.get("/api/live/snapshot").get_json()
    assert after["stats"]["total_checked_in"] == 1
    assert after["recent_checkins"][0]["participant_code"] == seeded_data["p_valid_code"]


def test_reports_csv_pdf_and_certificate_lifecycle(client, seeded_data):
    login_as(client, "org_test")

    # Certificate blocked before check-in
    cert_before = client.get(f"/participants/{seeded_data['p_valid_id']}/certificate.pdf")
    assert cert_before.status_code == 302

    # Perform valid check-in
    assert client.post("/api/checkin", json={"code": seeded_data["p_valid_code"]}).status_code == 200

    # Certificate unlocked after check-in
    cert_after = client.get(f"/participants/{seeded_data['p_valid_id']}/certificate.pdf")
    assert cert_after.status_code == 200
    assert cert_after.mimetype == "application/pdf"
    assert cert_after.data.startswith(b"%PDF")

    # CSV and PDF attendance reports
    csv_resp = client.get("/reports/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.mimetype
    assert seeded_data["p_valid_code"].encode("utf-8") in csv_resp.data

    pdf_resp = client.get("/reports/export.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF")


def test_all_primary_pages_render_without_errors(client, seeded_data):
    login_as(client, "org_test")
    pages = [
        "/dashboard",
        "/events",
        "/sessions",
        "/participants/register",
        "/participants",
        "/checkin",
        "/monitor",
        "/audit-logs",
        "/reports",
        "/settings",
    ]
    for path in pages:
        resp = client.get(path)
        assert resp.status_code == 200, f"Expected 200 on {path}, got {resp.status_code}"
        assert b"EventSync" in resp.data

    # Verify redesigned dashboard sections & local image assets
    dash = client.get("/dashboard")
    for marker in (
        b"hero-banner",
        b"AI and Machine Learning Workshops",
        b"Web Development Workshops",
        b"Data Science Workshops",
        b"Quick Action Panel",
        b"Participant Insights",
        b"Certificate Preview",
        b"Workshop Statistics",
    ):
        assert marker in dash.data

    for img_path in (
        "/static/images/hero-workshop.jpg",
        "/static/images/track-ai-ml.jpg",
        "/static/images/track-web-dev.jpg",
        "/static/images/track-data-science.jpg",
    ):
        img_resp = client.get(img_path)
        assert img_resp.status_code == 200
        assert len(img_resp.data) > 10000

    # Verify redesigned Live Check-In visual markers
    chk_page = client.get("/checkin")
    assert b"qrScannerFrame" in chk_page.data
    assert b"Participant Verification Panel" in chk_page.data
    assert b"Live Attendance Status" in chk_page.data
