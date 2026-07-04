"""
Excel export helpers for course and single-quiz gradebooks with cheat highlighting.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional

import openpyxl
from bson import ObjectId
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook import Workbook
from pymongo.database import Database

from app.services import grading_service
from app.services.excel_manager import (
    LEGACY_QUIZ_HEADER,
    STUDENT_ID_COL,
    _header_index_map,
    _is_quiz_column,
    quiz_column_header,
)

CHEAT_RED_FILL = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
CHEAT_RED_FONT = Font(color="9C0006", bold=True)
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")


def result_marked_cheated(result: dict) -> bool:
    if result.get("cheated"):
        return True
    if str(result.get("status", "")).strip().lower() == "cheated":
        return True
    return str(result.get("submit_reason", "")).strip().lower() == "cheating_detected"


def build_quiz_cheat_index(db: Database, course_code: str) -> set[tuple[int, str]]:
    """Pairs of (telegram_id, quiz_id) where the student was flagged for cheating."""
    cheated: set[tuple[int, str]] = set()
    for result in db.quiz_results.find({"course_code": course_code}):
        if not result_marked_cheated(result):
            continue
        telegram_id = result.get("telegram_id")
        quiz_id = str(result.get("quiz_id", ""))
        if telegram_id is not None and quiz_id:
            cheated.add((int(telegram_id), quiz_id))
    return cheated


def _resolve_row_telegram_id(db: Database, student_id_cell) -> Optional[int]:
    sid = str(student_id_cell or "").strip()
    if not sid:
        return None

    student = db.students.find_one({"academic_code": sid})
    if not student:
        try:
            student = db.students.find_one({"student_id": int(sid)})
        except (TypeError, ValueError):
            student = None
    if not student:
        return None
    telegram_id = student.get("telegram_id")
    return int(telegram_id) if telegram_id is not None else None


def _apply_cheat_style(cell) -> None:
    cell.fill = CHEAT_RED_FILL
    cell.font = CHEAT_RED_FONT


def apply_course_gradebook_quiz_cheat_cell_styles(
    db: Database,
    course_code: str,
    ws,
) -> None:
    """
    Overall course gradebook: red highlight ONLY on quiz score cells where that quiz was cheated.
    No Remarks column and no full-row highlighting.
    """
    headers = _header_index_map(ws)
    quizzes = list(db.prof_quizzes.find({"course_code": course_code}))
    header_to_quiz_id = {
        quiz_column_header(str(quiz["_id"]), quiz.get("title", "")): str(quiz["_id"])
        for quiz in quizzes
    }
    legacy_quiz_id = str(quizzes[0]["_id"]) if len(quizzes) == 1 else None
    cheat_index = build_quiz_cheat_index(db, course_code)

    for row in range(2, ws.max_row + 1):
        telegram_id = _resolve_row_telegram_id(db, ws.cell(row=row, column=STUDENT_ID_COL).value)
        if telegram_id is None:
            continue

        for header, col in headers.items():
            quiz_id = None
            if header == LEGACY_QUIZ_HEADER and legacy_quiz_id:
                quiz_id = legacy_quiz_id
            elif _is_quiz_column(header):
                quiz_id = header_to_quiz_id.get(header)
            if not quiz_id:
                continue
            if (telegram_id, quiz_id) in cheat_index:
                _apply_cheat_style(ws.cell(row=row, column=col))


def _aggregate_quiz_scores(db: Database, course_code: str) -> dict[int, dict]:
    """Per-telegram_id quiz scores and per-quiz cheat flags."""
    student_map: dict[int, dict] = {}
    for result in db.quiz_results.find({"course_code": course_code}):
        tid = int(result["telegram_id"])
        if tid not in student_map:
            student_map[tid] = {
                "name": grading_service.lookup_registered_student_name(
                    db,
                    telegram_id=tid,
                    student_id=result.get("student_id"),
                ),
                "scores": {},
                "cheated_quizzes": set(),
            }
        quiz_id = str(result.get("quiz_id", ""))
        if result_marked_cheated(result):
            student_map[tid]["cheated_quizzes"].add(quiz_id)
        if quiz_id not in student_map[tid]["scores"]:
            student_map[tid]["scores"][quiz_id] = 0
        if result.get("is_correct"):
            student_map[tid]["scores"][quiz_id] += 1
    return student_map


def export_course_quiz_summary_gradebook_bytes(
    db: Database,
    course_code: str,
    professor_id: int,
) -> BytesIO:
    """
    Multi-quiz course quiz summary: per-quiz columns, per-cell cheat highlight only.
    No Remarks column and no full-row highlighting.
    """
    quizzes = list(
        db.prof_quizzes.find({"course_code": course_code, "professor_id": professor_id})
    )
    if not quizzes:
        raise ValueError("No quizzes found for this course")

    student_map = _aggregate_quiz_scores(db, course_code)

    wb = Workbook()
    ws = wb.active
    ws.title = f"{course_code} Quiz Gradebook"

    headers = ["Student Name", "Telegram ID"]
    for index, quiz in enumerate(quizzes, 1):
        headers.append(f"Quiz {index}: {quiz.get('title', 'Quiz')[:20]}")
    headers.append("Quiz Total")

    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")

    quiz_total_col = len(headers)

    for row_idx, (tid, data) in enumerate(student_map.items(), 2):
        ws.cell(row=row_idx, column=1, value=data["name"])
        ws.cell(row=row_idx, column=2, value=tid)
        total = 0
        for col_offset, quiz in enumerate(quizzes, 3):
            quiz_id = str(quiz["_id"])
            score = data["scores"].get(quiz_id, 0)
            cell = ws.cell(row=row_idx, column=col_offset, value=score)
            if quiz_id in data.get("cheated_quizzes", set()):
                _apply_cheat_style(cell)
            total += score
        ws.cell(row=row_idx, column=quiz_total_col, value=total)

    _autosize_worksheet(ws)
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


def export_single_quiz_gradebook_bytes(
    db: Database,
    course_code: str,
    quiz_id: str,
    professor_id: int,
) -> BytesIO:
    """
    Single-quiz gradebook: Remarks column and full-row red highlight when cheated on this quiz.
    """
    try:
        quiz = db.prof_quizzes.find_one({
            "_id": ObjectId(quiz_id),
            "course_code": course_code,
            "professor_id": professor_id,
        })
    except Exception:
        quiz = None
    if not quiz:
        raise ValueError("Quiz not found")

    quiz_id_str = str(quiz["_id"])
    student_map: dict[int, dict] = {}

    for result in db.quiz_results.find({"quiz_id": quiz_id_str}):
        tid = int(result["telegram_id"])
        if tid not in student_map:
            student_map[tid] = {
                "name": grading_service.lookup_registered_student_name(
                    db,
                    telegram_id=tid,
                    student_id=result.get("student_id"),
                ),
                "score": 0,
                "cheated": False,
            }
        if result_marked_cheated(result):
            student_map[tid]["cheated"] = True
        if result.get("is_correct"):
            student_map[tid]["score"] += 1

    wb = Workbook()
    ws = wb.active
    ws.title = f"{quiz.get('title', 'Quiz')[:28]}"

    headers = ["Student Name", "Telegram ID", "Score", "Remarks"]
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")

    for row_idx, (tid, data) in enumerate(student_map.items(), 2):
        ws.cell(row=row_idx, column=1, value=data["name"])
        ws.cell(row=row_idx, column=2, value=tid)
        ws.cell(row=row_idx, column=3, value=data["score"])
        remarks = "Cheated" if data.get("cheated") else "Completed"
        ws.cell(row=row_idx, column=4, value=remarks)

        if remarks == "Cheated":
            for col in range(1, len(headers) + 1):
                _apply_cheat_style(ws.cell(row=row_idx, column=col))

    _autosize_worksheet(ws)
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


def _autosize_worksheet(ws) -> None:
    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 30)
