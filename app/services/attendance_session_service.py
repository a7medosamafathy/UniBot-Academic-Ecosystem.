"""
Rolling 30-second attendance PIN/QR for active class sessions.

Only the OTP for the current time window is accepted. Previous windows
invalidate automatically when the window index advances.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
from datetime import datetime, timedelta
from typing import Optional

import qrcode
from pymongo.database import Database

from app.core.config import settings

ATTENDANCE_OTP_WINDOW_SECONDS = 30


def session_window_index(session: dict, at: Optional[datetime] = None) -> int:
    at = at or datetime.utcnow()
    started = datetime.fromisoformat(session["created_at"])
    elapsed = max(0.0, (at - started).total_seconds())
    return int(elapsed // ATTENDANCE_OTP_WINDOW_SECONDS)


def rolling_otp(session_id: str, window_index: int) -> str:
    key = f"{settings.SECRET_KEY}:attendance:{session_id}".encode()
    digest = hmac.new(key, str(window_index).encode(), hashlib.sha256).hexdigest()
    return str(int(digest[:8], 16) % 1_000_000).zfill(6)


def generate_qr_base64(deep_link: str) -> str:
    qr = qrcode.QRCode(version=1, box_size=8, border=3)
    qr.add_data(deep_link)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#1e293b", back_color="white")
    buffered = io.BytesIO()
    img.save(buffered, format="PNG")
    return base64.b64encode(buffered.getvalue()).decode()


def session_is_active(session: dict, at: Optional[datetime] = None) -> bool:
    if not session.get("active"):
        return False
    at = at or datetime.utcnow()
    expires_at = datetime.fromisoformat(session["expires_at"])
    return at <= expires_at


def build_live_code_payload(session: dict) -> dict:
    """Current PIN, QR, and countdown for an active session."""
    sid = str(session["_id"])
    window_index = session_window_index(session)
    otp = rolling_otp(sid, window_index)

    started = datetime.fromisoformat(session["created_at"])
    window_end = started + timedelta(seconds=(window_index + 1) * ATTENDANCE_OTP_WINDOW_SECONDS)
    now = datetime.utcnow()
    seconds_remaining = max(0, int((window_end - now).total_seconds()))

    session_expires = datetime.fromisoformat(session["expires_at"])
    session_seconds_remaining = max(0, int((session_expires - now).total_seconds()))

    deep_link = f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start=att_{otp}"
    qr_base64 = generate_qr_base64(deep_link)

    base_url = settings.QUIZ_WEBAPP_BASE_URL.rstrip("/")
    display_token = session.get("display_token")
    display_url = (
        f"{base_url}/attendance-live.html?token={display_token}"
        if display_token
        else None
    )

    return {
        "session_id": sid,
        "course_code": session.get("course_code"),
        "lecture_number": session.get("lecture_number"),
        "otp": otp,
        "window_index": window_index,
        "seconds_remaining": seconds_remaining,
        "window_seconds": ATTENDANCE_OTP_WINDOW_SECONDS,
        "deep_link": deep_link,
        "qr_base64": qr_base64,
        "session_seconds_remaining": session_seconds_remaining,
        "session_expires_at": session_expires.isoformat(),
        "session_expires_in_minutes": round(session_seconds_remaining / 60, 2),
        "active": session_is_active(session, now),
        "display_token": display_token,
        "display_url": display_url,
    }


def otp_matches_current_window(session: dict, otp: str) -> bool:
    if not session_is_active(session):
        return False
    if session.get("otp_mode") == "rolling" or session.get("display_token"):
        expected = rolling_otp(str(session["_id"]), session_window_index(session))
        return str(otp).strip() == expected
    return str(otp).strip() == str(session.get("otp", "")).strip()


def find_active_session_by_otp(db: Database, otp: str) -> Optional[dict]:
    """Resolve student OTP against active sessions (current window only)."""
    clean_otp = str(otp or "").strip()
    if not clean_otp:
        return None

    now = datetime.utcnow()
    for session in db.attendance_sessions.find({"active": True}):
        if not session_is_active(session, now):
            continue
        if otp_matches_current_window(session, clean_otp):
            return session
    return None


def new_display_token() -> str:
    return secrets.token_urlsafe(24)


def resolve_public_live_session(db: Database, display_token: str) -> dict:
    """
    Public projector API payload.

    Always returns a JSON-safe dict (no HTTP 404). Frontend should stop polling
    when status is ``closed`` or ``not_found``.
    """
    from urllib.parse import unquote

    token = unquote((display_token or "")).strip()
    if not token:
        return {
            "status": "not_found",
            "active": False,
            "message": "Missing session token.",
        }

    session = db.attendance_sessions.find_one({"display_token": token})
    if not session:
        return {
            "status": "not_found",
            "active": False,
            "message": "Session not found.",
        }

    if not session_is_active(session):
        return {
            "status": "closed",
            "active": False,
            "course_code": session.get("course_code"),
            "lecture_number": session.get("lecture_number"),
            "message": "This attendance session has ended.",
        }

    payload = build_live_code_payload(session)
    payload["status"] = "active"
    return payload
