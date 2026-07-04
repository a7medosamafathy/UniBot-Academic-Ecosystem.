"""
MongoDB document models and shared domain enums.

These Pydantic models describe the shape of documents stored in MongoDB
(and mirror MySQL rows where noted). Routes and business logic should adopt
them incrementally; existing collections remain valid via optional fields and
legacy status aliases documented on each model.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Shared enums
# ---------------------------------------------------------------------------


class LostItemStatus(str, Enum):
    """Soft-delete lifecycle for lost & found items."""

    ACTIVE = "active"
    RESTORED = "restored"
    DELETED = "deleted"

    # Legacy values still present in existing documents
    LOST = "Lost"
    RESOLVED = "Resolved"


class DeadlineType(str, Enum):
    PROJECT = "Project"
    EXAM = "Exam"
    ASSIGNMENT = "Assignment"
    QUIZ = "Quiz"
    OTHER = "Other"


class AnnouncementType(str, Enum):
    LECTURE_CANCEL = "lecture_cancel"
    SECTION_CANCEL = "section_cancel"
    GENERAL = "general"
    URGENT = "urgent"


class ActivityCategory(str, Enum):
    TECH = "tech"
    SPORTS = "sports"
    CULTURAL = "cultural"
    OTHER = "other"


# ---------------------------------------------------------------------------
# Core academic entities
# ---------------------------------------------------------------------------


class Advisor(BaseModel):
    id: int
    name: str
    email: str
    office_hours: str


class Course(BaseModel):
    course_id: int
    course_code: str
    name_en: str
    name_ar: str
    credits: int
    # Grading & attendance configuration (Excel gradebook prep)
    attendance_points_per_lecture: Optional[float] = None
    total_lectures: Optional[int] = None


class LectureGradingConfig(BaseModel):
    """
    Per-course attendance grading configuration.
    Maps to the `attendance_gradebook_config` MongoDB collection.
    """

    id: Optional[str] = None
    course_code: str
    professor_id: int
    total_lectures: int
    attendance_points_per_lecture: Optional[float] = None
    total_marks: Optional[float] = None
    mark_per_lecture: Optional[float] = None
    updated_at: Optional[datetime] = None


class Enrollment(BaseModel):
    course_id: int
    course_code: Optional[str] = None
    name_en: Optional[str] = None
    name_ar: Optional[str] = None
    grade: Optional[float] = None


class StudentGrades(BaseModel):
    """
    Per-student, per-course grade breakdown for Excel export and dashboards.
    Maps to the `student_grades` MongoDB collection.
    """

    id: Optional[str] = None
    student_id: int
    course_code: str
    attendance_score: Optional[float] = None
    quiz_total_score: Optional[float] = None
    midterm_score: Optional[float] = None
    final_score: Optional[float] = None
    assignment_score: Optional[float] = None
    updated_at: Optional[datetime] = None


class Financials(BaseModel):
    student_id: int
    total_tuition: float
    paid_amount: float
    scholarship_percentage: float = 0.0
    next_installment_date: date


class Attendance(BaseModel):
    student_id: int
    course_code: str
    date: date
    status: str
    location_lat: Optional[float] = None
    location_lon: Optional[float] = None


class Student(BaseModel):
    student_id: int
    telegram_id: Optional[int] = None
    academic_code: str
    full_name_en: str
    full_name_ar: str
    phone_number: str
    password_hash: str
    gpa: float = 0.0
    major: str
    advisor_id: Optional[int] = None
    language_pref: str = "en"
    notifications_enabled: bool = True
    verification_code: Optional[str] = None
    email: Optional[str] = None
    # Aggregated weak topics from quiz / AI learning analysis
    weak_topics: List[str] = Field(default_factory=list)


class GPAHistory(BaseModel):
    student_id: int
    semester: str
    gpa: float
    semester_order: int


# ---------------------------------------------------------------------------
# Quiz & AI learning style
# ---------------------------------------------------------------------------


class FailedQuestionLogEntry(BaseModel):
    """Single incorrect answer record for adaptive learning."""

    question_index: int
    question_text: str
    topic: Optional[str] = None
    selected_option_id: int
    correct_option_id: int
    course_code: Optional[str] = None
    answered_at: datetime


class QuizQuestion(BaseModel):
    question: str
    options: List[str]
    correct_index: int = Field(
        ...,
        description="Zero-based index of the correct option in options.",
    )
    topic: Optional[str] = None


class Quiz(BaseModel):
    """Professor-created quiz. Maps to `prof_quizzes` collection."""

    id: Optional[str] = None
    professor_id: int
    course_code: str
    title: str
    questions: List[QuizQuestion] = Field(default_factory=list)
    poll_ids: List[str] = Field(default_factory=list)
    created_at: Optional[datetime] = None


class QuizAttempt(BaseModel):
    """
    Student quiz answer record.
    Maps to `quiz_results` collection.
  """

    id: Optional[str] = None
    quiz_id: str
    telegram_id: int
    student_id: Optional[int] = None
    student_name: Optional[str] = None
    course_code: str
    poll_id: str
    option_id: int
    is_correct: bool = False
    answered_at: Optional[datetime] = None
    failed_questions_log: List[FailedQuestionLogEntry] = Field(default_factory=list)
    weak_topics: List[str] = Field(
        default_factory=list,
        description="Topic tags derived from questions answered incorrectly.",
    )


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------


class Announcement(BaseModel):
    """Course announcement. Maps to `course_announcements` collection."""

    id: Optional[str] = None
    professor_id: int
    professor_name: str
    course_code: str
    announcement_type: AnnouncementType | str = AnnouncementType.GENERAL
    message: str
    created_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Lost & found
# ---------------------------------------------------------------------------


class LostItem(BaseModel):
    """Lost & found item. Maps to `lost_and_found` collection."""

    id: Optional[str] = None
    reporter_id: Optional[int] = None
    item_name: str
    description: str
    image_url: Optional[str] = None
    image_file_id: Optional[str] = None
    status: LostItemStatus = LostItemStatus.ACTIVE
    contact_info: str
    created_at: datetime
    resolved_at: Optional[datetime] = None
    resolved_by: Optional[int] = None
    deleted_at: Optional[datetime] = None


# Backward-compatible alias
LostAndFound = LostItem


# ---------------------------------------------------------------------------
# Assignments & submissions
# ---------------------------------------------------------------------------


class Assignment(BaseModel):
    """Professor assignment. Maps to `prof_assignments` collection."""

    id: Optional[str] = None
    professor_id: int
    course_code: str
    title: str
    description: str
    due_date: str = Field(..., description="Deadline in YYYY-MM-DD format.")
    published: bool = True
    created_at: Optional[datetime] = None


class AssignmentSubmission(BaseModel):
    """
    Student assignment submission.
    Maps to `assignment_submissions_prof` collection.
    """

    id: Optional[str] = None
    assignment_id: str
    student_id: int
    student_name: Optional[str] = None
    academic_code: Optional[str] = None
    course_code: str
    file_id: Optional[str] = Field(None, description="Telegram file identifier.")
    file_path: Optional[str] = Field(None, description="Stored file URL or path.")
    file_name: Optional[str] = None
    submission_date: Optional[datetime] = None
    grade: Optional[float] = None
    submitted_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Course materials
# ---------------------------------------------------------------------------


class CourseMaterial(BaseModel):
    """
    Uploaded course file with inline category (no separate category collection required).
    Maps to `materials` / `course_materials` collections.
    """

    id: Optional[str] = None
    course_code: str
    filename: str
    file_id: str
    category: str = "General"
    uploaded_by: int
    uploaded_at: datetime


# Backward-compatible alias
Material = CourseMaterial


# ---------------------------------------------------------------------------
# Deadlines
# ---------------------------------------------------------------------------


class Deadline(BaseModel):
    """
    Standalone academic deadline managed by professors/admins.
    Maps to `deadlines` collection.
    """

    id: Optional[str] = None
    course_code: str
    subject: str
    date: str = Field(..., description="Due date in YYYY-MM-DD format.")
    type: DeadlineType | str = DeadlineType.ASSIGNMENT
    description: Optional[str] = None
    created_by: Optional[int] = Field(None, description="Professor or admin identifier.")
    updated_at: Optional[datetime] = None
    assignment_id: Optional[str] = Field(
        None,
        description="Optional link to a prof_assignments document.",
    )


# ---------------------------------------------------------------------------
# Student activities (MySQL mirror — see mysql_db.StudentActivity)
# ---------------------------------------------------------------------------


class StudentActivityModel(BaseModel):
    """Pydantic mirror of the MySQL `student_activities` table."""

    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    name: str
    description: Optional[str] = None
    schedule: Optional[str] = None
    category: ActivityCategory | str
    location: Optional[str] = None
    contact_info: Optional[str] = None
    is_active: bool = True
    created_by: Optional[str] = Field(
        None,
        description="Professor or admin identifier (email or id).",
    )
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
