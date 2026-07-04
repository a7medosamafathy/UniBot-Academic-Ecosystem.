"""
Student Grades Portal — structured academic history for the Telegram Mini App.

Provides level → term → course scorecards with component breakdowns using the
university weight system (Quiz 10, Practical 15, Midterm 25, Final 50 = 100).
Uses rich mock data for levels 1–3; overlays real totals from MongoDB `grades`
when available for matching course codes.
"""

from __future__ import annotations

from typing import Any

from pymongo.database import Database

from app.db.telegram_lookup import find_student_doc, serialize_mongo_doc

# Fixed university grading weights (must sum to 100).
GRADE_WEIGHTS: dict[str, int] = {
    "quiz": 10,
    "practical": 15,
    "midterm": 25,
    "final": 50,
}


def score_to_letter(score: float) -> str:
    if score >= 97:
        return "A+"
    if score >= 93:
        return "A"
    if score >= 89:
        return "A-"
    if score >= 85:
        return "B+"
    if score >= 80:
        return "B"
    if score >= 75:
        return "B-"
    if score >= 70:
        return "C+"
    if score >= 65:
        return "C"
    if score >= 60:
        return "D+"
    if score >= 55:
        return "D"
    return "F"


def percentage_to_gpa_4_0(pct: float) -> float:
    """Map percentage average to a standard 4.0 GPA scale."""
    if pct >= 97:
        return 4.0
    if pct >= 93:
        return 4.0
    if pct >= 90:
        return 3.7
    if pct >= 87:
        return 3.3
    if pct >= 83:
        return 3.0
    if pct >= 80:
        return 2.7
    if pct >= 77:
        return 2.3
    if pct >= 73:
        return 2.0
    if pct >= 70:
        return 1.7
    if pct >= 67:
        return 1.3
    if pct >= 65:
        return 1.0
    if pct >= 60:
        return 0.7
    return 0.0


def _variance_factor(course_code: str, component: str) -> float:
    """Deterministic per-component variation (≈ ±4%) for realistic mock scores."""
    token = f"{course_code}:{component}"
    h = sum(ord(c) for c in token) % 9
    return 0.96 + (h * 0.01)


def _breakdown_from_total(total_pct: float, course_code: str = "") -> dict[str, dict[str, float | int]]:
    """
    Build weighted component scores that sum to the course total (out of 100).

    Weights: Quiz 10, Practical 15, Midterm 25, Final 50.
    Final is adjusted so quiz + practical + midterm + final == total_pct.
    """
    total_pct = round(min(max(float(total_pct), 0.0), 100.0), 1)
    ratio = total_pct / 100.0
    breakdown: dict[str, dict[str, float | int]] = {}
    accumulated = 0.0

    for key in ("quiz", "practical", "midterm"):
        maximum = GRADE_WEIGHTS[key]
        factor = _variance_factor(course_code, key)
        score = round(min(maximum * ratio * factor, maximum), 1)
        breakdown[key] = {"score": score, "max": maximum}
        accumulated += score

    final_max = GRADE_WEIGHTS["final"]
    final_score = round(min(max(total_pct - accumulated, 0.0), final_max), 1)
    breakdown["final"] = {"score": final_score, "max": final_max}
    return breakdown


def _build_gpa_bucket(percentage: float) -> dict[str, Any]:
    pct = round(percentage, 1)
    return {
        "percentage": pct,
        "scale_4_0": round(percentage_to_gpa_4_0(pct), 2),
        "letter_grade": score_to_letter(pct),
    }


def _course(
    code: str,
    name_en: str,
    name_ar: str,
    total: float,
    *,
    quiz: float | None = None,
    midterm: float | None = None,
    practical: float | None = None,
    final: float | None = None,
) -> dict[str, Any]:
    if all(v is not None for v in (quiz, midterm, practical, final)):
        breakdown = {
            "quiz": {"score": round(quiz, 1), "max": GRADE_WEIGHTS["quiz"]},
            "practical": {"score": round(practical, 1), "max": GRADE_WEIGHTS["practical"]},
            "midterm": {"score": round(midterm, 1), "max": GRADE_WEIGHTS["midterm"]},
            "final": {"score": round(final, 1), "max": GRADE_WEIGHTS["final"]},
        }
        total = round(
            sum(float(breakdown[k]["score"]) for k in breakdown),
            1,
        )
    else:
        breakdown = _breakdown_from_total(total, code)
        total = round(sum(float(breakdown[k]["score"]) for k in breakdown), 1)

    return {
        "code": code,
        "name_en": name_en,
        "name_ar": name_ar,
        "total_score": total,
        "letter_grade": score_to_letter(total),
        "breakdown": breakdown,
        "weights": dict(GRADE_WEIGHTS),
    }


def _term(label_en: str, label_ar: str, courses: list[dict[str, Any]]) -> dict[str, Any]:
    if not courses:
        empty_gpa = _build_gpa_bucket(0.0)
        empty_gpa["letter_grade"] = "—"
        return {
            "label_en": label_en,
            "label_ar": label_ar,
            "overall_score": 0.0,
            "letter_grade": "—",
            "term_gpa": empty_gpa,
            "courses": [],
        }
    overall = round(sum(c["total_score"] for c in courses) / len(courses), 1)
    return {
        "label_en": label_en,
        "label_ar": label_ar,
        "overall_score": overall,
        "letter_grade": score_to_letter(overall),
        "term_gpa": _build_gpa_bucket(overall),
        "courses": courses,
    }


# Comprehensive mock academic history (Levels 1–3, Terms 1–2).
MOCK_ACADEMIC_HISTORY: dict[str, dict[str, Any]] = {
    "1": {
        "label_en": "Level 1",
        "label_ar": "المستوى الأول",
        "terms": {
            "1": _term(
                "Term 1",
                "الترم الأول",
                [
                    _course("CS101", "Intro to Computer Science", "مقدمة في علوم الحاسب", 78.0),
                    _course("MATH101", "Calculus I", "تفاضل وتكامل 1", 82.5),
                    _course("PHYS101", "General Physics", "فيزياء عامة", 74.0),
                    _course("ENG101", "English Composition", "الكتابة باللغة الإنجليزية", 88.0),
                ],
            ),
            "2": _term(
                "Term 2",
                "الترم الثاني",
                [
                    _course("CS102", "Programming Fundamentals", "أساسيات البرمجة", 85.0),
                    _course("MATH102", "Calculus II", "تفاضل وتكامل 2", 79.5),
                    _course("PHYS102", "Physics Lab", "معمل الفيزياء", 91.0),
                    _course("STAT101", "Statistics", "إحصاء", 76.0),
                ],
            ),
        },
    },
    "2": {
        "label_en": "Level 2",
        "label_ar": "المستوى الثاني",
        "terms": {
            "1": _term(
                "Term 1",
                "الترم الأول",
                [
                    _course("CS201", "Data Structures", "هياكل البيانات", 83.0),
                    _course("CS202", "Computer Architecture", "معمارية الحاسبات", 77.0),
                    _course("MATH202", "Discrete Mathematics", "رياضيات متقطعة", 72.5),
                    _course("SWE201", "Software Engineering I", "هندسة البرمجيات 1", 86.0),
                ],
            ),
            "2": _term(
                "Term 2",
                "الترم الثاني",
                [
                    _course("CS203", "Database Systems", "قواعد البيانات", 88.0),
                    _course("CS204", "Operating Systems", "نظم التشغيل", 81.0),
                    _course("NET201", "Computer Networks", "شبكات الحاسب", 79.0),
                    _course("SWE202", "Software Engineering II", "هندسة البرمجيات 2", 84.5),
                ],
            ),
        },
    },
    "3": {
        "label_en": "Level 3",
        "label_ar": "المستوى الثالث",
        "terms": {
            "1": _term(
                "Term 1",
                "الترم الأول",
                [
                    _course("SWE301", "Software Engineering", "هندسة البرمجيات", 92.0),
                    _course("CS301", "Algorithms", "الخوارزميات", 87.0),
                    _course("AI301", "Artificial Intelligence", "الذكاء الاصطناعي", 90.0),
                    _course("SEC301", "Information Security", "أمن المعلومات", 85.0),
                ],
            ),
            "2": _term(
                "Term 2",
                "الترم الثاني",
                [
                    _course("CS302", "Machine Learning", "تعلم الآلة", 89.0),
                    _course("CS303", "Web Technologies", "تقنيات الويب", 93.0),
                    _course("SWE302", "Software Project I", "مشروع برمجيات 1", 91.5),
                    _course("ETH301", "Professional Ethics", "أخلاقيات المهنة", 88.0),
                ],
            ),
        },
    },
}


def _deep_copy_levels() -> dict[str, dict[str, Any]]:
    import copy

    return copy.deepcopy(MOCK_ACADEMIC_HISTORY)


def _refresh_term_aggregates(term: dict[str, Any]) -> None:
    courses = term.get("courses") or []
    if not courses:
        empty_gpa = _build_gpa_bucket(0.0)
        empty_gpa["letter_grade"] = "—"
        term["overall_score"] = 0.0
        term["letter_grade"] = "—"
        term["term_gpa"] = empty_gpa
        return
    overall = round(sum(c["total_score"] for c in courses) / len(courses), 1)
    term["overall_score"] = overall
    term["letter_grade"] = score_to_letter(overall)
    term["term_gpa"] = _build_gpa_bucket(overall)


def _apply_db_grade_overlays(levels: dict[str, dict[str, Any]], db_scores: dict[str, float]) -> None:
    """Replace course totals when MongoDB has a matching course_code score."""
    if not db_scores:
        return
    for level in levels.values():
        for term in level.get("terms", {}).values():
            courses = term.get("courses") or []
            for course in courses:
                code = course.get("code")
                if code and code in db_scores:
                    total = round(float(db_scores[code]), 1)
                    course["breakdown"] = _breakdown_from_total(total, str(code))
                    course["total_score"] = round(
                        sum(float(course["breakdown"][k]["score"]) for k in course["breakdown"]),
                        1,
                    )
                    course["letter_grade"] = score_to_letter(course["total_score"])
            _refresh_term_aggregates(term)


def _compute_cumulative_gpa(levels: dict[str, dict[str, Any]]) -> dict[str, Any]:
    all_scores = [
        course["total_score"]
        for level in levels.values()
        for term in level.get("terms", {}).values()
        for course in (term.get("courses") or [])
    ]
    cumulative_pct = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0.0
    return _build_gpa_bucket(cumulative_pct)


def get_student_grades_portal(telegram_id: int, db: Database) -> dict[str, Any]:
    """
    Return structured grades JSON for the Mini App.

    Raises ValueError when the Telegram user is not linked to a student record.
    """
    student_doc = find_student_doc(db, telegram_id)
    if not student_doc:
        raise ValueError("Student not linked")

    student = serialize_mongo_doc(student_doc) or {}
    student_id = student.get("student_id")

    db_scores: dict[str, float] = {}
    if student_id is not None:
        for row in db.grades.find({"student_id": student_id}):
            code = row.get("course_code")
            score = row.get("score")
            if code and score is not None:
                db_scores[str(code)] = float(score)

    levels = _deep_copy_levels()
    _apply_db_grade_overlays(levels, db_scores)

    cumulative_gpa = _compute_cumulative_gpa(levels)

    return {
        "student": {
            "student_id": student_id,
            "name_en": student.get("full_name_en") or "Student",
            "name_ar": student.get("full_name_ar") or student.get("full_name_en") or "طالب",
            "major": student.get("major"),
        },
        "grading_weights": dict(GRADE_WEIGHTS),
        "cumulative_gpa": cumulative_gpa,
        "cumulative": {
            "overall_score": cumulative_gpa["percentage"],
            "letter_grade": cumulative_gpa["letter_grade"],
        },
        "levels": levels,
    }
