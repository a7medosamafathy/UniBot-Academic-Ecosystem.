"""Shared MongoDB lookups for Telegram-linked students and professors."""

from __future__ import annotations

from typing import Any


def telegram_identity_filter(telegram_id: int) -> dict[str, Any]:
    """Match either telegram_id or telegram_chat_id (legacy / restart-safe)."""
    tid = int(telegram_id)
    return {
        "$or": [
            {"telegram_id": tid},
            {"telegram_chat_id": tid},
        ]
    }


def serialize_mongo_doc(doc: dict | None) -> dict | None:
    """Normalize a MongoDB document for bot/API consumers."""
    if not doc:
        return None
    result: dict[str, Any] = {}
    for key, value in doc.items():
        if key == "_id":
            result["id"] = str(value)
        elif hasattr(value, "__class__") and value.__class__.__name__ == "ObjectId":
            result[key] = str(value)
        else:
            result[key] = value
    return result


def find_student_doc(db, telegram_id: int) -> dict | None:
    return db.students.find_one(telegram_identity_filter(telegram_id))


def find_professor_doc(db, telegram_id: int) -> dict | None:
    return db.professors.find_one(telegram_identity_filter(telegram_id))
