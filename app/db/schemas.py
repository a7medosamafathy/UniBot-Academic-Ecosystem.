"""
Request / response Pydantic schemas for upcoming API routes.

These DTOs are intentionally separate from document models in `models.py`.
Routes will import from here in a later step; nothing in this module is wired
into FastAPI yet so existing endpoints remain unchanged.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.db.models import (
    ActivityCategory,
    AnnouncementType,
    DeadlineType,
    LostItemStatus,
)


# ---------------------------------------------------------------------------
# Quiz & AI learning style
# ---------------------------------------------------------------------------


class RecordQuizAnswerSchema(BaseModel):
    poll_id: str
    telegram_id: int
    option_id: int
    student_name: Optional[str] = None
    topic: Optional[str] = None


class UpdateStudentWeakTopicsSchema(BaseModel):
    telegram_id: int
    weak_topics: List[str]


# ---------------------------------------------------------------------------
# Grading & attendance
# ---------------------------------------------------------------------------


class SetCourseGradingConfigSchema(BaseModel):
    telegram_id: int
    course_code: str
    total_lectures: int
    attendance_points_per_lecture: float


class UpsertStudentGradesSchema(BaseModel):
    telegram_id: int
    course_code: str
    student_id: int
    attendance_score: Optional[float] = None
    quiz_total_score: Optional[float] = None
    midterm_score: Optional[float] = None
    final_score: Optional[float] = None
    assignment_score: Optional[float] = None


class StudentGradesResponse(BaseModel):
    student_id: int
    course_code: str
    attendance_score: Optional[float] = None
    quiz_total_score: Optional[float] = None
    midterm_score: Optional[float] = None
    final_score: Optional[float] = None
    assignment_score: Optional[float] = None
    updated_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------


class CreateAnnouncementSchema(BaseModel):
    telegram_id: int
    course_code: str
    announcement_type: AnnouncementType | str = AnnouncementType.GENERAL
    message: str
    professor_name: Optional[str] = Field(
        None,
        description="Override; otherwise resolved from the professor profile.",
    )


class AnnouncementResponse(BaseModel):
    id: str
    professor_id: int
    professor_name: str
    course_code: str
    announcement_type: str
    message: str
    created_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Lost & found
# ---------------------------------------------------------------------------


class ReportLostItemSchema(BaseModel):
    telegram_id: int
    name: str
    description: str
    contact: str
    image_file_id: Optional[str] = None


class UpdateLostItemStatusSchema(BaseModel):
    telegram_id: int
    item_id: str
    status: LostItemStatus


# ---------------------------------------------------------------------------
# Assignments & course materials
# ---------------------------------------------------------------------------


class CreateAssignmentSchema(BaseModel):
    telegram_id: int
    course_code: str
    title: str
    description: str
    due_date: str = Field(..., description="Deadline in YYYY-MM-DD format.")


class SubmitAssignmentSchema(BaseModel):
    telegram_id: int
    assignment_id: str
    file_id: Optional[str] = None
    file_path: Optional[str] = None
    file_name: Optional[str] = None


class GradeSubmissionSchema(BaseModel):
    telegram_id: int
    submission_id: str
    grade: float
    grading_mode: Optional[str] = "manual"


class UploadCourseMaterialSchema(BaseModel):
    telegram_id: int
    course_code: str
    filename: str
    file_id: str
    category: str = "General"


# ---------------------------------------------------------------------------
# Deadlines
# ---------------------------------------------------------------------------


class CreateDeadlineSchema(BaseModel):
    telegram_id: int
    course_code: str
    subject: str
    date: str = Field(..., description="Due date in YYYY-MM-DD format.")
    type: DeadlineType | str = DeadlineType.ASSIGNMENT
    description: Optional[str] = None
    assignment_id: Optional[str] = None


class UpdateDeadlineSchema(BaseModel):
    telegram_id: int
    deadline_id: str
    subject: Optional[str] = None
    date: Optional[str] = None
    type: Optional[DeadlineType | str] = None
    description: Optional[str] = None


# ---------------------------------------------------------------------------
# Student activities (MySQL)
# ---------------------------------------------------------------------------


class CreateStudentActivitySchema(BaseModel):
    name: str
    description: Optional[str] = None
    schedule: Optional[str] = None
    category: ActivityCategory | str
    location: Optional[str] = None
    contact_info: Optional[str] = None
    created_by: Optional[str] = None


class UpdateStudentActivitySchema(BaseModel):
    activity_id: int
    name: Optional[str] = None
    description: Optional[str] = None
    schedule: Optional[str] = None
    category: Optional[ActivityCategory | str] = None
    location: Optional[str] = None
    contact_info: Optional[str] = None
    is_active: Optional[bool] = None


class StudentActivityResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    schedule: Optional[str] = None
    category: str
    location: Optional[str] = None
    contact_info: Optional[str] = None
    is_active: bool = True
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
