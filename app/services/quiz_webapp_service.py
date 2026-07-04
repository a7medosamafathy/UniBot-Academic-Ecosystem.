"""
Telegram Mini App quiz submission and grading helpers.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database

from app.services import grading_service

logger = logging.getLogger(__name__)

WEBAPP_POLL_PREFIX = "webapp_q"


class QuizAttemptLockedError(Exception):
    """Raised when a student tries to reopen a submitted or anti-cheat locked quiz."""


def _result_marked_cheated(result: dict) -> bool:
    if result.get("cheated"):
        return True
    if str(result.get("status", "")).strip().lower() == "cheated":
        return True
    return str(result.get("submit_reason", "")).strip().lower() == "cheating_detected"


def is_quiz_attempt_locked(db: Database, quiz_id: str, student_id: int) -> bool:
    """True if this student may not start or resume the Mini App quiz."""
    student = db.students.find_one({"student_id": int(student_id)})
    if not student:
        return False

    telegram_id = student.get("telegram_id")
    if telegram_id is None:
        return False

    clean_quiz_id = normalize_quiz_id(quiz_id)
    results = list(db.quiz_results.find({
        "quiz_id": clean_quiz_id,
        "telegram_id": telegram_id,
    }))
    if not results:
        return False

    if any(_result_marked_cheated(r) for r in results):
        return True

    try:
        quiz = db.prof_quizzes.find_one({"_id": parse_quiz_object_id(clean_quiz_id)})
    except ValueError:
        return False
    if not quiz:
        return False

    questions = quiz.get("questions") or []
    if not questions:
        return False

    expected_polls = [webapp_poll_id(i) for i in range(len(questions))]
    return quiz_already_completed(db, clean_quiz_id, int(telegram_id), expected_polls)


def normalize_quiz_id(quiz_id: str) -> str:
    """Strip whitespace; accept raw MongoDB id strings without regex validation."""
    return str(quiz_id or "").strip()


def parse_quiz_object_id(quiz_id: str) -> ObjectId:
    """Parse a quiz id for MongoDB lookup; raise ValueError when invalid."""
    cleaned = normalize_quiz_id(quiz_id)
    if not cleaned:
        raise ValueError("Quiz not found")
    try:
        return ObjectId(cleaned)
    except (InvalidId, TypeError):
        raise ValueError("Quiz not found") from None


def webapp_poll_id(question_index: int) -> str:
    return f"{WEBAPP_POLL_PREFIX}{question_index}"


def ensure_webapp_poll_ids(db: Database, quiz: dict) -> list[str]:
    """Register synthetic poll_ids for web-app quizzes so gradebook sync works."""
    quiz_id = str(quiz["_id"])
    questions = quiz.get("questions") or []
    existing = list(quiz.get("poll_ids") or [])
    needed = [webapp_poll_id(i) for i in range(len(questions))]
    missing = [pid for pid in needed if pid not in existing]
    if missing:
        db.prof_quizzes.update_one(
            {"_id": quiz["_id"]},
            {"$push": {"poll_ids": {"$each": missing}}},
        )
        existing.extend(missing)
    return needed or existing


def quiz_already_completed(db: Database, quiz_id: str, telegram_id: int, poll_ids: list[str]) -> bool:
    if not poll_ids:
        return False
    answered = db.quiz_results.count_documents({
        "quiz_id": quiz_id,
        "telegram_id": telegram_id,
        "poll_id": {"$in": poll_ids},
    })
    return answered >= len(poll_ids)


def get_quiz_for_student(db: Database, quiz_id: str, student_id: int) -> dict:
    """Return quiz payload for Mini App (no correct answers exposed)."""
    try:
        quiz = db.prof_quizzes.find_one({"_id": parse_quiz_object_id(quiz_id)})
    except ValueError:
        quiz = None
    if not quiz:
        raise ValueError("Quiz not found")

    student = db.students.find_one({"student_id": student_id})
    if not student:
        raise ValueError("Student not found")

    if is_quiz_attempt_locked(db, quiz_id, student_id):
        raise QuizAttemptLockedError("Quiz already submitted or locked.")

    questions = []
    for i, q in enumerate(quiz.get("questions") or []):
        questions.append({
            "question_index": i,
            "question": q.get("question", ""),
            "options": list(q.get("options") or []),
        })

    return {
        "quiz_id": normalize_quiz_id(quiz_id),
        "title": quiz.get("title", "Quiz"),
        "course_code": quiz.get("course_code", ""),
        "duration_minutes": quiz.get("duration_minutes"),
        "question_count": len(questions),
        "questions": questions,
        "student_id": student_id,
        "telegram_id": student.get("telegram_id"),
    }


def process_quiz_submit(
    db: Database,
    student_id: int,
    quiz_id: str,
    answers: list[dict[str, Any]],
    reason: str = "completed",
) -> dict:
    """
    Record Mini App quiz answers, finalize attempt, sync gradebook.

    If reason is ``cheating_detected``, the entire quiz is scored as 0 (no partial credit).
    """
    try:
        quiz = db.prof_quizzes.find_one({"_id": parse_quiz_object_id(quiz_id)})
    except ValueError:
        quiz = None
    if not quiz:
        raise ValueError("Quiz not found")

    student = db.students.find_one({"student_id": int(student_id)})
    if not student:
        raise ValueError("Student not found")

    telegram_id = student.get("telegram_id")
    if telegram_id is None:
        raise ValueError("Student Telegram account not linked")

    questions = quiz.get("questions") or []
    if not questions:
        raise ValueError("Quiz has no questions")

    poll_ids = ensure_webapp_poll_ids(db, quiz)
    if quiz_already_completed(db, quiz_id, telegram_id, poll_ids):
        raise ValueError("Quiz already submitted and locked")

    answer_map: dict[int, int] = {}
    for item in answers or []:
        try:
            q_idx = int(item.get("question_index"))
            opt = int(item.get("option_id"))
        except (TypeError, ValueError):
            continue
        answer_map[q_idx] = opt

    cheating = (reason or "").strip().lower() == "cheating_detected"
    attempt_status = "Cheated" if cheating else "Completed"
    now = datetime.utcnow().isoformat()
    from app.services.grading_service import lookup_registered_student_name
    student_name = lookup_registered_student_name(db, student_id=student_id)

    for i, q in enumerate(questions):
        poll_id = webapp_poll_id(i)
        correct_idx = q.get("correct_index", q.get("correct_option_index", 0))

        if cheating:
            # Absolute zero: no partial credit for answers given before detection.
            option_id = -1
            is_correct = False
        elif i in answer_map:
            option_id = answer_map[i]
            is_correct = option_id == correct_idx
        else:
            option_id = -1
            is_correct = False

        db.quiz_results.update_one(
            {
                "quiz_id": quiz_id,
                "telegram_id": telegram_id,
                "poll_id": poll_id,
            },
            {"$set": {
                "quiz_id": quiz_id,
                "course_code": quiz.get("course_code", ""),
                "telegram_id": telegram_id,
                "student_id": student_id,
                "student_name": student_name,
                "poll_id": poll_id,
                "question_index": i,
                "option_id": option_id,
                "is_correct": is_correct,
                "answered_at": now,
                "submit_reason": reason,
                "status": attempt_status,
                "cheated": cheating,
                "delivery_mode": "webapp",
            }},
            upsert=True,
        )

    quiz = db.prof_quizzes.find_one({"_id": quiz["_id"]}) or quiz
    quiz_sync = grading_service.sync_quiz_completion_to_gradebook(
        db,
        quiz,
        telegram_id,
        student_name=student_name,
    )

    correct = 0 if cheating else sum(
        1 for i in range(len(questions))
        if db.quiz_results.find_one({
            "quiz_id": quiz_id,
            "telegram_id": telegram_id,
            "poll_id": webapp_poll_id(i),
            "is_correct": True,
        })
    )

    return {
        "status": "submitted",
        "reason": reason,
        "attempt_status": attempt_status,
        "cheated": cheating,
        "correct": correct,
        "total": len(questions),
        "quiz_sync": quiz_sync,
        "locked": True,
        "final_score": correct,
    }
