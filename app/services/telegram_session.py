"""
Restart-safe Telegram session helpers.

The bot must not rely solely on volatile context.user_data for authentication.
After a process restart, session flags are lost but MongoDB links remain — these
helpers silently restore session state from the database.
"""

from __future__ import annotations

import logging
from typing import Any

from telegram.ext import ContextTypes

from app.db.telegram_lookup import (
    find_professor_doc,
    find_student_doc,
    serialize_mongo_doc,
)

logger = logging.getLogger(__name__)


def _get_db():
    from app.db.database import db_instance

    return db_instance


def find_student_by_telegram(telegram_id: int) -> dict[str, Any] | None:
    """Direct MongoDB student lookup (no HTTP dependency)."""
    try:
        doc = find_student_doc(_get_db(), telegram_id)
        return serialize_mongo_doc(doc)
    except Exception as exc:
        logger.error("MongoDB student lookup failed for telegram_id=%s: %s", telegram_id, exc)
        return None


def find_professor_by_telegram(telegram_id: int) -> dict[str, Any] | None:
    """Direct MongoDB professor lookup (no HTTP dependency)."""
    try:
        doc = find_professor_doc(_get_db(), telegram_id)
        return serialize_mongo_doc(doc)
    except Exception as exc:
        logger.error("MongoDB professor lookup failed for telegram_id=%s: %s", telegram_id, exc)
        return None


def rebuild_student_session(context: ContextTypes.DEFAULT_TYPE, student: dict[str, Any]) -> None:
    """Populate context.user_data from a linked student record."""
    lang = student.get("language_pref") or student.get("lang") or "en"
    context.user_data["lang"] = lang
    context.user_data["student_linked"] = True
    if student.get("student_id") is not None:
        context.user_data["student_id"] = student["student_id"]
    if student.get("full_name_en"):
        context.user_data["full_name_en"] = student["full_name_en"]
    if student.get("full_name_ar"):
        context.user_data["full_name_ar"] = student["full_name_ar"]
    if student.get("academic_code"):
        context.user_data["academic_code"] = student["academic_code"]


def rebuild_professor_session(context: ContextTypes.DEFAULT_TYPE, professor: dict[str, Any]) -> None:
    """Populate context.user_data from a linked professor record."""
    context.user_data["professor_linked"] = True
    if professor.get("professor_id") is not None:
        context.user_data["professor_id"] = professor["professor_id"]
    if professor.get("name"):
        context.user_data["professor_name"] = professor["name"]
    if professor.get("email"):
        context.user_data["prof_email"] = professor["email"]


async def ensure_student_session(
    context: ContextTypes.DEFAULT_TYPE,
    telegram_id: int,
) -> dict[str, Any] | None:
    """
    Return the linked student document and restore session fields when missing.

    Only returns None when the user is genuinely absent from MongoDB.
    """
    student = find_student_by_telegram(telegram_id)
    if student:
        if not context.user_data.get("student_linked"):
            rebuild_student_session(context, student)
            logger.info("Restored student session from MongoDB for telegram_id=%s", telegram_id)
        elif not context.user_data.get("lang"):
            rebuild_student_session(context, student)
    return student


async def ensure_professor_session(
    context: ContextTypes.DEFAULT_TYPE,
    telegram_id: int,
) -> dict[str, Any] | None:
    """Return the linked professor document and restore session fields when missing."""
    professor = find_professor_by_telegram(telegram_id)
    if professor:
        if not context.user_data.get("professor_linked"):
            rebuild_professor_session(context, professor)
            logger.info("Restored professor session from MongoDB for telegram_id=%s", telegram_id)
    return professor
