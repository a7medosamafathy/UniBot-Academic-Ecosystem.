from collections import defaultdict
from datetime import datetime, time


def _parse_due_datetime(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)

    raw = str(value).strip()
    for parser in (
        lambda x: datetime.fromisoformat(x.replace("Z", "+00:00")).replace(tzinfo=None),
        lambda x: datetime.strptime(x, "%Y-%m-%d"),
    ):
        try:
            parsed = parser(raw)
            if parsed.time() == time.min:
                return parsed.replace(hour=23, minute=59, second=59)
            return parsed
        except ValueError:
            continue
    return None


def _course_label(item, course_names):
    code = item.get("course_code") or item.get("code") or "Unknown Course"
    name = course_names.get(code)
    if name and name != code:
        return f"{name} ({code})"
    return code


def _item_title(item):
    return (
        item.get("title")
        or item.get("subject")
        or item.get("assignment_name")
        or item.get("task_name")
        or item.get("name")
        or "Pending item"
    )


def _item_kind(item):
    return str(item.get("type") or item.get("kind") or "").lower()


def _is_exam(item):
    text = f"{_item_kind(item)} {_item_title(item)}".lower()
    return any(keyword in text for keyword in ("exam", "midterm", "final"))


def _normalize_items(deadlines, courses):
    course_names = {}
    for course in courses or []:
        code = course.get("code") or course.get("course_code")
        if code:
            course_names[code] = course.get("name_en") or course.get("name") or code

    items = []
    for deadline in deadlines or []:
        raw_date = deadline.get("due_date") or deadline.get("deadline_date") or deadline.get("date") or deadline.get("exam_date")
        due_at = _parse_due_datetime(raw_date)
        if not due_at:
            continue
        items.append({
            "course": _course_label(deadline, course_names),
            "title": _item_title(deadline),
            "due_at": due_at,
            "due_text": due_at.date().isoformat(),
            "is_exam": _is_exam(deadline),
        })
    return sorted(items, key=lambda item: item["due_at"])


def _bullet_lines(items, empty_text, formatter):
    if not items:
        return [f"- {empty_text}"]
    return [f"- {formatter(item)}" for item in items]


def build_student_notifications(student: dict, deadlines: list, risk: dict, attendance_pct: float, courses: list | None = None) -> str:
    """Build the exact student-facing notification report required by the bot."""
    now = datetime.utcnow()
    items = [item for item in _normalize_items(deadlines, courses or []) if item["due_at"] >= now]

    high = []
    medium = []
    low = []
    for item in items:
        hours_left = (item["due_at"] - now).total_seconds() / 3600
        if hours_left <= 48:
            high.append(item)
        elif hours_left <= 120:
            medium.append(item)
        else:
            low.append(item)

    exams = [item for item in items if item["is_exam"]]
    grouped = defaultdict(list)
    for item in items:
        grouped[item["course"]].append(item)

    lines = ["Notifications", ""]

    lines.append("🔴 High Priority")
    if high:
        lines.extend(_bullet_lines(
            high,
            "",
            lambda item: f"{item['course']} — {item['title']} — Due: {item['due_text']}",
        ))
    else:
        lines.append("- No urgent notifications right now.")
    lines.append("")

    lines.append("🟡 Medium Priority")
    lines.extend(_bullet_lines(
        medium,
        "No medium priority notifications right now.",
        lambda item: f"{item['course']} — {item['title']} — Due: {item['due_text']}",
    ))
    lines.append("")

    lines.append("🟢 Low Priority")
    lines.extend(_bullet_lines(
        low,
        "No low priority notifications right now.",
        lambda item: f"{item['course']} — {item['title']} — Due: {item['due_text']}",
    ))
    lines.append("")

    lines.append("Exam Countdowns")
    lines.extend(_bullet_lines(
        exams,
        "No exams scheduled.",
        lambda item: f"{item['course']}: {max(0, (item['due_at'].date() - now.date()).days)} days remaining",
    ))
    lines.append("")

    lines.append("Deadline Reminders")
    lines.extend(_bullet_lines(
        items,
        "No pending deadlines.",
        lambda item: f"{item['course']} — {item['title']} — Due: {item['due_text']}",
    ))
    lines.append("")

    lines.append("Grouped by Course")
    if grouped:
        for course in sorted(grouped, key=lambda course_name: grouped[course_name][0]["due_at"]):
            pending = "; ".join(f"{item['title']} — Due: {item['due_text']}" for item in grouped[course])
            lines.append(f"- {course}: {pending}")
    else:
        lines.append("- No pending items grouped by course.")

    return "\n".join(lines)
