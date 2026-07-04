"""
Course material integrity checks and cleanup.

Only documents uploaded via the Telegram bot should remain in `materials` and
`course_materials`. Valid bot records must carry a Telegram file reference and
a professor identifier that exists in the `professors` collection.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Set, Tuple

from datetime import datetime

from pymongo.database import Database

logger = logging.getLogger(__name__)

MATERIAL_COLLECTIONS = ("materials", "course_materials")


def _telegram_file_id(doc: dict) -> str | None:
    raw = doc.get("telegram_file_id") or doc.get("file_id")
    if raw is None:
        return None
    value = str(raw).strip()
    return value or None


def _professor_id(doc: dict) -> Any:
    if doc.get("professor_id") is not None:
        return doc.get("professor_id")
    return doc.get("uploaded_by")


def _load_valid_professor_ids(db: Database) -> Set[Any]:
    ids: Set[Any] = set()
    for prof in db.professors.find({}, {"professor_id": 1}):
        pid = prof.get("professor_id")
        if pid is not None:
            ids.add(pid)
            ids.add(str(pid))
    return ids


def is_valid_bot_material(doc: dict, valid_professor_ids: Set[Any] | None = None) -> bool:
    """Return True when the document has bot-required metadata."""
    file_id = _telegram_file_id(doc)
    if not file_id:
        return False

    prof_id = _professor_id(doc)
    if prof_id is None:
        return False

    if valid_professor_ids is not None:
        if prof_id not in valid_professor_ids and str(prof_id) not in valid_professor_ids:
            return False

    return True


def find_orphaned_materials(db: Database) -> Dict[str, List[dict]]:
    """Scan both collections and return orphaned documents grouped by collection."""
    valid_prof_ids = _load_valid_professor_ids(db)
    orphaned: Dict[str, List[dict]] = {name: [] for name in MATERIAL_COLLECTIONS}

    for collection_name in MATERIAL_COLLECTIONS:
        collection = db[collection_name]
        for doc in collection.find({}):
            if not is_valid_bot_material(doc, valid_prof_ids):
                orphaned[collection_name].append(doc)

    return orphaned


def cleanup_orphaned_materials(db: Database, *, dry_run: bool = False) -> dict:
    """
    Remove non-bot materials from `materials` and `course_materials`.

    Returns a summary dict with counts and deleted document ids per collection.
    """
    orphaned = find_orphaned_materials(db)
    summary: dict = {
        "dry_run": dry_run,
        "collections": {},
        "total_orphaned": 0,
        "total_deleted": 0,
    }

    for collection_name, docs in orphaned.items():
        ids = [doc["_id"] for doc in docs]
        summary["collections"][collection_name] = {
            "orphaned_count": len(docs),
            "orphaned_ids": [str(i) for i in ids],
            "sample": [
                {
                    "id": str(d["_id"]),
                    "course_code": d.get("course_code"),
                    "filename": d.get("filename") or d.get("file_name"),
                    "file_id": d.get("file_id"),
                    "professor_id": _professor_id(d),
                }
                for d in docs[:5]
            ],
        }
        summary["total_orphaned"] += len(docs)

        if not dry_run and ids:
            result = db[collection_name].delete_many({"_id": {"$in": ids}})
            deleted = result.deleted_count
            summary["collections"][collection_name]["deleted_count"] = deleted
            summary["total_deleted"] += deleted
            logger.info(
                "Material cleanup: deleted %s orphaned docs from %s",
                deleted,
                collection_name,
            )
        else:
            summary["collections"][collection_name]["deleted_count"] = 0

    return summary


def validate_material_upload_payload(
    db: Database,
    *,
    telegram_id: int,
    file_id: str,
) -> Tuple[dict, str]:
    """
    Validate professor + Telegram file_id for upload endpoints.

    Returns (professor_doc, normalized_file_id).
    Raises ValueError with a user-facing message on failure.
    """
    if not telegram_id:
        raise ValueError("telegram_id is required.")

    normalized_file_id = (file_id or "").strip()
    if not normalized_file_id:
        raise ValueError("A valid Telegram file_id is required.")
    if len(normalized_file_id) < 10:
        raise ValueError("file_id does not appear to be a valid Telegram file reference.")

    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise ValueError("Professor not linked to this Telegram account.")

    professor_id = prof.get("professor_id")
    if professor_id is None:
        raise ValueError("Professor record is missing professor_id.")

    return prof, normalized_file_id


def build_bot_material_document(
    *,
    prof: dict,
    course_code: str,
    filename: str,
    file_id: str,
    category: str = "General",
) -> dict:
    """Canonical material document for bot uploads."""
    professor_id = prof["professor_id"]
    now = datetime.utcnow().isoformat()
    return {
        "course_code": course_code,
        "course_name": course_code,
        "filename": filename,
        "file_name": filename,
        "file_id": file_id,
        "telegram_file_id": file_id,
        "category": category or "General",
        "professor_id": professor_id,
        "uploaded_by": professor_id,
        "uploaded_at": now,
        "source": "telegram_bot",
    }
