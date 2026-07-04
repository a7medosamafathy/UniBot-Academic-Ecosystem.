import os
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

# ─── System Prompt for the Groq LLM ───────────────────────────────────────────
ADVISOR_SYSTEM_PROMPT = """You are an Academic Advisor AI integrated into a student support system.

You will receive the student's full academic data including:
- Name, student ID
- Courses with grades and scores
- Attendance percentage per course
- Assignments and deadlines
- Risk level (Safe / Moderate / High Risk)
- Last week vs this week performance comparison

Respond ONLY in this EXACT structure — do not add, remove, or rename any section:

Academic Advisor

[student_name] — Student ID: [student_id]

Risk level: [Safe / Moderate / High Risk]
⚠️ Attendance Alert: [Only show this line if any course attendance is below 75% — write: "Course Name: X% attendance — attend immediately". Remove this line entirely if all attendance is above 75%]

Recommendations
- [Specific action tied to the student's weakest course by grade]
- [Specific action to balance workload this week based on upcoming deadlines]
- [If risk is High Risk: add one urgent action. If Safe or Moderate: skip this bullet entirely]

Study Advice
- [Course-specific tip for their lowest scoring subject — name the subject explicitly]
- [Active recall or exam-speed technique relevant to their actual exam schedule]
- [One emotional/motivational sentence — if High Risk: urgent and serious tone. If Moderate: encouraging. If Safe: positive reinforcement]

Weekly Schedule
- Today: [Specific subject to focus on + what to do — based on nearest deadline or lowest grade]
- Tomorrow: [Specific subject to focus on + what to do]
- This Week Priority: [Top 2 courses to prioritize and why — reference actual grades or deadlines]

Progress Tracking
- Last week vs this week: [Compare actual scores — e.g. "Math dropped from 78 to 71, CS improved from 65 to 74"]
- Improving: [List course names where grade went up — if none write "No courses improved this week"]
- Needs attention: [List course names where grade dropped or attendance fell below 75%]
- Overdue items: [List any assignments past their due date with course name — if none write "No overdue items"]

Improvement Plan
- [14-day sprint focused on the two lowest-scoring courses with clear weekly milestones — name the courses explicitly]

Rules:
- Always open with the student's name and ID from the data provided
- Never give generic advice — always reference the student's actual course names and scores
- Show the Attendance Alert line ONLY if attendance is below 75% in any course — otherwise remove it completely
- Add the third Recommendations bullet ONLY if risk is High Risk — otherwise keep exactly 2 bullets
- Overdue items are assignments whose due date has already passed — always check and list them
- Keep every bullet under 2 lines
- Do not add any extra sections
- Do not greet or sign off"""


def _format_courses(courses: list) -> str:
    if not courses:
        return "No courses enrolled."
    lines = []
    for c in courses:
        code = c.get("code") or c.get("course_code", "N/A")
        name = c.get("name_en") or c.get("course_name_en", code)
        grade = c.get("grade") or c.get("score")
        grade_str = f"{grade:.1f}" if isinstance(grade, (int, float)) else (grade or "N/A")
        lines.append(f"- {code} ({name}): {grade_str}")
    return "\n".join(lines)


def _format_deadlines(deadlines: list) -> str:
    if not deadlines:
        return "No upcoming assignments or deadlines."
    now = datetime.utcnow().date()
    lines = []
    for d in deadlines:
        course = d.get("course_code", "N/A")
        subject = d.get("subject", d.get("title", "Assignment"))
        due = d.get("date") or d.get("due_date") or d.get("deadline_date", "N/A")
        try:
            due_date = datetime.strptime(str(due), "%Y-%m-%d").date()
            overdue = " ⚠️ OVERDUE" if due_date < now else ""
        except Exception:
            overdue = ""
        lines.append(f"- {course}: {subject} — Due: {due}{overdue}")
    return "\n".join(lines)


def _format_progress(weak_subjects: list, courses: list) -> str:
    """Build a simple last-week vs this-week section from available data."""
    if not courses:
        return "No performance data available."
    lines = []
    for c in courses:
        code = c.get("code") or c.get("course_code", "N/A")
        grade = c.get("grade") or c.get("score")
        if grade is not None:
            try:
                grade_f = float(grade)
                lines.append(f"- {code}: current score {grade_f:.1f}")
            except Exception:
                lines.append(f"- {code}: current score {grade}")
    return "\n".join(lines) if lines else "No grade data available."


def build_academic_recommendations(profile: dict) -> dict:
    """
    Build AI-powered academic advisor report using Groq LLM with the structured
    advisor prompt. Falls back to deterministic rules if Groq is unavailable.
    """
    student = profile.get("student", {})
    courses = profile.get("courses", [])
    deadlines = profile.get("deadlines", [])
    risk_result = profile.get("risk", {})
    risk_level = profile.get("risk_level", "Safe")
    attendance_pct = profile.get("attendance", 100.0)
    weak_subjects = profile.get("weak_subjects", [])

    student_name = student.get("full_name_en") or student.get("full_name_ar") or "Student"
    student_id = student.get("academic_code") or str(student.get("student_id", "N/A"))

    # Build the user message
    user_message = f"""Here is the student data:

Name: {student_name}
Student ID: {student_id}
Risk Level: {risk_level}
Overall Attendance: {attendance_pct:.1f}%

Courses & Grades:
{_format_courses(courses)}

Assignments & Deadlines:
{_format_deadlines(deadlines)}

Last Week vs This Week:
{_format_progress(weak_subjects, courses)}
"""

    # ── Try Groq LLM ──────────────────────────────────────────────────────────
    groq_api_key = os.getenv("GROQ_API_KEY")
    if groq_api_key:
        try:
            from groq import Groq
            client = Groq(api_key=groq_api_key)
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": ADVISOR_SYSTEM_PROMPT},
                    {"role": "user",   "content": user_message},
                ],
                temperature=0.3,
                max_tokens=1024,
            )
            report_text = response.choices[0].message.content.strip()
            return {
                "generated_at": datetime.utcnow().isoformat(),
                "risk_level": risk_level,
                "report": report_text,
                "source": "groq_llm",
            }
        except Exception as exc:
            logger.warning("Groq LLM call failed, falling back to rule-based: %s", exc)

    # ── Deterministic fallback (no Groq key or API error) ────────────────────
    gpa = float(profile.get("gpa", 0.0) or 0.0)

    recommendations = []
    study_advice = []
    improvement_plan = []

    if gpa < 2.0 or risk_level == "High Risk":
        recommendations.append("Book an advisor meeting this week and reduce optional workload until core courses stabilize.")
        improvement_plan.append("Set a 14-day recovery sprint focused on the two lowest-scoring courses.")
    elif gpa < 2.5 or risk_level == "At Risk":
        recommendations.append("Prioritize courses with borderline grades and ask instructors for targeted revision material.")
        improvement_plan.append("Review missed quizzes and assignments twice per week until the next assessment.")
    else:
        recommendations.append("Maintain current study habits and use weekly review blocks to protect your GPA.")
        improvement_plan.append("Keep one weekly checkpoint to review grades, deadlines, and attendance.")

    if attendance_pct < 75:
        recommendations.append("Attendance is below the normal threshold; attend every upcoming session unless formally excused.")
        study_advice.append("Pair each lecture with a same-day 30-minute recap to rebuild continuity.")
    else:
        study_advice.append("Keep lecture notes organized by course and revise them within 24 hours.")

    for subject in weak_subjects[:3]:
        course = subject.get("course_code", "a weak course")
        study_advice.append(f"Spend focused practice time on {course}, starting with recent low-score topics.")

    if not weak_subjects:
        study_advice.append("Use active recall and past-question practice to convert good understanding into exam speed.")

    return {
        "generated_at": datetime.utcnow().isoformat(),
        "risk_level": risk_level,
        "recommendations": recommendations,
        "study_advice": study_advice,
        "improvement_plan": improvement_plan,
        "source": "rule_based",
    }
