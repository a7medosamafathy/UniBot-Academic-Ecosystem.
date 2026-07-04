"""
Thread-safe Excel gradebook manager for per-course attendance and assessment tracking.

Each course gets a workbook at:
    {GRADEBOOK_DIR}/{course_code}_gradebook.xlsx

Columns:
    Student ID | Student Name | Lecture 1 .. N | Quiz: {title} (per quiz) |
    Assignment Score | Midterm | Final | Total
"""

from __future__ import annotations

import logging
import os
import threading
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

logger = logging.getLogger(__name__)

DEFAULT_GRADEBOOK_DIR = Path(
    os.environ.get("GRADEBOOK_DIR", "data/gradebooks")
)

STUDENT_ID_COL = 1
STUDENT_NAME_COL = 2
LECTURE_START_COL = 3

LEGACY_QUIZ_HEADER = "Quiz Score"

FIXED_TAIL_HEADERS = (
    "Assignment Score",
    "Midterm",
    "Final",
    "Total",
)

# Backward-compatible alias used by update_assessment_score validation.
ASSESSMENT_HEADERS = FIXED_TAIL_HEADERS


def quiz_column_header(quiz_id: str, quiz_title: str) -> str:
    """Stable Excel column label for one quiz (title + short id for uniqueness)."""
    title = (quiz_title or "Untitled").strip() or "Untitled"
    short_id = str(quiz_id)[-6:]
    if len(title) > 35:
        title = title[:32] + "..."
    return f"Quiz: {title} ({short_id})"


def _is_quiz_column(name: str) -> bool:
    return name.startswith("Quiz:") or name == LEGACY_QUIZ_HEADER


def _is_scored_column(name: str) -> bool:
    """Columns that contribute to the Total column."""
    return (
        name.startswith("Lecture ")
        or _is_quiz_column(name)
        or name in FIXED_TAIL_HEADERS[:-1]
    )

HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
PRESENT_FILL = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
ABSENT_FILL = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")

_file_locks: Dict[str, threading.Lock] = {}
_meta_lock = threading.Lock()


def _lock_for(course_code: str) -> threading.Lock:
    with _meta_lock:
        if course_code not in _file_locks:
            _file_locks[course_code] = threading.Lock()
        return _file_locks[course_code]


def gradebook_path(course_code: str, base_dir: Path | None = None) -> Path:
    root = base_dir or DEFAULT_GRADEBOOK_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{course_code}_gradebook.xlsx"


def lecture_header(lecture_number: int) -> str:
    return f"Lecture {lecture_number}"


def build_headers(total_lectures: int, quiz_headers: Optional[List[str]] = None) -> List[str]:
    headers = ["Student ID", "Student Name"]
    headers.extend(lecture_header(i) for i in range(1, total_lectures + 1))
    if quiz_headers:
        headers.extend(quiz_headers)
    headers.extend(FIXED_TAIL_HEADERS)
    return headers


def _quiz_headers_from_sheet(headers: Dict[str, int]) -> List[str]:
    quiz_cols = [name for name in headers if _is_quiz_column(name)]
    return sorted(quiz_cols, key=lambda name: headers[name])


def _header_index_map(ws: Worksheet) -> Dict[str, int]:
    mapping: Dict[str, int] = {}
    for col in range(1, ws.max_column + 1):
        value = ws.cell(row=1, column=col).value
        if value:
            mapping[str(value)] = col
    return mapping


def _apply_header_style(ws: Worksheet, col_count: int) -> None:
    for col in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")


def _autosize_columns(ws: Worksheet) -> None:
    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 30)


def _atomic_save(wb: Workbook, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".xlsx.tmp")
    wb.save(tmp_path)
    os.replace(tmp_path, path)


def _find_student_row(ws: Worksheet, student_id: str, student_name: str | None = None) -> Optional[int]:
    student_id = str(student_id).strip()
    for row in range(2, ws.max_row + 1):
        cell_id = str(ws.cell(row=row, column=STUDENT_ID_COL).value or "").strip()
        if cell_id == student_id:
            return row
    if student_name:
        normalized = student_name.strip().lower()
        for row in range(2, ws.max_row + 1):
            cell_name = str(ws.cell(row=row, column=STUDENT_NAME_COL).value or "").strip().lower()
            if cell_name == normalized:
                return row
    return None


def _lecture_columns(headers: Dict[str, int]) -> List[Tuple[int, str]]:
    return sorted(
        [(col, name) for name, col in headers.items() if name.startswith("Lecture ")],
        key=lambda item: int(item[1].split()[-1]),
    )


def _recalculate_total(ws: Worksheet, row: int, headers: Dict[str, int]) -> None:
    total = 0.0
    for name, col in headers.items():
        if _is_scored_column(name):
            value = ws.cell(row=row, column=col).value
            try:
                total += float(value or 0)
            except (TypeError, ValueError):
                continue
    total_col = headers.get("Total")
    if total_col:
        ws.cell(row=row, column=total_col, value=round(total, 2))


def _ensure_quiz_column(
    ws: Worksheet,
    headers: Dict[str, int],
    quiz_id: str,
    quiz_title: str,
) -> Tuple[Dict[str, int], str]:
    """Insert a per-quiz column before the fixed assessment tail if missing."""
    col_name = quiz_column_header(quiz_id, quiz_title)
    if col_name in headers:
        return headers, col_name

    insert_at = headers.get("Assignment Score") or headers.get("Total")
    if insert_at is None:
        insert_at = ws.max_column + 1

    ws.insert_cols(insert_at)
    cell = ws.cell(row=1, column=insert_at, value=col_name)
    cell.font = HEADER_FONT
    cell.fill = HEADER_FILL
    cell.alignment = Alignment(horizontal="center")

    shifted: Dict[str, int] = {}
    for name, col in headers.items():
        shifted[name] = col + 1 if col >= insert_at else col
    shifted[col_name] = insert_at
    return shifted, col_name


def _recalculate_attendance_total(ws: Worksheet, row: int, headers: Dict[str, int]) -> float:
    attendance_total = 0.0
    for col, _name in _lecture_columns(headers):
        value = ws.cell(row=row, column=col).value
        try:
            attendance_total += float(value or 0)
        except (TypeError, ValueError):
            continue
    return round(attendance_total, 2)


class ExcelGradebookManager:
    """High-level API for course gradebook workbooks."""

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = base_dir or DEFAULT_GRADEBOOK_DIR

    def path_for(self, course_code: str) -> Path:
        return gradebook_path(course_code, self.base_dir)

    def exists(self, course_code: str) -> bool:
        return self.path_for(course_code).is_file()

    def initialize_gradebook(
        self,
        course_code: str,
        students: List[dict],
        total_lectures: int,
        attendance_points_per_lecture: float,
        quiz_headers: Optional[List[str]] = None,
    ) -> Path:
        """
        Create or rebuild the workbook for a course.
        Preserves assessment scores when rebuilding if the file already exists.
        """
        path = self.path_for(course_code)
        lock = _lock_for(course_code)
        with lock:
            preserved: Dict[str, dict] = {}
            existing_quiz_headers: List[str] = []
            if path.is_file():
                preserved = self._read_assessment_snapshot(path)
                wb_existing = openpyxl.load_workbook(path, read_only=True, data_only=True)
                existing_quiz_headers = _quiz_headers_from_sheet(_header_index_map(wb_existing.active))
                wb_existing.close()

            merged_quiz_headers = list(dict.fromkeys((quiz_headers or []) + existing_quiz_headers))

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = f"{course_code} Gradebook"

            headers = build_headers(total_lectures, merged_quiz_headers or None)
            for col, header in enumerate(headers, 1):
                ws.cell(row=1, column=col, value=header)
            _apply_header_style(ws, len(headers))

            for row_idx, student in enumerate(students, 2):
                sid = str(student.get("student_id", ""))
                name = student.get("name", "")
                ws.cell(row=row_idx, column=STUDENT_ID_COL, value=sid)
                ws.cell(row=row_idx, column=STUDENT_NAME_COL, value=name)
                for lecture_col in range(LECTURE_START_COL, LECTURE_START_COL + total_lectures):
                    ws.cell(row=row_idx, column=lecture_col, value=0)
                    ws.cell(row=row_idx, column=lecture_col).fill = ABSENT_FILL

                header_map = _header_index_map(ws)
                snapshot = preserved.get(sid) or preserved.get(name.strip().lower())
                if snapshot:
                    for qcol, score in (snapshot.get("quiz_columns") or {}).items():
                        if qcol in header_map and score is not None:
                            ws.cell(row=row_idx, column=header_map[qcol], value=score)
                    for field, col_name in (
                        ("assignment_score", "Assignment Score"),
                        ("midterm", "Midterm"),
                        ("final", "Final"),
                    ):
                        if snapshot.get(field) is not None and col_name in header_map:
                            ws.cell(
                                row=row_idx,
                                column=header_map[col_name],
                                value=snapshot[field],
                            )
                _recalculate_total(ws, row_idx, header_map)

            _autosize_columns(ws)
            meta = wb.create_sheet("_meta")
            meta.sheet_state = "hidden"
            meta["A1"] = "points_per_lecture"
            meta["B1"] = attendance_points_per_lecture
            meta["A2"] = "total_lectures"
            meta["B2"] = total_lectures

            _atomic_save(wb, path)
            logger.info(
                "Initialized gradebook course=%s lectures=%s students=%s",
                course_code,
                total_lectures,
                len(students),
            )
            return path

    def _read_assessment_snapshot(self, path: Path) -> Dict[str, dict]:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        headers = _header_index_map(ws)
        snapshot: Dict[str, dict] = {}
        for row in range(2, ws.max_row + 1):
            sid = str(ws.cell(row=row, column=STUDENT_ID_COL).value or "").strip()
            name = str(ws.cell(row=row, column=STUDENT_NAME_COL).value or "").strip().lower()
            if not sid and not name:
                continue
            entry = {
                "quiz_columns": {},
                "assignment_score": ws.cell(row=row, column=headers.get("Assignment Score", 0)).value
                if headers.get("Assignment Score")
                else None,
                "midterm": ws.cell(row=row, column=headers.get("Midterm", 0)).value
                if headers.get("Midterm")
                else None,
                "final": ws.cell(row=row, column=headers.get("Final", 0)).value
                if headers.get("Final")
                else None,
            }
            for name, col in headers.items():
                if _is_quiz_column(name):
                    entry["quiz_columns"][name] = ws.cell(row=row, column=col).value
            if sid:
                snapshot[sid] = entry
            if name:
                snapshot[name] = entry
        wb.close()
        return snapshot

    def update_lecture_attendance(
        self,
        course_code: str,
        student_id: str,
        student_name: str,
        lecture_number: int,
        points: float,
    ) -> float:
        """Write attendance points for one lecture; returns updated attendance subtotal."""
        path = self.path_for(course_code)
        if not path.is_file():
            raise FileNotFoundError(f"Gradebook not found for {course_code}")

        lock = _lock_for(course_code)
        with lock:
            wb = openpyxl.load_workbook(path)
            ws = wb.active
            headers = _header_index_map(ws)
            col_name = lecture_header(lecture_number)
            if col_name not in headers:
                raise ValueError(f"Column {col_name} not in gradebook for {course_code}")

            row = _find_student_row(ws, student_id, student_name)
            if row is None:
                row = ws.max_row + 1
                ws.cell(row=row, column=STUDENT_ID_COL, value=str(student_id))
                ws.cell(row=row, column=STUDENT_NAME_COL, value=student_name)
            elif student_name:
                ws.cell(row=row, column=STUDENT_NAME_COL, value=student_name)

            col = headers[col_name]
            cell = ws.cell(row=row, column=col, value=round(points, 2))
            cell.fill = PRESENT_FILL if points > 0 else ABSENT_FILL

            attendance_total = _recalculate_attendance_total(ws, row, headers)
            _recalculate_total(ws, row, headers)
            _autosize_columns(ws)
            _atomic_save(wb, path)
            return attendance_total

    def update_assessment_score(
        self,
        course_code: str,
        student_id: str,
        student_name: str,
        column_name: str,
        score: float,
    ) -> None:
        if column_name not in FIXED_TAIL_HEADERS[:-1]:
            raise ValueError(f"Unsupported assessment column: {column_name}")

        path = self.path_for(course_code)
        if not path.is_file():
            raise FileNotFoundError(f"Gradebook not found for {course_code}")

        lock = _lock_for(course_code)
        with lock:
            wb = openpyxl.load_workbook(path)
            ws = wb.active
            headers = _header_index_map(ws)
            if column_name not in headers:
                raise ValueError(f"Column {column_name} missing in gradebook")

            row = _find_student_row(ws, student_id, student_name)
            if row is None:
                row = ws.max_row + 1
                ws.cell(row=row, column=STUDENT_ID_COL, value=str(student_id))
                ws.cell(row=row, column=STUDENT_NAME_COL, value=student_name)
            elif student_name:
                ws.cell(row=row, column=STUDENT_NAME_COL, value=student_name)

            ws.cell(row=row, column=headers[column_name], value=round(score, 2))
            _recalculate_total(ws, row, headers)
            _autosize_columns(ws)
            _atomic_save(wb, path)

    def ensure_quiz_columns(
        self,
        course_code: str,
        quiz_definitions: List[Tuple[str, str]],
    ) -> None:
        """Ensure the workbook has a column for every quiz in the course."""
        if not quiz_definitions:
            return
        path = self.path_for(course_code)
        if not path.is_file():
            return

        lock = _lock_for(course_code)
        with lock:
            wb = openpyxl.load_workbook(path)
            ws = wb.active
            headers = _header_index_map(ws)
            changed = False
            for quiz_id, quiz_title in quiz_definitions:
                if quiz_column_header(quiz_id, quiz_title) not in headers:
                    headers, _ = _ensure_quiz_column(ws, headers, quiz_id, quiz_title)
                    changed = True
            if changed:
                _autosize_columns(ws)
                _atomic_save(wb, path)

    def update_quiz_score(
        self,
        course_code: str,
        student_id: str,
        student_name: str,
        quiz_id: str,
        quiz_title: str,
        correct_count: int,
        total_questions: int,
    ) -> None:
        """Persist quiz result in a dedicated column for this quiz."""
        path = self.path_for(course_code)
        if not path.is_file():
            raise FileNotFoundError(f"Gradebook not found for {course_code}")

        lock = _lock_for(course_code)
        with lock:
            wb = openpyxl.load_workbook(path)
            ws = wb.active
            headers = _header_index_map(ws)
            headers, col_name = _ensure_quiz_column(ws, headers, quiz_id, quiz_title)

            row = _find_student_row(ws, student_id, student_name)
            if row is None:
                row = ws.max_row + 1
                ws.cell(row=row, column=STUDENT_ID_COL, value=str(student_id))
                ws.cell(row=row, column=STUDENT_NAME_COL, value=student_name)
            elif student_name:
                ws.cell(row=row, column=STUDENT_NAME_COL, value=student_name)

            ws.cell(row=row, column=headers[col_name], value=round(float(correct_count), 2))
            _recalculate_total(ws, row, headers)
            _autosize_columns(ws)
            _atomic_save(wb, path)

        logger.info(
            "Quiz score synced course=%s student=%s quiz=%s score=%s/%s column=%s",
            course_code,
            student_id,
            quiz_id,
            correct_count,
            total_questions,
            col_name,
        )

    def read_workbook_bytes(self, course_code: str) -> bytes:
        path = self.path_for(course_code)
        if not path.is_file():
            raise FileNotFoundError(f"Gradebook not found for {course_code}")
        lock = _lock_for(course_code)
        with lock:
            with open(path, "rb") as handle:
                return handle.read()

    def export_workbook_bytes(self, course_code: str) -> BytesIO:
        data = self.read_workbook_bytes(course_code)
        buffer = BytesIO(data)
        buffer.seek(0)
        return buffer


excel_manager = ExcelGradebookManager()
