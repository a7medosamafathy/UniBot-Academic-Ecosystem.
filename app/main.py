import dotenv
dotenv.load_dotenv()

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, FileResponse
from pathlib import Path
from pymongo.database import Database
from app.db import models, database
from app.core.config import settings
import bcrypt
from datetime import datetime, timedelta
import secrets
import io
import base64
import qrcode
import logging
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pydantic import BaseModel, Field, field_validator
from typing import Optional, List
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from math import radians, cos, sin, asin, sqrt
from app.services.academic_advisor import build_academic_recommendations
from app.services.study_planner import build_study_plan
from app.services.notification_engine import build_student_notifications
from app.services import grading_service
from app.services import attendance_session_service
from app.services import material_integrity
from app.services.quiz_webapp_service import (
    QuizAttemptLockedError,
    get_quiz_for_student,
    normalize_quiz_id,
    process_quiz_submit,
)
from app.services.quiz_analytics_service import build_quiz_analytics, resolve_question_index
from app.db.schemas import SetCourseGradingConfigSchema, GradeSubmissionSchema


try:
    from app.ml.ml_services import ml_system
except ImportError:
    ml_system = None # Mocking if it fails

app = FastAPI(title=settings.PROJECT_NAME)
logger = logging.getLogger(__name__)

_cors_origins = [
    origin.strip()
    for origin in settings.CORS_ORIGINS.split(",")
    if origin.strip()
] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

OTP_EXPIRY_MINUTES = 5
OTP_MAX_FAILED_ATTEMPTS = 5
OTP_LOCK_MINUTES = 15
OTP_REQUEST_WINDOW_SECONDS = 60
OTP_VERIFY_WINDOW_SECONDS = 30
OTP_REQUEST_LIMIT = 3
OTP_VERIFY_LIMIT = 10
ATTENDANCE_QR_EXPIRY_SECONDS = 120
CAMPUS_LAT = 30.0444
CAMPUS_LON = 31.2357
CAMPUS_RADIUS_METERS = 100.0

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.get("/attendance-live.html", include_in_schema=False)
def serve_attendance_live_page():
    """Classroom projector page for rolling attendance PIN/QR."""
    page_path = _STATIC_DIR / "attendance-live.html"
    if not page_path.is_file():
        raise HTTPException(status_code=404, detail="attendance-live.html not found")
    return FileResponse(page_path, media_type="text/html")


@app.get("/grades.html", include_in_schema=False)
def serve_grades_mini_app():
    """Telegram Mini App entry for student grades scorecard."""
    page_path = _STATIC_DIR / "grades.html"
    if not page_path.is_file():
        raise HTTPException(status_code=404, detail="grades.html not found")
    return FileResponse(page_path, media_type="text/html")


@app.get("/quiz.html", include_in_schema=False)
def serve_quiz_mini_app():
    """Telegram Mini App entry for secure student quizzes."""
    quiz_path = _STATIC_DIR / "quiz.html"
    if not quiz_path.is_file():
        raise HTTPException(status_code=404, detail="quiz.html not found")
    return FileResponse(quiz_path, media_type="text/html")

def get_password_hash(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

# Startup Configuration
@app.on_event("startup")
def startup_event():
    print("Starting College Assistant API... Ensure MongoDB is running on port 27017.")
    print("Run `python seed_db.py` to inject mock testing data if the database is empty.")

# --- Pydantic Body Schemas ---
class RequestAccessSchema(BaseModel):
    academic_code: str
    email: str

class VerifyAccessSchema(BaseModel):
    academic_code: str
    telegram_id: int
    otp: str

class LogoutSchema(BaseModel):
    telegram_id: int

class ToggleNotificationsSchema(BaseModel):
    telegram_id: int
    enabled: bool

class ReportLostItemSchema(BaseModel):
    telegram_id: int
    name: str
    description: str
    contact: str
    image_file_id: Optional[str] = None

class MarkAttendanceSchema(BaseModel):
    telegram_id: int
    otp: str
    lat: Optional[float] = None
    lon: Optional[float] = None

class ProfessorRequestAccessSchema(BaseModel):
    email: str

class ProfessorVerifyAccessSchema(BaseModel):
    email: str
    telegram_id: int
    otp: str

class StartSessionSchema(BaseModel):
    telegram_id: int
    course_code: str
    lecture_number: Optional[int] = None

class CloseSessionSchema(BaseModel):
    telegram_id: int
    course_code: str

class StudyPlanSchema(BaseModel):
    telegram_id: int
    days: int = 7

# --- NEW SCHEMAS FOR FEATURES 1-10 ---

class ExtendSessionSchema(BaseModel):
    telegram_id: int
    course_code: str
    extend_minutes: int

class UploadRosterSchema(BaseModel):
    telegram_id: int
    course_code: str
    students: List[dict]  # [{"name": "...", "student_id": "..."}]

class UploadScheduleSchema(BaseModel):
    telegram_id: int
    schedules: List[dict]  # [{"course": "...", "section": "...", "date": "...", "time": "...", "location": "...", "type": "..."}]

class ScheduleQuerySchema(BaseModel):
    telegram_id: int
    query: str

class SetLectureGradingSchema(BaseModel):
    telegram_id: int
    course_code: str
    total_lectures: int
    total_marks: Optional[float] = None
    attendance_points_per_lecture: Optional[float] = None

class CreateMaterialCategorySchema(BaseModel):
    telegram_id: int
    course_code: str
    category_name: str

class UploadMaterialCategorizedSchema(BaseModel):
    telegram_id: int
    course_code: str = Field(..., min_length=1)
    filename: str = Field(..., min_length=1)
    file_id: str = Field(..., min_length=10, description="Telegram document file_id from the bot.")
    category: str = "General"

    @field_validator("file_id", "course_code", "filename")
    @classmethod
    def strip_and_require(cls, v: str) -> str:
        value = (v or "").strip()
        if not value:
            raise ValueError("Field cannot be empty.")
        return value


class AdminCleanupMaterialsSchema(BaseModel):
    telegram_id: int
    dry_run: bool = False

class DeleteMaterialCategorySchema(BaseModel):
    telegram_id: int
    course_code: str
    category_name: str
    cascade: bool = False

class RenameMaterialCategorySchema(BaseModel):
    telegram_id: int
    course_code: str
    old_name: str
    new_name: str

class CreateProfQuizSchema(BaseModel):
    telegram_id: int
    course_code: str
    title: str
    questions: List[dict]  # [{"question": "...", "options": [...], "correct_index": 0}]
    duration_minutes: Optional[int] = None
    delivery_method: Optional[str] = None  # "poll" | "webapp"

class RecordQuizAnswerSchema(BaseModel):
    poll_id: str
    telegram_id: int
    option_id: int
    student_name: Optional[str] = None


class QuizAnswerItemSchema(BaseModel):
    question_index: int
    option_id: int


class QuizSubmitSchema(BaseModel):
    student_id: int
    quiz_id: str
    answers: List[QuizAnswerItemSchema] = []
    reason: Optional[str] = "completed"

class CreateAssignmentSchema(BaseModel):
    telegram_id: int
    course_code: str
    title: str
    description: str
    due_date: str  # YYYY-MM-DD

class DeleteAssignmentSchema(BaseModel):
    telegram_id: int
    assignment_id: str

class UpdateAssignmentSchema(BaseModel):
    telegram_id: int
    assignment_id: str
    title: Optional[str] = None
    description: Optional[str] = None
    due_date: Optional[str] = None

class StudentSubmitAssignmentSchema(BaseModel):
    telegram_id: int
    assignment_id: str
    file_id: str
    file_name: str

class AIReviewAssignmentSchema(BaseModel):
    telegram_id: int
    assignment_id: str
    submission_id: str
    target_grade: Optional[float] = None

class CourseAnnouncementSchema(BaseModel):
    telegram_id: int
    course_code: str
    announcement_type: str  # "lecture_cancel", "section_cancel", "general", "urgent"
    message: str

# --- Helper Functions ---
def format_doc(doc: dict) -> dict:
    """Serialize a MongoDB document by converting ObjectId fields to strings."""
    if doc is None:
        return {}
    result = {}
    for k, v in doc.items():
        if k == "_id":
            result["id"] = str(v)
        else:
            result[k] = str(v) if hasattr(v, '__class__') and v.__class__.__name__ == 'ObjectId' else v
    return result

def send_otp_email(to_email: str, otp_code: str, user_name: str = "User"):
    # ---------------------------------------------------------------
    # TERMINAL MODE: OTP is printed to the console instead of emailed.
    # Retrieve the code from this terminal output and enter it in the bot.
    # ---------------------------------------------------------------
    print("\n" + "=" * 55)
    print("  🔐  COLLEGE ASSISTANT — VERIFICATION CODE")
    print("=" * 55)
    print(f"  Recipient : {to_email}")
    print(f"  Name      : {user_name}")
    print(f"  OTP Code  : {otp_code}")
    print("=" * 55 + "\n")
    return True

def utcnow() -> datetime:
    return datetime.utcnow()

def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        logger.warning("Invalid stored datetime value: %s", value)
        return None

def generate_numeric_otp(length: int = 6) -> str:
    upper = 10 ** length
    return f"{secrets.randbelow(upper):0{length}d}"

def enforce_rate_limit(db: Database, key: str, limit: int, window_seconds: int):
    """Small Mongo-backed limiter for OTP endpoints; safe for single-process graduation deployment."""
    now = utcnow()
    since = now - timedelta(seconds=window_seconds)
    db.rate_limits.delete_many({"created_at": {"$lt": since.isoformat()}})
    count = db.rate_limits.count_documents({"key": key, "created_at": {"$gte": since.isoformat()}})
    if count >= limit:
        logger.warning("Rate limit exceeded for key=%s", key)
        raise HTTPException(status_code=429, detail="Too many requests. Please wait and try again.")
    db.rate_limits.insert_one({"key": key, "created_at": now.isoformat()})

def store_otp(db: Database, collection_name: str, user_doc: dict, otp: str):
    collection = getattr(db, collection_name)
    collection.update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "verification_code": otp,
                "verification_created_at": utcnow().isoformat(),
                "verification_attempts": 0,
                "verification_locked_until": None,
            }
        },
    )

def validate_otp(db: Database, collection_name: str, user_doc: dict, supplied_otp: str):
    collection = getattr(db, collection_name)
    now = utcnow()
    locked_until = parse_dt(user_doc.get("verification_locked_until"))
    if locked_until and now < locked_until:
        logger.warning("Locked OTP verification attempted for %s:%s", collection_name, user_doc.get("_id"))
        raise HTTPException(status_code=423, detail="Verification temporarily locked. Please try again later.")

    saved_otp = user_doc.get("verification_code")
    created_at = parse_dt(user_doc.get("verification_created_at"))
    attempts = int(user_doc.get("verification_attempts", 0) or 0)
    if not saved_otp or not created_at:
        raise HTTPException(status_code=400, detail="No active verification session. Please request a new OTP.")

    if now - created_at > timedelta(minutes=OTP_EXPIRY_MINUTES):
        collection.update_one(
            {"_id": user_doc["_id"]},
            {"$set": {"verification_code": None, "verification_created_at": None, "verification_attempts": 0}},
        )
        logger.info("Expired OTP for %s:%s", collection_name, user_doc.get("_id"))
        raise HTTPException(status_code=400, detail=f"OTP has expired ({OTP_EXPIRY_MINUTES} minutes limit). Please request a new one.")

    if saved_otp != supplied_otp:
        new_attempts = attempts + 1
        update = {"verification_attempts": new_attempts}
        remaining = OTP_MAX_FAILED_ATTEMPTS - new_attempts
        if new_attempts >= OTP_MAX_FAILED_ATTEMPTS:
            update["verification_locked_until"] = (now + timedelta(minutes=OTP_LOCK_MINUTES)).isoformat()
            update["verification_code"] = None
            update["verification_created_at"] = None
            remaining = 0
            logger.warning("OTP locked after failed attempts for %s:%s", collection_name, user_doc.get("_id"))
        else:
            logger.info("Failed OTP attempt %s/%s for %s:%s", new_attempts, OTP_MAX_FAILED_ATTEMPTS, collection_name, user_doc.get("_id"))
        collection.update_one({"_id": user_doc["_id"]}, {"$set": update})
        if remaining <= 0:
            raise HTTPException(status_code=423, detail=f"Too many failed attempts. Verification locked for {OTP_LOCK_MINUTES} minutes.")
        raise HTTPException(status_code=400, detail=f"Invalid OTP. {remaining} attempt(s) remaining.")

def clear_otp_and_link(collection, user_doc: dict, telegram_id: int):
    collection.update_one(
        {"_id": user_doc["_id"]},
        {"$set": {
            "telegram_id": telegram_id,
            "verification_code": None,
            "verification_created_at": None,
            "verification_attempts": 0,
            "verification_locked_until": None,
        }},
    )

def calculate_attendance_pct(student_id: int, db: Database) -> float:
    enrollments = list(db.enrollments.find({"student_id": student_id}))
    if not enrollments:
        return 100.0
    
    total_present = 0
    total_sessions = 0
    
    for en in enrollments:
        course = db.courses.find_one({"course_id": en["course_id"]})
        if course:
            course_code = course["course_code"]
            present = db.attendance.count_documents({"student_id": student_id, "course_code": course_code, "status": "Present"})
            absent = db.attendance.count_documents({"student_id": student_id, "course_code": course_code, "status": "Absent"})
            
            total_present += present
            total_sessions += (present + absent)
            
    if total_sessions == 0:
        return 100.0
        
    return round((total_present / total_sessions) * 100, 1)

def haversine(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(radians, [lon1, lat1, lon2, lat2])
    dlon = lon2 - lon1 
    dlat = lat2 - lat1 
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * asin(sqrt(a)) 
    r = 6371000  # Radius of earth in meters
    return c * r

# --- API Endpoints for Bot ---

@app.get("/")
def read_root():
    return {"message": "Welcome to College Assistant API"}

@app.post("/api/auth/request-access")
def request_access(body: RequestAccessSchema, db: Database = Depends(database.get_db)):
    try:
        enforce_rate_limit(db, f"student_otp_request:{body.academic_code}:{body.email}", OTP_REQUEST_LIMIT, OTP_REQUEST_WINDOW_SECONDS)
        student = db.students.find_one({"academic_code": body.academic_code, "email": body.email})
    except Exception as db_err:
        if isinstance(db_err, HTTPException):
            raise db_err
        raise HTTPException(status_code=503, detail="Database connection timeout. Please try again later.")
        
    if not student:
        raise HTTPException(status_code=404, detail="Student credential mismatch or not found")
    
    otp = generate_numeric_otp(4)
    
    try:
        store_otp(db, "students", student, otp)
        logger.info("Student verification requested for academic_code=%s", body.academic_code)
    except Exception as db_err:
        raise HTTPException(status_code=503, detail="Database connection timeout. Please try again later.")
    
    send_otp_email(body.email, otp, student.get("full_name_en", "Student"))
    
    masked_email = body.email[0:2] + "***" + body.email.split('@')[1]
    return {"status": "otp_sent", "message": f"OTP sent to {masked_email}"}

@app.post("/api/auth/verify")
def verify_access(body: VerifyAccessSchema, db: Database = Depends(database.get_db)):
    try:
        enforce_rate_limit(db, f"student_otp_verify:{body.academic_code}", OTP_VERIFY_LIMIT, OTP_VERIFY_WINDOW_SECONDS)
        student = db.students.find_one({"academic_code": body.academic_code})
    except Exception as db_err:
        if isinstance(db_err, HTTPException):
            raise db_err
        raise HTTPException(status_code=503, detail="Database connection timeout. Please try again later.")
        
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    
    validate_otp(db, "students", student, body.otp)
         
    # Success
    try:
        clear_otp_and_link(db.students, student, body.telegram_id)
        logger.info("Student linked successfully academic_code=%s telegram_id=%s", body.academic_code, body.telegram_id)
    except Exception as db_err:
        raise HTTPException(status_code=503, detail="Database connection timeout. Please try again later.")
        
    return {"message": "Linked successfully", "name": student["full_name_en"], "lang": student["language_pref"]}

@app.post("/api/auth/logout")
def logout(body: LogoutSchema, db: Database = Depends(database.get_db)):
    try:
        # Could be student
        student = db.students.find_one({"telegram_id": body.telegram_id})
        if student:
            db.students.update_one({"_id": student["_id"]}, {"$set": {"telegram_id": None}})
            return {"status": "logged_out", "message": "Successfully logged out"}
        
        # Could be professor
        prof = db.professors.find_one({"telegram_id": body.telegram_id})
        if prof:
            db.professors.update_one({"_id": prof["_id"]}, {"$set": {"telegram_id": None}})
            return {"status": "logged_out", "message": "Successfully logged out"}
    except Exception as db_err:
        raise HTTPException(status_code=503, detail="Database connection timeout. Please try again later.")

    return {"status": "error", "message": "User not found or already logged out"}

@app.post("/api/settings/notifications")
def toggle_notifications(body: ToggleNotificationsSchema, db: Database = Depends(database.get_db)):
    try:
        student = db.students.find_one({"telegram_id": body.telegram_id})
        if not student:
            raise HTTPException(status_code=404, detail="Student not found")
        db.students.update_one({"_id": student["_id"]}, {"$set": {"notifications_enabled": body.enabled}})
    except HTTPException as he:
        raise he
    except Exception as db_err:
        raise HTTPException(status_code=503, detail="Database connection timeout. Please try again later.")
    return {"status": "updated", "notifications_enabled": body.enabled}

@app.get("/api/student/{telegram_id}")
def get_student_info(telegram_id: int, db: Database = Depends(database.get_db)):
    from app.db.telegram_lookup import find_student_doc, serialize_mongo_doc

    student = serialize_mongo_doc(find_student_doc(db, telegram_id))
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")
    return student

@app.get("/api/student/{telegram_id}/courses")
def get_courses(telegram_id: int, db: Database = Depends(database.get_db)):
    from app.db.telegram_lookup import find_student_doc

    student = find_student_doc(db, telegram_id)
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    
    enrollments = db.enrollments.find({"student_id": student.get("student_id")})
    courses_response = []
    for en in enrollments:
        course_id = en.get("course_id")
        if not course_id:
            continue
        course = db.courses.find_one({"course_id": course_id})
        if course:
            course_code = course.get("course_code")
            grade_doc = db.grades.find_one({"student_id": student.get("student_id"), "course_code": course_code})
            grade_value = grade_doc.get("score") if grade_doc else None
            
            courses_response.append({
                "code": course_code or "Unknown",
                "name_en": course.get("name_en", "Unknown"),
                "name_ar": course.get("name_ar", "غير معروف"),
                "grade": grade_value
            })
    return courses_response

@app.post("/api/attendance")
def mark_attendance(body: MarkAttendanceSchema, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": body.telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    
    # 1. Lookup active session — only the current 30-second rolling PIN is valid.
    session = attendance_session_service.find_active_session_by_otp(db, body.otp)
    if not session:
        raise HTTPException(
            status_code=404,
            detail="Invalid or expired attendance code. Use the current PIN/QR shown by your professor.",
        )
    
    # 2. Check if expired
    expires_at = datetime.fromisoformat(session["expires_at"])
    if datetime.utcnow() > expires_at:
        db.attendance_sessions.update_one({"_id": session["_id"]}, {"$set": {"active": False}})
        raise HTTPException(status_code=400, detail="This attendance session has expired.")
    
    # 3. Mark attendance (verification code only — geofence disabled)
    today_str = datetime.now().strftime("%Y-%m-%d")
    course_code = session["course_code"]
    lecture_number = session.get("lecture_number")
    if not lecture_number:
        lecture_number = grading_service.assign_lecture_number(db, course_code)

    existing_query = {
        "student_id": student["student_id"],
        "course_code": course_code,
        "lecture_number": lecture_number,
    }
    existing = db.attendance.find_one(existing_query)

    if existing:
        return {
            "status": "already_marked",
            "message": f"Attendance already marked for {course_code} — Lecture {lecture_number}.",
            "lecture_number": lecture_number,
        }

    db.attendance.insert_one({
        "student_id": student["student_id"],
        "academic_code": student.get("academic_code"),
        "course_code": course_code,
        "date": today_str,
        "status": "Present",
        "location_lat": body.lat,
        "location_lon": body.lon,
        "qr_session_id": str(session["_id"]),
        "lecture_number": lecture_number,
        "marked_at": datetime.utcnow().isoformat(),
    })

    grade_sync = grading_service.sync_attendance_to_gradebook(
        db, student, course_code, session
    )
    logger.info("Attendance marked student_id=%s course=%s session=%s", student["student_id"], course_code, session["_id"])
    response = {"status": "success", "message": f"Attendance for {course_code} marked successfully."}
    if grade_sync:
        response["grade_sync"] = grade_sync
    return response

@app.get("/api/advisor/{telegram_id}")
def get_advisor(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student or not student.get("advisor_id"):
        raise HTTPException(status_code=404, detail="No advisor found")
    
    advisor = db.advisors.find_one({"id": student.get("advisor_id")})
    return format_doc(advisor)

@app.post("/api/lost_found/report")
def report_lost_item(body: ReportLostItemSchema, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": body.telegram_id})
    
    doc_id = db.lost_and_found.insert_one({
        "reporter_id": student.get("student_id") if student else None,
        "item_name": body.name,
        "description": body.description,
        "contact_info": body.contact,
        "image_file_id": body.image_file_id,
        "status": "Lost",
        "created_at": datetime.utcnow().isoformat()
    }).inserted_id
    
    return {"status": "success", "id": str(doc_id)}

@app.get("/api/lost_found/items")
def get_lost_items(db: Database = Depends(database.get_db)):
    items = list(db.lost_and_found.find({
        "status": {"$nin": ["Resolved", "resolved", "deleted"]},
    }))
    return [format_doc(item) for item in items]

@app.post("/api/lost_found/resolve/{item_id}")
def resolve_lost_item(item_id: str, telegram_id: int, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
        
    try:
        item = db.lost_and_found.find_one({"_id": ObjectId(item_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid item ID")
        
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
        
    if item.get("reporter_id") != student.get("student_id"):
        raise HTTPException(status_code=403, detail="You can only resolve your own posts")
        
    db.lost_and_found.update_one(
        {"_id": ObjectId(item_id)},
        {"$set": {
            "status": "Resolved",
            "resolved_at": datetime.utcnow().isoformat(),
            "resolved_by": student.get("student_id")
        }}
    )
    return {"status": "success"}

@app.delete("/api/lost_found/delete/{item_id}")
def delete_lost_item(item_id: str, telegram_id: int, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
        
    try:
        item = db.lost_and_found.find_one({"_id": ObjectId(item_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid item ID")
        
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
        
    if item.get("reporter_id") != student.get("student_id"):
        raise HTTPException(status_code=403, detail="You can only delete your own posts")

    db.lost_and_found.update_one(
        {"_id": ObjectId(item_id)},
        {"$set": {
            "status": "resolved",
            "is_deleted": True,
            "deleted_at": datetime.utcnow().isoformat(),
            "deleted_by": student.get("student_id"),
        }},
    )
    return {"status": "success"}

@app.get("/api/lost_found/my_items")
def get_my_lost_items(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
        
    items = list(db.lost_and_found.find({
        "reporter_id": student.get("student_id"),
        "status": {"$nin": ["Resolved", "resolved", "deleted"]},
    }))
    return [format_doc(item) for item in items]

@app.get("/api/student/{telegram_id}/deadlines")
def get_deadlines(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")
    
    # 1. Fetch courses enrolled by this student
    enrollments = list(db.enrollments.find({"student_id": student.get("student_id")}))
    course_ids = [e.get("course_id") for e in enrollments if e.get("course_id") is not None]
    
    courses = list(db.courses.find({"course_id": {"$in": course_ids}}))
    course_codes = [c.get("course_code") for c in courses if c.get("course_code")]
    
    # 2. Find deadlines for these course codes
    deadlines = list(db.deadlines.find({"course_code": {"$in": course_codes}}))
    now = datetime.now()
    upcoming: list[dict] = []
    for d in deadlines:
        raw_date = d.get("date") or d.get("due_date")
        if not raw_date:
            continue
        try:
            deadline_dt = datetime.strptime(str(raw_date)[:10], "%Y-%m-%d").replace(
                hour=23, minute=59, second=59
            )
            if deadline_dt <= now:
                continue
            upcoming.append(d)
        except ValueError:
            continue
    upcoming.sort(key=lambda item: str(item.get("date") or item.get("due_date") or "")[:10])
    return [format_doc(d) for d in upcoming]

@app.get("/api/faqs")
def get_faqs():
    return [
        {
            "q_en": "How to register?", 
            "a_en": "Go to the registrar office... or use the online banner portal during the registration week.",
            "q_ar": "كيفية التسجيل؟",
            "a_ar": "توجه إلى مكتب التسجيل والقبول... أو استخدم البوابة الإلكترونية خلال أسبوع التسجيل المعلم."
        },
        {
            "q_en": "Library hours?", 
            "a_en": "Every day from 8 AM - 8 PM, except Fridays.",
            "q_ar": "ساعات العمل بالمكتبة؟",
            "a_ar": "يومياً من الساعة 8 صباحاً حتى 8 مساءً، عدا أيام الجمعة."
        },
        {
            "q_en": "How to reset university password?", 
            "a_en": "Contact IT support at it-support@college.edu or visit the laboratory services center in Building B.",
            "q_ar": "كيفية إعادة تعيين كلمة المرور؟",
            "a_ar": "اتصل بالدعم الفني عبر البريد الإلكتروني it-support@college.edu أو قم بزيارة مركز خدمات المعامل في مبنى ب."
        }
    ]

def calculate_student_grade_avg(student_id: int, db: Database) -> float:
    grades = list(db.grades.find({"student_id": student_id}))
    if not grades:
        return 85.0
    total = sum([g.get("score", 0.0) for g in grades])
    return round(total / len(grades), 1)

def calculate_consecutive_absences(student_id: int, db: Database) -> int:
    records = list(db.attendance.find({"student_id": student_id}).sort("date", -1))
    count = 0
    for r in records:
        if r["status"] == "Absent":
            count += 1
        else:
            break
    return count

def calculate_assignment_submissions(student_id: int, db: Database):
    total = db.assignment_submissions.count_documents({"student_id": student_id})
    submitted = db.assignment_submissions.count_documents({"student_id": student_id, "status": "Submitted"})
    return submitted, total

def recalculate_and_save_student_risk(student: dict, db: Database) -> dict:
    student_id = student.get("student_id")
    if not student_id:
        return {"has_changed": False, "prev_level": "Safe", "current_level": "Safe", "calculation": {}}
    
    # 1. Real grade average
    grade_avg = calculate_student_grade_avg(student_id, db)
    
    # 2. Real attendance percentage
    attendance_pct = calculate_attendance_pct(student_id, db)
    
    # 3. Real assignment submission rate
    submitted_assignments, total_assignments = calculate_assignment_submissions(student_id, db)
    submission_rate = submitted_assignments / total_assignments if total_assignments > 0 else 1.0
    
    # 4. Consecutive absences count
    consecutive_absences = calculate_consecutive_absences(student_id, db)
    
    # 5. Strict rule-based classification
    if grade_avg < 60.0 or (grade_avg < 70.0 and attendance_pct < 75.0):
        risk_level = "High Risk"
    elif 60.0 <= grade_avg <= 70.0 or attendance_pct < 75.0:
        risk_level = "At Risk"
    else:
        risk_level = "Safe"
        
    # Performance standing score out of 100
    score = int((grade_avg * 0.5) + (attendance_pct * 0.3) + (submission_rate * 20.0))
    score = max(0, min(100, score))
    
    # 6. Weakest subject ranking
    grades_list = list(db.grades.find({"student_id": student_id}))
    weak_subjects = []
    for g in grades_list:
        course_code = g.get("course_code", "Unknown")
        score_val = g.get("score", 0.0)
        course_info = db.courses.find_one({"course_code": course_code})
        course_name_en = course_info.get("name_en", course_code) if course_info else course_code
        course_name_ar = course_info.get("name_ar", course_code) if course_info else course_code
        
        status_en = "Failing" if score_val < 60.0 else "Borderline" if score_val <= 70.0 else "Good"
        status_ar = "راسب" if score_val < 60.0 else "على الحافة" if score_val <= 70.0 else "جيد"
        
        if score_val <= 70.0:
            weak_subjects.append({
                "course_code": course_code,
                "course_name_en": course_name_en,
                "course_name_ar": course_name_ar,
                "score": score_val,
                "status_en": status_en,
                "status_ar": status_ar
            })
            
    weak_subjects.sort(key=lambda x: x["score"])
    
    yt_resources = {
        "CS101": {
            "focus_en": "Python Loops, Conditional Statements & Functions",
            "focus_ar": "حلقات التكرار في بايثون، الجمل الشرطية والدوال البرمجية",
            "videos": [
                {"title": "Python for Beginners - Mosh", "url": "https://www.youtube.com/watch?v=_uQrJ0TkZlc"},
                {"title": "Learn Programming Basics - freeCodeCamp", "url": "https://www.youtube.com/watch?v=zOjov-2OZ0E"}
            ]
        },
        "MATH202": {
            "focus_en": "Calculus Chapters 3 & 4: Techniques of Integration",
            "focus_ar": "فصول التفاضل والتكامل 3 و 4: طرق التكامل والاشتقاق المتعدد",
            "videos": [
                {"title": "Calculus for Beginners - Khan Academy", "url": "https://www.youtube.com/watch?v=WsQQvHm4lSw"},
                {"title": "Solving Integration Problems - Prof. Leonard", "url": "https://www.youtube.com/watch?v=dH2S-N054Fs"}
            ]
        },
        "PHYS101": {
            "focus_en": "Newton's Laws of Motion & Momentum equations",
            "focus_ar": "قوانين نيوتن للحركة ومعادلات كمية الحركة والطاقة",
            "videos": [
                {"title": "Physics: Laws of Motion - Khan Academy", "url": "https://www.youtube.com/watch?v=kKKM8Y-u7ds"},
                {"title": "Newton's Laws of Motion - CrashCourse", "url": "https://www.youtube.com/watch?v=1XSyyjcEHo0"}
            ]
        },
        "SWE301": {
            "focus_en": "SDLC Life Cycles, Agile methodologies & UML Diagrams",
            "focus_ar": "دورة حياة تطوير البرمجيات، منهجية أجايل ورسم مخططات UML",
            "videos": [
                {"title": "Software Engineering Basics - freeCodeCamp", "url": "https://www.youtube.com/watch?v=X3paOmcrTjQ"},
                {"title": "Agile Methodology Tutorial - Edureka", "url": "https://www.youtube.com/watch?v=683f7c4613c"}
            ]
        },
        "AI401": {
            "focus_en": "Uninformed Search (BFS/DFS) & Heuristic Search (A*)",
            "focus_ar": "خوارزميات البحث غير الموجه (BFS/DFS) والبحث الموجه (A*)",
            "videos": [
                {"title": "Introduction to AI - CS50 Harvard", "url": "https://www.youtube.com/watch?v=5NgNicANyqM"},
                {"title": "How Neural Networks Work - 3Blue1Brown", "url": "https://www.youtube.com/watch?v=aircAruvnKk"}
            ]
        },
        "ENG101": {
            "focus_en": "Academic Paragraph Structure & Essay Drafting",
            "focus_ar": "صياغة الفقرات الأكاديمية وكتابة المقالات الانشائية الرسمية",
            "videos": [
                {"title": "Academic Essay Writing Basics", "url": "https://www.youtube.com/watch?v=oAUMG_z4yUo"}
            ]
        }
    }
    
    diagnosed_subjects = []
    for ws in weak_subjects:
        res = yt_resources.get(ws["course_code"], {
            "focus_en": "Course fundamental concepts",
            "focus_ar": "المفاهيم والأسس العامة للمادة الأكاديمية",
            "videos": [{"title": "General Academic Tutorials", "url": "https://www.youtube.com"}]
        })
        diagnosed_subjects.append({
            **ws,
            "focus_en": res["focus_en"],
            "focus_ar": res["focus_ar"],
            "videos": res["videos"]
        })
        
    prev_calc = db.risk_history.find_one({"student_id": student_id}, sort=[("timestamp", -1)])
    prev_level = prev_calc["risk_level"] if prev_calc else "Safe"
    
    calc_doc = {
        "student_id": student_id,
        "timestamp": datetime.utcnow().isoformat(),
        "grade_average": grade_avg,
        "attendance_pct": attendance_pct,
        "submitted_assignments": submitted_assignments,
        "total_assignments": total_assignments,
        "consecutive_absences": consecutive_absences,
        "risk_level": risk_level,
        "score": score,
        "weak_subjects": diagnosed_subjects
    }
    db.risk_history.insert_one(calc_doc)
    
    has_changed = (prev_level != risk_level)
    
    return {
        "has_changed": has_changed,
        "prev_level": prev_level,
        "current_level": risk_level,
        "calculation": calc_doc
    }

@app.get("/api/ml/predict-risk/{telegram_id}")
def predict_student_risk(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
        
    res = recalculate_and_save_student_risk(student, db)
    return format_doc(res["calculation"])

@app.get("/api/student/{telegram_id}/risk-history")
def get_student_risk_history(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
        
    history = list(db.risk_history.find({"student_id": student.get("student_id")}).sort("timestamp", 1))
    return [format_doc(h) for h in history]

@app.get("/api/ml/evaluation")
def get_ml_evaluation_report():
    if ml_system is None:
        raise HTTPException(status_code=503, detail="ML system is unavailable")
    return ml_system.get_evaluation_report()

def build_student_academic_profile(student: dict, db: Database) -> dict:
    """Shared read model for new advisory features without changing existing collections."""
    risk_result = recalculate_and_save_student_risk(student, db)["calculation"]
    courses = get_courses(student["telegram_id"], db)
    deadlines = get_deadlines(student["telegram_id"], db)
    return {
        "student": format_doc(dict(student)),
        "gpa": student.get("gpa", 0.0),
        "attendance": risk_result.get("attendance_pct", 100.0),
        "risk_level": risk_result.get("risk_level", "Safe"),
        "weak_subjects": risk_result.get("weak_subjects", []),
        "courses": courses,
        "deadlines": deadlines,
        "risk": format_doc(risk_result),
    }

@app.get("/api/student/{telegram_id}/academic-advisor")
def get_ai_academic_advisor(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    profile = build_student_academic_profile(student, db)
    return build_academic_recommendations(profile)

@app.post("/api/student/study-plan")
def create_smart_study_plan(body: StudyPlanSchema, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": body.telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    profile = build_student_academic_profile(student, db)
    return build_study_plan(profile, days=body.days)

@app.get("/api/student/{telegram_id}/notifications")
def get_student_notifications(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    profile = build_student_academic_profile(student, db)
    notifications = build_student_notifications(
        student=student,
        courses=profile["courses"],
        deadlines=profile["deadlines"],
        risk=profile["risk"],
        attendance_pct=profile["attendance"],
    )
    return {"notifications": notifications}

# --- Professor API Endpoints ---

@app.post("/api/professor/request-access")
def professor_request_access(body: ProfessorRequestAccessSchema, db: Database = Depends(database.get_db)):
    enforce_rate_limit(db, f"professor_otp_request:{body.email}", OTP_REQUEST_LIMIT, OTP_REQUEST_WINDOW_SECONDS)
    prof = db.professors.find_one({"email": body.email})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor email not found")
    
    otp = generate_numeric_otp(6)
    
    store_otp(db, "professors", prof, otp)
    logger.info("Professor verification requested for email=%s", body.email)
    
    send_otp_email(body.email, otp, prof.get("name", "Professor"))
    
    masked_email = body.email[0:2] + "***" + body.email.split('@')[1]
    return {"status": "otp_sent", "message": f"OTP sent to {masked_email}"}

@app.post("/api/professor/verify")
def professor_verify_access(body: ProfessorVerifyAccessSchema, db: Database = Depends(database.get_db)):
    enforce_rate_limit(db, f"professor_otp_verify:{body.email}", OTP_VERIFY_LIMIT, OTP_VERIFY_WINDOW_SECONDS)
    prof = db.professors.find_one({"email": body.email})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not found")
    
    validate_otp(db, "professors", prof, body.otp)
        
    clear_otp_and_link(db.professors, prof, body.telegram_id)
    logger.info("Professor linked successfully email=%s telegram_id=%s", body.email, body.telegram_id)
    return {"message": "Linked successfully", "name": prof["name"]}

@app.get("/api/professor/{telegram_id}")
def get_professor_info(telegram_id: int, db: Database = Depends(database.get_db)):
    from app.db.telegram_lookup import find_professor_doc, serialize_mongo_doc

    prof = serialize_mongo_doc(find_professor_doc(db, telegram_id))
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    return prof

@app.get("/api/professor/{telegram_id}/courses")
def get_professor_courses(telegram_id: int, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not found")
    
    course_codes = prof.get("courses", [])
    courses = list(db.courses.find({"course_code": {"$in": course_codes}}))
    return [format_doc(c) for c in courses]

@app.post("/api/professor/start-session")
def start_attendance_session(body: StartSessionSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    
    # 1. Rolling PIN windows (30s); session itself may last longer.
    display_token = attendance_session_service.new_display_token()
    
    # 2. QR sessions are intentionally short-lived to reduce screenshot/replay abuse.
    expires_at = (datetime.utcnow() + timedelta(seconds=ATTENDANCE_QR_EXPIRY_SECONDS)).isoformat()
    
    # 3. Create active session in DB
    db.attendance_sessions.update_many(
        {"course_code": body.course_code, "active": True},
        {"$set": {"active": False}}
    )

    try:
        lecture_number = grading_service.resolve_session_lecture_number(
            db, body.course_code, body.lecture_number
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    session_doc = {
        "course_code": body.course_code,
        "created_at": datetime.utcnow().isoformat(),
        "expires_at": expires_at,
        "active": True,
        "professor_id": prof["professor_id"],
        "lecture_number": lecture_number,
        "session_type": "qr",
        "otp_mode": "rolling",
        "display_token": display_token,
        "campus_lat": CAMPUS_LAT,
        "campus_lon": CAMPUS_LON,
        "campus_radius_meters": CAMPUS_RADIUS_METERS
    }
    result = db.attendance_sessions.insert_one(session_doc)
    session_doc["_id"] = result.inserted_id

    live = attendance_session_service.build_live_code_payload(session_doc)
    
    return {
        "status": "success",
        "course_code": body.course_code,
        "lecture_number": lecture_number,
        "session_id": live["session_id"],
        "otp": live["otp"],
        "seconds_remaining": live["seconds_remaining"],
        "window_seconds": live["window_seconds"],
        "expires_in_minutes": round(ATTENDANCE_QR_EXPIRY_SECONDS / 60, 2),
        "expires_in_seconds": ATTENDANCE_QR_EXPIRY_SECONDS,
        "deep_link": live["deep_link"],
        "qr_base64": live["qr_base64"],
        "display_token": display_token,
        "display_url": live["display_url"],
    }


@app.get("/api/professor/{telegram_id}/lecture-options/{course_code}")
def get_lecture_session_options(
    telegram_id: int,
    course_code: str,
    db: Database = Depends(database.get_db),
):
    """Lecture picker data for the streamlined Start Class Session flow."""
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    if course_code not in prof.get("courses", []):
        raise HTTPException(status_code=403, detail="Course not assigned to this professor")
    return grading_service.get_lecture_session_options(db, course_code)


@app.get("/api/professor/{telegram_id}/session/{session_id}/live")
def get_professor_session_live_code(
    telegram_id: int,
    session_id: str,
    db: Database = Depends(database.get_db),
):
    """Current rolling PIN/QR for professor live display refresh."""
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    from bson.objectid import ObjectId
    try:
        session = db.attendance_sessions.find_one({"_id": ObjectId(session_id)})
    except Exception:
        session = None
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.get("professor_id") != prof["professor_id"]:
        raise HTTPException(status_code=403, detail="Not your session")

    if not attendance_session_service.session_is_active(session):
        return {"active": False, "session_id": session_id}

    return attendance_session_service.build_live_code_payload(session)


@app.get("/api/attendance/live/{display_token}")
def get_public_attendance_live_code(display_token: str, db: Database = Depends(database.get_db)):
    """Public read-only live code for classroom projector page (token is unguessable)."""
    return attendance_session_service.resolve_public_live_session(db, display_token)


@app.get("/api/professor/{telegram_id}/active-sessions")
def get_professor_active_sessions(telegram_id: int, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not found")
        
    sessions = list(db.attendance_sessions.find({"professor_id": prof["professor_id"], "active": True}))
    valid_sessions = []
    
    for s in sessions:
        expires_at = datetime.fromisoformat(s["expires_at"])
        if datetime.utcnow() > expires_at:
            db.attendance_sessions.update_one({"_id": s["_id"]}, {"$set": {"active": False}})
        else:
            doc = format_doc(s)
            if attendance_session_service.session_is_active(s):
                live = attendance_session_service.build_live_code_payload(s)
                doc.update({
                    "otp": live["otp"],
                    "seconds_remaining": live["seconds_remaining"],
                    "window_seconds": live["window_seconds"],
                    "display_url": live.get("display_url"),
                })
            valid_sessions.append(doc)
            
    return valid_sessions

def compute_session_roster(course_code: str, db: Database):
    course = db.courses.find_one({"course_code": course_code})
    if not course:
        return {"marked": [], "unmarked": [], "marked_count": 0, "unmarked_count": 0, "total": 0}
        
    enrollments = list(db.enrollments.find({"course_id": course["course_id"]}))
    student_ids = [e["student_id"] for e in enrollments]
    students = list(db.students.find({"student_id": {"$in": student_ids}}))
    
    marked = []
    unmarked = []
    today_str = datetime.now().strftime("%Y-%m-%d")
    
    for s in students:
        att = db.attendance.find_one({
            "student_id": s["student_id"],
            "course_code": course_code,
            "date": today_str,
            "status": "Present"
        })
        student_info = {
            "name_en": s["full_name_en"],
            "name_ar": s["full_name_ar"],
            "academic_code": s["academic_code"]
        }
        if att:
            marked.append(student_info)
        else:
            unmarked.append(student_info)
            
    return {
        "marked": marked,
        "unmarked": unmarked,
        "marked_count": len(marked),
        "unmarked_count": len(unmarked),
        "total": len(students)
    }

@app.get("/api/professor/{telegram_id}/session-roster/{course_code}")
def get_session_roster(telegram_id: int, course_code: str, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not found")
        
    if course_code not in prof.get("courses", []):
        raise HTTPException(status_code=403, detail="You are not authorized for this course.")
        
    return compute_session_roster(course_code, db)

@app.post("/api/professor/close-session")
def close_attendance_session(body: CloseSessionSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not found")
        
    db.attendance_sessions.update_many(
        {"course_code": body.course_code, "active": True},
        {"$set": {"active": False}}
    )
    
    roster = compute_session_roster(body.course_code, db)
    return {
        "status": "closed",
        "message": f"Attendance session for {body.course_code} has been manually closed.",
        "roster": roster
    }


@app.post("/api/professor/delete-session")
def delete_attendance_session(body: CloseSessionSchema, db: Database = Depends(database.get_db)):
    """Remove active attendance session(s) for a course (professor cancel / cleanup)."""
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not found")
    if body.course_code not in prof.get("courses", []):
        raise HTTPException(status_code=403, detail="You are not authorized for this course.")

    result = db.attendance_sessions.delete_many({
        "course_code": body.course_code,
        "active": True,
    })
    return {
        "status": "deleted",
        "course_code": body.course_code,
        "deleted_count": result.deleted_count,
    }


class UploadMaterialSchema(BaseModel):
    telegram_id: int
    course_code: str = Field(..., min_length=1)
    filename: str = Field(..., min_length=1)
    file_id: str = Field(..., min_length=10, description="Telegram document file_id from the bot.")

    @field_validator("file_id", "course_code", "filename")
    @classmethod
    def strip_and_require(cls, v: str) -> str:
        value = (v or "").strip()
        if not value:
            raise ValueError("Field cannot be empty.")
        return value


@app.post("/api/professor/upload-material")
def upload_material(body: UploadMaterialSchema, db: Database = Depends(database.get_db)):
    try:
        prof, file_id = material_integrity.validate_material_upload_payload(
            db,
            telegram_id=body.telegram_id,
            file_id=body.file_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    material_doc = material_integrity.build_bot_material_document(
        prof=prof,
        course_code=body.course_code.strip(),
        filename=body.filename.strip(),
        file_id=file_id,
        category="General",
    )
    db.materials.insert_one(material_doc)
    db.course_materials.insert_one({**material_doc})
    return {"status": "success", "message": "Material registered in DB"}


@app.get("/api/grades")
def get_student_grades_portal_api(
    telegram_id: int = Query(..., description="Linked Telegram user id"),
    db: Database = Depends(database.get_db),
):
    """Structured academic scorecard for the Grades Mini App."""
    from app.services.student_grades_portal import get_student_grades_portal

    try:
        return get_student_grades_portal(telegram_id, db)
    except ValueError:
        raise HTTPException(status_code=404, detail="Student not linked")


@app.get("/api/student/{telegram_id}/materials")
def get_student_materials(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")
    
    # Enrolled courses
    enrollments = list(db.enrollments.find({"student_id": student.get("student_id")}))
    course_ids = [e.get("course_id") for e in enrollments if e.get("course_id") is not None]
    courses = list(db.courses.find({"course_id": {"$in": course_ids}}))
    course_codes = [c.get("course_code") for c in courses if c.get("course_code")]
    
    materials = list(db.materials.find({"course_code": {"$in": course_codes}}))
    return [format_doc(m) for m in materials]


@app.get("/api/student/{telegram_id}/academic-chart")
def get_student_academic_chart(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")
        
    student_id = student.get("student_id")
    if not student_id:
        raise HTTPException(status_code=404, detail="Student ID missing")
    
    # 1. Fetch current grades
    enrollments = list(db.enrollments.find({"student_id": student_id}))
    current_grades = []
    for en in enrollments:
        course_id = en.get("course_id")
        if not course_id:
            continue
        course = db.courses.find_one({"course_id": course_id})
        if course and course.get("course_code"):
            course_code = course.get("course_code")
            grade_doc = db.grades.find_one({"student_id": student_id, "course_code": course_code})
            score_val = grade_doc.get("score") if grade_doc else None
            if score_val is not None:
                current_grades.append({
                    "course_code": course_code,
                    "score": score_val
                })
                
    # 2. Fetch GPA history
    gpa_history = list(db.gpa_history.find({"student_id": student_id}).sort("semester_order", 1))
    
    # Fallback if no GPA history exists
    if not gpa_history:
        gpa_history = [
            {"semester": "Fall 2024", "gpa": round(student.get("gpa", 3.0) - 0.2, 2)},
            {"semester": "Spring 2025", "gpa": round(student.get("gpa", 3.0), 2)},
            {"semester": "Fall 2025", "gpa": round(student.get("gpa", 3.0) + 0.1, 2)}
        ]
        
    # Generate Matplotlib chart
    try:
        # Style configuration
        plt.style.use('ggplot' if 'ggplot' in plt.style.available else 'default')
        
        # Dual-plot subplots side by side
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5.5))
        fig.patch.set_facecolor('#0f172a')  # Slate 900
        
        # Subplot 1: GPA History (Line Plot)
        ax1.set_facecolor('#1e293b')  # Slate 800
        semesters = [x["semester"] for x in gpa_history]
        gpas = [x["gpa"] for x in gpa_history]
        
        ax1.plot(semesters, gpas, marker='o', color='#0ea5e9', linewidth=3, markersize=8, label='GPA')
        ax1.fill_between(semesters, gpas, color='#0ea5e9', alpha=0.15)
        
        ax1.set_title("GPA Progression", color='#f8fafc', fontsize=14, pad=15, fontweight='bold')
        ax1.set_xlabel("Semester", color='#94a3b8', labelpad=10)
        ax1.set_ylabel("GPA", color='#94a3b8', labelpad=10)
        ax1.set_ylim(0, 4.2)
        ax1.tick_params(colors='#94a3b8')
        ax1.grid(True, color='#334155', linestyle='--', alpha=0.5)
        
        for i, val in enumerate(gpas):
            ax1.annotate(f"{val:.2f}", (semesters[i], gpas[i]), textcoords="offset points", 
                         xytext=(0, 10), ha='center', color='#f8fafc', fontweight='bold')
                         
        # Subplot 2: Course Grades (Bar Plot)
        ax2.set_facecolor('#1e293b')
        if current_grades:
            courses = [x["course_code"] for x in current_grades]
            scores = [x["score"] for x in current_grades]
        else:
            courses = ["No Grades"]
            scores = [0.0]
            
        colors = []
        for s in scores:
            if s >= 85:
                colors.append('#10b981') # Emerald
            elif s >= 70:
                colors.append('#f59e0b') # Amber
            else:
                colors.append('#ef4444') # Rose
                
        bars = ax2.bar(courses, scores, color=colors, width=0.5, edgecolor='#0f172a', linewidth=1)
        ax2.set_title("Current Course Grades", color='#f8fafc', fontsize=14, pad=15, fontweight='bold')
        ax2.set_xlabel("Course Code", color='#94a3b8', labelpad=10)
        ax2.set_ylabel("Score / 100", color='#94a3b8', labelpad=10)
        ax2.set_ylim(0, 110)
        ax2.tick_params(colors='#94a3b8')
        ax2.grid(True, color='#334155', linestyle='--', alpha=0.5)
        
        for bar in bars:
            height = bar.get_height()
            ax2.annotate(f"{height:.1f}" if height > 0 else "N/A", 
                         xy=(bar.get_x() + bar.get_width() / 2, height),
                         xytext=(0, 3), textcoords="offset points",
                         ha='center', va='bottom', color='#f8fafc', fontweight='bold')
                         
        # Adjust layout
        student_name = student.get("full_name_en", "Student")
        plt.suptitle(f"Academic Performance Dashboard - {student_name}", color='#f8fafc', fontsize=16, fontweight='bold', y=0.98)
        plt.tight_layout()
        
        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=300, facecolor=fig.get_facecolor(), edgecolor='none')
        buf.seek(0)
        plt.close(fig)
        
        return StreamingResponse(buf, media_type="image/png")
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Chart generation failed: {str(e)}")


# =============================================================================
# NEW FEATURE ROUTES (Features 1-10) — ADDITIVE, no existing routes modified
# =============================================================================

# --- Feature 1: Attendance Session Extension ---

@app.post("/api/professor/extend-session")
def extend_attendance_session(body: ExtendSessionSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    session = db.attendance_sessions.find_one({"course_code": body.course_code, "active": True})
    if not session:
        raise HTTPException(status_code=404, detail="No active session found for this course")

    current_expires = datetime.fromisoformat(session["expires_at"])
    new_expires = current_expires + timedelta(minutes=body.extend_minutes)

    db.attendance_sessions.update_one(
        {"_id": session["_id"]},
        {"$set": {"expires_at": new_expires.isoformat()}}
    )
    logger.info("Session extended course=%s by=%d min by prof=%s", body.course_code, body.extend_minutes, body.telegram_id)
    return {
        "status": "extended",
        "course_code": body.course_code,
        "new_expires_at": new_expires.isoformat(),
        "extended_by_minutes": body.extend_minutes,
        "session_seconds_remaining": max(0, int((new_expires - datetime.utcnow()).total_seconds())),
    }


# --- Feature 2: Student Roster Upload ---

@app.post("/api/student/schedule-assistant")
def schedule_assistant(body: ScheduleQuerySchema, db: Database = Depends(database.get_db)):
    from app.services.ai_schedule_assistant import answer_schedule_query, SCHEDULE_QUERY_FALLBACK

    try:
        response_text = answer_schedule_query(body.telegram_id, body.query)
        status = "error" if response_text == SCHEDULE_QUERY_FALLBACK else "success"
        return {"status": status, "response": response_text}
    except Exception as e:
        logging.getLogger(__name__).error(f"Schedule assistant endpoint failed: {e}")
        return {"status": "error", "response": SCHEDULE_QUERY_FALLBACK}

@app.post("/api/admin/upload-schedule")
def upload_academic_schedule(body: UploadScheduleSchema, db: Database = Depends(database.get_db)):
    # Authenticate via telegram_id if needed, assuming admin/professor check here
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=403, detail="Unauthorized. Only professors/admins can upload schedules.")
        
    for sched in body.schedules:
        # We store them by course and type
        db.academic_schedules.insert_one({
            "course": sched.get("course", "Unknown"),
            "section": sched.get("section", "Unknown"),
            "date": sched.get("date", ""),
            "time": sched.get("time", ""),
            "location": sched.get("location", ""),
            "type": sched.get("type", "Lecture"),
            "uploaded_by": prof["professor_id"],
            "uploaded_at": datetime.utcnow().isoformat()
        })
    return {"status": "success", "inserted": len(body.schedules)}

@app.post("/api/professor/upload-roster")
def upload_course_roster(body: UploadRosterSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    if body.course_code not in prof.get("courses", []):
        raise HTTPException(status_code=403, detail="Not authorized for this course")

    # Upsert roster (replace existing roster for this course)
    db.course_rosters.update_one(
        {"course_code": body.course_code},
        {"$set": {
            "course_code": body.course_code,
            "professor_id": prof["professor_id"],
            "students": body.students,
            "uploaded_at": datetime.utcnow().isoformat()
        }},
        upsert=True
    )
    logger.info("Roster uploaded course=%s students=%d", body.course_code, len(body.students))
    return {"status": "success", "course_code": body.course_code, "student_count": len(body.students)}


@app.get("/api/professor/{telegram_id}/roster/{course_code}")
def get_course_roster(telegram_id: int, course_code: str, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    roster = db.course_rosters.find_one({"course_code": course_code})
    if not roster:
        raise HTTPException(status_code=404, detail="No roster uploaded for this course")
    return {"course_code": course_code, "students": roster["students"], "uploaded_at": roster.get("uploaded_at")}


# --- Feature 3: Lecture-Based Attendance Grading ---

@app.post("/api/professor/set-lecture-grading")
def set_lecture_grading(body: SetLectureGradingSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    if body.attendance_points_per_lecture is not None:
        points_per_lecture = body.attendance_points_per_lecture
    elif body.total_marks is not None and body.total_lectures > 0:
        points_per_lecture = round(body.total_marks / body.total_lectures, 4)
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide attendance_points_per_lecture or total_marks with total_lectures.",
        )

    try:
        config = grading_service.configure_course_grading(
            db=db,
            professor_id=prof["professor_id"],
            course_code=body.course_code,
            total_lectures=body.total_lectures,
            attendance_points_per_lecture=points_per_lecture,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "status": "configured",
        "course_code": body.course_code,
        "attendance_points_per_lecture": points_per_lecture,
        "mark_per_lecture": points_per_lecture,
        "total_marks": config.get("total_marks"),
        "excel_path": config.get("excel_path"),
    }


@app.post("/api/professor/set-course-grading-config")
def set_course_grading_config(body: SetCourseGradingConfigSchema, db: Database = Depends(database.get_db)):
    """Configure course using the dedicated grading schema (points per lecture + total lectures)."""
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    try:
        config = grading_service.configure_course_grading(
            db=db,
            professor_id=prof["professor_id"],
            course_code=body.course_code,
            total_lectures=body.total_lectures,
            attendance_points_per_lecture=body.attendance_points_per_lecture,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "status": "configured",
        "course_code": body.course_code,
        "attendance_points_per_lecture": body.attendance_points_per_lecture,
        "total_lectures": body.total_lectures,
        "total_marks": config.get("total_marks"),
        "excel_path": config.get("excel_path"),
    }


# --- Feature 4: Excel Attendance Gradebook ---

@app.get("/api/professor/{telegram_id}/gradebook/{course_code}")
def get_attendance_gradebook(telegram_id: int, course_code: str, db: Database = Depends(database.get_db)):
    from app.services.excel_manager import excel_manager

    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    if excel_manager.exists(course_code):
        buffer = grading_service.export_attendance_gradebook_bytes(db, course_code)
        return StreamingResponse(
            buffer,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={course_code}_gradebook.xlsx"},
        )

    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    roster_students = grading_service.get_course_roster(db, course_code)
    if not roster_students:
        raise HTTPException(status_code=404, detail="No students found for this course")

    config = grading_service.get_grading_config(db, course_code)
    total_lectures = config["total_lectures"] if config else 0
    mark_per_lecture = grading_service.get_points_per_lecture(config) if config else 0.0

    sessions = list(db.attendance_sessions.find({"course_code": course_code}).sort("created_at", 1))
    all_sessions = sessions[:total_lectures] if total_lectures > 0 else sessions

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"{course_code} Gradebook"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    present_fill = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
    absent_fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")

    headers = ["Student ID", "Student Name"]
    for i in range(1, len(all_sessions) + 1):
        headers.append(f"Lecture {i}")
    headers.extend(["Quiz Score", "Assignment Score", "Midterm", "Final", "Total"])

    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for row_idx, student in enumerate(roster_students, 2):
        roster_id = str(student.get("student_id", ""))
        real_name = student.get("name") or grading_service.resolve_gradebook_row_name(db, roster_id)
        ws.cell(row=row_idx, column=1, value=roster_id)
        ws.cell(row=row_idx, column=2, value=real_name)

        total_marks_earned = 0.0
        for col_offset, session in enumerate(all_sessions, 3):
            session_date = session.get("created_at", "")[:10]
            db_student = db.students.find_one({"academic_code": roster_id})
            att_filters = [{"academic_code": roster_id}]
            if db_student:
                att_filters.append({"student_id": db_student.get("student_id")})
            if student.get("db_student_id"):
                att_filters.append({"student_id": student.get("db_student_id")})
            att = db.attendance.find_one({
                "course_code": course_code,
                "date": session_date,
                "status": "Present",
                "$or": att_filters
            })
            if att:
                cell = ws.cell(row=row_idx, column=col_offset, value=round(mark_per_lecture, 2))
                cell.fill = present_fill
                total_marks_earned += mark_per_lecture
            else:
                cell = ws.cell(row=row_idx, column=col_offset, value=0)
                cell.fill = absent_fill

        ws.cell(row=row_idx, column=len(headers), value=round(total_marks_earned, 2))

    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 30)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={course_code}_gradebook.xlsx"},
    )


# --- Feature 5: Organized Course Materials ---

@app.post("/api/professor/create-material-category")
def create_material_category(body: CreateMaterialCategorySchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    existing = db.material_categories.find_one({
        "course_code": body.course_code,
        "category_name": body.category_name
    })
    if existing:
        return {"status": "exists", "message": "Category already exists"}

    db.material_categories.insert_one({
        "course_code": body.course_code,
        "professor_id": prof["professor_id"],
        "category_name": body.category_name,
        "created_at": datetime.utcnow().isoformat()
    })
    return {"status": "created", "course_code": body.course_code, "category_name": body.category_name}


@app.get("/api/professor/{telegram_id}/material-categories/{course_code}")
def get_material_categories(telegram_id: int, course_code: str, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    names = set()
    for c in db.material_categories.find({"course_code": course_code}):
        if c.get("category_name"):
            names.add(c["category_name"])

    course_filter = {"$or": [{"course_code": course_code}, {"course_name": course_code}]}
    for m in db.course_materials.find(course_filter):
        names.add(m.get("category") or "General")
    for m in db.materials.find(course_filter):
        names.add(m.get("category") or "General")

    return sorted(names) if names else ["General"]


def _material_category_filter(course_code: str, category_name: str) -> dict:
    return {
        "$or": [{"course_code": course_code}, {"course_name": course_code}],
        "category": category_name,
    }


def _count_category_materials(db: Database, course_code: str, category_name: str) -> int:
    """Count unique materials in a category across both bot collections."""
    filt = _material_category_filter(course_code, category_name)
    seen: set[str] = set()
    for coll_name in ("materials", "course_materials"):
        for doc in db[coll_name].find(filt):
            seen.add(str(doc.get("file_id") or doc["_id"]))
    return len(seen)


@app.get("/api/professor/{telegram_id}/material-categories-detail/{course_code}")
def get_material_categories_detail(telegram_id: int, course_code: str, db: Database = Depends(database.get_db)):
    """Return categories with material counts for professor category management."""
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    names = set()
    for c in db.material_categories.find({"course_code": course_code}):
        if c.get("category_name"):
            names.add(c["category_name"])
    course_filter = {"$or": [{"course_code": course_code}, {"course_name": course_code}]}
    for m in db.course_materials.find(course_filter):
        names.add(m.get("category") or "General")
    for m in db.materials.find(course_filter):
        names.add(m.get("category") or "General")

    result = []
    for name in sorted(names) if names else ["General"]:
        result.append({
            "category_name": name,
            "material_count": _count_category_materials(db, course_code, name),
        })
    return result


@app.post("/api/professor/delete-material-category")
def delete_material_category(body: DeleteMaterialCategorySchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    material_count = _count_category_materials(db, body.course_code, body.category_name)
    if material_count > 0 and not body.cascade:
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"Category '{body.category_name}' contains {material_count} material(s).",
                "material_count": material_count,
                "requires_cascade": True,
            },
        )

    filt = _material_category_filter(body.course_code, body.category_name)
    materials_deleted = 0
    if body.cascade and material_count > 0:
        r1 = db.materials.delete_many(filt)
        r2 = db.course_materials.delete_many(filt)
        materials_deleted = r1.deleted_count + r2.deleted_count

    db.material_categories.delete_one({
        "course_code": body.course_code,
        "category_name": body.category_name,
    })
    return {
        "status": "deleted",
        "course_code": body.course_code,
        "category_name": body.category_name,
        "materials_deleted": materials_deleted,
        "cascade": body.cascade,
    }


@app.post("/api/professor/rename-material-category")
def rename_material_category(body: RenameMaterialCategorySchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    db.material_categories.update_one(
        {"course_code": body.course_code, "category_name": body.old_name},
        {"$set": {"category_name": body.new_name}}
    )
    # Keep already-uploaded materials consistent with the renamed category
    db.materials.update_many(
        {"course_code": body.course_code, "category": body.old_name},
        {"$set": {"category": body.new_name}}
    )
    db.course_materials.update_many(
        {"$or": [{"course_code": body.course_code}, {"course_name": body.course_code}], "category": body.old_name},
        {"$set": {"category": body.new_name}}
    )
    return {"status": "renamed", "old_name": body.old_name, "new_name": body.new_name}


@app.get("/api/student/{telegram_id}/materials-categorized")
def get_student_materials_categorized(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")

    enrollments = list(db.enrollments.find({"student_id": student.get("student_id")}))
    course_ids = [e.get("course_id") for e in enrollments if e.get("course_id") is not None]
    courses = list(db.courses.find({"course_id": {"$in": course_ids}}))
    course_codes = [c.get("course_code") for c in courses if c.get("course_code")]

    # Get materials for enrolled courses (support both course_code and legacy course_name)
    materials = list(db.course_materials.find({
        "$or": [
            {"course_code": {"$in": course_codes}},
            {"course_name": {"$in": course_codes}},
        ]
    }))
    if not materials:
        materials = list(db.materials.find({
            "$or": [
                {"course_code": {"$in": course_codes}},
                {"course_name": {"$in": course_codes}},
            ]
        }))

    from collections import defaultdict
    grouped = defaultdict(lambda: defaultdict(list))
    for m in materials:
        course_key = m.get("course_code") or m.get("course_name")
        if not course_key:
            continue
        grouped[course_key][m.get("category", "General")].append({
            "file_name": m.get("file_name") or m.get("filename"),
            "file_id": str(m.get("file_id", "")),
            "id": str(m["_id"])
        })

    result = []
    for course_code, categories in grouped.items():
        for cat_name, files in categories.items():
            result.append({
                "course_code": course_code,
                "category": cat_name,
                "files": files
            })
    return result


@app.post("/api/professor/upload-material-categorized")
def upload_material_categorized(body: UploadMaterialCategorizedSchema, db: Database = Depends(database.get_db)):
    """Register course material uploaded via the Telegram bot only."""
    try:
        prof, file_id = material_integrity.validate_material_upload_payload(
            db,
            telegram_id=body.telegram_id,
            file_id=body.file_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    material_doc = material_integrity.build_bot_material_document(
        prof=prof,
        course_code=body.course_code.strip(),
        filename=body.filename.strip(),
        file_id=file_id,
        category=(body.category or "General").strip() or "General",
    )
    db.materials.insert_one(material_doc)
    db.course_materials.insert_one({**material_doc})
    return {"status": "success", "message": "Material registered with category"}


@app.post("/api/admin/cleanup-materials")
def admin_cleanup_materials(body: AdminCleanupMaterialsSchema, db: Database = Depends(database.get_db)):
    """
    Remove materials that lack Telegram bot metadata (file_id / professor_id).
    Professors linked via telegram_id may trigger this maintenance endpoint.
    """
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=403, detail="Unauthorized. Professor login required.")

    summary = material_integrity.cleanup_orphaned_materials(db, dry_run=body.dry_run)

    remaining = {
        name: db[name].count_documents({})
        for name in material_integrity.MATERIAL_COLLECTIONS
    }
    summary["remaining_counts"] = remaining
    summary["sanitized"] = not body.dry_run and summary["total_orphaned"] == summary["total_deleted"]
    return summary


# --- Feature 6: Professor-Created Quizzes ---

@app.post("/api/professor/create-quiz")
def create_prof_quiz(body: CreateProfQuizSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    quiz_doc = {
        "professor_id": prof["professor_id"],
        "course_code": body.course_code,
        "title": body.title,
        "questions": body.questions,
        "created_at": datetime.utcnow().isoformat(),
        "poll_ids": [],  # filled after sending polls
    }
    if body.duration_minutes is not None:
        quiz_doc["duration_minutes"] = int(body.duration_minutes)
    if body.delivery_method:
        method = body.delivery_method.strip().lower()
        if method in ("poll", "webapp"):
            quiz_doc["delivery_method"] = method
    result = db.prof_quizzes.insert_one(quiz_doc)
    return {"status": "created", "quiz_id": str(result.inserted_id)}


@app.post("/api/professor/quiz-answer")
def record_quiz_answer(body: RecordQuizAnswerSchema, db: Database = Depends(database.get_db)):
    quiz = db.prof_quizzes.find_one({"poll_ids": body.poll_id})
    if not quiz:
        return {"status": "ignored"}

    # Find which question this poll corresponds to
    poll_ids = quiz.get("poll_ids") or []
    questions = quiz.get("questions") or []
    num_questions = len(questions)
    question_index = -1
    is_correct = False
    if body.poll_id in poll_ids:
        global_idx = poll_ids.index(body.poll_id)
        if num_questions > 0:
            question_index = global_idx % num_questions
        else:
            question_index = global_idx
    else:
        resolved = resolve_question_index(quiz, body.poll_id)
        if resolved is not None:
            question_index = resolved

    if 0 <= question_index < num_questions:
        q = questions[question_index]
        is_correct = (body.option_id == q.get("correct_index", q.get("correct_option_index", -1)))

    student = db.students.find_one({"telegram_id": body.telegram_id})
    resolved_name = grading_service.registered_student_name(
        student,
        body.student_name,
    ) or (str(body.telegram_id) if student is None else "")

    db.quiz_results.update_one(
        {"quiz_id": str(quiz["_id"]), "telegram_id": body.telegram_id, "poll_id": body.poll_id},
        {"$set": {
            "quiz_id": str(quiz["_id"]),
            "course_code": quiz["course_code"],
            "telegram_id": body.telegram_id,
            "student_id": student.get("student_id") if student else None,
            "student_name": resolved_name,
            "poll_id": body.poll_id,
            "question_index": question_index if question_index >= 0 else None,
            "option_id": body.option_id,
            "is_correct": is_correct,
            "answered_at": datetime.utcnow().isoformat(),
            "status": "Completed",
            "cheated": False,
        }},
        upsert=True
    )

    quiz_sync = grading_service.sync_quiz_completion_to_gradebook(
        db,
        quiz,
        body.telegram_id,
        student_name=body.student_name,
    )

    response = {"status": "recorded", "is_correct": is_correct}
    if quiz_sync:
        response["quiz_sync"] = quiz_sync
    return response


@app.post("/api/professor/quiz-add-poll-id")
def add_poll_id_to_quiz(quiz_id: str, poll_id: str, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    try:
        db.prof_quizzes.update_one(
            {"_id": ObjectId(quiz_id)},
            {"$push": {"poll_ids": poll_id}}
        )
        return {"status": "ok"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/quizzes/{quiz_id}")
def get_quiz_for_webapp(
    quiz_id: str,
    student_id: Optional[int] = Query(default=None),
    user_id: Optional[int] = Query(default=None),
    db: Database = Depends(database.get_db),
):
    """Load quiz questions for the Telegram Mini App (correct answers withheld)."""
    resolved_student_id = student_id if student_id is not None else user_id
    if resolved_student_id is None:
        raise HTTPException(status_code=422, detail="student_id or user_id is required")

    try:
        return get_quiz_for_student(
            db,
            normalize_quiz_id(quiz_id),
            int(resolved_student_id),
        )
    except QuizAttemptLockedError:
        raise HTTPException(
            status_code=403,
            detail="Quiz already submitted or locked.",
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/quizzes/submit")
def submit_quiz_webapp(body: QuizSubmitSchema, db: Database = Depends(database.get_db)):
    """
    Submit a Mini App quiz attempt.

    ``reason`` may be ``completed`` or ``cheating_detected``. On cheating detection,
    the entire quiz is scored as 0 (no partial credit) and the attempt is locked.
    """
    try:
        payload = process_quiz_submit(
            db,
            student_id=body.student_id,
            quiz_id=normalize_quiz_id(body.quiz_id),
            answers=[a.model_dump() for a in body.answers],
            reason=body.reason or "completed",
        )
        return payload
    except ValueError as exc:
        detail = str(exc)
        status = 409 if "already submitted" in detail.lower() else 404
        raise HTTPException(status_code=status, detail=detail)
    except Exception as exc:
        logger.error("Quiz webapp submit error: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to submit quiz")


@app.get("/api/professor/quiz-analytics/{quiz_id}")
def get_quiz_analytics(quiz_id: str, telegram_id: int, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    try:
        quiz = db.prof_quizzes.find_one({"_id": ObjectId(quiz_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid quiz ID")
        
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")
        
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof or prof["professor_id"] != quiz["professor_id"]:
        raise HTTPException(status_code=403, detail="Unauthorized")

    return build_quiz_analytics(db, quiz)


# --- Feature 7: Quiz Gradebook ---

@app.get("/api/professor/{telegram_id}/quiz-gradebook/{course_code}")
def get_quiz_gradebook(
    telegram_id: int,
    course_code: str,
    quiz_id: Optional[str] = None,
    db: Database = Depends(database.get_db),
):
    from app.services.quiz_gradebook_export import (
        export_course_quiz_summary_gradebook_bytes,
        export_single_quiz_gradebook_bytes,
    )

    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    try:
        if quiz_id:
            buffer = export_single_quiz_gradebook_bytes(
                db,
                course_code,
                quiz_id,
                prof["professor_id"],
            )
            filename = f"{course_code}_quiz_{quiz_id[-6:]}_gradebook.xlsx"
        else:
            buffer = export_course_quiz_summary_gradebook_bytes(
                db,
                course_code,
                prof["professor_id"],
            )
            filename = f"{course_code}_quiz_gradebook.xlsx"
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# --- Feature 8: Assignment Management ---

@app.post("/api/professor/create-assignment")
def create_assignment(body: CreateAssignmentSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    try:
        due = datetime.strptime(body.due_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid due date format. Use YYYY-MM-DD.")
    if due < datetime.utcnow().date():
        raise HTTPException(status_code=400, detail="Due date must not be in the past.")

    doc = {
        "professor_id": prof["professor_id"],
        "course_code": body.course_code,
        "title": body.title,
        "description": body.description,
        "due_date": body.due_date,
        "created_at": datetime.utcnow().isoformat(),
        "published": True
    }
    result = db.prof_assignments.insert_one(doc)
    assignment_id = str(result.inserted_id)
    logger.info("Assignment created course=%s title=%s", body.course_code, body.title)

    db.deadlines.update_one(
        {"course_code": body.course_code, "assignment_id": assignment_id},
        {"$set": {
            "course_code": body.course_code,
            "assignment_id": assignment_id,
            "subject": body.title,
            "date": body.due_date,
            "type": "Assignment",
            "description": body.description[:500] if body.description else "",
            "updated_at": datetime.utcnow().isoformat(),
        }},
        upsert=True,
    )
    return {"status": "created", "assignment_id": assignment_id}


@app.post("/api/professor/delete-assignment")
def delete_assignment(body: DeleteAssignmentSchema, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    try:
        assignment_id = body.assignment_id
        result = db.prof_assignments.delete_one({
            "_id": ObjectId(assignment_id),
            "professor_id": prof["professor_id"],
        })
        if result.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Assignment not found or not authorized")
        db.assignment_submissions_prof.delete_many({"assignment_id": assignment_id})
        db.deadlines.delete_many({"assignment_id": assignment_id})
        return {"status": "deleted"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/professor/{telegram_id}/assignment/{assignment_id}")
def get_professor_assignment(telegram_id: int, assignment_id: str, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId

    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    try:
        assignment = db.prof_assignments.find_one({
            "_id": ObjectId(assignment_id),
            "professor_id": prof["professor_id"],
        })
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid assignment ID")
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return format_doc(assignment)


@app.post("/api/professor/update-assignment")
def update_assignment(body: UpdateAssignmentSchema, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId

    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    if not any([body.title, body.description, body.due_date]):
        raise HTTPException(status_code=400, detail="At least one field (title, description, due_date) is required.")

    try:
        assignment = db.prof_assignments.find_one({
            "_id": ObjectId(body.assignment_id),
            "professor_id": prof["professor_id"],
        })
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid assignment ID")
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found or not authorized")

    updates: dict = {"updated_at": datetime.utcnow().isoformat()}
    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="Title cannot be empty.")
        updates["title"] = title
    if body.description is not None:
        updates["description"] = body.description.strip()
    if body.due_date is not None:
        try:
            due = datetime.strptime(body.due_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid due date format. Use YYYY-MM-DD.")
        if due < datetime.utcnow().date():
            raise HTTPException(status_code=400, detail="Due date must not be in the past.")
        updates["due_date"] = body.due_date.strip()

    db.prof_assignments.update_one({"_id": ObjectId(body.assignment_id)}, {"$set": updates})

    deadline_set = {
        "updated_at": datetime.utcnow().isoformat(),
    }
    if "title" in updates:
        deadline_set["subject"] = updates["title"]
    if "description" in updates:
        deadline_set["description"] = updates["description"][:500]
    if "due_date" in updates:
        deadline_set["date"] = updates["due_date"]
    db.deadlines.update_one(
        {"assignment_id": body.assignment_id},
        {"$set": deadline_set},
    )

    updated = db.prof_assignments.find_one({"_id": ObjectId(body.assignment_id)})
    return {"status": "updated", "assignment": format_doc(updated)}


@app.get("/api/student/{telegram_id}/assignments")
def get_student_assignments(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")

    enrollments = list(db.enrollments.find({"student_id": student.get("student_id")}))
    course_ids = [e.get("course_id") for e in enrollments if e.get("course_id") is not None]
    courses = list(db.courses.find({"course_id": {"$in": course_ids}}))
    course_codes = [c.get("course_code") for c in courses if c.get("course_code")]

    assignments = list(db.prof_assignments.find({"course_code": {"$in": course_codes}, "published": True}))
    return [format_doc(a) for a in assignments]


@app.post("/api/student/submit-assignment")
def submit_assignment(body: StudentSubmitAssignmentSchema, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    student = db.students.find_one({"telegram_id": body.telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")

    try:
        assignment = db.prof_assignments.find_one({"_id": ObjectId(body.assignment_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid assignment ID")

    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")

    due_date_str = assignment.get("due_date")
    if due_date_str:
        try:
            # Hard deadline enforcement (end of the due date day UTC)
            due_date = datetime.strptime(due_date_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
            if datetime.utcnow() > due_date:
                raise HTTPException(status_code=400, detail="The deadline for this assignment has passed.")
        except ValueError:
            pass # If due_date is malformed, ignore strict enforcement

    existing = db.assignment_submissions_prof.find_one({
        "assignment_id": body.assignment_id,
        "student_id": student["student_id"]
    })
    if existing:
        return {"status": "already_submitted", "message": "You already submitted this assignment"}

    db.assignment_submissions_prof.insert_one({
        "assignment_id": body.assignment_id,
        "student_id": student["student_id"],
        "student_name": student.get("full_name_en", ""),
        "academic_code": student.get("academic_code", ""),
        "course_code": assignment.get("course_code", ""),
        "file_id": body.file_id,
        "file_name": body.file_name,
        "submission_date": datetime.utcnow().isoformat(),
        "submitted_at": datetime.utcnow().isoformat(),
        "grade": None,
    })
    return {"status": "submitted", "message": f"Assignment '{assignment['title']}' submitted successfully"}


@app.get("/api/professor/{telegram_id}/assignment-submissions/{assignment_id}")
def get_assignment_submissions(telegram_id: int, assignment_id: str, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    subs = list(db.assignment_submissions_prof.find({"assignment_id": assignment_id}))
    return [format_doc(s) for s in subs]


@app.get("/api/professor/{telegram_id}/submission/{submission_id}")
def get_professor_submission(telegram_id: int, submission_id: str, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId

    prof = db.professors.find_one({"telegram_id": telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    try:
        submission = db.assignment_submissions_prof.find_one({"_id": ObjectId(submission_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid submission ID")
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    try:
        assignment = db.prof_assignments.find_one({"_id": ObjectId(submission["assignment_id"])})
    except Exception:
        assignment = None
    if not assignment or assignment.get("professor_id") != prof["professor_id"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    return format_doc(submission)


@app.post("/api/professor/ai-grade-submission")
def ai_grade_submission_endpoint(body: AIReviewAssignmentSchema, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    from app.services.assignment_grading_service import ai_grade_submission

    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    try:
        assignment = db.prof_assignments.find_one({"_id": ObjectId(body.assignment_id)})
        submission = db.assignment_submissions_prof.find_one({"_id": ObjectId(body.submission_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid ID")

    if not assignment or not submission:
        raise HTTPException(status_code=404, detail="Assignment or submission not found")
    if assignment.get("professor_id") != prof["professor_id"]:
        raise HTTPException(status_code=403, detail="Not authorized")

    try:
        result = ai_grade_submission(assignment, submission, target_grade=body.target_grade)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        logger.error("AI grade failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"AI grading failed: {exc}")

    db.assignment_submissions_prof.update_one(
        {"_id": ObjectId(body.submission_id)},
        {"$set": {
            "ai_review": result["review"],
            "ai_suggested_grade": result["suggested_grade"],
            "ai_reviewed_at": datetime.utcnow().isoformat(),
        }},
    )
    return {"status": "graded", **result}


@app.post("/api/professor/grade-submission")
def grade_submission(body: GradeSubmissionSchema, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId

    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    try:
        submission = db.assignment_submissions_prof.find_one({"_id": ObjectId(body.submission_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid submission ID")

    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")

    try:
        assignment = db.prof_assignments.find_one({"_id": ObjectId(submission["assignment_id"])})
    except Exception:
        assignment = None

    if not assignment or assignment.get("professor_id") != prof["professor_id"]:
        raise HTTPException(status_code=403, detail="Not authorized to grade this submission")

    db.assignment_submissions_prof.update_one(
        {"_id": ObjectId(body.submission_id)},
        {"$set": {
            "grade": body.grade,
            "graded_at": datetime.utcnow().isoformat(),
            "grading_mode": body.grading_mode or "manual",
        }},
    )

    student = db.students.find_one({"student_id": submission.get("student_id")})
    course_code = assignment.get("course_code", submission.get("course_code", ""))
    if student and course_code:
        grading_service.sync_assignment_grade_to_gradebook(db, student, course_code, body.grade)
        grading_service.upsert_student_grades(
            db,
            student_id=student["student_id"],
            course_code=course_code,
            assignment_score=body.grade,
        )

    return {
        "status": "graded",
        "grade": body.grade,
        "student_name": submission.get("student_name"),
        "course_code": course_code,
    }


# --- Feature 9: AI Assignment Review ---

@app.post("/api/professor/ai-review-assignment")
def ai_review_assignment(body: AIReviewAssignmentSchema, db: Database = Depends(database.get_db)):
    from bson.objectid import ObjectId
    import os

    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")

    try:
        assignment = db.prof_assignments.find_one({"_id": ObjectId(body.assignment_id)})
        submission = db.assignment_submissions_prof.find_one({"_id": ObjectId(body.submission_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid ID")

    if not assignment or not submission:
        raise HTTPException(status_code=404, detail="Assignment or submission not found")

    try:
        from groq import Groq as GroqClient
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise HTTPException(status_code=503, detail="GROQ_API_KEY not configured")

        client = GroqClient(api_key=api_key)
        prompt = (
            f"You are an academic assignment reviewer assistant. Review the following student submission.\n\n"
            f"Assignment Title: {assignment['title']}\n"
            f"Assignment Description: {assignment['description']}\n"
            f"Student Name: {submission.get('student_name', 'Unknown')}\n"
            f"Submitted File: {submission.get('file_name', 'Unknown')}\n\n"
            f"Note: Since you cannot read the actual file content, provide a general review framework "
            f"based on the assignment description. Focus on:\n"
            f"1. Relevance to instructions\n"
            f"2. Key areas the student should address\n"
            f"3. Improvement suggestions\n"
            f"4. A review summary\n\n"
            f"IMPORTANT: Do NOT assign a grade. This is a review only. Final grading is the professor's responsibility."
        )

        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3
        )
        review_text = response.choices[0].message.content

        # Store the review in the submission record
        db.assignment_submissions_prof.update_one(
            {"_id": ObjectId(body.submission_id)},
            {"$set": {"ai_review": review_text, "reviewed_at": datetime.utcnow().isoformat()}}
        )

        return {"status": "reviewed", "review": review_text}
    except Exception as e:
        logger.error("AI review failed: %s", str(e))
        raise HTTPException(status_code=500, detail=f"AI review failed: {str(e)}")


# --- Feature 10: Course Announcements ---

@app.post("/api/professor/send-announcement")
def send_course_announcement(body: CourseAnnouncementSchema, db: Database = Depends(database.get_db)):
    prof = db.professors.find_one({"telegram_id": body.telegram_id})
    if not prof:
        raise HTTPException(status_code=404, detail="Professor not linked")
    if body.course_code not in prof.get("courses", []):
        raise HTTPException(status_code=403, detail="Not authorized for this course")

    # Store announcement
    announcement_doc = {
        "professor_id": prof["professor_id"],
        "professor_name": prof.get("name", "Professor"),
        "course_code": body.course_code,
        "announcement_type": body.announcement_type,
        "message": body.message,
        "created_at": datetime.utcnow().isoformat()
    }
    result = db.course_announcements.insert_one(announcement_doc)

    # Get enrolled students in this course
    course = db.courses.find_one({"course_code": body.course_code})
    enrolled_student_ids = []
    if course:
        enrollments = list(db.enrollments.find({"course_id": course["course_id"]}))
        enrolled_student_ids = [e["student_id"] for e in enrollments]

    enrolled_students = list(db.students.find({
        "student_id": {"$in": enrolled_student_ids},
        "telegram_id": {"$ne": None}
    }))

    return {
        "status": "stored",
        "announcement_id": str(result.inserted_id),
        "target_student_count": len(enrolled_students),
        "enrolled_telegram_ids": [s["telegram_id"] for s in enrolled_students]
    }


@app.get("/api/student/{telegram_id}/announcements")
def get_student_announcements(telegram_id: int, db: Database = Depends(database.get_db)):
    student = db.students.find_one({"telegram_id": telegram_id})
    if not student:
        raise HTTPException(status_code=404, detail="Student not linked")

    enrollments = list(db.enrollments.find({"student_id": student.get("student_id")}))
    course_ids = [e.get("course_id") for e in enrollments if e.get("course_id") is not None]
    courses = list(db.courses.find({"course_id": {"$in": course_ids}}))
    course_codes = [c.get("course_code") for c in courses if c.get("course_code")]

    announcements = list(
        db.course_announcements.find({
            "course_code": {"$in": course_codes},
            "is_deleted": {"$ne": True},
        }).sort("created_at", -1).limit(20)
    )
    return [format_doc(a) for a in announcements]
