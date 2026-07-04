"""
College Services — faculty directory, professor messaging, and student activities.

Queries MySQL when available; falls back to built-in mock records.
Persists professor inbox messages and activity registrations in MongoDB.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

logger = logging.getLogger(__name__)

DEPT_LABELS: dict[str, dict[str, str]] = {
    "CS": {"en": "Computer Science", "ar": "علوم الحاسب", "search": "علوم الحاسب"},
    "IS": {"en": "Information Systems", "ar": "نظم المعلومات", "search": "نظم المعلومات"},
    "IT": {"en": "Information Technology", "ar": "تكنولوجيا المعلومات", "search": "تكنولوجيا المعلومات"},
    "MM": {"en": "Multimedia", "ar": "الوسائط المتعددة", "search": "الوسائط"},
}

MESSAGE_CATEGORIES: dict[str, dict[str, str]] = {
    "scientific": {
        "key": "scientific",
        "ar": "❓ سؤال علمي",
        "en": "❓ Academic Question",
    },
    "absence": {
        "key": "absence",
        "ar": "📝 عذر غياب",
        "en": "📝 Absence Excuse",
    },
    "grades": {
        "key": "grades",
        "ar": "📑 مراجعة درجات",
        "en": "📑 Grade Review",
    },
}

PROFESSOR_INBOX_ACTIONS: dict[str, dict[str, str]] = {
    "accept": {"ar": "✅ قبول", "en": "✅ Accepted", "status": "accepted"},
    "reject": {"ar": "❌ رفض", "en": "❌ Rejected", "status": "rejected"},
    "office_hours": {
        "ar": "📅 راجع الساعات المكتبية",
        "en": "📅 See Office Hours",
        "status": "office_hours",
    },
}

MOCK_FACULTY_BY_DEPT: dict[str, list[SimpleNamespace]] = {
    "CS": [
        SimpleNamespace(
            id="mock_cs_1",
            name="Prof. Ahmed Hassan",
            department="علوم الحاسب (CS)",
            email="ahmed.hassan@fc.edu",
            office_room="A-201",
            office_hours="الأحد والثلاثاء: 10:00-12:00",
        ),
        SimpleNamespace(
            id="mock_cs_2",
            name="Dr. Sara Ali",
            department="علوم الحاسب (CS)",
            email="sara.ali@fc.edu",
            office_room="A-305",
            office_hours="الإثنين والخميس: 11:00-01:00",
        ),
    ],
    "IS": [
        SimpleNamespace(
            id="mock_is_1",
            name="Dr. Mona Ibrahim",
            department="نظم المعلومات (IS)",
            email="mona.ibrahim@fc.edu",
            office_room="B-102",
            office_hours="الثلاثاء والأربعاء: 12:00-02:00",
        ),
        SimpleNamespace(
            id="mock_is_2",
            name="Prof. Karim Nour",
            department="نظم المعلومات (IS)",
            email="karim.nour@fc.edu",
            office_room="B-210",
            office_hours="الأحد: 09:00-11:00",
        ),
    ],
    "IT": [
        SimpleNamespace(
            id="mock_it_1",
            name="Dr. Youssef Mahmoud",
            department="تكنولوجيا المعلومات (IT)",
            email="youssef.m@fc.edu",
            office_room="C-115",
            office_hours="الإثنين والأربعاء: 10:00-12:00",
        ),
        SimpleNamespace(
            id="mock_it_2",
            name="Prof. Laila Adly",
            department="تكنولوجيا المعلومات (IT)",
            email="laila.adly@fc.edu",
            office_room="C-220",
            office_hours="الثلاثاء: 01:00-03:00",
        ),
    ],
    "MM": [
        SimpleNamespace(
            id="mock_mm_1",
            name="Dr. Hana Reda",
            department="الوسائط المتعددة (MM)",
            email="hana.reda@fc.edu",
            office_room="D-108",
            office_hours="الأحد والخميس: 11:00-01:00",
        ),
        SimpleNamespace(
            id="mock_mm_2",
            name="Prof. Omar Farid",
            department="الوسائط المتعددة (MM)",
            email="omar.farid@fc.edu",
            office_room="D-204",
            office_hours="الثلاثاء والأربعاء: 09:00-11:00",
        ),
    ],
}

MOCK_ACTIVITIES_BY_CATEGORY: dict[str, list[SimpleNamespace]] = {
    "tech": [
        SimpleNamespace(
            id="mock_act_tech_1",
            name="Programming Club",
            description="Weekly coding sessions, hackathons, and peer mentoring.",
            schedule="Every Wednesday, 4:00 PM",
            location="Lab 402 — CS Building",
            category="tech",
            base_participants=24,
        ),
        SimpleNamespace(
            id="mock_act_tech_2",
            name="AI & Robotics Society",
            description="Hands-on ML workshops and robotics lab projects.",
            schedule="Every Sunday, 2:00 PM",
            location="Innovation Hub — Room 12",
            category="tech",
            base_participants=18,
        ),
    ],
    "sports": [
        SimpleNamespace(
            id="mock_act_sports_1",
            name="College Football Team",
            description="Inter-faculty matches and fitness training sessions.",
            schedule="Tuesday & Thursday, 4:00 PM",
            location="Main Sports Field",
            category="sports",
            base_participants=32,
        ),
        SimpleNamespace(
            id="mock_act_sports_2",
            name="Basketball Club",
            description="Open court sessions for all skill levels.",
            schedule="Every Wednesday, 5:00 PM",
            location="Indoor Gym — Court B",
            category="sports",
            base_participants=15,
        ),
    ],
}

MOCK_ACTIVITY_ANNOUNCEMENTS: dict[str, list[dict[str, str]]] = {
    "mock_act_tech_1": [
        {
            "date": "2026-06-20",
            "text_ar": "ورشة Git & GitHub يوم الأربعاء — حضور مفتوح لجميع المستويات.",
            "text_en": "Git & GitHub workshop this Wednesday — all levels welcome.",
        },
        {
            "date": "2026-06-15",
            "text_ar": "فوز الفريق بالمركز الثاني في Hackathon الكلية! 🎉",
            "text_en": "Team placed 2nd in the faculty hackathon! 🎉",
        },
    ],
    "mock_act_tech_2": [
        {
            "date": "2026-06-18",
            "text_ar": "جلسة تدريبية على TensorFlow Lite — التسجيل مفتوح.",
            "text_en": "TensorFlow Lite training session — registration open.",
        },
    ],
    "mock_act_sports_1": [
        {
            "date": "2026-06-22",
            "text_ar": "مباراة ودية ضد كلية الهندسة — السبت 4 مساءً.",
            "text_en": "Friendly match vs Engineering Faculty — Saturday 4 PM.",
        },
    ],
    "mock_act_sports_2": [
        {
            "date": "2026-06-19",
            "text_ar": "بطولة 3×3 داخلية — سجل اسمك مع الكابتن.",
            "text_en": "Internal 3×3 tournament — register with the captain.",
        },
    ],
}


def dept_search_token(dept_code: str) -> str:
    return DEPT_LABELS.get(dept_code, {}).get("search", dept_code)


def activity_id_str(activity: Any) -> str:
    raw = getattr(activity, "id", None)
    return str(raw) if raw is not None else ""


def _all_mock_faculty() -> list[SimpleNamespace]:
    rows: list[SimpleNamespace] = []
    for group in MOCK_FACULTY_BY_DEPT.values():
        rows.extend(group)
    return rows


def find_faculty_by_target_id(prof_target_id: str) -> SimpleNamespace | None:
    for prof in _all_mock_faculty():
        if str(prof.id) == str(prof_target_id):
            return prof
    try:
        from app.db.mysql_db import FacultyMember, SessionLocal

        session = SessionLocal()
        try:
            row = session.query(FacultyMember).filter(
                FacultyMember.id == int(prof_target_id)
            ).first()
            if row:
                return row
        finally:
            session.close()
    except Exception:
        pass
    return None


def resolve_professor_mongo_id(db, prof_target_id: str) -> int | None:
    faculty = find_faculty_by_target_id(prof_target_id)
    if not faculty or not getattr(faculty, "email", None):
        return None
    doc = db.professors.find_one({"email": str(faculty.email).lower()})
    if not doc:
        doc = db.professors.find_one({"email": faculty.email})
    if doc:
        return doc.get("professor_id")
    return None


def _query_mysql_faculty(dept_token: str) -> list[Any] | None:
    try:
        from app.db.mysql_db import FacultyMember, SessionLocal

        session = SessionLocal()
        try:
            return session.query(FacultyMember).filter(
                FacultyMember.department.ilike(f"%{dept_token}%")
            ).all()
        finally:
            session.close()
    except Exception as exc:
        logger.warning("MySQL faculty query unavailable: %s", exc)
        return None


def _search_mysql_faculty(query_text: str) -> list[Any] | None:
    try:
        from app.db.mysql_db import FacultyMember, SessionLocal

        session = SessionLocal()
        try:
            return session.query(FacultyMember).filter(
                (FacultyMember.name.ilike(f"%{query_text}%"))
                | (FacultyMember.department.ilike(f"%{query_text}%"))
            ).all()
        finally:
            session.close()
    except Exception as exc:
        logger.warning("MySQL faculty search unavailable: %s", exc)
        return None


def _query_mysql_activities(category: str) -> list[Any] | None:
    try:
        from app.db.mysql_db import SessionLocal, StudentActivity

        session = SessionLocal()
        try:
            rows = session.query(StudentActivity).filter(
                StudentActivity.category == category,
                StudentActivity.is_active.is_(True),
            ).all()
            for row in rows:
                if not hasattr(row, "base_participants"):
                    row.base_participants = 0
                if not getattr(row, "location", None):
                    row.location = "Campus — TBA"
            return rows
        finally:
            session.close()
    except Exception as exc:
        logger.warning("MySQL activities query unavailable: %s", exc)
        return None


def get_faculty_for_department(dept_code: str) -> list[Any]:
    dept_token = dept_search_token(dept_code)
    mysql_rows = _query_mysql_faculty(dept_token)
    if mysql_rows:
        return mysql_rows
    return list(MOCK_FACULTY_BY_DEPT.get(dept_code, []))


def search_faculty(query_text: str) -> list[Any]:
    mysql_rows = _search_mysql_faculty(query_text)
    if mysql_rows:
        return mysql_rows

    needle = query_text.strip().lower()
    if not needle:
        return []

    results = []
    for prof in _all_mock_faculty():
        haystack = f"{prof.name} {prof.department}".lower()
        if needle in haystack:
            results.append(prof)
    return results


def get_activities_for_category(category: str) -> list[Any]:
    mysql_rows = _query_mysql_activities(category)
    if mysql_rows:
        return mysql_rows
    return list(MOCK_ACTIVITIES_BY_CATEGORY.get(category, []))


def get_activity_by_id(activity_id: str) -> Any | None:
    for activities in MOCK_ACTIVITIES_BY_CATEGORY.values():
        for act in activities:
            if activity_id_str(act) == str(activity_id):
                return act
    try:
        from app.db.mysql_db import SessionLocal, StudentActivity

        session = SessionLocal()
        try:
            row = session.query(StudentActivity).filter(
                StudentActivity.id == int(activity_id)
            ).first()
            if row:
                if not hasattr(row, "base_participants"):
                    row.base_participants = 0
                if not getattr(row, "location", None):
                    row.location = "Campus — TBA"
                return row
        finally:
            session.close()
    except Exception:
        pass
    return None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def count_activity_participants(db, activity_id: str) -> int:
    activity = get_activity_by_id(activity_id)
    base = int(getattr(activity, "base_participants", 0) or 0) if activity else 0
    try:
        live = db.activity_registrations.count_documents({"activity_id": str(activity_id)})
    except Exception:
        live = 0
    return base + live


def is_student_registered(db, activity_id: str, student_id: int | None) -> bool:
    if student_id is None:
        return False
    try:
        return (
            db.activity_registrations.find_one(
                {"activity_id": str(activity_id), "student_id": student_id}
            )
            is not None
        )
    except Exception:
        return False


def join_activity(
    db,
    activity_id: str,
    *,
    student_id: int | None,
    student_telegram_id: int,
    student_name: str,
) -> tuple[bool, str]:
    """Register student for activity. Returns (success, reason_code)."""
    if student_id is None:
        return False, "not_linked"

    if is_student_registered(db, activity_id, student_id):
        return False, "already_joined"

    try:
        db.activity_registrations.insert_one(
            {
                "activity_id": str(activity_id),
                "student_id": student_id,
                "student_telegram_id": student_telegram_id,
                "student_name": student_name,
                "joined_at": _utcnow().isoformat(),
            }
        )
        return True, "joined"
    except Exception as exc:
        logger.error("Failed to register activity participant: %s", exc)
        return False, "error"


def get_activity_announcements(activity_id: str, db=None) -> list[dict[str, str]]:
    announcements: list[dict[str, str]] = []
    if db is not None:
        try:
            for doc in db.activity_announcements.find(
                {"activity_id": str(activity_id)}
            ).sort("date", -1).limit(5):
                announcements.append(
                    {
                        "date": doc.get("date", ""),
                        "text_ar": doc.get("text_ar") or doc.get("text", ""),
                        "text_en": doc.get("text_en") or doc.get("text", ""),
                    }
                )
        except Exception:
            pass
    mock = MOCK_ACTIVITY_ANNOUNCEMENTS.get(str(activity_id), [])
    if not announcements:
        return mock
    return announcements


def _md_esc(value: Any) -> str:
    """Escape dynamic values for Telegram legacy Markdown."""
    s = str(value if value is not None else "")
    for ch in ("\\", "_", "*", "`", "["):
        s = s.replace(ch, f"\\{ch}")
    return s


def format_faculty_card(
    prof: Any,
    fields: dict[str, str],
    lang: str,
    *,
    dept_label: str | None = None,
    page: int | None = None,
    total: int | None = None,
) -> str:
    """RTL-safe faculty card: bold label on one line, plain value on the next."""
    lines: list[str] = []

    if dept_label:
        if lang == "ar":
            header = f"👨‍🏫 **{_md_esc(dept_label)}** — دليل أعضاء هيئة التدريس"
        else:
            header = f"👨‍🏫 **{_md_esc(dept_label)}** — Faculty Staff Directory"
        if page is not None and total is not None and total > 0:
            header += f"  ({page + 1}/{total})"
        lines.append(header)
        lines.append("")

    if lang == "ar":
        lines.extend(
            [
                "👨‍🏫 **الاسم:**",
                _md_esc(getattr(prof, "name", "")),
                "🏛️ **القسم:**",
                _md_esc(getattr(prof, "department", "")),
                "🚪 **المكتب:**",
                _md_esc(fields.get("office", "")),
                "🕒 **المواعيد:**",
                _md_esc(fields.get("hours", "")),
                "📍 **التواجد:**",
                _md_esc(fields.get("status", "")),
            ]
        )
    else:
        lines.extend(
            [
                "👨‍🏫 **Name:**",
                _md_esc(getattr(prof, "name", "")),
                "🏛️ **Department:**",
                _md_esc(getattr(prof, "department", "")),
                "🚪 **Office:**",
                _md_esc(fields.get("office", "")),
                "🕒 **Hours:**",
                _md_esc(fields.get("hours", "")),
                "📍 **Status:**",
                _md_esc(fields.get("status", "")),
            ]
        )

    return "\n".join(lines)


# Backward-compatible alias used by older imports.
format_faculty_card_html = format_faculty_card


def format_activity_card_text(
    activity: Any,
    participant_count: int,
    lang: str,
    *,
    joined: bool = False,
    page: int | None = None,
    total: int | None = None,
    category_title: str | None = None,
) -> str:
    """RTL-safe activity card using plain Markdown (no monospace/code blocks)."""
    name = getattr(activity, "name", "Activity")
    schedule = getattr(activity, "schedule", None) or ("غير محدد" if lang == "ar" else "TBA")
    location = getattr(activity, "location", None) or ("غير محدد" if lang == "ar" else "TBA")
    description = getattr(activity, "description", None) or ""

    lines: list[str] = []
    if category_title:
        header = f"⚽ **{_md_esc(category_title)}**"
        if page is not None and total is not None and total > 0:
            header += f"  ({page + 1}/{total})"
        lines.extend([header, ""])

    lines.extend([f"🏅 **{_md_esc(name)}**", ""])

    if lang == "ar":
        lines.extend(
            [
                "📅 **الموعد:**",
                _md_esc(schedule),
                "📍 **المكان:**",
                _md_esc(location),
                "👥 **المسجلين حالياً:**",
                str(participant_count),
                "📝 **الوصف:**",
                _md_esc(description),
            ]
        )
        if joined:
            lines.extend(["", "✅ **أنت مسجل في هذا النشاط**"])
        return "\n".join(lines)

    lines.extend(
        [
            "📅 **Schedule:**",
            _md_esc(schedule),
            "📍 **Location:**",
            _md_esc(location),
            "👥 **Registered now:**",
            str(participant_count),
            "📝 **About:**",
            _md_esc(description),
        ]
    )
    if joined:
        lines.extend(["", "✅ **You are registered for this activity**"])
    return "\n".join(lines)


# Parse mode for college-service cards (faculty + activities).
COLLEGE_CARD_PARSE_MODE = "Markdown"


def save_professor_message(
    db,
    *,
    prof_target_id: str,
    student_id: int | None,
    student_name: str,
    student_telegram_id: int,
    category: str,
    message_text: str,
    lang: str = "ar",
) -> tuple[bool, str, dict[str, Any] | None]:
    """
    Persist a structured inbox message for the professor.

    Returns (success, reason_code, saved_doc_or_none).
    """
    if category not in MESSAGE_CATEGORIES:
        return False, "invalid_category", None

    if not message_text or not message_text.strip():
        return False, "empty_message", None

    faculty = find_faculty_by_target_id(prof_target_id)
    professor_email = getattr(faculty, "email", None) if faculty else None
    professor_name = getattr(faculty, "name", None) if faculty else None
    professor_mongo_id = resolve_professor_mongo_id(db, prof_target_id)

    since = (_utcnow() - timedelta(hours=1)).isoformat()
    try:
        recent = db.professor_messages.count_documents(
            {
                "student_telegram_id": student_telegram_id,
                "prof_target_id": str(prof_target_id),
                "category": category,
                "status": "pending",
                "timestamp": {"$gte": since},
            }
        )
        if recent > 0:
            return False, "rate_limited", None
    except Exception:
        pass

    doc = {
        "message_id": str(uuid.uuid4()),
        "prof_target_id": str(prof_target_id),
        "professor_mongo_id": professor_mongo_id,
        "professor_email": professor_email,
        "professor_name": professor_name,
        "student_id": student_id,
        "student_name": student_name,
        "student_telegram_id": student_telegram_id,
        "category": category,
        "category_label_ar": MESSAGE_CATEGORIES[category]["ar"],
        "category_label_en": MESSAGE_CATEGORIES[category]["en"],
        "message_text": message_text.strip(),
        "status": "pending",
        "professor_response": None,
        "timestamp": _utcnow().isoformat(),
    }

    try:
        print(f"DEBUG INSERT: email='{professor_email}', target_id='{prof_target_id}', status='pending'")
        db.professor_messages.insert_one(doc)
        doc.pop("_id", None)
        return True, "saved", doc
    except Exception as exc:
        logger.error("Failed to save professor message: %s", exc)
        return False, "error", None


def _resolve_prof_target_ids_for_professor(professor_doc: dict) -> list[str]:
    """Map a logged-in professor document to faculty-directory target IDs."""
    ids: list[str] = []
    email = (professor_doc.get("email") or "").strip().lower()

    if professor_doc.get("faculty_id") is not None:
        ids.append(str(professor_doc["faculty_id"]))

    if email:
        for prof in _all_mock_faculty():
            prof_email = (getattr(prof, "email", None) or "").strip().lower()
            if prof_email == email:
                ids.append(str(prof.id))

        try:
            from app.db.mysql_db import FacultyMember, SessionLocal

            session = SessionLocal()
            try:
                rows = session.query(FacultyMember).filter(
                    FacultyMember.email.ilike(email)
                ).all()
                for row in rows:
                    ids.append(str(row.id))
            finally:
                session.close()
        except Exception:
            pass

    return list(dict.fromkeys(ids))


def _professor_inbox_query(professor_doc: dict) -> dict[str, Any]:
    email = (professor_doc.get("email") or "").strip()
    email_lower = email.lower()
    professor_id = professor_doc.get("professor_id")
    clauses: list[dict[str, Any]] = []

    if professor_id is not None:
        clauses.append({"professor_mongo_id": professor_id})

    if email_lower:
        clauses.append({"professor_email": {"$regex": f"^{re.escape(email_lower.split('@')[0])}@", "$options": "i"}})

    for target_id in _resolve_prof_target_ids_for_professor(professor_doc):
        clauses.append({"prof_target_id": str(target_id)})

    if not clauses:
        return {"professor_mongo_id": -1}
    return {"$or": clauses}


def get_professor_inbox_query(professor_doc: dict) -> dict[str, Any]:
    """Public helper for inbox query criteria (used by handlers for debug logging)."""
    return _professor_inbox_query(professor_doc)


def clear_pending_professor_message(
    db,
    *,
    prof_target_id: str,
    student_telegram_id: int,
    category: str,
) -> int:
    """Cancel pending inbox messages for a student/professor/category trio."""
    if category not in MESSAGE_CATEGORIES:
        return 0
    try:
        result = db.professor_messages.update_many(
            {
                "student_telegram_id": student_telegram_id,
                "prof_target_id": str(prof_target_id),
                "category": category,
                "status": "pending",
            },
            {
                "$set": {
                    "status": "cancelled",
                    "professor_response": "cancelled_by_student",
                    "responded_at": _utcnow().isoformat(),
                }
            },
        )
        return int(result.modified_count)
    except Exception as exc:
        logger.error("Failed to clear pending professor message: %s", exc)
        return 0


def get_grouped_inbox_messages(db, professor_doc: dict) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {
        key: [] for key in MESSAGE_CATEGORIES
    }
    logged_in_email = (professor_doc.get("email") or "").strip()
    logged_in_id = professor_doc.get("professor_id")
    print(f"DEBUG FETCH: searching for email='{logged_in_email}' OR target_id='{logged_in_id}' with status='pending'")
    try:
        cursor = db.professor_messages.find(_professor_inbox_query(professor_doc)).sort(
            "timestamp", -1
        )
        for doc in cursor:
            category = doc.get("category", "scientific")
            if category not in grouped:
                grouped[category] = []
            grouped[category].append(doc)
    except Exception as exc:
        logger.error("Failed to load professor inbox: %s", exc)
    return grouped


def apply_professor_message_action(
    db,
    message_id: str,
    action: str,
    professor_doc: dict,
) -> tuple[bool, dict[str, Any] | None]:
    if action not in PROFESSOR_INBOX_ACTIONS:
        return False, None

    try:
        doc = db.professor_messages.find_one(
            {"message_id": message_id, **_professor_inbox_query(professor_doc)}
        )
        if not doc:
            return False, None

        status = PROFESSOR_INBOX_ACTIONS[action]["status"]
        db.professor_messages.update_one(
            {"message_id": message_id},
            {
                "$set": {
                    "status": status,
                    "professor_response": action,
                    "responded_at": _utcnow().isoformat(),
                }
            },
        )
        doc["status"] = status
        doc["professor_response"] = action
        return True, doc
    except Exception as exc:
        logger.error("Failed to apply professor inbox action: %s", exc)
        return False, None
