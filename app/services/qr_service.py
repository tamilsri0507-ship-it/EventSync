"""QR code generation service for participant workshop passes."""

import base64
from io import BytesIO

import qrcode
from qrcode.constants import ERROR_CORRECT_M


def build_qr_payload(participant_code: str) -> str:
    """Build deterministic EventSync QR payload string."""
    return f"EVENTSYNC:{participant_code.strip().upper()}"


def generate_qr_png_bytes(participant_code: str) -> bytes:
    """Generate a high-contrast PNG QR code image as raw bytes."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(build_qr_payload(participant_code))
    qr.make(fit=True)

    img = qr.make_image(fill_color="#111214", back_color="#F5F5F7")
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def generate_qr_data_uri(participant_code: str) -> str:
    """Return a base64 data URI suitable for embedding directly in HTML templates."""
    raw = generate_qr_png_bytes(participant_code)
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:image/png;base64,{encoded}"
