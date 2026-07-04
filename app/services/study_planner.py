from datetime import datetime, timedelta


def build_study_plan(profile: dict, days: int = 7) -> dict:
    """Generate a compact weekly study schedule from courses, deadlines, and weak subjects."""
    days = max(1, min(days, 21))
    courses = profile.get("courses", [])
    deadlines = profile.get("deadlines", [])
    weak_subjects = profile.get("weak_subjects", [])

    course_codes = [c.get("code") or c.get("course_code") for c in courses if c.get("code") or c.get("course_code")]
    weak_codes = [w.get("course_code") for w in weak_subjects if w.get("course_code")]
    prioritized = list(dict.fromkeys(weak_codes + course_codes))

    if not prioritized:
        prioritized = ["General Review"]

    schedule = []
    today = datetime.utcnow().date()
    for offset in range(days):
        course = prioritized[offset % len(prioritized)]
        date_value = today + timedelta(days=offset)
        schedule.append({
            "date": date_value.isoformat(),
            "course_code": course,
            "focus": "Weak-topic practice" if course in weak_codes else "Lecture review and summary notes",
            "recommended_minutes": 90 if course in weak_codes else 60,
        })

    urgent_deadlines = sorted(
        [d for d in deadlines if d.get("due_date") or d.get("deadline_date")],
        key=lambda d: d.get("due_date") or d.get("deadline_date")
    )[:5]

    return {
        "generated_at": datetime.utcnow().isoformat(),
        "exam_preparation": [
            "Start with active recall before rereading notes.",
            "Solve past questions under timed conditions.",
            "Reserve the final day before each exam for mistakes review, not new material.",
        ],
        "weekly_schedule": schedule,
        "time_allocation": {
            "weak_courses_minutes": 90,
            "normal_courses_minutes": 60,
            "daily_revision_minutes": 30,
        },
        "upcoming_deadlines": urgent_deadlines,
    }
