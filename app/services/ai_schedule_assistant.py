import os
import logging
from typing import List, Dict, Any
from app.db.database import db_instance

logger = logging.getLogger(__name__)

SCHEDULE_QUERY_FALLBACK = (
    "عذراً، لم أستطع فهم سؤالك. يرجى كتابة السؤال بشكل أوضح "
    "(مثال: متى محاضرتي القادمة؟) 🤔"
)

def get_student_schedules(telegram_id: int) -> List[Dict[str, Any]]:
    student = db_instance.students.find_one({"telegram_id": telegram_id})
    if not student:
        return []

    enrolled_courses = student.get("courses") or []
    if not enrolled_courses:
        enrollments = list(db_instance.enrollments.find({"student_id": student.get("student_id")}))
        course_ids = [e.get("course_id") for e in enrollments if e.get("course_id") is not None]
        if course_ids:
            courses = list(db_instance.courses.find({"course_id": {"$in": course_ids}}))
            enrolled_courses = [c.get("course_code") for c in courses if c.get("course_code")]

    if not enrolled_courses:
        return []

    schedules = list(db_instance.academic_schedules.find(
        {"course": {"$in": enrolled_courses}},
        {"_id": 0}
    ))
    return schedules

def answer_schedule_query(telegram_id: int, query: str) -> str:
    try:
        schedules = get_student_schedules(telegram_id)
        if not schedules:
            return "I couldn't find any schedules for your enrolled courses. Ask your professor to upload the academic schedule."

        schedule_text = ""
        for s in schedules:
            schedule_text += f"- Course: {s.get('course')}, Type: {s.get('type')}, Date: {s.get('date')}, Time: {s.get('time')}, Location: {s.get('location')}\n"

        try:
            from groq import Groq
            from app.ml.pdf_qa import get_groq_api_key
        except ImportError:
            logger.error("Groq client not installed for schedule assistant")
            return SCHEDULE_QUERY_FALLBACK

        api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
        if not api_key:
            logger.error("Groq API key missing for schedule assistant")
            return SCHEDULE_QUERY_FALLBACK

        client = Groq(api_key=api_key)

        prompt = f"""
    You are a helpful AI Academic Schedule Assistant for a university student.
    Here is the student's current academic schedule (lectures, sections, exams, etc.):
    
    {schedule_text}
    
    The student is asking: "{query}"
    
    Answer the student's question accurately based ONLY on the provided schedule. 
    Keep your answer clear, concise, and friendly. Do not hallucinate classes that aren't listed.
    """

        response = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a helpful academic schedule assistant."},
                {"role": "user", "content": prompt},
            ],
            model="llama-3.3-70b-versatile",
            temperature=0.3,
        )
        content = (response.choices[0].message.content or "").strip()
        if not content:
            return SCHEDULE_QUERY_FALLBACK
        return content
    except Exception as e:
        logger.error(f"Schedule assistant query failed: {e}")
        return SCHEDULE_QUERY_FALLBACK

def generate_exam_study_plan(telegram_id: int) -> str:
    schedules = get_student_schedules(telegram_id)
    if not schedules:
        return "I couldn't find any courses enrolled for you to generate a study plan."
        
    exam_schedules = [s for s in schedules if 'exam' in str(s.get('type', '')).lower() or 'midterm' in str(s.get('type', '')).lower() or 'final' in str(s.get('type', '')).lower()]
    
    if not exam_schedules:
        return "You have no upcoming exams listed in the academic schedule."
        
    schedule_text = ""
    for s in exam_schedules:
        schedule_text += f"- Exam: {s.get('course')}, Date: {s.get('date')}, Time: {s.get('time')}\n"

    try:
        from groq import Groq
        from app.ml.pdf_qa import get_groq_api_key
    except ImportError:
        return "Groq client not installed."

    api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
    if not api_key:
        return "Groq API key is missing."

    client = Groq(api_key=api_key)
    
    prompt = f"""
    You are an expert AI Academic Advisor and Study Planner.
    The student has the following upcoming exams:
    
    {schedule_text}
    
    Please generate a structured, day-by-day smart study plan leading up to these exams.
    Prioritize the exams based on their dates. Suggest study techniques, breaks, and allocate time effectively.
    Use Markdown formatting for a beautiful presentation.
    """
    
    try:
        response = client.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are an expert AI study planner."},
                {"role": "user", "content": prompt}
            ],
            model="llama-3.3-70b-versatile",
            temperature=0.5
        )
        return response.choices[0].message.content
    except Exception as e:
        logger.error(f"Error querying Groq: {e}")
        return "Sorry, I am having trouble connecting to the AI service right now to generate your study plan."
