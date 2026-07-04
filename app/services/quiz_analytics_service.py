"""
Quiz analytics aggregation with per-student deduplication.
"""

from __future__ import annotations

from typing import Any, Optional

from pymongo.database import Database

from app.services.quiz_webapp_service import WEBAPP_POLL_PREFIX


def _student_key(result: dict) -> Any:
    if result.get("student_id") is not None:
        return ("student_id", result["student_id"])
    if result.get("telegram_id") is not None:
        return ("telegram_id", result["telegram_id"])
    return None


def resolve_question_index(quiz: dict, poll_id: Optional[str]) -> Optional[int]:
    """Map a poll_id to its question index for native and web-app quizzes."""
    if not poll_id:
        return None

    if poll_id.startswith(WEBAPP_POLL_PREFIX):
        try:
            return int(poll_id[len(WEBAPP_POLL_PREFIX):])
        except ValueError:
            return None

    questions = quiz.get("questions") or []
    num_questions = len(questions)
    poll_ids = quiz.get("poll_ids") or []
    if poll_id not in poll_ids or num_questions == 0:
        return None

    global_idx = poll_ids.index(poll_id)
    return global_idx % num_questions


def _dedupe_quiz_results(quiz: dict, results: list[dict]) -> list[dict]:
    """
    Keep the latest answer per student per question.

    Prevents duplicate counts when submit/answer endpoints are triggered more than once.
    """
    latest: dict[tuple, dict] = {}
    for result in results:
        sk = _student_key(result)
        if sk is None:
            continue

        q_idx = result.get("question_index")
        if q_idx is None:
            q_idx = resolve_question_index(quiz, result.get("poll_id"))
        if q_idx is None:
            continue

        try:
            q_idx = int(q_idx)
        except (TypeError, ValueError):
            continue

        key = (sk, q_idx)
        existing = latest.get(key)
        if not existing or (result.get("answered_at") or "") >= (existing.get("answered_at") or ""):
            latest[key] = result

    return list(latest.values())


def _question_points(question: dict) -> float:
    """Points awarded for one correct answer; defaults to 1 per question."""
    for key in ("points", "weight", "score"):
        value = question.get(key)
        if value is not None:
            try:
                points = float(value)
                if points >= 0:
                    return points
            except (TypeError, ValueError):
                continue
    return 1.0


def _total_possible_score(questions: list[dict]) -> float:
    if not questions:
        return 0.0
    return round(sum(_question_points(q) for q in questions), 2)


def _estimate_difficulty(average_score: float, total_possible: float) -> tuple[str, float]:
    """Return (difficulty_label, average_percentage)."""
    if total_possible <= 0:
        return "N/A", 0.0

    percentage = (average_score / total_possible) * 100
    if percentage >= 80:
        difficulty = "Easy 🟢"
    elif percentage >= 50:
        difficulty = "Medium 🟡"
    else:
        difficulty = "Hard 🔴"

    return difficulty, round(percentage, 1)


def build_quiz_analytics(db: Database, quiz: dict) -> dict:
    """Build analytics payload for a professor quiz."""
    quiz_id = str(quiz["_id"])
    questions = quiz.get("questions") or []
    raw_results = list(db.quiz_results.find({"quiz_id": quiz_id}))
    results = _dedupe_quiz_results(quiz, raw_results)

    participants: set[Any] = set()
    for result in results:
        sk = _student_key(result)
        if sk is not None:
            participants.add(sk)

    analytics: dict[str, Any] = {
        "title": quiz.get("title", "Quiz"),
        "total_responses": len(participants),
        "questions": [],
    }

    for i, question in enumerate(questions):
        q_results = []
        for result in results:
            q_idx = result.get("question_index")
            if q_idx is None:
                q_idx = resolve_question_index(quiz, result.get("poll_id"))
            try:
                if int(q_idx) == i:
                    q_results.append(result)
            except (TypeError, ValueError):
                continue

        total_q_responses = len(q_results)
        correct_count = sum(1 for r in q_results if r.get("is_correct"))
        incorrect_count = total_q_responses - correct_count
        correct_percentage = (
            (correct_count / total_q_responses * 100) if total_q_responses > 0 else 0.0
        )

        options_stats = []
        for opt_idx, opt_text in enumerate(question.get("options") or []):
            opt_count = sum(
                1 for r in q_results
                if r.get("option_id") == opt_idx and int(r.get("option_id", -1)) >= 0
            )
            opt_pct = (opt_count / total_q_responses * 100) if total_q_responses > 0 else 0.0
            options_stats.append({
                "option_text": opt_text,
                "count": opt_count,
                "percentage": round(opt_pct, 1),
            })

        analytics["questions"].append({
            "question_text": question.get("question"),
            "total_responses": total_q_responses,
            "correct_responses": correct_count,
            "incorrect_responses": incorrect_count,
            "correct_percentage": round(correct_percentage, 1),
            "options": options_stats,
        })

    student_scores: dict[Any, int] = {}
    for result in results:
        sk = _student_key(result)
        if sk is None:
            continue
        if sk not in student_scores:
            student_scores[sk] = 0
        if result.get("is_correct"):
            student_scores[sk] += 1

    scores = list(student_scores.values())
    total_possible = _total_possible_score(questions)
    average_score = round(sum(scores) / len(scores), 2) if scores else 0.0
    difficulty, average_pct = _estimate_difficulty(average_score, total_possible)

    analytics["total_possible_score"] = total_possible
    analytics["average_score"] = average_score
    analytics["average_score_percentage"] = average_pct
    analytics["estimated_difficulty"] = difficulty
    analytics["highest_score"] = max(scores) if scores else 0
    analytics["lowest_score"] = min(scores) if scores else 0

    return analytics
