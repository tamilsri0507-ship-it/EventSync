"""CSV, PDF attendance report, and digital participation certificate generators."""

import csv
from io import BytesIO, StringIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from app.models import CheckIn, Event, Participant, Session, utcnow_naive
from app.services.audit_service import get_setting


def generate_attendance_csv(event_id: int | None = None, session_id: int | None = None) -> bytes:
    """Generate UTF-8 CSV report of participant registrations and check-in statuses."""
    query = Participant.query.join(Session).join(Event)
    if event_id:
        query = query.filter(Participant.event_id == event_id)
    if session_id:
        query = query.filter(Participant.session_id == session_id)

    participants = query.order_by(Event.title.asc(), Session.start_time.asc(), Participant.full_name.asc()).all()

    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Participant Code",
            "Full Name",
            "Email",
            "Organization",
            "Event Code",
            "Event Title",
            "Session Code",
            "Session Title",
            "Ticket Status",
            "Checked In",
            "Check-In Ref",
            "Check-In Method",
            "Checked-In At (UTC)",
        ]
    )

    for p in participants:
        chk = p.check_in
        writer.writerow(
            [
                p.participant_code,
                p.full_name,
                p.email,
                p.organization or "",
                p.event.event_code if p.event else "",
                p.event.title if p.event else "",
                p.session.session_code if p.session else "",
                p.session.title if p.session else "",
                p.effective_status,
                "Yes" if chk else "No",
                chk.check_in_ref if chk else "",
                chk.method if chk else "",
                chk.checked_in_at.strftime("%Y-%m-%d %H:%M:%S") if chk else "",
            ]
        )

    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def generate_attendance_pdf(event_id: int | None = None, session_id: int | None = None) -> bytes:
    """Generate a professionally formatted PDF attendance report using ReportLab."""
    query = Participant.query.join(Session).join(Event)
    if event_id:
        query = query.filter(Participant.event_id == event_id)
    if session_id:
        query = query.filter(Participant.session_id == session_id)

    participants = query.order_by(Event.title.asc(), Session.start_time.asc(), Participant.full_name.asc()).all()

    total_reg = len([p for p in participants if p.ticket_status != "revoked"])
    total_checked = len([p for p in participants if p.is_checked_in])
    rate = round((total_checked / total_reg) * 100.0, 1) if total_reg else 0.0

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    def draw_header(page_num: int):
        c.setFillColor(colors.HexColor("#111214"))
        c.rect(0, height - 28 * mm, width, 28 * mm, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#A78BFA"))
        c.rect(0, height - 29 * mm, width, 1 * mm, fill=1, stroke=0)

        c.setFillColor(colors.HexColor("#F5F5F7"))
        c.setFont("Helvetica-Bold", 15)
        c.drawString(15 * mm, height - 13 * mm, "EventSync – Live Workshop Check-In")
        c.setFillColor(colors.HexColor("#C4B5FD"))
        c.setFont("Helvetica", 9.5)
        c.drawString(15 * mm, height - 20 * mm, "Official Attendance & Capacity Analytics Report")

        c.setFillColor(colors.HexColor("#A1A1AA"))
        c.setFont("Helvetica", 8.5)
        c.drawRightString(width - 15 * mm, height - 13 * mm, f"Generated: {utcnow_naive().strftime('%Y-%m-%d %H:%M UTC')}")
        c.drawRightString(width - 15 * mm, height - 20 * mm, f"Page {page_num}")

    page = 1
    draw_header(page)

    y = height - 42 * mm
    # Summary bar
    c.setFillColor(colors.HexColor("#1B1D21"))
    c.roundRect(15 * mm, y - 14 * mm, width - 30 * mm, 16 * mm, 3 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#F5F5F7"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(20 * mm, y - 8 * mm, f"Active Registrations: {total_reg}")
    c.drawString(75 * mm, y - 8 * mm, f"Checked In: {total_checked}")
    c.drawString(120 * mm, y - 8 * mm, f"Attendance Rate: {rate}%")

    y -= 24 * mm
    # Table header
    c.setFillColor(colors.HexColor("#25282E"))
    c.rect(15 * mm, y - 6 * mm, width - 30 * mm, 7 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#C4B5FD"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(17 * mm, y - 4 * mm, "Code")
    c.drawString(48 * mm, y - 4 * mm, "Participant")
    c.drawString(93 * mm, y - 4 * mm, "Session")
    c.drawString(145 * mm, y - 4 * mm, "Status")
    c.drawString(168 * mm, y - 4 * mm, "Check-In Time")

    y -= 10 * mm
    c.setFont("Helvetica", 8)

    if not participants:
        c.setFillColor(colors.HexColor("#71717A"))
        c.drawString(17 * mm, y, "No participant records match the selected report filter.")
    else:
        for idx, p in enumerate(participants):
            if y < 20 * mm:
                c.showPage()
                page += 1
                draw_header(page)
                y = height - 40 * mm
                c.setFont("Helvetica", 8)

            if idx % 2 == 0:
                c.setFillColor(colors.HexColor("#F4F4F5"))
                c.rect(15 * mm, y - 2 * mm, width - 30 * mm, 6 * mm, fill=1, stroke=0)

            c.setFillColor(colors.HexColor("#18181B"))
            c.drawString(17 * mm, y, p.participant_code[:18])
            c.drawString(48 * mm, y, (p.full_name or "")[:24])
            c.drawString(93 * mm, y, (p.session.title if p.session else "")[:28])

            status = p.effective_status.upper()
            if status == "CHECKED_IN":
                c.setFillColor(colors.HexColor("#16A34A"))
            elif status == "REVOKED":
                c.setFillColor(colors.HexColor("#DC2626"))
            else:
                c.setFillColor(colors.HexColor("#52525B"))
            c.drawString(145 * mm, y, status)

            c.setFillColor(colors.HexColor("#3F3F46"))
            chk_time = p.check_in.checked_in_at.strftime("%Y-%m-%d %H:%M") if p.check_in else "—"
            c.drawString(168 * mm, y, chk_time)
            y -= 6.2 * mm

    c.save()
    return buffer.getvalue()


def generate_certificate_pdf(participant: Participant) -> bytes:
    """Generate a Digital Participation Certificate PDF for a checked-in participant."""
    if not participant.is_checked_in:
        raise ValueError("Certificate is only available after participant check-in is verified.")

    issuer = get_setting("certificate_issuer", "EventSync Workshop Operations")
    buffer = BytesIO()
    page_size = landscape(A4)
    width, height = page_size
    c = canvas.Canvas(buffer, pagesize=page_size)

    # Graphite Black outer frame
    c.setFillColor(colors.HexColor("#111214"))
    c.rect(0, 0, width, height, fill=1, stroke=0)

    # Charcoal inner card
    margin = 14 * mm
    c.setFillColor(colors.HexColor("#1B1D21"))
    c.setStrokeColor(colors.HexColor("#363940"))
    c.setLineWidth(1.5)
    c.roundRect(margin, margin, width - 2 * margin, height - 2 * margin, 6 * mm, fill=1, stroke=1)

    # Violet accent border
    inset = 18 * mm
    c.setStrokeColor(colors.HexColor("#A78BFA"))
    c.setLineWidth(1)
    c.roundRect(inset, inset, width - 2 * inset, height - 2 * inset, 4 * mm, fill=0, stroke=1)

    # Top brand header
    c.setFillColor(colors.HexColor("#C4B5FD"))
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(width / 2, height - 34 * mm, "EVENTSYNC – LIVE WORKSHOP CHECK-IN")

    c.setFillColor(colors.HexColor("#F5F5F7"))
    c.setFont("Helvetica-Bold", 28)
    c.drawCentredString(width / 2, height - 50 * mm, "Certificate of Participation")

    c.setFillColor(colors.HexColor("#A1A1AA"))
    c.setFont("Helvetica", 12)
    c.drawCentredString(width / 2, height - 64 * mm, "This is to certify that")

    # Participant Name
    c.setFillColor(colors.HexColor("#A78BFA"))
    c.setFont("Helvetica-Bold", 26)
    c.drawCentredString(width / 2, height - 80 * mm, participant.full_name)

    if participant.organization:
        c.setFillColor(colors.HexColor("#A1A1AA"))
        c.setFont("Helvetica", 11)
        c.drawCentredString(width / 2, height - 89 * mm, participant.organization)

    # Workshop / Session details
    c.setFillColor(colors.HexColor("#F5F5F7"))
    c.setFont("Helvetica", 12.5)
    c.drawCentredString(width / 2, height - 104 * mm, "attended and completed verified live check-in for the workshop session")

    c.setFillColor(colors.HexColor("#C4B5FD"))
    c.setFont("Helvetica-Bold", 16)
    session_title = participant.session.title if participant.session else "Workshop Session"
    c.drawCentredString(width / 2, height - 116 * mm, session_title)

    event_title = participant.event.title if participant.event else "EventSync Event"
    venue = participant.event.venue if participant.event else ""
    c.setFillColor(colors.HexColor("#A1A1AA"))
    c.setFont("Helvetica", 11.5)
    c.drawCentredString(width / 2, height - 126 * mm, f"{event_title}  •  {venue}")

    # Divider line
    c.setStrokeColor(colors.HexColor("#363940"))
    c.line(45 * mm, 46 * mm, width - 45 * mm, 46 * mm)

    # Verification Footer
    chk = participant.check_in
    c.setFillColor(colors.HexColor("#F5F5F7"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(30 * mm, 36 * mm, issuer)
    c.setFillColor(colors.HexColor("#A1A1AA"))
    c.setFont("Helvetica", 9)
    c.drawString(30 * mm, 30 * mm, "Authorized Organizer Verification")

    c.setFillColor(colors.HexColor("#22C55E"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawRightString(width - 30 * mm, 36 * mm, f"Verified Check-In: {chk.check_in_ref}")
    c.setFillColor(colors.HexColor("#A1A1AA"))
    c.setFont("Helvetica", 8.5)
    c.drawRightString(
        width - 30 * mm,
        30 * mm,
        f"Code: {participant.participant_code}  |  {chk.checked_in_at.strftime('%Y-%m-%d %H:%M UTC')}",
    )

    c.save()
    return buffer.getvalue()
