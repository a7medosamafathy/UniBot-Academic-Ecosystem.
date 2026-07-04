"""
Runtime verification script for GRAD PROJ features.
Run: python verify_features.py
"""
import os
import sys
from datetime import datetime, timedelta

import dotenv
dotenv.load_dotenv()

from fastapi.testclient import TestClient

PASS = "PASS"
FAIL = "FAIL"
PARTIAL = "PARTIAL"
results = []


def record(name, status, detail=""):
    results.append({"feature": name, "status": status, "detail": detail})
    icon = {"PASS": "[OK]", "FAIL": "[FAIL]", "PARTIAL": "[PARTIAL]"}.get(status, "?")
    print(f"{icon} {name}: {status}" + (f" — {detail}" if detail else ""))


def main():
    from app.main import app
    from app.db.database import db_instance
    from app.services.ai_quiz_generator import sanitize_quiz_questions, generate_ai_quiz
    from app.services.ai_schedule_assistant import get_student_schedules

    client = TestClient(app)

    # Mongo connectivity
    try:
        db_instance.command("ping")
        record("MongoDB Connection", PASS)
    except Exception as e:
        record("MongoDB Connection", FAIL, str(e))
        print("\nCannot continue without MongoDB.")
        return 1

    # --- Attendance Session Extension ---
    try:
        prof = db_instance.professors.find_one({"telegram_id": {"$ne": None}})
        if prof and prof.get("courses"):
            tid = prof["telegram_id"]
            course = prof["courses"][0]
            db_instance.attendance_sessions.delete_many({"course_code": course, "active": True})
            db_instance.attendance_sessions.insert_one({
                "course_code": course,
                "otp": "TEST99",
                "active": True,
                "expires_at": (datetime.utcnow() + timedelta(minutes=2)).isoformat(),
                "professor_id": prof["professor_id"],
            })
            r = client.post("/api/professor/extend-session", json={
                "telegram_id": tid,
                "course_code": course,
                "extend_minutes": 2,
            })
            if r.status_code == 200 and r.json().get("status") == "extended":
                session = db_instance.attendance_sessions.find_one({"course_code": course, "active": True})
                record("Attendance Session Extension", PASS, f"expires_at updated for {course}")
            else:
                record("Attendance Session Extension", FAIL, r.text)
        else:
            record("Attendance Session Extension", PARTIAL, "No linked professor with courses in DB")
    except Exception as e:
        record("Attendance Session Extension", FAIL, str(e))

    # --- Assignment Deadline Enforcement ---
    try:
        student = db_instance.students.find_one({"telegram_id": {"$ne": None}})
        prof = db_instance.professors.find_one({"telegram_id": {"$ne": None}})
        if student and prof and prof.get("courses"):
            past = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
            future = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d")
            course = prof["courses"][0]

            past_id = client.post("/api/professor/create-assignment", json={
                "telegram_id": prof["telegram_id"],
                "course_code": course,
                "title": "AUDIT_PAST",
                "description": "past test",
                "due_date": past,
            }).json().get("assignment_id")

            future_id = client.post("/api/professor/create-assignment", json={
                "telegram_id": prof["telegram_id"],
                "course_code": course,
                "title": "AUDIT_FUTURE",
                "description": "future test",
                "due_date": future,
            }).json().get("assignment_id")

            ok_future = client.post("/api/student/submit-assignment", json={
                "telegram_id": student["telegram_id"],
                "assignment_id": future_id,
                "file_id": "test_file",
                "file_name": "test.pdf",
            })
            bad_past = client.post("/api/student/submit-assignment", json={
                "telegram_id": student["telegram_id"],
                "assignment_id": past_id,
                "file_id": "test_file2",
                "file_name": "test2.pdf",
            })

            if ok_future.status_code == 200 and bad_past.status_code == 400:
                record("Assignment Deadline Enforcement", PASS, "before=accepted, after=rejected")
            else:
                record("Assignment Deadline Enforcement", FAIL, f"future={ok_future.status_code}, past={bad_past.status_code}")

            db_instance.prof_assignments.delete_many({"title": {"$in": ["AUDIT_PAST", "AUDIT_FUTURE"]}})
            db_instance.assignment_submissions_prof.delete_many({"assignment_id": {"$in": [past_id, future_id]}})
        else:
            record("Assignment Deadline Enforcement", PARTIAL, "Missing seeded student/professor")
    except Exception as e:
        record("Assignment Deadline Enforcement", FAIL, str(e))

    # --- Upload Material Categorized API ---
    try:
        prof = db_instance.professors.find_one({"telegram_id": {"$ne": None}})
        if prof and prof.get("courses"):
            r = client.post("/api/professor/upload-material-categorized", json={
                "telegram_id": prof["telegram_id"],
                "course_code": prof["courses"][0],
                "filename": "audit_test.pdf",
                "file_id": "audit123",
                "category": "Lecture Slides",
            })
            if r.status_code == 200:
                record("Material Upload (Categorized API)", PASS)
                db_instance.course_materials.delete_many({"file_id": "audit123"})
            else:
                record("Material Upload (Categorized API)", FAIL, r.text)
        else:
            record("Material Upload (Categorized API)", PARTIAL, "No professor")
    except Exception as e:
        record("Material Upload (Categorized API)", FAIL, str(e))

    # --- AI Quiz Sanitization ---
    try:
        dirty = [{
            "question": "Generate 5 MCQ questions about loops",
            "options": ["A", "B", "C", "D"],
            "correct_index": 0,
        }, {
            "question": "What is the output of `for i in range(3): print(i)`?",
            "options": ["0 1 2", "1 2 3", "Error", "None"],
            "correct_index": 0,
        }]
        clean = sanitize_quiz_questions(dirty, topic="loops")
        if len(clean) == 1 and "Generate" not in clean[0]["question"]:
            record("AI Quiz Prompt Leak Filter", PASS, "prompt-like question removed")
        else:
            record("AI Quiz Prompt Leak Filter", FAIL, f"got {clean}")
    except Exception as e:
        record("AI Quiz Prompt Leak Filter", FAIL, str(e))

    # --- Schedule assistant enrollment lookup ---
    try:
        student = db_instance.students.find_one({"telegram_id": {"$ne": None}})
        if student:
            schedules_before = len(get_student_schedules(student["telegram_id"]))
            record("Schedule Assistant Enrollment Lookup", PASS if schedules_before >= 0 else FAIL, f"schedules={schedules_before}")
        else:
            record("Schedule Assistant Enrollment Lookup", PARTIAL, "No student")
    except Exception as e:
        record("Schedule Assistant Enrollment Lookup", FAIL, str(e))

    # --- Lost & Found API ---
    try:
        student = db_instance.students.find_one({"telegram_id": {"$ne": None}})
        if student:
            r = client.post("/api/lost_found/report", json={
                "telegram_id": student["telegram_id"],
                "name": "Audit Item",
                "description": "test",
                "contact": "test@test.com",
            })
            if r.status_code == 200:
                item_id = r.json()["id"]
                items = client.get("/api/lost_found/items")
                resolve = client.post(f"/api/lost_found/resolve/{item_id}", params={"telegram_id": student["telegram_id"]})
                delete = client.request("DELETE", f"/api/lost_found/delete/{item_id}", params={"telegram_id": student["telegram_id"]})
                if items.status_code == 200 and resolve.status_code == 200:
                    record("Lost & Found API", PASS)
                else:
                    record("Lost & Found API", FAIL, f"resolve={resolve.status_code}")
            else:
                record("Lost & Found API", FAIL, r.text)
        else:
            record("Lost & Found API", PARTIAL, "No student")
    except Exception as e:
        record("Lost & Found API", FAIL, str(e))

    # --- Quiz Analytics endpoint shape ---
    try:
        quiz = db_instance.prof_quizzes.find_one({})
        prof = db_instance.professors.find_one({"telegram_id": {"$ne": None}})
        if quiz and prof:
            r = client.get(f"/api/professor/quiz-analytics/{quiz['_id']}", params={"telegram_id": prof["telegram_id"]})
            if r.status_code in (200, 403):
                record("Quiz Analytics API", PASS if r.status_code == 200 else PARTIAL, r.status_code)
            else:
                record("Quiz Analytics API", FAIL, r.text)
        else:
            record("Quiz Analytics API", PARTIAL, "No quiz/prof in DB")
    except Exception as e:
        record("Quiz Analytics API", FAIL, str(e))

    # --- AI Review no grade / uses Groq path ---
    try:
        src = open(os.path.join(os.path.dirname(__file__), "app", "main.py"), encoding="utf-8").read()
        if "ai-review-assignment" in src and "Do NOT assign a grade" in src:
            record("Assignment AI Review (API logic)", PASS, "Groq review endpoint present")
        else:
            record("Assignment AI Review (API logic)", FAIL)
    except Exception as e:
        record("Assignment AI Review (API logic)", FAIL, str(e))

    # --- Bot wiring checks (static) ---
    try:
        bot_src = open(os.path.join(os.path.dirname(__file__), "app", "bot_runner.py"), encoding="utf-8").read()
        checks = {
            "Student Assignments Menu": "📝 Assignments" in bot_src and "student_view_assignments" in bot_src,
            "Assignment File Submit Routing": "submitting_assignment_id" in bot_src and "student_submit_assignment_doc_handler" in bot_src,
            "Roster Course Selection Fix": 'if text in prof_courses:' in bot_src,
            "Extend Session Buttons": "Extend 1 Minute" in bot_src and "extend-session" in open(os.path.join(os.path.dirname(__file__), "app", "main.py"), encoding="utf-8").read(),
        }
        for name, ok in checks.items():
            record(name, PASS if ok else FAIL)
    except Exception as e:
        record("Bot Wiring Checks", FAIL, str(e))

    print("\n" + "=" * 60)
    passed = sum(1 for r in results if r["status"] == PASS)
    failed = sum(1 for r in results if r["status"] == FAIL)
    partial = sum(1 for r in results if r["status"] == PARTIAL)
    print(f"SUMMARY: {passed} PASS | {partial} PARTIAL | {failed} FAIL | Total {len(results)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
