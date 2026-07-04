from pymongo import MongoClient
import bcrypt
from datetime import datetime, timedelta
import random

def get_password_hash(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def seed_database():
    print("Connecting to MongoDB...")
    client = MongoClient("mongodb://localhost:27017")
    db = client["college_bot"]

    print("Dropping existing collections for clean state...")
    db.advisors.drop()
    db.courses.drop()
    db.students.drop()
    db.enrollments.drop()
    db.financials.drop()
    db.attendance.drop()
    db.lost_and_found.drop()
    db.professors.drop()
    db.deadlines.drop()
    db.attendance_sessions.drop()
    db.grades.drop()
    db.assignment_submissions.drop()
    db.risk_history.drop()
    db.gpa_history.drop()
    db.materials.drop()

    print("Inserting Advisors...")
    advisors = [
        {"id": 1, "name": "Dr. Ahmed Hassan", "email": "ahmed.hassan@college.edu", "office_hours": "Mon-Wed 10:00 - 12:00"},
        {"id": 2, "name": "Dr. Sarah Kamal", "email": "sarah.kamal@college.edu", "office_hours": "Tue-Thu 13:00 - 15:00"},
        {"id": 3, "name": "Prof. Tarek Ziad", "email": "tarek.ziad@college.edu", "office_hours": "Sun-Tue 09:00 - 11:00"}
    ]
    db.advisors.insert_many(advisors)

    print("Inserting Courses...")
    courses = [
        {"course_id": 1, "course_code": "CS101", "name_en": "Intro to Computer Science", "name_ar": "مقدمة في علوم الحاسب", "credits": 3},
        {"course_id": 2, "course_code": "MATH202", "name_en": "Calculus II", "name_ar": "تفاضل وتكامل 2", "credits": 4},
        {"course_id": 3, "course_code": "PHYS101", "name_en": "General Physics", "name_ar": "فيزياء عامة", "credits": 4},
        {"course_id": 4, "course_code": "SWE301", "name_en": "Software Engineering", "name_ar": "هندسة البرمجيات", "credits": 3},
        {"course_id": 5, "course_code": "AI401", "name_en": "Artificial Intelligence", "name_ar": "الذكاء الاصطناعي", "credits": 3},
        {"course_id": 6, "course_code": "ENG101", "name_en": "English Composition", "name_ar": "الكتابة باللغة الانجليزية", "credits": 2}
    ]
    db.courses.insert_many(courses)

    print("Inserting 10 Students...")
    students = [
        {
            "student_id": 1,
            "academic_code": "2023001",
            "full_name_en": "Omar Tarek",
            "full_name_ar": "عمر طارق",
            "phone_number": "+201012345678",
            "email": "omar@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Computer Science",
            "advisor_id": 1,
            "language_pref": "en",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 2,
            "academic_code": "2023002",
            "full_name_en": "Nouran Ali",
            "full_name_ar": "نوران علي",
            "phone_number": "+201123456789",
            "email": "nouran@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Software Engineering",
            "advisor_id": 2,
            "language_pref": "ar",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 3,
            "academic_code": "2024001",
            "full_name_en": "Ziad Mostafa",
            "full_name_ar": "زياد مصطفى",
            "phone_number": "+201234567890",
            "email": "ziad@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Artificial Intelligence",
            "advisor_id": 3,
            "language_pref": "en",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 4,
            "academic_code": "2023004",
            "full_name_en": "Mariam Ahmed",
            "full_name_ar": "مريم أحمد",
            "phone_number": "+201023456789",
            "email": "mariam@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Computer Science",
            "advisor_id": 1,
            "language_pref": "en",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 5,
            "academic_code": "2023005",
            "full_name_en": "Youssef Mahmoud",
            "full_name_ar": "يوسف محمود",
            "phone_number": "+201034567890",
            "email": "youssef@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Software Engineering",
            "advisor_id": 2,
            "language_pref": "ar",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 6,
            "academic_code": "2024002",
            "full_name_en": "Farida Khaled",
            "full_name_ar": "فريدة خالد",
            "phone_number": "+201045678901",
            "email": "farida@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Artificial Intelligence",
            "advisor_id": 3,
            "language_pref": "en",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 7,
            "academic_code": "2024003",
            "full_name_en": "Karim Sherif",
            "full_name_ar": "كريم شريف",
            "phone_number": "+201056789012",
            "email": "karim@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Computer Science",
            "advisor_id": 1,
            "language_pref": "ar",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 8,
            "academic_code": "2023008",
            "full_name_en": "Hana Yasser",
            "full_name_ar": "هنا ياسر",
            "phone_number": "+201067890123",
            "email": "hana@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Software Engineering",
            "advisor_id": 2,
            "language_pref": "en",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 9,
            "academic_code": "2023009",
            "full_name_en": "Mostafa Hany",
            "full_name_ar": "مصطفى هاني",
            "phone_number": "+201078901234",
            "email": "mostafa@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Computer Science",
            "advisor_id": 1,
            "language_pref": "en",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        },
        {
            "student_id": 10,
            "academic_code": "2024005",
            "full_name_en": "Laila Amr",
            "full_name_ar": "ليلى عمرو",
            "phone_number": "+201089012345",
            "email": "laila@college.edu",
            "password_hash": get_password_hash("password123"),
            "major": "Artificial Intelligence",
            "advisor_id": 3,
            "language_pref": "ar",
            "notifications_enabled": True,
            "verification_code": None,
            "telegram_id": None
        }
    ]
    db.students.insert_many(students)

    print("Inserting Enrollments...")
    enrollments = [
        {"student_id": 1, "course_id": 1},
        {"student_id": 1, "course_id": 2},
        {"student_id": 1, "course_id": 4},
        {"student_id": 1, "course_id": 5},
        
        {"student_id": 2, "course_id": 1},
        {"student_id": 2, "course_id": 2},
        {"student_id": 2, "course_id": 3},
        
        {"student_id": 3, "course_id": 1},
        {"student_id": 3, "course_id": 3},
        {"student_id": 3, "course_id": 6},
        
        {"student_id": 4, "course_id": 1},
        {"student_id": 4, "course_id": 2},
        {"student_id": 4, "course_id": 4},
        
        {"student_id": 5, "course_id": 1},
        {"student_id": 5, "course_id": 4},
        
        {"student_id": 6, "course_id": 5},
        {"student_id": 6, "course_id": 6},
        
        {"student_id": 7, "course_id": 1},
        {"student_id": 7, "course_id": 4},
        
        {"student_id": 8, "course_id": 1},
        {"student_id": 8, "course_id": 4},
        
        {"student_id": 9, "course_id": 1},
        {"student_id": 9, "course_id": 4},
        
        {"student_id": 10, "course_id": 5},
        {"student_id": 10, "course_id": 6}
    ]
    db.enrollments.insert_many(enrollments)

    print("Inserting Real Subject Grades...")
    grades = [
        # Student 1 (Omar) - Safe/Good Standing
        {"student_id": 1, "course_code": "CS101", "score": 92.0},
        {"student_id": 1, "course_code": "MATH202", "score": 88.5},
        {"student_id": 1, "course_code": "SWE301", "score": 95.0},
        {"student_id": 1, "course_code": "AI401", "score": 91.0},
        
        # Student 2 (Nouran) - At Risk / High Risk
        {"student_id": 2, "course_code": "CS101", "score": 45.0}, # Failing
        {"student_id": 2, "course_code": "MATH202", "score": 58.0}, # Failing/Borderline
        {"student_id": 2, "course_code": "PHYS101", "score": 62.0}, # Borderline
        
        # Student 3 (Ziad)
        {"student_id": 3, "course_code": "CS101", "score": 80.0},
        {"student_id": 3, "course_code": "PHYS101", "score": 75.0},
        {"student_id": 3, "course_code": "ENG101", "score": 85.0},
        
        # Student 4 (Mariam)
        {"student_id": 4, "course_code": "CS101", "score": 98.0},
        {"student_id": 4, "course_code": "MATH202", "score": 96.0},
        {"student_id": 4, "course_code": "SWE301", "score": 99.0},
        
        # Student 5 (Youssef)
        {"student_id": 5, "course_code": "CS101", "score": 52.0},
        {"student_id": 5, "course_code": "SWE301", "score": 64.0},
        
        # Student 6 (Farida)
        {"student_id": 6, "course_code": "AI401", "score": 90.0},
        {"student_id": 6, "course_code": "ENG101", "score": 93.0},
        
        # Student 7 (Karim)
        {"student_id": 7, "course_code": "CS101", "score": 78.0},
        {"student_id": 7, "course_code": "SWE301", "score": 82.0},
        
        # Student 8 (Hana) - Failed
        {"student_id": 8, "course_code": "CS101", "score": 42.0}, # Failing
        {"student_id": 8, "course_code": "SWE301", "score": 50.0}, # Failing
        
        # Student 9 (Mostafa)
        {"student_id": 9, "course_code": "CS101", "score": 85.0},
        {"student_id": 9, "course_code": "SWE301", "score": 88.0},
        
        # Student 10 (Laila)
        {"student_id": 10, "course_code": "AI401", "score": 82.0},
        {"student_id": 10, "course_code": "ENG101", "score": 90.0}
    ]
    db.grades.insert_many(grades)

    print("Inserting Assignment Submissions...")
    submissions = []
    # Seed 9 total assignments for each student to test ratios
    for student_id in range(1, 11):
        # Determine how many they submit based on their risk profile
        if student_id in [2, 8]:  # High risk
            submitted_count = 4 if student_id == 2 else 3
        elif student_id in [5]:  # Moderate risk
            submitted_count = 6
        else:  # Good students
            submitted_count = 9
            
        for i in range(1, 10):
            status = "Submitted" if i <= submitted_count else "Pending"
            course_code = "CS101"
            submissions.append({
                "student_id": student_id,
                "course_code": course_code,
                "assignment_name": f"Assignment {i} - Loops & Logic",
                "status": status
            })
    db.assignment_submissions.insert_many(submissions)

    print("Inserting Attendance Records...")
    attendance = []
    now = datetime.now()
    # Past 14 days attendance records
    for offset in range(1, 15): 
        date_str = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
        
        # Perfect / standard students (Mariam, Omar, Farida, Ziad, Mostafa, Laila, Karim)
        for s_id in [1, 3, 4, 6, 7, 9, 10]:
            status = "Present" if random.random() > 0.08 else "Absent" # ~92% attendance
            attendance.append({"student_id": s_id, "course_code": "CS101" if s_id != 6 and s_id != 10 else "AI401", "date": date_str, "status": status, "location_lat": 30.0444, "location_lon": 31.2357})
            
        # Poor attendance students (Nouran, Youssef, Hana)
        # Nouran Ali has consecutive absences at the end to test the absences counter!
        for s_id in [2, 5, 8]:
            if s_id == 2 and offset <= 3:  # Last 3 days are consecutive absences
                status = "Absent"
            else:
                status = "Present" if random.random() > 0.50 else "Absent" # ~50% attendance
            attendance.append({"student_id": s_id, "course_code": "CS101", "date": date_str, "status": status, "location_lat": 30.0440, "location_lon": 31.2350})

    db.attendance.insert_many(attendance)

    print("Inserting Lost & Found items...")
    lost_items = [
        {
            "reporter_id": 1,
            "item_name": "Blue Leather Wallet",
            "description": "Lost near the library main hall, contains national ID card and student ID card.",
            "status": "Lost",
            "contact_info": "@OmarT_Telegram",
            "created_at": (now - timedelta(days=2)).isoformat()
        },
        {
            "reporter_id": 3,
            "item_name": "AirPods Pro Case",
            "description": "Found a white AirPods Pro case in Lab 402.",
            "status": "Found",
            "contact_info": "+201234567890",
            "created_at": (now - timedelta(hours=5)).isoformat()
        }
    ]
    db.lost_and_found.insert_many(lost_items)

    print("Inserting 5 Professors...")
    professors = [
        {
            "professor_id": 1,
            "name": "Dr. Ahmed Hassan",
            "email": "ahmed.hassan@college.edu",
            "courses": ["CS101", "SWE301"],
            "verification_code": None,
            "telegram_id": None
        },
        {
            "professor_id": 2,
            "name": "Dr. Sarah Kamal",
            "email": "sarah.kamal@college.edu",
            "courses": ["MATH202", "PHYS101"],
            "verification_code": None,
            "telegram_id": None
        },
        {
            "professor_id": 3,
            "name": "Prof. Tarek Ziad",
            "email": "tarek.ziad@college.edu",
            "courses": ["AI401", "ENG101"],
            "verification_code": None,
            "telegram_id": None
        },
        {
            "professor_id": 4,
            "name": "Dr. Mona Selim",
            "email": "mona.selim@college.edu",
            "courses": ["CS101", "AI401"],
            "verification_code": None,
            "telegram_id": None
        },
        {
            "professor_id": 5,
            "name": "Prof. Khaled Refaat",
            "email": "khaled.refaat@college.edu",
            "courses": ["SWE301", "MATH202"],
            "verification_code": None,
            "telegram_id": None
        }
    ]
    db.professors.insert_many(professors)

    print("Inserting Deadlines...")
    deadlines = [
        {
            "course_code": "CS101",
            "subject": "CS101 Term Project Draft",
            "date": "2026-07-30",
            "type": "Project"
        },
        {
            "course_code": "MATH202",
            "subject": "MATH202 Calculus Midterm Exam",
            "date": "2026-07-30",
            "type": "Exam"
        },
        {
            "course_code": "PHYS101",
            "subject": "PHYS101 Physics Lab Report 3",
            "date": "2026-07-30",
            "type": "Assignment"
        },
        {
            "course_code": "SWE301",
            "subject": "SWE301 Requirements Specification Doc",
            "date": "2026-07-30",
            "type": "Project"
        },
        {
            "course_code": "AI401",
            "subject": "AI401 Search Algorithm Deliverable",
            "date": "2026-07-30",
            "type": "Assignment"
        }
    ]
    db.deadlines.insert_many(deadlines)

    print("Inserting GPA History...")
    gpa_history = []
    semesters = [
        {"semester": "Fall 2024", "order": 1},
        {"semester": "Spring 2025", "order": 2},
        {"semester": "Fall 2025", "order": 3}
    ]
    for s_id in range(1, 11):
        if s_id in [1, 4, 6, 9, 10]:
            base_gpa = 3.5
            trend = [0.0, 0.1, 0.2]
        elif s_id in [2, 8]:
            base_gpa = 2.4
            trend = [0.0, -0.2, -0.4]
        else:
            base_gpa = 2.8
            trend = [0.0, 0.05, -0.1]
            
        for idx, sem in enumerate(semesters):
            gpa_val = round(base_gpa + trend[idx] + random.uniform(-0.1, 0.1), 2)
            gpa_val = max(0.0, min(4.0, gpa_val))
            gpa_history.append({
                "student_id": s_id,
                "semester": sem["semester"],
                "gpa": gpa_val,
                "semester_order": sem["order"]
            })
    db.gpa_history.insert_many(gpa_history)

    print("--- Database seeding complete! ---")
    print("Ready with 10 student and 5 professor test accounts.")

if __name__ == "__main__":
    db = MongoClient("mongodb://localhost:27017")["college_bot"]
    seed_database()
