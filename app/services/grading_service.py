"""
Business logic for attendance & grading, syncing MongoDB with Excel gradebooks.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from bson.objectid import ObjectId
from pymongo.database import Database

from app.services.excel_manager import excel_manager, quiz_column_header

logger = logging.getLogger(__name__)


def registered_student_name(
    student: Optional[dict],
    fallback: Optional[str] = None,
) -> str:
    """Return the MongoDB registered name; never prefer Telegram display nicknames."""
    if student:
        name = student.get("full_name_en") or student.get("full_name_ar")
        if name:
            return str(name).strip()
    return (fallback or "").strip()


def lookup_registered_student_name(
    db: Database,
    *,
    telegram_id: Optional[int] = None,
    student_id: Optional[int] = None,
    academic_code: Optional[str] = None,
) -> str:
    """
    Fresh lookup from ``students`` collection for Excel gradebook rows.
    Never reads ``quiz_results`` or other cached Telegram display names.
    """
    student_record: Optional[dict] = None
    if telegram_id is not None:
        student_record = db.students.find_one({"telegram_id": telegram_id})
    if not student_record and student_id is not None:
        student_record = db.students.find_one({"student_id": student_id})
    if not student_record and academic_code:
        student_record = db.students.find_one({"academic_code": str(academic_code).strip()})

    name = registered_student_name(student_record)
    return name or "Unknown User"


def resolve_gradebook_row_name(db: Database, student_id_cell: str) -> str:
    """Resolve a gradebook row's registered name from the Student ID cell value."""
    sid = str(student_id_cell or "").strip()
    if not sid:
        return "Unknown User"

    name = lookup_registered_student_name(db, academic_code=sid)
    if name != "Unknown User":
        return name

    try:
        name = lookup_registered_student_name(db, student_id=int(sid))
        if name != "Unknown User":
            return name
    except (TypeError, ValueError):
        pass

    try:
        tid = int(float(sid))
        name = lookup_registered_student_name(db, telegram_id=tid)
        if name != "Unknown User":
            return name
    except (TypeError, ValueError):
        pass

    return "Unknown User"


def apply_registered_names_to_gradebook_sheet(db: Database, ws) -> int:
    """Rewrite Student Name cells from MongoDB; returns count of rows updated."""
    from app.services.excel_manager import STUDENT_ID_COL, STUDENT_NAME_COL

    updated = 0
    for row in range(2, ws.max_row + 1):
        sid = str(ws.cell(row=row, column=STUDENT_ID_COL).value or "").strip()
        if not sid:
            continue

        real_name = resolve_gradebook_row_name(db, sid)
        if real_name == "Unknown User":
            continue

        current = str(ws.cell(row=row, column=STUDENT_NAME_COL).value or "").strip()
        if current != real_name:
            ws.cell(row=row, column=STUDENT_NAME_COL, value=real_name)
            updated += 1

    return updated


def export_attendance_gradebook_bytes(db: Database, course_code: str):
    """Export the live attendance gradebook with registered names and per-quiz cheat cell styles."""
    import openpyxl
    from io import BytesIO

    from app.services.excel_manager import _lock_for, excel_manager
    from app.services.quiz_gradebook_export import apply_course_gradebook_quiz_cheat_cell_styles

    path = excel_manager.path_for(course_code)
    if not path.is_file():
        raise FileNotFoundError(f"Gradebook not found for {course_code}")

    lock = _lock_for(course_code)
    with lock:
        wb = openpyxl.load_workbook(path)
        ws = wb.active
        apply_registered_names_to_gradebook_sheet(db, ws)
        apply_course_gradebook_quiz_cheat_cell_styles(db, course_code, ws)
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        wb.close()
        return buffer


def enrich_roster_with_registered_names(db: Database, roster: list[dict]) -> list[dict]:
    """Replace roster display names with MongoDB registered names when available."""
    enriched: list[dict] = []
    for entry in roster:
        sid = str(entry.get("student_id", "")).strip()
        db_student_id = entry.get("db_student_id")
        if db_student_id is None and sid:
            record = db.students.find_one({"academic_code": sid})
            if record:
                db_student_id = record.get("student_id")

        real_name = lookup_registered_student_name(
            db,
            student_id=db_student_id,
            academic_code=sid or None,
        )
        enriched.append({
            **entry,
            "student_id": sid,
            "db_student_id": db_student_id,
            "name": real_name if real_name != "Unknown User" else entry.get("name", ""),
        })
    return enriched


def refresh_gradebook_student_names(db: Database, course_code: str) -> None:
    """Rewrite the live workbook Student Name column from MongoDB before export."""
    import openpyxl
    from app.services.excel_manager import (
        _atomic_save,
        _lock_for,
        excel_manager,
    )

    path = excel_manager.path_for(course_code)
    if not path.is_file():
        return

    lock = _lock_for(course_code)
    with lock:
        wb = openpyxl.load_workbook(path)
        ws = wb.active
        changed = apply_registered_names_to_gradebook_sheet(db, ws) > 0
        if changed:
            _atomic_save(wb, path)
        wb.close()


def get_course_roster(db: Database, course_code: str) -> list[dict]:
    """Return roster rows as {name, student_id} for Excel and grading."""
    roster_doc = db.course_rosters.find_one({"course_code": course_code})
    if roster_doc and roster_doc.get("students"):
        return enrich_roster_with_registered_names(db, roster_doc["students"])

    course = db.courses.find_one({"course_code": course_code})
    if not course:
        return []

    enrollments = list(db.enrollments.find({"course_id": course["course_id"]}))
    student_ids = [e["student_id"] for e in enrollments]
    students = list(db.students.find({"student_id": {"$in": student_ids}}))
    return enrich_roster_with_registered_names(
        db,
        [
            {
                "name": s["full_name_en"],
                "student_id": s.get("academic_code", str(s["student_id"])),
                "db_student_id": s["student_id"],
            }
            for s in students
        ],
    )


def get_grading_config(db: Database, course_code: str) -> Optional[dict]:
    return db.attendance_gradebook_config.find_one({"course_code": course_code})


def get_points_per_lecture(config: dict) -> float:
    if config.get("attendance_points_per_lecture") is not None:
        return float(config["attendance_points_per_lecture"])
    return float(config.get("mark_per_lecture", 0.0))


_points_per_lecture = get_points_per_lecture


def configure_course_grading(
    db: Database,
    professor_id: int,
    course_code: str,
    total_lectures: int,
    attendance_points_per_lecture: float,
) -> dict:
    """
    Persist professor grading configuration, update the Course document,
    and initialize the live Excel gradebook.
    """
    if total_lectures <= 0:
        raise ValueError("total_lectures must be positive")
    if attendance_points_per_lecture < 0:
        raise ValueError("attendance_points_per_lecture cannot be negative")

    total_marks = round(attendance_points_per_lecture * total_lectures, 4)
    now = datetime.utcnow().isoformat()

    config_doc = {
        "course_code": course_code,
        "professor_id": professor_id,
        "total_lectures": total_lectures,
        "attendance_points_per_lecture": attendance_points_per_lecture,
        "total_marks": total_marks,
        "mark_per_lecture": attendance_points_per_lecture,
        "updated_at": now,
        "excel_path": str(excel_manager.path_for(course_code)),
    }
    db.attendance_gradebook_config.update_one(
        {"course_code": course_code},
        {"$set": config_doc},
        upsert=True,
    )

    db.courses.update_one(
        {"course_code": course_code},
        {
            "$set": {
                "attendance_points_per_lecture": attendance_points_per_lecture,
                "total_lectures": total_lectures,
            }
        },
    )

    roster = get_course_roster(db, course_code)
    excel_manager.initialize_gradebook(
        course_code=course_code,
        students=roster,
        total_lectures=total_lectures,
        attendance_points_per_lecture=attendance_points_per_lecture,
        quiz_headers=get_quiz_column_headers(db, course_code),
    )

    logger.info(
        "Configured grading course=%s lectures=%s points_per_lecture=%s",
        course_code,
        total_lectures,
        attendance_points_per_lecture,
    )
    return config_doc


def get_total_attendance_marks(config: dict) -> float:
    """Maximum attendance points achievable across all lectures."""
    if config.get("total_marks") is not None:
        return float(config["total_marks"])
    total_lectures = int(config.get("total_lectures") or 0)
    return round(_points_per_lecture(config) * total_lectures, 4)


def suggest_lecture_number(db: Database, course_code: str) -> int:
    """Suggest the next lecture index (first gap, else last session + 1)."""
    config = get_grading_config(db, course_code)
    total_lectures = int(config.get("total_lectures") or 0) if config else 0

    used = {
        int(s["lecture_number"])
        for s in db.attendance_sessions.find({"course_code": course_code})
        if s.get("lecture_number") is not None
    }

    if total_lectures > 0:
        for n in range(1, total_lectures + 1):
            if n not in used:
                return n
        return total_lectures

    if used:
        return max(used) + 1
    return 1


def assign_lecture_number(db: Database, course_code: str) -> int:
    """Assign the next lecture index for a newly opened attendance session."""
    return suggest_lecture_number(db, course_code)


def resolve_session_lecture_number(
    db: Database,
    course_code: str,
    lecture_number: Optional[int] = None,
) -> int:
    """Validate professor-selected lecture number or fall back to suggestion."""
    if lecture_number is None:
        return suggest_lecture_number(db, course_code)

    lecture_number = int(lecture_number)
    if lecture_number <= 0:
        raise ValueError("lecture_number must be a positive integer")

    config = get_grading_config(db, course_code)
    total_lectures = int(config.get("total_lectures") or 0) if config else 0
    if total_lectures > 0 and lecture_number > total_lectures:
        raise ValueError(
            f"Lecture {lecture_number} exceeds configured total lectures ({total_lectures})."
        )
    return lecture_number


def get_lecture_session_options(db: Database, course_code: str) -> dict:
    """Options for the professor lecture picker when opening attendance."""
    config = get_grading_config(db, course_code)
    suggested = suggest_lecture_number(db, course_code)
    total_lectures = int(config.get("total_lectures") or 0) if config else 0
    points_per_lecture = _points_per_lecture(config) if config else None
    total_marks = get_total_attendance_marks(config) if config else None

    quick_picks: list[int] = []
    if total_lectures > 0:
        for n in range(max(1, suggested - 1), min(total_lectures, suggested + 2) + 1):
            if n not in quick_picks:
                quick_picks.append(n)
    else:
        quick_picks = [max(1, suggested - 1), suggested, suggested + 1]

    return {
        "course_code": course_code,
        "suggested_lecture": suggested,
        "total_lectures": total_lectures,
        "has_grading_config": bool(config),
        "attendance_points_per_lecture": points_per_lecture,
        "total_attendance_marks": total_marks,
        "quick_pick_lectures": quick_picks[:5],
    }


def get_quiz_column_headers(db: Database, course_code: str) -> list[str]:
    """Return ordered Excel column headers for all quizzes in a course."""
    quizzes = list(db.prof_quizzes.find({"course_code": course_code}).sort("created_at", 1))
    return [quiz_column_header(str(q["_id"]), q.get("title", "")) for q in quizzes]


def _initialize_course_gradebook(db: Database, course_code: str, config: dict) -> None:
    roster = get_course_roster(db, course_code)
    excel_manager.initialize_gradebook(
        course_code=course_code,
        students=roster,
        total_lectures=config.get("total_lectures", 0),
        attendance_points_per_lecture=_points_per_lecture(config),
        quiz_headers=get_quiz_column_headers(db, course_code),
    )


def upsert_student_grades(
    db: Database,
    student_id: int,
    course_code: str,
    **fields,
) -> None:
    payload = {k: v for k, v in fields.items() if v is not None}
    if not payload:
        return
    payload["updated_at"] = datetime.utcnow().isoformat()
    db.student_grades.update_one(
        {"student_id": student_id, "course_code": course_code},
        {"$set": {"student_id": student_id, "course_code": course_code, **payload}},
        upsert=True,
    )


def upsert_quiz_grade(
    db: Database,
    student_id: int,
    course_code: str,
    quiz_id: str,
    score: float,
) -> None:
    """Store a per-quiz score without overwriting other quiz grades."""
    safe_quiz_id = str(quiz_id)
    db.student_grades.update_one(
        {"student_id": student_id, "course_code": course_code},
        {
            "$set": {
                "student_id": student_id,
                "course_code": course_code,
                f"grades.quizzes.{safe_quiz_id}": float(score),
                "updated_at": datetime.utcnow().isoformat(),
            }
        },
        upsert=True,
    )
    doc = db.student_grades.find_one({"student_id": student_id, "course_code": course_code})
    quiz_scores = (doc.get("grades") or {}).get("quizzes") or {}
    quiz_total = round(sum(float(v) for v in quiz_scores.values()), 2)
    db.student_grades.update_one(
        {"student_id": student_id, "course_code": course_code},
        {"$set": {"quiz_total_score": quiz_total}},
    )


def sync_attendance_to_gradebook(
    db: Database,
    student: dict,
    course_code: str,
    session: dict,
) -> Optional[dict]:
    """
    After a successful attendance mark, update MongoDB student_grades and Excel.
    Returns sync metadata or None if gradebook is not configured.
    """
    config = get_grading_config(db, course_code)
    if not config:
        logger.warning("Attendance marked but no grading config for course=%s", course_code)
        return None

    lecture_number = session.get("lecture_number")
    if not lecture_number:
        lecture_number = assign_lecture_number(db, course_code)

    points = _points_per_lecture(config)
    student_id_display = student.get("academic_code", str(student["student_id"]))
    student_name = lookup_registered_student_name(
        db,
        student_id=student.get("student_id"),
        telegram_id=student.get("telegram_id"),
        academic_code=student_id_display,
    )

    try:
        attendance_total = excel_manager.update_lecture_attendance(
            course_code=course_code,
            student_id=student_id_display,
            student_name=student_name,
            lecture_number=lecture_number,
            points=points,
        )
    except FileNotFoundError:
        _initialize_course_gradebook(db, course_code, config)
        attendance_total = excel_manager.update_lecture_attendance(
            course_code=course_code,
            student_id=student_id_display,
            student_name=student_name,
            lecture_number=lecture_number,
            points=points,
        )

    total_marks = get_total_attendance_marks(config)
    attendance_pct = (
        round((attendance_total / total_marks) * 100, 2) if total_marks > 0 else None
    )

    upsert_student_grades(
        db,
        student_id=student["student_id"],
        course_code=course_code,
        attendance_score=attendance_total,
        attendance_percentage=attendance_pct,
    )

    return {
        "lecture_number": lecture_number,
        "points_awarded": points,
        "attendance_score": attendance_total,
        "total_attendance_marks": total_marks,
        "attendance_percentage": attendance_pct,
    }


def calculate_quiz_score(db: Database, quiz_id: str, telegram_id: int) -> Optional[dict]:
    """Return {correct, total, complete} for a student's quiz attempt."""
    try:
        quiz = db.prof_quizzes.find_one({"_id": ObjectId(quiz_id)})
    except Exception:
        return None
    if not quiz:
        return None

    poll_ids = quiz.get("poll_ids", [])
    total_questions = len(quiz.get("questions", []))
    if total_questions == 0:
        return None

    results = list(
        db.quiz_results.find(
            {"quiz_id": quiz_id, "telegram_id": telegram_id, "poll_id": {"$in": poll_ids}}
        )
    )
    answered_polls = {r["poll_id"] for r in results}
    complete = len(answered_polls) >= total_questions and total_questions > 0
    correct = sum(1 for r in results if r.get("is_correct"))
    return {"correct": correct, "total": total_questions, "complete": complete}


def sync_quiz_completion_to_gradebook(
    db: Database,
    quiz: dict,
    telegram_id: int,
    student_name: Optional[str] = None,
) -> Optional[dict]:
    """
    When a student finishes all quiz questions, write Quiz Score to Excel + MongoDB.
    """
    quiz_id = str(quiz["_id"])
    course_code = quiz["course_code"]
    poll_ids = quiz.get("poll_ids", [])
    total_questions = len(quiz.get("questions", []))
    if total_questions == 0:
        return None

    results = list(
        db.quiz_results.find(
            {"quiz_id": quiz_id, "telegram_id": telegram_id, "poll_id": {"$in": poll_ids}}
        )
    )
    answered_polls = {r["poll_id"] for r in results}
    if len(answered_polls) < total_questions:
        return None

    correct = sum(1 for r in results if r.get("is_correct"))
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        return None

    student_id_display = student.get("academic_code", str(student["student_id"]))
    display_name = lookup_registered_student_name(
        db,
        telegram_id=telegram_id,
        student_id=student.get("student_id"),
    )
    quiz_title = quiz.get("title", "")

    config = get_grading_config(db, course_code)
    if config and not excel_manager.exists(course_code):
        _initialize_course_gradebook(db, course_code, config)

    if excel_manager.exists(course_code):
        quiz_defs = [
            (str(q["_id"]), q.get("title", ""))
            for q in db.prof_quizzes.find({"course_code": course_code}).sort("created_at", 1)
        ]
        excel_manager.ensure_quiz_columns(course_code, quiz_defs)
        excel_manager.update_quiz_score(
            course_code=course_code,
            student_id=student_id_display,
            student_name=display_name,
            quiz_id=quiz_id,
            quiz_title=quiz_title,
            correct_count=correct,
            total_questions=total_questions,
        )

    upsert_quiz_grade(
        db,
        student_id=student["student_id"],
        course_code=course_code,
        quiz_id=quiz_id,
        score=float(correct),
    )

    return {
        "quiz_id": quiz_id,
        "correct": correct,
        "total": total_questions,
        "quiz_score": float(correct),
    }


def sync_assignment_grade_to_gradebook(
    db: Database,
    student: dict,
    course_code: str,
    grade: float,
) -> None:
    """Write assignment grade to Excel Assignment Score column and MongoDB."""
    student_id_display = student.get("academic_code", str(student["student_id"]))
    student_name = lookup_registered_student_name(
        db,
        student_id=student.get("student_id"),
        telegram_id=student.get("telegram_id"),
        academic_code=student_id_display,
    )

    config = get_grading_config(db, course_code)
    if config and not excel_manager.exists(course_code):
        _initialize_course_gradebook(db, course_code, config)

    if excel_manager.exists(course_code):
        excel_manager.update_assessment_score(
            course_code=course_code,
            student_id=student_id_display,
            student_name=student_name,
            column_name="Assignment Score",
            score=float(grade),
        )
        logger.info(
            "Assignment grade synced course=%s student=%s grade=%s",
            course_code,
            student_id_display,
            grade,
        )
