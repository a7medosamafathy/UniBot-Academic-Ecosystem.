import dotenv
dotenv.load_dotenv()

import asyncio
import html
import logging
import os
import httpx
import base64
import io
from urllib.parse import urlencode
from datetime import datetime, timedelta, timezone
from telegram import (
    Update, 
    ReplyKeyboardMarkup, 
    KeyboardButton, 
    ReplyKeyboardRemove,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
    InputMediaPhoto,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.helpers import escape_markdown
from telegram.ext import (
    ApplicationBuilder, 
    ContextTypes, 
    CommandHandler, 
    MessageHandler, 
    filters, 
    ConversationHandler,
    CallbackQueryHandler,
    PollAnswerHandler
)
from app.core.config import settings
from app.services.telegram_messaging import (
    api_detail_message,
    safe_edit,
    safe_push_notification,
    safe_reply,
    safe_send_text,
    send_long_message,
    user_friendly_error,
)

_MD2 = ParseMode.MARKDOWN_V2


def _md2(value) -> str:
    """Escape dynamic text for Telegram MarkdownV2."""
    return escape_markdown(str(value) if value is not None else "", version=2)

# #region agent log
def _dbg_log(location, message, data, hypothesis_id, run_id="pre-fix"):
    import json
    import time
    try:
        with open("debug-357ae2.log", "a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "sessionId": "357ae2",
                        "runId": run_id,
                        "hypothesisId": hypothesis_id,
                        "location": location,
                        "message": message,
                        "data": data,
                        "timestamp": int(time.time() * 1000),
                    }
                )
                + "\n"
            )
    except Exception:
        pass
# #endregion

# Configuration
API_URL = settings.API_BASE_URL
BOT_TOKEN = settings.TELEGRAM_BOT_TOKEN

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# States for unified ConversationHandler
(
    LOGIN_CODE, 
    LOGIN_EMAIL, 
    LOGIN_OTP, 
    MAIN_MENU,
    PROF_EMAIL,
    PROF_OTP,
    PROF_MENU,
    PROF_CHOOSE_COURSE,
    PROF_CHOOSE_LECTURE,
    STUDENT_ATTENDANCE_LOCATION,
    STUDENT_ATTENDANCE_OTP,
    DEEP_LINK_LOCATION,
    PDF_QA,
    PROF_UPLOAD_COURSE,
    PROF_UPLOAD_DOC,
    STUDY_MODE,
    REPORT_LOST_NAME,
    REPORT_LOST_DESC,
    REPORT_LOST_CONTACT,
    REPORT_LOST_PHOTO,
    STAFF_DIRECTORY_SEARCH,
    STUDENT_ACTIVITIES_MENU,
    AWAITING_FORWARDED_FILE,
    ACADEMIC_SUB_MENU,
    COLLEGE_SUB_MENU,
    AI_SUB_MENU,
    WAITING_FOR_DEPT,
    EXPECTING_PROF_MESSAGE,
    # --- NEW STATES FOR FEATURES 1-10 ---
    PROF_EXTEND_SESSION,
    PROF_ROSTER_UPLOAD,
    PROF_SET_GRADING,
    PROF_CREATE_CATEGORY,
    PROF_QUIZ_CREATE,
    PROF_QUIZ_QUESTION,
    PROF_CREATE_ASSIGNMENT,
    PROF_ANNOUNCEMENT,
    PROF_ASSIGN_COURSE_FOR_ROSTER,
    PROF_GRADEBOOK_MENU,
    PROF_ASSIGNMENT_REVIEW,
    AWAITING_SCHEDULE_QUERY,
    STUDENT_ASSIGNMENT_SUBMIT,
    PROF_GRADE_SUBMISSION,
    WAITING_FOR_CUSTOM_DURATION,
    WAITING_FOR_FILE_COMMAND,
    WAITING_FOR_QUIZ_CART,
    WAITING_FOR_DELIVERY_METHOD,
) = range(46)

import re
from datetime import datetime

def check_availability(office_hours_str: str) -> bool:
    if not office_hours_str:
        return False
    # A simple check: if the current day matches a day in the string and current time is within bounds.
    # To keep it robust without overcomplicating NLP parsing, we do basic keyword matching.
    now = datetime.now()
    day_mapping = {
        0: ['monday', 'الاثنين', 'الإثنين'],
        1: ['tuesday', 'الثلاثاء', 'الثلثاء'],
        2: ['wednesday', 'الاربعاء', 'الأربعاء'],
        3: ['thursday', 'الخميس'],
        4: ['friday', 'الجمعة'],
        5: ['saturday', 'السبت'],
        6: ['sunday', 'الاحد', 'الأحد']
    }
    today_keywords = day_mapping[now.weekday()]
    
    # Check if today is mentioned
    text_lower = office_hours_str.lower()
    if not any(k in text_lower for k in today_keywords):
        return False
        
    # Extract time ranges like 10-12
    times = re.findall(r'(\d+)\s*-\s*(\d+)', text_lower)
    for start, end in times:
        try:
            start_h = int(start)
            end_h = int(end)
            # Adjust for PM if needed (simple heuristic: if end is 1,2,3,4 it means 13,14,15,16)
            if start_h < 8: start_h += 12
            if end_h < 8: end_h += 12
            if start_h <= now.hour < end_h:
                return True
        except:
            continue
    return False

def get_countdown_string(deadline_date_str: str, lang: str = "en") -> str:
    try:
        deadline_date = datetime.strptime(deadline_date_str, "%Y-%m-%d")
        deadline_time = deadline_date.replace(hour=23, minute=59, second=59)
        now = datetime.now()
        
        diff = deadline_time - now
        if diff.total_seconds() <= 0:
            return "Expired" if lang == "en" else "منتهي"
            
        days = diff.days
        hours = diff.seconds // 3600
        minutes = (diff.seconds % 3600) // 60
        
        parts = []
        if lang == "en":
            if days > 0:
                parts.append(f"{days} day(s)")
            if hours > 0:
                parts.append(f"{hours} hour(s)")
            if minutes > 0:
                parts.append(f"{minutes} minute(s)")
            return " ".join(parts) + " remaining"
        else:
            if days > 0:
                parts.append(f"{days} يوم")
            if hours > 0:
                parts.append(f"{hours} ساعة")
            if minutes > 0:
                parts.append(f"{minutes} دقيقة")
            return "متبقي " + " و ".join(parts)
    except Exception as e:
        logging.error(f"Error computing countdown: {e}")
        return ""


def _html_esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def _deadline_id(deadline: dict) -> str:
    return str(deadline.get("id") or deadline.get("_id") or "")


def format_deadline_card_html(deadline: dict, lang: str) -> str:
    course_code = _html_esc(deadline.get("course_code", ""))
    subject = _html_esc(deadline.get("subject", ""))
    dtype = _html_esc(deadline.get("type", ""))
    date_str = _html_esc(deadline.get("date", ""))
    countdown = _html_esc(get_countdown_string(deadline.get("date", ""), lang))

    if lang == "ar":
        return (
            "📅 <b>المادة:</b>\n"
            f"{course_code} - {subject} ({dtype})\n"
            "⏳ <b>تاريخ التسليم:</b>\n"
            f"{date_str}\n"
            "⏱️ <b>الوقت المتبقي:</b>\n"
            f"{countdown}"
        )
    return (
        "📅 <b>Course:</b>\n"
        f"{course_code} - {subject} ({dtype})\n"
        "⏳ <b>Due date:</b>\n"
        f"{date_str}\n"
        "⏱️ <b>Time remaining:</b>\n"
        f"{countdown}"
    )


def _deadline_pagination_keyboard(
    page: int,
    total: int,
    deadline_id: str,
    lang: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if total > 1:
        nav_row: list[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(
                InlineKeyboardButton(
                    "◀️ السابق" if lang == "ar" else "◀️ Previous",
                    callback_data=f"dl_page_{page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                f"{page + 1} / {total}",
                callback_data=f"dl_pageinfo_{page}",
            )
        )
        if page < total - 1:
            nav_row.append(
                InlineKeyboardButton(
                    "التالي ▶️" if lang == "ar" else "Next ▶️",
                    callback_data=f"dl_page_{page + 1}",
                )
            )
        rows.append(nav_row)
    rows.append([
        InlineKeyboardButton(
            "🔔 تفعيل التنبيه" if lang == "ar" else "🔔 Enable Reminder",
            callback_data=f"dl_remind_{deadline_id}",
        )
    ])
    return InlineKeyboardMarkup(rows)


async def _send_deadline_card(message, deadlines: list, page: int, lang: str):
    total = len(deadlines)
    page = max(0, min(page, total - 1))
    deadline = deadlines[page]
    card = format_deadline_card_html(deadline, lang)
    keyboard = _deadline_pagination_keyboard(page, total, _deadline_id(deadline), lang)
    await message.reply_html(card, reply_markup=keyboard)


async def deadline_pagination_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    lang = context.user_data.get("lang", "en")
    deadlines = context.user_data.get("deadlines_list") or []

    if data.startswith("dl_pageinfo_"):
        page = int(data.replace("dl_pageinfo_", "", 1))
        total = len(deadlines)
        await query.answer(f"{page + 1} / {total}" if total else "—")
        return MAIN_MENU

    if not data.startswith("dl_page_"):
        await query.answer()
        return MAIN_MENU

    if not deadlines:
        await query.answer(
            "Session expired. Open Deadlines again."
            if lang == "en"
            else "انتهت الجلسة. يرجى فتح المواعيد مرة أخرى.",
            show_alert=True,
        )
        return MAIN_MENU

    page = int(data.replace("dl_page_", "", 1))
    total = len(deadlines)
    page = max(0, min(page, total - 1))
    context.user_data["deadlines_page"] = page
    deadline = deadlines[page]
    card = format_deadline_card_html(deadline, lang)
    keyboard = _deadline_pagination_keyboard(page, total, _deadline_id(deadline), lang)
    try:
        await query.edit_message_text(card, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    except Exception:
        await query.message.reply_html(card, reply_markup=keyboard)
    await query.answer()
    return MAIN_MENU


async def deadline_reminder_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    if not data.startswith("dl_remind_"):
        await query.answer()
        return MAIN_MENU

    deadline_id = data.replace("dl_remind_", "", 1)
    lang = context.user_data.get("lang", "en")
    user_id = query.from_user.id

    from app.db.database import db_instance

    student = await asyncio.to_thread(
        db_instance.students.find_one,
        {"$or": [{"telegram_id": user_id}, {"telegram_chat_id": user_id}]},
    )
    student_id = student.get("student_id") if student else None

    try:
        existing = await asyncio.to_thread(
            db_instance.deadline_reminders.find_one,
            {"student_id": student_id, "deadline_id": deadline_id},
        )
        if not existing:
            await asyncio.to_thread(
                db_instance.deadline_reminders.insert_one,
                {
                    "student_id": student_id,
                    "deadline_id": deadline_id,
                    "created_at": datetime.now().isoformat(),
                },
            )
    except Exception as exc:
        logging.error("Failed to save deadline reminder: %s", exc)

    if lang == "ar":
        await query.answer("تم تفعيل التنبيه! سيتم تذكيرك قبل الموعد. ⏰", show_alert=True)
    else:
        await query.answer("Reminder enabled! You will be notified before the deadline. ⏰", show_alert=True)
    return MAIN_MENU

def get_smart_risk_recommendation(data: dict, lang: str = "en") -> str:
    gpa = data["debug_features"]["gpa"]
    attendance = data["debug_features"]["att"]
    failed = data["debug_features"]["failed"]
    
    if attendance < 75.0:
        if lang == "en":
            explanation = "Your dynamic campus attendance is currently **below the 75% threshold**. Regular classroom attendance is statistically linked to academic achievement."
            tips = [
                "Map your transport to arrive 15 minutes before the lecture begins to bypass campus entry gate delays.",
                "Form a peer group with classmates who attend regularly to share study notes and stay accountable.",
                "Review the syllabus; attendance and lab participation accounts for up to 10% of the course weight."
            ]
            videos = [
                "[Effective Time Management Tips](https://www.youtube.com/watch?v=iONDebHX9qk)",
                "[Anti-Procrastination for Students](https://www.youtube.com/watch?v=gT_3gK4C-2U)"
            ]
        else:
            explanation = "نسبة حضورك الإجمالية حالياً **أقل من الحد الأدنى المطلوب وهو 75%**. يؤثر عدم الانتظام بالحضور بشكل مباشر على استيعابك للمقررات واجتياز الامتحانات بنجاح."
            tips = [
                "خطط للوصول إلى الكلية قبل المحاضرة بـ 15 دقيقة لتجنب أي تأخير مفاجئ على بوابات الدخول.",
                "شكل مجموعة دراسية مع زملائك المنتظمين في الحضور للحفاظ على الانضباط وتبادل الملاحظات الأكاديمية.",
                "راجع توصيف المقرر؛ حيث يمثل الحضور والمشاركة ما يصل إلى 10% من المجموع النهائي لدرجات المادة."
            ]
            videos = [
                "[تنظيم الوقت الدراسي بفعالية](https://www.youtube.com/watch?v=FqG7Gv_FzG4)",
                "[سر الانضباط الذاتي والالتزام](https://www.youtube.com/watch?v=Vl8dGg0m5Fw)"
            ]
            
    elif failed > 0 or gpa < 2.5:
        if lang == "en":
            explanation = "You have failed courses or near-failing grades in some of your registered courses. Additional academic support is highly recommended to improve your GPA."
            tips = [
                "Visit your professor or academic advisor during office hours to clarify difficult concepts.",
                "Solve at least 3 past exams or sample quizzes before the upcoming assessments.",
                "Dedicate at least 2 hours of daily self-study for each struggling course code."
            ]
            videos = [
                "[Active Recall Study Strategy](https://www.youtube.com/watch?v=C2z7F1wE1t0)",
                "[Bounce Back From Bad Grades](https://www.youtube.com/watch?v=p4v38t_6V_M)"
            ]
        else:
            explanation = "لديك درجات منخفضة أو راسبة في بعض المقررات المسجلة. نوصي بشدة بالحصول على دعم أكاديمي إضافي لتحسين معدلك التراكمي وتفادي الإنذار الأكاديمي."
            tips = [
                "قم بزيارة أستاذ المقرر أو مرشدك الأكاديمي خلال الساعات المكتبية لتوضيح النقاط غير المفهومة.",
                "قم بحل ما لا يقل عن 3 نماذج من امتحانات سابقة أو اختبارات قصيرة للتدرب على صياغة الأسئلة.",
                "خصص ساعتين على الأقل للمذاكرة الفردية المركزة يومياً لكل مقرر تواجه فيه صعوبة."
            ]
            videos = [
                "[طريقة المذاكرة الصحيحة والفعالة](https://www.youtube.com/watch?v=fV5p7x9XQyA)",
                "[كيف تتعامل مع الدرجات السيئة وتحسن مستواك](https://www.youtube.com/watch?v=mDmg4WbQj9c)"
            ]
            
    else:
        if lang == "en":
            explanation = "The ML system indicates potential academic risk due to high course load and schedule constraints. Enhancing time management and study habits is advised."
            tips = [
                "Use a digital calendar (Google Calendar / Notion) to plan all assignment deadlines and exam dates.",
                "Apply the Pomodoro Technique (25 minutes study, 5 minutes break) to maintain focus.",
                "Prioritize high-weight tasks first to optimize score outcomes."
            ]
            videos = [
                "[Ali Abdaal - Student Time Management Guide](https://www.youtube.com/watch?v=kO8lW7S-hYk)",
                "[How to Study Less and Study Smart](https://www.youtube.com/watch?v=AnYd84I0b6w)"
            ]
        else:
            explanation = "يشير نموذج الذكاء الاصطناعي إلى احتمالية وجود خطورة أكاديمية نتيجة لضغط الجدول الدراسي. يُنصح بتعزيز مهارات إدارة الوقت واستراتيجيات المذاكرة الذكية."
            tips = [
                "استخدم تقويماً رقمياً (مثل Google Calendar أو Notion) لتنظيم كافة مواعيد التسليمات والاختبارات.",
                "طبق تقنية البومودورو (25 دقيقة مذاكرة تركيز، تليها 5 دقائق راحة) للحفاظ على نشاطك الذهني.",
                "أعطِ الأولوية للمهام ذات الوزن الأكبر في الدرجات أولاً لضمان تحقيق أفضل تقييم."
            ]
            videos = [
                "[إدارة الوقت للطلاب بأسلوب عملي](https://www.youtube.com/watch?v=5Uf3sW3Hyl0)",
                "[شرح تقنية الطماطم (البومودورو) لزيادة التركيز](https://www.youtube.com/watch?v=0kFpQe-LecA)"
            ]

    if lang == "en":
        msg = f"🔍 **Smart Diagnostic Analysis:**\n{explanation}\n\n"
        msg += "💡 **Actionable Study Tips:**\n"
        for i, tip in enumerate(tips, 1):
            msg += f"{i}. {tip}\n"
        msg += "\n🎥 **Recommended Video Tutorials:**\n"
        for v in videos:
            msg += f"🔹 {v}\n"
    else:
        msg = f"🔍 **التحليل والتشخيص الذكي لمستواك:**\n{explanation}\n\n"
        msg += "💡 **نصائح أكاديمية قابلة للتطبيق:**\n"
        for i, tip in enumerate(tips, 1):
            msg += f"{i}. {tip}\n"
        msg += "\n🎥 **روابط دروس مرئية مقترحة:**\n"
        for v in videos:
            msg += f"🔹 {v}\n"
    return msg

def format_risk_diagnostic_report(data: dict, lang: str) -> str:
    status = data.get("risk_level")
    score = data.get("score", 0)
    grade_avg = data.get("grade_average", 0.0)
    att_pct = data.get("attendance_pct", 0.0)
    submitted = data.get("submitted_assignments", 0)
    total_assign = data.get("total_assignments", 0)
    consec_abs = data.get("consecutive_absences", 0)
    weak_subjects = data.get("weak_subjects", [])
    
    icon = "🟢" if status == "Safe" else "🟠" if status == "At Risk" else "🔴"
    
    if lang == "en":
        msg = f"{icon} **Academic Risk Analysis: {status}**\n"
        msg += f"📊 **Performance Score:** `{score}/100`\n\n"
        msg += f"**Academic Diagnostics:**\n"
        msg += f"🔹 Grade Average: `{grade_avg}` "
        msg += "⚠️ (Critical)" if grade_avg < 60 else "⚠️ (Borderline)" if grade_avg <= 70 else "✅ (Good)"
        msg += f"\n🔹 Attendance: `{att_pct}%` "
        msg += "⚠️ (Below 75% threshold)" if att_pct < 75 else "✅ (Satisfactory)"
        msg += f"\n🔹 Assignments: `{submitted} of {total_assign} submitted`"
        if consec_abs > 0:
            msg += f"\n🔹 Consecutive Absences: `{consec_abs}` ⚠️"
            
        if weak_subjects:
            msg += "\n\n📚 **Your Weakest Subjects (Ranked):**\n"
            for idx, ws in enumerate(weak_subjects, 1):
                status_lbl = "Failing ❌" if ws["score"] < 60 else "Borderline ⚠️"
                msg += f"{idx}. {ws['course_name_en']} — `{ws['score']}/100` ({status_lbl})\n"
                msg += f"   💡 *Focus on:* {ws['focus_en']}\n"
                for vid in ws.get("videos", []):
                    msg += f"   📺 [{vid['title']}]({vid['url']})\n"
        else:
            msg += "\n\n🎉 Excellent! You have no weak or failing subjects."
    else:
        ar_status = "آمن" if status == "Safe" else "معرض للخطر" if status == "At Risk" else "خطورة عالية"
        msg = f"{icon} **تحليل المخاطر الأكاديمية: {ar_status}**\n"
        msg += f"📊 **معدل الأداء الأكاديمي:** `{score}/100`\n\n"
        msg += f"**المؤشرات الأكاديمية الفعالة:**\n"
        msg += f"🔹 متوسط الدرجات: `{grade_avg}` "
        msg += "⚠️ (حرج)" if grade_avg < 60 else "⚠️ (مقبول)" if grade_avg <= 70 else "✅ (جيد)"
        msg += f"\n🔹 نسبة الحضور: `{att_pct}%` "
        msg += "⚠️ (أقل من الحد المطلوب 75%)" if att_pct < 75 else "✅ (مرضي)"
        msg += f"\n🔹 المهام الدراسية: `تم تسليم {submitted} من {total_assign}`"
        if consec_abs > 0:
            msg += f"\n🔹 الغيابات المتتالية: `{consec_abs}` محاضرات ⚠️"
            
        if weak_subjects:
            msg += "\n\n📚 **المواد الدراسية الأضعف (حسب الترتيب):**\n"
            for idx, ws in enumerate(weak_subjects, 1):
                status_lbl = "غير مجتاز ❌" if ws["score"] < 60 else "على الحافة ⚠️"
                msg += f"{idx}. {ws['course_name_ar']} — `{ws['score']}/100` ({status_lbl})\n"
                msg += f"   💡 *ركز على:* {ws['focus_ar']}\n"
                for vid in ws.get("videos", []):
                    msg += f"   📺 [{vid['title']}]({vid['url']})\n"
        else:
            msg += "\n\n🎉 ممتاز! ليس لديك أي مواد ضعيفة أو معرضة للفشل حالياً."
            
    return msg

# Keyboards
def get_main_menu_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["📚 الخدمات الأكاديمية"],
            ["🏛️ خدمات الكلية"],
            ["🤖 مساعدة وذكاء اصطناعي"],
            ["⚙️ الإعدادات", "English"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            ["📚 Academic Services"],
            ["🏛️ College Services"],
            ["🤖 AI & Help"],
            ["⚙️ Settings", "العربية"]
        ], resize_keyboard=True)

def get_academic_menu_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["✅ تسجيل الحضور", "🎓 درجاتي"],
            ["📅 المواعيد", "📖 وضع الدراسة"],
            ["📚 الماتريال والمحاضرات"],
            ["🔙 رجوع للقائمة الرئيسية"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            ["✅ Record Attendance", "🎓 Grades"],
            ["📅 Deadlines", "📖 Study Mode"],
            ["📝 Assignments", "📢 Announcements"],
            ["📚 Course Materials"],
            ["🔙 Back to Main Menu"]
        ], resize_keyboard=True)

FACULTY_DIRECTORY_BUTTON_AR = "👨🏫 دليل أعضاء هيئة التدريس"
FACULTY_DIRECTORY_BUTTON_EN = "👨🏫 Faculty Staff Directory"
FACULTY_DIRECTORY_KEYWORDS = (
    "دليل أعضاء هيئة التدريس",
    "دليل الدكاترة",
    "Faculty Staff Directory",
    "Faculty Directory",
)
COLLEGE_CALLBACK_DEBOUNCE_SEC = 0.5

def get_college_menu_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            [FACULTY_DIRECTORY_BUTTON_AR, "⚽ الأنشطة الطلابية"],
            ["🔍 المفقودات"],
            ["🔙 رجوع"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            [FACULTY_DIRECTORY_BUTTON_EN, "⚽ Student Activities"],
            ["🔍 Lost & Found"],
            ["🔙 Back"]
        ], resize_keyboard=True)

def get_ai_help_menu_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["🤖 الذكاء الاصطناعي"],
            ["🧭 المرشد الأكاديمي", "🗓️ خطة مذاكرة ذكية"],
            ["📅 مساعد الجدول", "🔔 التنبيهات"],
            ["❓ الأسئلة الشائعة", "🔙 رجوع"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            ["🤖 ML Features"],
            ["🧭 Academic Advisor", "🗓️ Smart Study Plan"],
            ["📅 Schedule Assistant", "🔔 Notifications"],
            ["❓ FAQs", "🔙 Back"]
        ], resize_keyboard=True)

def get_settings_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["🔔 تفعيل التنبيهات", "🔕 تعطيل التنبيهات"],
            ["🔙 القائمة الرئيسية", "🚪 تسجيل الخروج"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
             ["🔔 Enable Notif.", "🔕 Disable Notif."],
             ["🔙 Main Menu", "🚪 Logout"]
        ], resize_keyboard=True)

def get_ml_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["⚠️ فحص مستوى الخطر", "📈 عرض منحنى المخاطر"],
            ["🔙 القائمة الرئيسية"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            ["⚠️ Check Risk Level", "📈 View Risk Trend"],
            ["🔙 Main Menu"]
        ], resize_keyboard=True)

def get_professor_menu_keyboard():
    return ReplyKeyboardMarkup([
        ["📚 Course Management", "📊 Attendance & Grades"],
        ["📝 Assessments", "📢 Communication"],
        ["⚙️ Settings"]
    ], resize_keyboard=True)

def get_prof_course_mgmt_keyboard():
    return ReplyKeyboardMarkup([
        ["📤 Upload Course Materials"],
        ["📋 Manage Roster"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)

def get_prof_attendance_keyboard():
    return ReplyKeyboardMarkup([
        ["🏁 Start Class Session", "📊 View Active Sessions"],
        ["📊 Download Grade Sheet", "⚙️ Configure Attendance/Grades"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)


# Student attendance button labels (EN + AR) and professor grading buttons
STUDENT_ATTENDANCE_BUTTONS = {
    "✅ Record Attendance", "📋 Attendance", "📋 الحضور", "✅ تسجيل الحضور",
}
PROF_CONFIGURE_GRADING_BUTTONS = {"⚙️ Configure Attendance/Grades", "⚙️ Configure Grading"}
PROF_DOWNLOAD_GRADE_SHEET_BUTTONS = {"📊 Download Grade Sheet", "📊 Attendance Gradebook"}


def format_attendance_success_message(data: dict, lang: str = "en") -> str:
    """Concise student attendance confirmation."""
    if data.get("status") == "already_marked":
        lecture = data.get("lecture_number")
        if lang == "en":
            if lecture:
                return f"⚠️ Already marked for Lecture {lecture}."
            return "⚠️ Attendance already marked for this lecture."
        if lecture:
            return f"⚠️ لقد سجّلت الحضور للمحاضرة {lecture} مسبقاً."
        return "⚠️ لقد سجّلت الحضور لهذه المحاضرة مسبقاً."

    grade_sync = data.get("grade_sync") or {}
    if lang == "en":
        msg = "✅ Attendance recorded successfully!"
        if grade_sync:
            lecture = grade_sync.get("lecture_number", "?")
            points = grade_sync.get("points_awarded", 0)
            pct = grade_sync.get("attendance_percentage")
            pts_line = f"⭐️ +{points} pts (Lecture {lecture})"
            if pct is not None:
                pts_line += f" | 📊 Total Grade: {pct}%"
            msg += f"\n   {pts_line}"
    else:
        msg = "✅ تم تسجيل حضورك بنجاح!"
        if grade_sync:
            lecture = grade_sync.get("lecture_number", "?")
            points = grade_sync.get("points_awarded", 0)
            pct = grade_sync.get("attendance_percentage")
            pts_line = f"⭐️ +{points} نقطة (محاضرة {lecture})"
            if pct is not None:
                pts_line += f" | 📊 المجموع: {pct}%"
            msg += f"\n   {pts_line}"
    return msg


def build_lecture_picker_keyboard(options: dict) -> ReplyKeyboardMarkup:
    """One-tap suggested lecture + quick alternatives."""
    suggested = int(options.get("suggested_lecture") or 1)
    rows = [[f"✅ Lecture {suggested} — Start Now"]]

    quick = [
        f"Lecture {n}"
        for n in (options.get("quick_pick_lectures") or [])
        if int(n) != suggested
    ]
    if quick:
        rows.append(quick[:3])

    rows.append(["✏️ Enter Lecture #", "🔙 Professor Menu"])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def parse_lecture_selection(text: str, options: dict | None = None) -> int | None:
    """Parse professor lecture choice from reply keyboard or custom input."""
    raw = (text or "").strip()
    if not raw or raw in ("🔙 Professor Menu", "✏️ Enter Lecture #"):
        return None

    match = re.search(r"(\d+)", raw)
    if not match:
        return None

    lecture_number = int(match.group(1))
    if options:
        total = int(options.get("total_lectures") or 0)
        if total > 0 and lecture_number > total:
            return None
    if lecture_number <= 0:
        return None
    return lecture_number


def _md_monospace(value: str) -> str:
    """Wrap dynamic text in a Telegram legacy-Markdown code span (safe for URLs/tokens)."""
    safe = str(value or "").replace("`", "'")
    return f"`{safe}`"


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    mins, secs = divmod(seconds, 60)
    if mins and secs:
        return f"{mins}m {secs}s"
    if mins:
        return f"{mins}m"
    return f"{secs}s"


def build_attendance_live_caption(
    data: dict,
    *,
    pin_seconds: int | None = None,
    session_seconds: int | None = None,
    closed: bool = False,
    confirm_delete: bool = False,
) -> str:
    """Minimal caption: course/lecture, PIN, refresh countdown, session duration."""
    if confirm_delete:
        course = data.get("course_code", "")
        return f"❌ *Delete session for {_md_monospace(course)}?*\n\nThis cannot be undone."
    if closed:
        course = data.get("course_code", "")
        lecture = data.get("lecture_number")
        title = f"{course} — Lecture {lecture}" if lecture else str(course)
        return f"🛑 *Session Closed*\n\n{_md_monospace(title)}\n\nAttendance is no longer being accepted."

    course = data.get("course_code", "")
    lecture = data.get("lecture_number")
    otp = data.get("otp", "------")
    pin_secs = pin_seconds if pin_seconds is not None else int(data.get("seconds_remaining") or 30)
    sess_secs = (
        session_seconds
        if session_seconds is not None
        else int(data.get("session_seconds_remaining") or data.get("expires_in_seconds") or 0)
    )
    title = f"{course} — Lecture {lecture}" if lecture else str(course)
    return (
        f"🟢 {_md_monospace(title)}\n\n"
        f"🔑 *PIN:* {_md_monospace(otp)}\n"
        f"⏱ *Refreshes in:* {pin_secs}s\n"
        f"🕐 *Session:* {_format_duration(sess_secs)}"
    )


def attendance_session_keyboard(
    course_code: str,
    display_url: str | None,
    *,
    confirm_delete: bool = False,
) -> InlineKeyboardMarkup:
    if confirm_delete:
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Yes, delete", callback_data=f"attdelok_{course_code}"),
                InlineKeyboardButton("Cancel", callback_data=f"attdelno_{course_code}"),
            ],
        ])
    rows: list[list[InlineKeyboardButton]] = []
    if display_url:
        rows.append([InlineKeyboardButton("💻 Open Projector", url=display_url)])
    rows.append([
        InlineKeyboardButton("⏱️ +2 Mins", callback_data=f"extdo_{course_code}_2"),
        InlineKeyboardButton("⏱️ +5 Mins", callback_data=f"extdo_{course_code}_5"),
        InlineKeyboardButton("⏱️ +10 Mins", callback_data=f"extdo_{course_code}_10"),
    ])
    rows.append([
        InlineKeyboardButton("❌ Delete Session", callback_data=f"attdel_{course_code}"),
        InlineKeyboardButton("🛑 Close Session", callback_data=f"attclose_{course_code}"),
    ])
    return InlineKeyboardMarkup(rows)


async def fetch_live_session_payload(telegram_id: int, session_id: str) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{API_URL}/professor/{telegram_id}/session/{session_id}/live")
        if r.status_code == 200:
            return r.json()
    except Exception as exc:
        logging.warning("fetch_live_session_payload failed: %s", exc)
    return None


def _attendance_job_meta(application, session_id: str) -> dict | None:
    if not application:
        return None
    return application.bot_data.get("attendance_live_jobs", {}).get(session_id)


async def render_attendance_session_message(
    bot,
    job_meta: dict,
    payload: dict,
    *,
    pin_seconds: int | None = None,
    session_seconds: int | None = None,
    confirm_delete: bool = False,
    closed: bool = False,
) -> None:
    """Update the single consolidated session photo message (caption + optional QR)."""
    course_code = job_meta.get("course_code") or payload.get("course_code", "")
    display_url = payload.get("display_url") or job_meta.get("display_url")
    caption = build_attendance_live_caption(
        payload,
        pin_seconds=pin_seconds,
        session_seconds=session_seconds,
        closed=closed,
        confirm_delete=confirm_delete,
    )
    keyboard = None if closed else attendance_session_keyboard(
        course_code,
        display_url,
        confirm_delete=confirm_delete,
    )
    chat_id = job_meta["chat_id"]
    message_id = job_meta["message_id"]
    new_otp = payload.get("otp")
    otp_changed = new_otp and new_otp != job_meta.get("last_otp")

    try:
        if otp_changed and payload.get("qr_base64") and not closed and not confirm_delete:
            qr_bytes = base64.b64decode(payload["qr_base64"])
            photo_file = io.BytesIO(qr_bytes)
            photo_file.name = "attendance_qr.png"
            await bot.edit_message_media(
                chat_id=chat_id,
                message_id=message_id,
                media=InputMediaPhoto(
                    media=photo_file,
                    caption=caption,
                    parse_mode=ParseMode.MARKDOWN,
                ),
                reply_markup=keyboard,
            )
            job_meta["last_otp"] = new_otp
        else:
            await bot.edit_message_caption(
                chat_id=chat_id,
                message_id=message_id,
                caption=caption,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=keyboard,
            )
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            logging.debug("render_attendance_session_message: %s", exc)


async def apply_attendance_session_extend(
    query,
    context,
    course_code: str,
    minutes: int,
    user_id: int,
) -> None:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{API_URL}/professor/extend-session",
                json={
                    "telegram_id": user_id,
                    "course_code": course_code,
                    "extend_minutes": minutes,
                },
            )
        if r.status_code != 200:
            detail = r.json().get("detail", "Could not extend session.")
            await query.answer(detail, show_alert=True)
            return

        data = r.json()
        session_id = (
            context.application.bot_data.get("attendance_live_by_course", {}).get(course_code)
            if context.application
            else None
        )
        job_meta = _attendance_job_meta(context.application, session_id) if session_id else None
        live = await fetch_live_session_payload(user_id, session_id) if session_id else None
        if job_meta and live:
            job_meta["session_seconds"] = int(
                data.get("session_seconds_remaining") or live.get("session_seconds_remaining") or 0
            )
            for job in context.application.job_queue.get_jobs_by_name(f"att_live_{session_id}"):
                job.data["session_seconds"] = job_meta["session_seconds"]
            await render_attendance_session_message(
                context.bot,
                job_meta,
                live,
                pin_seconds=job_meta.get("pin_seconds"),
                session_seconds=job_meta["session_seconds"],
            )
        await query.answer(f"+{minutes} min")
    except Exception as exc:
        logging.error("apply_attendance_session_extend error: %s", exc, exc_info=True)
        await query.answer("Connection error", show_alert=True)


def stop_attendance_live_job(application, session_id: str) -> None:
    """Cancel background refresh for a closed attendance session."""
    if not application or not application.job_queue:
        return
    job_name = f"att_live_{session_id}"
    for job in application.job_queue.get_jobs_by_name(job_name):
        job.schedule_removal()
    live_jobs = application.bot_data.get("attendance_live_jobs", {})
    live_jobs.pop(session_id, None)
    by_course = application.bot_data.get("attendance_live_by_course", {})
    for course, sid in list(by_course.items()):
        if sid == session_id:
            by_course.pop(course, None)


async def refresh_attendance_live_display(context: ContextTypes.DEFAULT_TYPE) -> None:
    """1s tick: countdown caption; fetch new PIN/QR when the 30s window rolls."""
    job = context.job
    if not job or not job.data:
        return

    data = job.data
    chat_id = data.get("chat_id")
    message_id = data.get("message_id")
    session_id = data.get("session_id")
    telegram_id = data.get("telegram_id")
    if not all([chat_id, message_id, session_id, telegram_id]):
        job.schedule_removal()
        return

    pin_secs = data.get("pin_seconds")
    session_secs = data.get("session_seconds")
    if pin_secs is None or session_secs is None:
        need_fetch = True
    else:
        pin_secs -= 1
        session_secs = max(0, session_secs - 1)
        need_fetch = pin_secs <= 0

    try:
        if need_fetch:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(f"{API_URL}/professor/{telegram_id}/session/{session_id}/live")
            if r.status_code != 200:
                stop_attendance_live_job(context.application, session_id)
                job.schedule_removal()
                return
            payload = r.json()
            if not payload.get("active"):
                stop_attendance_live_job(context.application, session_id)
                job.schedule_removal()
                return
            pin_secs = int(payload.get("seconds_remaining") or 30)
            session_secs = int(payload.get("session_seconds_remaining") or session_secs or 0)
            data["display_url"] = payload.get("display_url")
            data["course_code"] = payload.get("course_code")
            data["lecture_number"] = payload.get("lecture_number")
        else:
            payload = {
                "course_code": data.get("course_code"),
                "lecture_number": data.get("lecture_number"),
                "otp": data.get("last_otp"),
                "display_url": data.get("display_url"),
            }

        data["pin_seconds"] = pin_secs
        data["session_seconds"] = session_secs
        job_meta = _attendance_job_meta(context.application, session_id) or data
        if need_fetch:
            job_meta.update({
                "chat_id": chat_id,
                "message_id": message_id,
                "course_code": payload.get("course_code"),
                "display_url": payload.get("display_url"),
                "pin_seconds": pin_secs,
                "session_seconds": session_secs,
            })
        else:
            job_meta["pin_seconds"] = pin_secs
            job_meta["session_seconds"] = session_secs

        await render_attendance_session_message(
            context.bot,
            job_meta,
            payload if need_fetch else {**payload, "otp": data.get("last_otp")},
            pin_seconds=pin_secs,
            session_seconds=session_secs,
        )
        if need_fetch and payload.get("otp"):
            data["last_otp"] = payload["otp"]
            job_meta["last_otp"] = payload["otp"]
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            logging.debug("Live attendance refresh: %s", exc)
    except Exception as exc:
        logging.warning("Live attendance refresh failed: %s", exc)


def schedule_attendance_live_refresh(
    application,
    *,
    chat_id: int,
    message_id: int,
    session_id: str,
    telegram_id: int,
    course_code: str,
    initial_payload: dict,
) -> None:
    """1s refresh for live PIN countdown; fetch new QR each 30s window."""
    stop_attendance_live_job(application, session_id)

    pin_seconds = int(initial_payload.get("seconds_remaining") or 30)
    session_seconds = int(
        initial_payload.get("session_seconds_remaining")
        or initial_payload.get("expires_in_seconds")
        or 0
    )
    application.bot_data.setdefault("attendance_live_jobs", {})[session_id] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "telegram_id": telegram_id,
        "course_code": course_code,
        "display_url": initial_payload.get("display_url"),
        "last_otp": initial_payload.get("otp"),
        "pin_seconds": pin_seconds,
        "session_seconds": session_seconds,
        "lecture_number": initial_payload.get("lecture_number"),
    }
    application.bot_data.setdefault("attendance_live_by_course", {})[course_code] = session_id

    application.job_queue.run_repeating(
        refresh_attendance_live_display,
        interval=1,
        first=1,
        name=f"att_live_{session_id}",
        data={
            "chat_id": chat_id,
            "message_id": message_id,
            "session_id": session_id,
            "telegram_id": telegram_id,
            "course_code": course_code,
            "display_url": initial_payload.get("display_url"),
            "last_otp": initial_payload.get("otp"),
            "lecture_number": initial_payload.get("lecture_number"),
            "pin_seconds": pin_seconds,
            "session_seconds": session_seconds,
        },
    )


async def launch_attendance_session(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    course_code: str,
    lecture_number: int,
):
    """Open a single consolidated QR + controls message."""
    user_id = update.effective_user.id

    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(
                f"{API_URL}/professor/start-session",
                json={
                    "telegram_id": user_id,
                    "course_code": course_code,
                    "lecture_number": lecture_number,
                },
            )

        if r.status_code != 200:
            detail = r.json().get("detail", "Could not open session.")
            await update.message.reply_text(
                f"❌ Failed: {detail}",
                reply_markup=get_professor_menu_keyboard(),
            )
            return PROF_MENU

        data = r.json()
        session_id = data.get("session_id")
        pin_seconds = int(data.get("seconds_remaining") or 30)
        session_seconds = int(
            data.get("session_seconds_remaining") or data.get("expires_in_seconds") or 0
        )

        qr_bytes = base64.b64decode(data["qr_base64"])
        photo_file = io.BytesIO(qr_bytes)
        photo_file.name = "attendance_qr.png"

        photo_msg = await update.message.reply_photo(
            photo=photo_file,
            caption=build_attendance_live_caption(
                data,
                pin_seconds=pin_seconds,
                session_seconds=session_seconds,
            ),
            reply_markup=attendance_session_keyboard(
                course_code,
                data.get("display_url"),
            ),
            parse_mode=ParseMode.MARKDOWN,
        )

        if session_id and context.application:
            schedule_attendance_live_refresh(
                context.application,
                chat_id=photo_msg.chat_id,
                message_id=photo_msg.message_id,
                session_id=session_id,
                telegram_id=user_id,
                course_code=course_code,
                initial_payload=data,
            )
    except Exception as e:
        await update.message.reply_text(
            f"Connection failure: {e}",
            reply_markup=get_professor_menu_keyboard(),
        )

    for key in ("session_course", "lecture_options", "awaiting_custom_lecture"):
        context.user_data.pop(key, None)
    return PROF_MENU


async def submit_student_attendance(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    otp: str,
    lang: str = "en",
    *,
    via_qr: bool = False,
):
    """Submit attendance using the rolling verification code only (no GPS)."""
    user_id = update.effective_user.id
    await update.message.reply_text(
        "🔄 Submitting attendance..."
        if lang == "en"
        else "🔄 جاري تسجيل الحضور...",
    )

    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(
                f"{API_URL}/attendance",
                json={
                    "telegram_id": user_id,
                    "otp": otp,
                },
            )

        if r.status_code == 200:
            data = r.json()
            msg = format_attendance_success_message(data, lang)
            if via_qr and data.get("status") != "already_marked":
                if lang == "en":
                    msg = msg.replace(
                        "Attendance recorded successfully!",
                        "Attendance recorded successfully via QR code!",
                        1,
                    )
                else:
                    msg = msg.replace(
                        "تم تسجيل حضورك بنجاح!",
                        "تم تسجيل حضورك بنجاح عن طريق الـ QR!",
                        1,
                    )
            await update.message.reply_text(
                msg,
                reply_markup=get_main_menu_keyboard(lang),
                parse_mode="Markdown",
            )
            return MAIN_MENU

        err = r.json().get("detail", "Could not record attendance. Code may be expired or invalid.")
        await update.message.reply_text(
            f"❌ Attendance Failed:\n\n{err}",
            reply_markup=get_main_menu_keyboard(lang),
        )
        return MAIN_MENU
    except Exception:
        await update.message.reply_text(
            "Service connection error. Please contact registrar IT support."
            if lang == "en"
            else "خطأ في الاتصال بالخدمة. يرجى التواصل مع الدعم الفني.",
            reply_markup=get_main_menu_keyboard(lang),
        )
        return MAIN_MENU


async def start_student_attendance_flow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Prompt student for OTP to record attendance (shared by menu buttons)."""
    lang = context.user_data.get("lang", "en")
    msg = (
        "Please enter the **6-digit attendance OTP code** shown by your professor:\n\n"
        "_Tip: You can also scan the QR code your professor displays._"
        if lang == "en" else
        "يرجى إدخال **رمز التحقق الرقمي للحضور (OTP) المكون من 6 أرقام** الذي يظهر أمامك مع أستاذ المادة:\n\n"
        "_يمكنك أيضاً مسح رمز QR الذي يعرضه الأستاذ._"
    )
    back_text = "🔙 Main Menu" if lang == "en" else "🔙 القائمة الرئيسية"
    keyboard = ReplyKeyboardMarkup([[back_text]], resize_keyboard=True)
    await update.message.reply_text(msg, reply_markup=keyboard, parse_mode="Markdown")
    return STUDENT_ATTENDANCE_OTP


async def send_prof_grade_sheet(update: Update, context: ContextTypes.DEFAULT_TYPE, course_code: str, user_id: int):
    """Download and send the live Excel grade sheet for a course."""
    processing = await update.message.reply_text(
        "📊 Preparing grade sheet, please wait..."
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(f"{API_URL}/professor/{user_id}/gradebook/{course_code}")
        if r.status_code == 200:
            file_bytes = io.BytesIO(r.content)
            file_bytes.name = f"{course_code}_gradebook.xlsx"
            await processing.delete()
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=file_bytes,
                filename=f"{course_code}_gradebook.xlsx",
                caption=(
                    f"📊 **Grade Sheet — {course_code}**\n\n"
                    "Columns: Lectures | Quiz | Assignment | Midterm | Final | Total\n"
                    "Green cells = attendance points earned."
                ),
                parse_mode="Markdown",
            )
        else:
            detail = r.json().get("detail", "Could not generate grade sheet.")
            await safe_edit(processing, api_detail_message(detail, lang="en"))
    except Exception as e:
        logging.error(f"Grade sheet download error: {e}", exc_info=True)
        await safe_edit(processing, user_friendly_error(e, lang="en"))

def get_prof_assessments_keyboard():
    return ReplyKeyboardMarkup([
        ["📝 Assignments", "🧩 Create Quiz"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)

def get_prof_communication_keyboard():
    return ReplyKeyboardMarkup([
        ["📢 Announcements", "📥 Inbox"],
        ["📥 صندوق الرسائل الواردة"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)

def get_prof_settings_keyboard():
    return ReplyKeyboardMarkup([
        ["🚪 Professor Logout"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)

def get_pdf_qa_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["🔙 الخروج من الأسئلة والأجوبة"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            ["🔙 Exit PDF QA"]
        ], resize_keyboard=True)

def get_study_menu_keyboard(courses: list, lang="en"):
    buttons = []
    # courses is list of dicts with 'code'
    for c in courses:
        buttons.append([c["code"]])
    buttons.append(["🌐 General Study" if lang == "en" else "🌐 دراسة عامة"])
    buttons.append(["🔙 Main Menu" if lang == "en" else "🔙 القائمة الرئيسية"])
    return ReplyKeyboardMarkup(buttons, resize_keyboard=True)

def get_study_mode_keyboard(lang="en"):
    if lang == "ar":
        return ReplyKeyboardMarkup([
            ["🔙 إنهاء وضع الدراسة"]
        ], resize_keyboard=True)
    else:
        return ReplyKeyboardMarkup([
            ["🔙 Exit Study Mode"]
        ], resize_keyboard=True)


# Helper function to check if student is linked (MongoDB-first; survives bot restarts)
async def get_student_db_info(telegram_id: int):
    from app.services.telegram_session import find_student_by_telegram

    student = find_student_by_telegram(telegram_id)
    if student:
        return student

    # Optional HTTP fallback when MongoDB is temporarily unavailable
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{API_URL}/student/{telegram_id}")
            if r.status_code == 200:
                return r.json()
    except Exception as e:
        logging.error(f"Error fetching student info via API: {e}")
    return None

# Helper function to check if professor is linked (MongoDB-first; survives bot restarts)
async def get_professor_db_info(telegram_id: int):
    from app.services.telegram_session import find_professor_by_telegram

    professor = find_professor_by_telegram(telegram_id)
    if professor:
        return professor

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{API_URL}/professor/{telegram_id}")
            if r.status_code == 200:
                return r.json()
    except Exception as e:
        logging.error(f"Error fetching professor info via API: {e}")
    return None

# --- Entry Points and Basic Commands ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    # Check if there is an argument from deep-linking (e.g. QR code scan)
    if context.args and len(context.args) > 0:
        arg = context.args[0]
        if arg.startswith("att_"):
            otp = arg.split("_")[1]
            
            # Check if student is logged in (MongoDB-first)
            from app.services.telegram_session import ensure_student_session

            student = await ensure_student_session(context, user_id)
            if not student:
                await update.message.reply_text(
                    "❌ You must be logged in as a student to record attendance.\n"
                    "Please type /login to authenticate first, then scan the QR code again."
                )
                return ConversationHandler.END
            
            # Save state
            context.user_data["lang"] = student.get("language_pref", "en")
            context.user_data["attendance_otp"] = otp
            lang = context.user_data["lang"]
            return await submit_student_attendance(
                update, context, otp, lang, via_qr=True
            )

    # Normal /start flow (Auto-Login Check via MongoDB query)
    from app.services.telegram_session import ensure_professor_session, ensure_student_session

    student = await ensure_student_session(context, user_id)
    if student:
        lang = context.user_data.get("lang", "en")
        name = student.get("full_name_en", "Student")
        msg = (
            f"Welcome back, {name}! 🎓\nOpened student menu."
            if lang == "en"
            else
            f"أهلاً بك مجدداً، {student.get('full_name_ar', name)}! 🎓\nتم فتح قائمة الطالب."
        )
        await update.message.reply_text(
            msg,
            reply_markup=get_main_menu_keyboard(lang)
        )
        return MAIN_MENU

    professor = await ensure_professor_session(context, user_id)
    if professor:
        name = professor.get("name", "Professor")
        msg = f"Welcome back, Dr. {name}! 👨‍🏫\nOpened professor portal."
        await update.message.reply_text(
            msg,
            reply_markup=get_professor_menu_keyboard()
        )
        return PROF_MENU

    await update.message.reply_text(
        "Welcome to the College Assistant Chatbot! 🎓\n\n"
        "Link your account to access your courses, grades, deadlines, and smart features.\n\n"
        "👉 **Students**: Type /login to start.\n"
        "👉 **Professors**: Type /professor to access the faculty portal."
    )
    return ConversationHandler.END

# --- Student Login Flow ---

async def login_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🔐 **Student Login**\nStep 1/3: Please enter your **Academic Code**:")
    return LOGIN_CODE

async def login_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text
    context.user_data['academic_code'] = code
    await update.message.reply_text("Step 2/3: Please enter your **Academic Email** (@college.edu):")
    return LOGIN_EMAIL

async def login_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    email = update.message.text.strip()
    code = context.user_data.get('academic_code')
    context.user_data['email'] = email
    
    await update.message.reply_text("🔄 Verifying credentials...")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{API_URL}/auth/request-access", 
                json={"academic_code": code, "email": email}
            )
        
        if response.status_code == 200:
            await update.message.reply_text(
                "✅ Credentials validated! A secure verification code (OTP) has been sent to your college email outlook address.\n\n"
                "Step 3/3: Please enter the 4-digit code to log in:"
            )
            return LOGIN_OTP
        else:
             err_detail = response.json().get('detail', 'ID and Email do not match.')
             await safe_reply(update, api_detail_message(err_detail, lang=context.user_data.get("lang", "en")) + " Please try /login again.")
             return ConversationHandler.END
    except Exception as e:
         await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")))
         return ConversationHandler.END

async def login_otp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    otp = update.message.text.strip()
    user_id = update.effective_user.id
    code = context.user_data.get('academic_code')

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{API_URL}/auth/verify", 
                json={"academic_code": code, "telegram_id": user_id, "otp": otp}
            )
        
        if response.status_code == 200:
            data = response.json()
            from app.services.telegram_session import ensure_student_session

            await ensure_student_session(context, user_id)
            if not context.user_data.get("lang"):
                context.user_data["lang"] = data.get("lang", "en")
            try:
                from app.db.database import db_instance
                db_instance.students.update_one(
                    {"academic_code": code},
                    {"$set": {"telegram_id": user_id, "telegram_chat_id": user_id}}
                )
            except Exception as db_err:
                logger.error(f"Failed to save telegram_chat_id in login: {db_err}")
            await update.message.reply_text(
                f"Welcome back, {data['name']}! ✅ Linked successfully.",
                reply_markup=get_main_menu_keyboard(context.user_data['lang'])
            )
            return MAIN_MENU
        else:
             err_detail = response.json().get('detail', 'Invalid OTP.')
             await safe_reply(update, api_detail_message(err_detail, lang=context.user_data.get("lang", "en")) + " Please try entering the code again.")
             return LOGIN_OTP
    except Exception as e:
         await update.message.reply_text(f"Service Error")
         return ConversationHandler.END

# --- Professor Login Flow ---

async def professor_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👨‍🏫 **Faculty Login**\nPlease enter your **Professor Academic Email**:")
    return PROF_EMAIL

async def prof_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    email = update.message.text.strip()
    context.user_data['prof_email'] = email
    
    await update.message.reply_text("🔄 Checking academic staff index...")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(f"{API_URL}/professor/request-access", json={"email": email})
            
        if response.status_code == 200:
            await update.message.reply_text(
                "✅ Access requested. A secure 6-digit verification code has been dispatched to your email address.\n\n"
                "Please enter the code to link this Telegram account:"
            )
            return PROF_OTP
        else:
            detail = response.json().get('detail', 'Professor email not found.')
            await update.message.reply_text(f"❌ Access Denied: {detail}. Please try /professor again.")
            return ConversationHandler.END
    except Exception as e:
        await update.message.reply_text(f"Service connection error: {e}")
        return ConversationHandler.END

async def prof_otp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    otp = update.message.text.strip()
    email = context.user_data.get('prof_email')
    user_id = update.effective_user.id
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{API_URL}/professor/verify", 
                json={"email": email, "telegram_id": user_id, "otp": otp}
            )
            
        if response.status_code == 200:
            data = response.json()
            try:
                from app.db.database import db_instance
                db_instance.professors.update_one(
                    {"email": email},
                    {"$set": {"telegram_id": user_id, "telegram_chat_id": user_id}}
                )
            except Exception as db_err:
                logger.error(f"Failed to save telegram_chat_id for prof in login: {db_err}")
            await update.message.reply_text(
                f"Welcome Dr. {data['name']}! ✅ Faculty credentials validated successfully.",
                reply_markup=get_professor_menu_keyboard()
            )
            return PROF_MENU
        else:
            detail = response.json().get('detail', 'Invalid OTP.')
            await update.message.reply_text(f"❌ Verification failed: {detail}. Please enter the code again:")
            return PROF_OTP
    except Exception as e:
        await update.message.reply_text("Service connection error.")
        return ConversationHandler.END

# --- Professor Commands and Handlers ---

async def professor_menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id

    # --- Categorized navigation (Issue #10) ---
    if text == "🔙 Professor Menu":
        await update.message.reply_text("📋 Professor Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    if text == "📚 Course Management":
        await update.message.reply_text("📚 *Course Management*", reply_markup=get_prof_course_mgmt_keyboard(), parse_mode="Markdown")
        return PROF_MENU
    if text == "📊 Attendance & Grades":
        await update.message.reply_text("📊 *Attendance & Grades*", reply_markup=get_prof_attendance_keyboard(), parse_mode="Markdown")
        return PROF_MENU
    if text == "📝 Assessments":
        await update.message.reply_text("📝 *Assessments*", reply_markup=get_prof_assessments_keyboard(), parse_mode="Markdown")
        return PROF_MENU
    if text == "📢 Communication":
        await update.message.reply_text("📢 *Communication*", reply_markup=get_prof_communication_keyboard(), parse_mode="Markdown")
        return PROF_MENU
    if text in ["📥 Inbox", "📥 صندوق الرسائل الواردة"]:
        return await show_professor_inbox(update, context)
    if text == "⚙️ Settings":
        await update.message.reply_text("⚙️ *Settings*", reply_markup=get_prof_settings_keyboard(), parse_mode="Markdown")
        return PROF_MENU

    if text == "🚪 Professor Logout":
        try:
            async with httpx.AsyncClient() as client:
                await client.post(f"{API_URL}/auth/logout", json={"telegram_id": user_id})
        except Exception as e:
            logging.exception("Professor logout failed")
            
        try:
            from app.db.database import db_instance
            db_instance.professors.update_many({"telegram_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
            db_instance.professors.update_many({"telegram_chat_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
        except Exception as db_err:
            logger.error(f"Failed to clear telegram fields for prof: {db_err}")
            
        context.user_data.clear()
        try:
            from app.ml.pdf_qa import clear_session_history
            clear_session_history(user_id)
        except Exception:
            pass
        await update.message.reply_text("👋 Faculty session ended. Goodbye!", reply_markup=ReplyKeyboardRemove())
        return ConversationHandler.END
        
    elif text == "🏁 Start Class Session":
        # Get courses
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(f"{API_URL}/professor/{user_id}/courses")
                
            if r.status_code == 200:
                courses = r.json()
                if not courses:
                    await update.message.reply_text("You are not currently assigned to teach any courses.")
                    return PROF_MENU
                
                # Present course keyboard
                keyboard_btns = [[c["course_code"]] for c in courses]
                keyboard_btns.append(["🔙 Professor Menu"])
                await update.message.reply_text(
                    "Please select which course class session you want to open attendance for:",
                    reply_markup=ReplyKeyboardMarkup(keyboard_btns, resize_keyboard=True)
                )
                return PROF_CHOOSE_COURSE
            else:
                await update.message.reply_text("Failed to retrieve your courses.")
        except Exception as e:
            await update.message.reply_text(f"Connection failure: {e}")
        return PROF_MENU
        
    elif text == "📊 View Active Sessions":
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(f"{API_URL}/professor/{user_id}/active-sessions")
            
            if r.status_code == 200:
                sessions = r.json()
                if not sessions:
                    await update.message.reply_text("No active attendance sessions currently open.")
                else:
                    await update.message.reply_text(
                        "📋 *Active attendance sessions:*",
                        parse_mode=ParseMode.MARKDOWN,
                    )
                    for s in sessions:
                        lecture = s.get("lecture_number")
                        secs = s.get("seconds_remaining", "?")
                        sess_secs = s.get("session_seconds_remaining")
                        otp = s.get("otp", "------")
                        title = f"{s['course_code']} — Lecture {lecture}" if lecture else s["course_code"]
                        msg = (
                            f"🔹 {_md_monospace(title)}\n"
                            f"   PIN {_md_monospace(otp)} · refresh {secs}s"
                        )
                        if sess_secs is not None:
                            msg += f" · session {_format_duration(sess_secs)}"
                        keyboard = InlineKeyboardMarkup([
                            [InlineKeyboardButton("💻 Open Projector", url=s["display_url"])]
                        ]) if s.get("display_url") else None
                        await update.message.reply_text(
                            msg,
                            reply_markup=keyboard,
                            parse_mode=ParseMode.MARKDOWN,
                        )
            else:
                await update.message.reply_text("Failed to retrieve sessions.")
        except Exception as e:
            logging.error(f"Error in active sessions: {e}", exc_info=True)
            await update.message.reply_text(f"❌ Connection failure: {e}")
        return PROF_MENU
        
    elif text == "📤 Upload Course Materials":
        return await upload_material_start(update, context)
        
    elif text == "📋 Manage Roster":
        return await prof_roster_start(update, context)
        
    elif text == "📊 Attendance Gradebook" or text in PROF_DOWNLOAD_GRADE_SHEET_BUTTONS:
        return await prof_gradebook_export_start(update, context)

    elif text == "⚙️ Configure Grading" or text in PROF_CONFIGURE_GRADING_BUTTONS:
        return await prof_set_grading_start(update, context)
        
    elif text == "📝 Assignments":
        return await prof_assignment_start(update, context)
        
    elif text == "📢 Announcements":
        return await prof_announcement_start(update, context)
        
    elif text == "🧩 Create Quiz":
        return await prof_quiz_start(update, context)
        
    else:
        await update.message.reply_text("Unknown faculty option.")
        return PROF_MENU


async def prof_choose_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id

    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    course_code = text.strip()
    context.user_data["session_course"] = course_code

    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{API_URL}/professor/{user_id}/lecture-options/{course_code}")

        if r.status_code != 200:
            detail = r.json().get("detail", "Could not load lecture options.")
            await update.message.reply_text(f"❌ {detail}", reply_markup=get_professor_menu_keyboard())
            return PROF_MENU

        options = r.json()
        context.user_data["lecture_options"] = options
        suggested = options.get("suggested_lecture", 1)
        total = options.get("total_lectures") or "—"
        configured = options.get("has_grading_config")

        config_hint = (
            f"Attendance: **{options.get('total_attendance_marks')}** total marks "
            f"÷ **{total}** lectures "
            f"= **{options.get('attendance_points_per_lecture')}** pts/lecture"
            if configured
            else "⚠️ Grades not configured yet — use **Configure Attendance/Grades** first."
        )

        await update.message.reply_text(
            f"📚 **{course_code}**\n\n"
            f"Suggested: **Lecture {suggested}** (of {total})\n"
            f"{config_hint}\n\n"
            "Tap **✅ Lecture N — Start Now** to open QR/PIN in one step:",
            reply_markup=build_lecture_picker_keyboard(options),
            parse_mode="Markdown",
        )
        return PROF_CHOOSE_LECTURE
    except Exception as e:
        await update.message.reply_text(f"Connection failure: {e}", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU


async def prof_choose_lecture(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    user_id = update.effective_user.id

    if text == "🔙 Professor Menu":
        for key in ("session_course", "lecture_options", "awaiting_custom_lecture"):
            context.user_data.pop(key, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    course_code = context.user_data.get("session_course")
    options = context.user_data.get("lecture_options") or {}

    if not course_code:
        await update.message.reply_text("Session expired. Start again from the menu.")
        return PROF_MENU

    if text == "✏️ Enter Lecture #":
        context.user_data["awaiting_custom_lecture"] = True
        total = options.get("total_lectures")
        hint = f" (1–{total})" if total else ""
        await update.message.reply_text(
            f"✏️ Enter the **lecture number**{hint}:",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown",
        )
        return PROF_CHOOSE_LECTURE

    lecture_number = parse_lecture_selection(text, options)
    if lecture_number is None:
        await update.message.reply_text(
            "❌ Invalid lecture number. Pick a button or enter a positive integer.",
            reply_markup=build_lecture_picker_keyboard(options),
        )
        return PROF_CHOOSE_LECTURE

    context.user_data.pop("awaiting_custom_lecture", None)
    return await launch_attendance_session(update, context, course_code, lecture_number)

# --- Student Main Menu Handler & Sub-features ---

async def menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id

    from app.services.telegram_session import ensure_student_session

    await ensure_student_session(context, user_id)
    lang = context.user_data.get("lang", "en")

    if text in ["العربية", "English"]:
        new_lang = "ar" if text == "العربية" else "en"
        context.user_data['lang'] = new_lang
        await update.message.reply_text(
            "Language changed / تم تغيير اللغة" if new_lang == 'en' else "تم تغيير اللغة / Language changed", 
            reply_markup=get_main_menu_keyboard(new_lang)
        )
        return MAIN_MENU
        
    # Sub-menu category routing
    if text in ["📚 الخدمات الأكاديمية", "📚 Academic Services"]:
        msg = "Academic Services Menu:" if lang == "en" else "قائمة الخدمات الأكاديمية:"
        await update.message.reply_text(msg, reply_markup=get_academic_menu_keyboard(lang))
        return MAIN_MENU
    elif text in ["🏛️ خدمات الكلية", "🏛️ College Services"]:
        msg = "College Services Menu:" if lang == "en" else "قائمة خدمات الكلية:"
        await update.message.reply_text(msg, reply_markup=get_college_menu_keyboard(lang))
        return MAIN_MENU
    elif text in ["🤖 مساعدة وذكاء اصطناعي", "🤖 AI & Help"]:
        msg = "AI & Help Menu:" if lang == "en" else "قائمة مساعدة وذكاء اصطناعي:"
        await update.message.reply_text(msg, reply_markup=get_ai_help_menu_keyboard(lang))
        return MAIN_MENU
    elif text in ["📚 الماتريال والمحاضرات", "📚 Course Materials"]:
        return await get_materials(update, context)
    
    async with httpx.AsyncClient() as client:
        # Settings Router
        if text in ["⚙️ Settings", "⚙️ الإعدادات"]:
            msg = "Settings Menu:" if lang == "en" else "قائمة الإعدادات:"
            await update.message.reply_text(msg, reply_markup=get_settings_keyboard(lang))
            return MAIN_MENU 
        
        elif text in ["🚪 Logout", "🚪 تسجيل الخروج"]:
             try:
                 await client.post(f"{API_URL}/auth/logout", json={"telegram_id": user_id})
             except Exception:
                 pass
             try:
                 from app.db.database import db_instance
                 db_instance.students.update_many({"telegram_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
                 db_instance.students.update_many({"telegram_chat_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
             except Exception as db_err:
                 logger.error(f"Failed to clear telegram fields for student: {db_err}")
             context.user_data.clear()
             try:
                 from app.ml.pdf_qa import clear_session_history
                 clear_session_history(user_id)
             except Exception:
                 pass
             await update.message.reply_text("👋 Logged out successfully.\nType /start to login again.", reply_markup=ReplyKeyboardRemove())
             return ConversationHandler.END

        elif text in ["🔔 Enable Notif.", "🔔 تفعيل التنبيهات"]:
            await client.post(f"{API_URL}/settings/notifications", json={"telegram_id": user_id, "enabled": True})
            msg = "Notifications Enabled ✅" if lang == 'en' else "تم تفعيل التنبيهات ✅"
            await update.message.reply_text(msg, reply_markup=get_settings_keyboard(lang))

        elif text in ["🔕 Disable Notif.", "🔕 تعطيل التنبيهات"]:
            await client.post(f"{API_URL}/settings/notifications", json={"telegram_id": user_id, "enabled": False})
            msg = "Notifications Disabled 🔕" if lang == 'en' else "تم تعطيل التنبيهات 🔕"
            await update.message.reply_text(msg, reply_markup=get_settings_keyboard(lang))

        elif text in ["🔙 Main Menu", "🔙 القائمة الرئيسية", "🔙 رجوع", "🔙 Back", "🔙 رجوع للقائمة الرئيسية", "🔙 Back to Main Menu"]:
             await update.message.reply_text("Student Menu:" if lang == 'en' else "القائمة الرئيسية:", reply_markup=get_main_menu_keyboard(lang))

        # Grades Router — Telegram Mini App scorecard
        elif text in ["🎓 Grades", "🎓 درجاتي"]:
            webapp_base = settings.QUIZ_WEBAPP_BASE_URL.rstrip("/")
            webapp_url = f"{webapp_base}/grades.html?telegram_id={user_id}"
            if lang == "en":
                intro = (
                    "📊 *Your academic scorecard*\n\n"
                    "Tap below to open your interactive grades dashboard "
                    "(levels, terms, and course breakdowns)."
                )
            else:
                intro = (
                    "📊 *سجل درجاتك الأكاديمي*\n\n"
                    "اضغط بالأسفل لفتح لوحة الدرجات التفاعلية "
                    "(المستويات، الترمات، وتفاصيل كل مادة)."
                )
            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "🎓 Open Grades Dashboard" if lang == "en" else "🎓 فتح لوحة الدرجات",
                        web_app=WebAppInfo(url=webapp_url),
                    )
                ]
            ])
            await update.message.reply_text(intro, reply_markup=keyboard, parse_mode="Markdown")

        # Attendance — Record Attendance / legacy labels
        elif text in STUDENT_ATTENDANCE_BUTTONS:
            return await start_student_attendance_flow(update, context)

        # Advisor Router
        elif text in ["👨‍🏫 Advisor", "👨‍🏫 المرشد الأكاديمي"]:
            try:
                r = await client.get(f"{API_URL}/advisor/{user_id}")
                if r.status_code == 200:
                    adv = r.json()
                    if lang == 'en':
                        msg = f"👨‍🏫 **Your Academic Advisor**:\n\n**Name:** {adv['name']}\n**Email:** {adv['email']}\n**Office Hours:** {adv['office_hours']}"
                    else:
                        msg = f"👨‍🏫 **المرشد الأكاديمي الخاص بك**:\n\n**الاسم:** {adv['name']}\n**البريد الإلكتروني:** {adv['email']}\n**الساعات المكتبية:** {adv['office_hours']}"
                    await update.message.reply_markdown(msg)
                else:
                    await update.message.reply_text("No advisor assigned." if lang == 'en' else "لم يتم تعيين مرشد أكاديمي بعد.")
            except Exception as e:
                  logging.exception("Error fetching advisor info")
                  await update.message.reply_text("Service unavailable.")

        # Lost & Found Router
        elif text in ["🔍 Lost & Found", "🔍 المفقودات"]:
            try:
                await _reply_lost_found_board(update, context, lang)
            except Exception:
                logging.exception("Error fetching lost & found items")
                await update.message.reply_text("Service unavailable.")
            return COLLEGE_SUB_MENU

        elif text in ["➕ Report Lost Item", "➕ الإبلاغ عن مفقود"]:
            msg = (
                "📝 **Reporting a Lost/Found Item**\n\n"
                "Please enter the **Name** of the item:"
                if lang == "en" else
                "📝 **الإبلاغ عن مفقود جديد**\n\n"
                "يرجى إدخال **اسم** السلعة المفقودة:"
            )
            cancel_btn = "🔙 Cancel" if lang == "en" else "🔙 إلغاء"
            await update.message.reply_text(msg, reply_markup=ReplyKeyboardMarkup([[cancel_btn]], resize_keyboard=True))
            return REPORT_LOST_NAME
            
        elif text in ["📝 Assignments"]:
            return await student_view_assignments(update, context)

        elif text in ["📢 Announcements"]:
            return await student_view_announcements(update, context)

        # Deadlines Router
        elif text in ["📅 Deadlines", "📅 المواعيد"]:
            try:
                r = await client.get(f"{API_URL}/student/{user_id}/deadlines")
                if r.status_code == 200:
                    deadlines = r.json()
                    if not deadlines:
                        await update.message.reply_text(
                            "No upcoming deadlines!"
                            if lang == "en"
                            else "لا توجد مواعيد تسليم قادمة!"
                        )
                        return MAIN_MENU

                    context.user_data["deadlines_list"] = deadlines
                    context.user_data["deadlines_page"] = 0
                    await _send_deadline_card(update.message, deadlines, 0, lang)
                    return MAIN_MENU
                else:
                    await update.message.reply_text(
                        "Error fetching deadlines."
                        if lang == "en"
                        else "فشل جلب مواعيد التسليم."
                    )
            except Exception:
                logging.exception("Error fetching deadlines")
                await update.message.reply_text("Service unavailable.")
            return MAIN_MENU

        # FAQs Router
        elif text in ["📅 Schedule Assistant", "📅 مساعد الجدول"]:
            msg = "📅 **AI Schedule Assistant**\n\nAsk me anything about your schedule (e.g. 'When is my next lecture?' or 'Where is my section tomorrow?'):" if lang == "en" else "📅 **مساعد الجدول الذكي**\n\nاسألني عن جدولك (مثلاً: 'متى محاضرتي القادمة؟' أو 'أين سكشني غداً؟'):"
            await update.message.reply_text(msg, reply_markup=ReplyKeyboardMarkup([["🔙 Back" if lang == "en" else "🔙 رجوع"]], resize_keyboard=True), parse_mode="Markdown")
            return AWAITING_SCHEDULE_QUERY
        elif text in ["❓ FAQs", "❓ الأسئلة الشائعة"]:
            lang = context.user_data.get('lang', 'en')
            help_msg = HELP_TEXT_AR if lang == 'ar' else HELP_TEXT_EN
            await update.message.reply_text(help_msg, parse_mode='Markdown')
            return MAIN_MENU

        # New advisory feature buttons
        elif text in ["🧭 Academic Advisor", "🧭 المرشد الأكاديمي"]:
            return await academic_advisor_command(update, context)

        elif text in ["🗓️ Smart Study Plan", "🗓️ خطة مذاكرة ذكية"]:
            return await smart_study_plan_command(update, context)

        elif text in ["🔔 Notifications", "🔔 التنبيهات"]:
            return await notifications_command(update, context)

        # Staff Directory Router
        elif any(keyword in text for keyword in FACULTY_DIRECTORY_KEYWORDS):
            intro = (
                "👨‍🏫 **دليل أعضاء هيئة التدريس**\n"
                "اختر القسم لعرض بيانات التواصل:"
                if lang == "ar"
                else "👨‍🏫 **Faculty Staff Directory**\n"
                "Select a department to view contact details:"
            )
            await update.message.reply_text(
                intro,
                reply_markup=_faculty_dept_keyboard(lang),
                parse_mode="Markdown",
            )
            return WAITING_FOR_DEPT

        # Student Activities Router
        elif any(keyword in text for keyword in ["الأنشطة الطلابية", "Student Activities"]):
            intro = (
                "⚽ **الأنشطة الطلابية**\n"
                "اختر التصنيف لاستكشاف النوادي والأنشطة:"
                if lang == "ar"
                else "⚽ **Student Activities**\n"
                "Choose a category to explore clubs and activities:"
            )
            await update.message.reply_text(
                intro,
                reply_markup=_student_activities_keyboard(lang),
                parse_mode="Markdown",
            )
            return STUDENT_ACTIVITIES_MENU

        # Study Mode Router
        elif text in ["📖 Study Mode", "📖 وضع الدراسة"]:
            return await study_mode_start(update, context)

        # --- ML Features Menu ---
        elif text in ["🤖 ML Features", "🤖 الذكاء الاصطناعي"]:
            msg = "Select an AI academic prediction feature:" if lang == 'en' else "اختر أحد مميزات الذكاء الاصطناعي التنبؤية:"
            await update.message.reply_text(msg, reply_markup=get_ml_keyboard(lang))
            return MAIN_MENU


        elif text in ["⚠️ Check Risk Level", "⚠️ فحص مستوى الخطر"]:
            try:
                r = await client.get(f"{API_URL}/ml/predict-risk/{user_id}")
                if r.status_code == 200:
                    data = r.json()
                    msg = format_risk_diagnostic_report(data, lang)
                    await update.message.reply_markdown(msg)
                else:
                    await update.message.reply_text("Could not analyze risk. Ensure your account is fully synced." if lang == 'en' else "فشل تحليل مستوى الخطورة الأكاديمية.")
            except Exception as e:
                await update.message.reply_text(f"Analysis failed: {e}")

        elif text in ["📈 View Risk Trend", "📈 عرض منحنى المخاطر"]:
            try:
                r = await client.get(f"{API_URL}/student/{user_id}/risk-history")
                if r.status_code == 200:
                    history = r.json()
                    if not history:
                        await update.message.reply_text(
                            "📈 No risk calculation history found yet. Tap 'Check Risk Level' first!"
                            if lang == "en" else
                            "📈 لم يتم العثور على سجل فحص مخاطر أكاديمية بعد. اضغط على 'فحص مستوى الخطر' أولاً!"
                        )
                        return MAIN_MENU
                        
                    # Build history trend chain
                    history.sort(key=lambda x: x["timestamp"])
                    
                    chain = []
                    for h in history:
                        lvl = h["risk_level"]
                        score = h.get("score", 0)
                        icon = "🟢" if lvl == "Safe" else "🟠" if lvl == "At Risk" else "🔴"
                        dt = h["timestamp"][:10]
                        lvl_lbl = "Safe" if lang == "en" else "آمن"
                        if lvl == "At Risk":
                            lvl_lbl = "At Risk" if lang == "en" else "معرض للخطر"
                        elif lvl == "High Risk":
                            lvl_lbl = "High Risk" if lang == "en" else "خطورة عالية"
                        chain.append(f"{icon} {lvl_lbl} (`{score}/100`) [{dt}]")
                        
                    trend_str = " ➡️ ".join(chain)
                    
                    if lang == "en":
                        msg = "📈 **Academic Risk Trend Over Time:**\n\n"
                        msg += trend_str
                        msg += "\n\n💡 *Keep monitoring your risk checks. Higher score means better standing!*"
                    else:
                        msg = "📈 **منحنى تحسن مستوى الخطر الأكاديمي:**\n\n"
                        msg += trend_str
                        msg += "\n\n💡 *استمر في متابعة مؤشراتك الدراسية. الدرجة الأعلى تعني التميز الدراسي!*"
                        
                    await update.message.reply_markdown(msg)
                else:
                    await update.message.reply_text("Failed to fetch risk history." if lang == "en" else "فشل جلب سجل المخاطر.")
            except Exception as e:
                await update.message.reply_text(f"Trend error: {e}")

        else:
            await update.message.reply_text("Unknown command." if lang == 'en' else "خيار غير معروف.")

    return MAIN_MENU

# --- Student Attendance Location & OTP Flow ---

async def student_attendance_location_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Legacy location state — geofence disabled; route to OTP entry."""
    return await start_student_attendance_flow(update, context)


async def student_attendance_otp_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    lang = context.user_data.get("lang", "en")

    if text in ["🔙 Main Menu", "🔙 القائمة الرئيسية"]:
        await update.message.reply_text(
            "Back to Main Menu:" if lang == "en" else "الرجوع للقائمة الرئيسية:",
            reply_markup=get_main_menu_keyboard(lang),
        )
        return MAIN_MENU

    return await submit_student_attendance(update, context, text, lang)


async def deep_link_location_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Legacy QR location state — submit immediately with stored OTP."""
    lang = context.user_data.get("lang", "en")
    otp = context.user_data.get("attendance_otp")
    if not otp:
        return await start_student_attendance_flow(update, context)
    return await submit_student_attendance(update, context, otp, lang, via_qr=True)

async def prof_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    data = query.data
    user_id = update.effective_user.id
    
    if data.startswith("download_"):
        mat_id = data.replace("download_", "")
        try:
            from app.db.database import db_instance
            from bson.objectid import ObjectId
            import os
            
            try:
                material = db_instance.course_materials.find_one({"_id": ObjectId(mat_id)})
            except:
                material = db_instance.course_materials.find_one({"file_id": mat_id})
                
            if not material:
                await query.message.reply_text("❌ File record not found in the database.")
                return
                
            file_path = material.get("file_path")
            
            if file_path and os.path.exists(file_path):
                def _read_file():
                    with open(file_path, 'rb') as f:
                        return f.read()
                file_bytes = await asyncio.to_thread(_read_file)
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=io.BytesIO(file_bytes),
                    filename=material.get("file_name")
                )
            elif material.get("file_id"):
                await context.bot.send_document(
                    chat_id=update.effective_chat.id, 
                    document=material["file_id"]
                )
            else:
                await query.message.reply_text("❌ File temporarily unavailable.")
                
        except Exception as e:
            import logging
            logging.error(f"Error sending document: {e}")
            await query.message.reply_text("❌ File temporarily unavailable.")
        return
        
    if data.startswith("attclose_"):
        course_code = data.replace("attclose_", "", 1)
        session_id = (
            context.application.bot_data.get("attendance_live_by_course", {}).get(course_code)
            if context.application
            else None
        )
        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(
                    f"{API_URL}/professor/close-session",
                    json={"telegram_id": user_id, "course_code": course_code},
                )
            if r.status_code != 200:
                await query.answer("Failed to close session", show_alert=True)
                return
            if session_id:
                stop_attendance_live_job(context.application, session_id)
            job_meta = _attendance_job_meta(context.application, session_id) if session_id else {
                "chat_id": query.message.chat_id,
                "message_id": query.message.message_id,
                "course_code": course_code,
            }
            payload = {"course_code": course_code, "lecture_number": job_meta.get("lecture_number")}
            await render_attendance_session_message(
                context.bot,
                job_meta,
                payload,
                closed=True,
            )
            await query.answer("Session closed")
        except Exception as e:
            logging.error(f"Error in attclose callback: {e}", exc_info=True)
            await query.answer("Connection failure", show_alert=True)
        return

    if data.startswith("attdelok_"):
        course_code = data.replace("attdelok_", "", 1)
        session_id = (
            context.application.bot_data.get("attendance_live_by_course", {}).get(course_code)
            if context.application
            else None
        )
        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(
                    f"{API_URL}/professor/delete-session",
                    json={"telegram_id": user_id, "course_code": course_code},
                )
            if r.status_code != 200:
                await query.answer("Delete failed", show_alert=True)
                return
            if session_id:
                stop_attendance_live_job(context.application, session_id)
            await context.bot.delete_message(
                chat_id=query.message.chat_id,
                message_id=query.message.message_id,
            )
            await query.answer("Session deleted")
        except Exception as e:
            logging.error(f"Error in attdelok callback: {e}", exc_info=True)
            await query.answer("Connection failure", show_alert=True)
        return

    if data.startswith("attdelno_"):
        course_code = data.replace("attdelno_", "", 1)
        session_id = (
            context.application.bot_data.get("attendance_live_by_course", {}).get(course_code)
            if context.application
            else None
        )
        job_meta = _attendance_job_meta(context.application, session_id) if session_id else None
        live = await fetch_live_session_payload(user_id, session_id) if session_id else None
        if job_meta and live:
            await render_attendance_session_message(
                context.bot,
                job_meta,
                live,
                pin_seconds=job_meta.get("pin_seconds"),
                session_seconds=job_meta.get("session_seconds"),
            )
        await query.answer()
        return

    if data.startswith("attdel_"):
        course_code = data.replace("attdel_", "", 1)
        session_id = (
            context.application.bot_data.get("attendance_live_by_course", {}).get(course_code)
            if context.application
            else None
        )
        job_meta = _attendance_job_meta(context.application, session_id) if session_id else {
            "chat_id": query.message.chat_id,
            "message_id": query.message.message_id,
            "course_code": course_code,
        }
        payload = {"course_code": course_code, "lecture_number": job_meta.get("lecture_number")}
        await render_attendance_session_message(
            context.bot,
            job_meta,
            payload,
            confirm_delete=True,
        )
        await query.answer()
        return

    elif data.startswith("extdo_"):
        rest = data[len("extdo_"):]
        try:
            course_code, minutes_str = rest.rsplit("_", 1)
            minutes = int(minutes_str)
        except ValueError:
            await query.answer("Invalid duration", show_alert=True)
            return
        await apply_attendance_session_extend(query, context, course_code, minutes, user_id)


# =============================================================================
# NEW FEATURE HANDLERS (Features 1-10) — all additive
# =============================================================================

# ---------- Feature 1: Extend Attendance Session ----------

async def prof_extend_session_choose_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Step 1: Professor presses 'Extend Session' — show course picker."""
    user_id = update.effective_user.id
    try:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        courses = prof.get("courses", []) if prof else []
        if not courses:
            await update.message.reply_text("❌ No courses assigned. Contact admin.")
            return PROF_MENU
        keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
        await update.message.reply_text(
            "🕐 **Extend Session**\n\nChoose the course whose active session you want to extend:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_EXTEND_SESSION
    except Exception as e:
        logging.error(f"prof_extend_session_choose_course error: {e}")
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

async def prof_extend_session_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Step 2: Professor selected course — ask how many minutes to extend."""
    text = update.message.text.strip()
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    context.user_data["extend_course"] = text
    await update.message.reply_text(
        f"⏱ Course **{text}** selected.\n\nHow many **minutes** would you like to extend the session by?\n_(Enter a number, e.g. 10)_",
        reply_markup=ReplyKeyboardMarkup([
            ["Extend 1 Minute", "Extend 2 Minutes"],
            ["Custom Extension"],
            ["🔙 Professor Menu"]
        ], resize_keyboard=True),
        parse_mode="Markdown"
    )
    return PROF_EXTEND_SESSION

async def prof_extend_session_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Legacy menu path: extend via reply keyboard — updates dashboard in-place when possible."""
    text = update.message.text.strip()
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    course_code = context.user_data.get("extend_course")
    if not course_code:
        await update.message.reply_text("❌ No course selected.", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    if text == "Extend 1 Minute":
        minutes = 1
    elif text == "Extend 2 Minutes":
        minutes = 2
    elif text == "Custom Extension":
        await update.message.reply_text("Please enter the number of minutes (e.g., 5):")
        return PROF_EXTEND_SESSION
    else:
        try:
            minutes = int(text)
            if minutes <= 0:
                raise ValueError("Must be positive")
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid positive number of minutes.")
            return PROF_EXTEND_SESSION
    user_id = update.effective_user.id
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{API_URL}/professor/extend-session", json={
                "telegram_id": user_id,
                "course_code": course_code,
                "extend_minutes": minutes
            })
        if r.status_code != 200:
            detail = r.json().get("detail", "Could not extend session.")
            await update.message.reply_text(f"❌ {detail}", reply_markup=get_professor_menu_keyboard())
            context.user_data.pop("extend_course", None)
            return PROF_MENU

        data = r.json()
        session_id = (
            context.application.bot_data.get("attendance_live_by_course", {}).get(course_code)
            if context.application
            else None
        )
        job_meta = _attendance_job_meta(context.application, session_id) if session_id else None
        live = await fetch_live_session_payload(user_id, session_id) if session_id else None
        if job_meta and live:
            job_meta["session_seconds"] = int(data.get("session_seconds_remaining") or 0)
            await render_attendance_session_message(
                context.bot,
                job_meta,
                live,
                pin_seconds=job_meta.get("pin_seconds"),
                session_seconds=job_meta["session_seconds"],
            )
        await update.message.reply_text(
            "Returned to Attendance & Grades menu.",
            reply_markup=get_prof_attendance_keyboard(),
        )
    except Exception as e:
        logging.error(f"prof_extend_session_confirm error: {e}")
        await update.message.reply_text(f"❌ Connection error: {e}", reply_markup=get_professor_menu_keyboard())
    context.user_data.pop("extend_course", None)
    return PROF_MENU


# ---------- Feature 2: Student Roster Upload ----------

async def prof_roster_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show course picker for roster upload."""
    user_id = update.effective_user.id
    # Clear any stale selection so a fresh course pick is always honored (Issue #5)
    context.user_data.pop("roster_course", None)
    try:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        courses = prof.get("courses", []) if prof else []
        keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
        await update.message.reply_text(
            "📋 **Manage Roster**\n\nSelect a course to upload/view the student roster:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_ROSTER_UPLOAD
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

async def prof_roster_course_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Professor selected a course — show options."""
    text = update.message.text.strip()
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    context.user_data["roster_course"] = text
    keyboard = ReplyKeyboardMarkup([
        ["📤 Upload Excel Roster", "👁 View Current Roster"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)
    await update.message.reply_text(
        f"📋 Course **{text}** selected.\n\nWhat would you like to do?",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )
    return PROF_ROSTER_UPLOAD

async def prof_roster_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle roster action selection."""
    text = update.message.text.strip()
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    user_id = update.effective_user.id
    course_code = context.user_data.get("roster_course", "")

    if not course_code:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        prof_courses = prof.get("courses", []) if prof else []
        if text in prof_courses:
            context.user_data["roster_course"] = text
            keyboard = ReplyKeyboardMarkup([
                ["📤 Upload Excel Roster", "👁 View Current Roster"],
                ["🔙 Professor Menu"]
            ], resize_keyboard=True)
            await update.message.reply_text(
                f"📋 Course **{text}** selected.\n\nWhat would you like to do?",
                reply_markup=keyboard,
                parse_mode="Markdown"
            )
            return PROF_ROSTER_UPLOAD

    course_code = context.user_data.get("roster_course", "")

    if text == "📤 Upload Excel Roster":
        await update.message.reply_text(
            f"📤 **Upload Roster for {course_code}**\n\n"
            "Please send an **Excel file (.xlsx)** with:\n"
            "- Column A: Student Name\n"
            "- Column B: Student ID\n\n"
            "_Send the file now, or press back to cancel._",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_ROSTER_UPLOAD

    elif text == "👁 View Current Roster":
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(f"{API_URL}/professor/{user_id}/roster/{course_code}")
            if r.status_code == 200:
                data = r.json()
                students = data.get("students", [])
                if not students:
                    await update.message.reply_text("📋 No students in the roster yet.", reply_markup=get_professor_menu_keyboard())
                    return PROF_MENU
                msg = f"📋 **Roster for {course_code}** ({len(students)} students):\n\n"
                for i, s in enumerate(students, 1):
                    msg += f"{i}. {s.get('name', 'N/A')} — ID: `{s.get('student_id', 'N/A')}`\n"
                await update.message.reply_text(msg, reply_markup=get_professor_menu_keyboard(), parse_mode="Markdown")
            else:
                await update.message.reply_text("📋 No roster uploaded yet for this course.", reply_markup=get_professor_menu_keyboard())
        except Exception as e:
            await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    return PROF_ROSTER_UPLOAD

async def prof_roster_excel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receive and parse the Excel roster file."""
    text = update.message.text if update.message.text else ""
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    doc = update.message.document
    if not doc:
        await update.message.reply_text("❌ Please send a valid Excel (.xlsx) file.")
        return PROF_ROSTER_UPLOAD

    if not (doc.file_name.lower().endswith(".xlsx") or doc.file_name.lower().endswith(".xls")):
        await update.message.reply_text("❌ Only Excel files (.xlsx) are supported for roster upload.")
        return PROF_ROSTER_UPLOAD

    course_code = context.user_data.get("roster_course", "")
    user_id = update.effective_user.id

    processing = await update.message.reply_text("📥 Processing your roster file...")
    try:
        import openpyxl
        file = await doc.get_file()
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_dir = os.path.join(base_dir, "temp_pdf")
        os.makedirs(temp_dir, exist_ok=True)
        local_path = os.path.join(temp_dir, f"roster_{user_id}_{doc.file_name}")
        await file.download_to_drive(local_path)

        wb = openpyxl.load_workbook(local_path)
        ws = wb.active
        students = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row[0] is not None:
                students.append({
                    "name": str(row[0]).strip(),
                    "student_id": str(row[1]).strip() if row[1] is not None else ""
                })

        if os.path.exists(local_path):
            os.remove(local_path)

        if not students:
            await processing.edit_text("❌ No students found in the Excel file. Make sure row 1 is a header and data starts from row 2.")
            return PROF_ROSTER_UPLOAD

        async with httpx.AsyncClient() as client:
            r = await client.post(f"{API_URL}/professor/upload-roster", json={
                "telegram_id": user_id,
                "course_code": course_code,
                "students": students
            })

        if r.status_code == 200:
            await processing.edit_text(
                f"✅ **Roster Uploaded Successfully!**\n\n"
                f"Course: **{course_code}**\n"
                f"Students loaded: **{len(students)}**"
            )
        else:
            detail = r.json().get("detail", "Upload failed.")
            await processing.edit_text(f"❌ {detail}")
    except Exception as e:
        logging.error(f"Roster Excel handler error: {e}", exc_info=True)
        await safe_edit(processing, user_friendly_error(e, lang="en"))

    context.user_data.pop("roster_course", None)
    await update.message.reply_text("Returned to professor menu.", reply_markup=get_professor_menu_keyboard())
    return PROF_MENU


# ---------- Feature 3: Lecture-Based Attendance Grading ----------

async def prof_set_grading_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show course picker for lecture grading config."""
    user_id = update.effective_user.id
    try:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        courses = prof.get("courses", []) if prof else []
        keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
        await update.message.reply_text(
            "⚙️ **Configure Attendance & Grades**\n\n"
            "Select a course to set **total lectures** and **total attendance marks**.\n"
            "Points per lecture are calculated automatically.",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        context.user_data["grading_step"] = "choose_course"
        return PROF_SET_GRADING
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

async def prof_set_grading_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Multi-step: course → total lectures → total marks → configure."""
    text = update.message.text.strip()
    user_id = update.effective_user.id
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    step = context.user_data.get("grading_step", "choose_course")

    if step == "choose_course":
        context.user_data["grading_course"] = text
        context.user_data["grading_step"] = "lectures"
        await update.message.reply_text(
            f"📚 Course **{text}** selected.\n\nHow many **total lectures** does this course have?\n_(Pick a preset or choose ✏️ Custom to type your own)_",
            reply_markup=ReplyKeyboardMarkup([["14", "20", "28"], ["✏️ Custom"], ["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_SET_GRADING

    elif step == "lectures":
        if text in ("✏️ Custom", "Custom"):
            await update.message.reply_text(
                "✏️ Enter the **total number of lectures** (e.g. 32):",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_SET_GRADING
        try:
            total_lectures = int(text)
            if total_lectures <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid positive integer for lectures.")
            return PROF_SET_GRADING
        context.user_data["grading_lectures"] = total_lectures
        context.user_data["grading_step"] = "marks"
        await update.message.reply_text(
            f"✅ **{total_lectures} lectures** set.\n\n"
            f"What is the **total attendance weight** for this course?\n"
            f"_(Points are auto-calculated: total ÷ {total_lectures} lectures per session)_",
            reply_markup=ReplyKeyboardMarkup([["5", "10", "15"], ["✏️ Custom"], ["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_SET_GRADING

    elif step == "marks":
        if text in ("✏️ Custom", "Custom"):
            await update.message.reply_text(
                "✏️ Enter **total attendance marks** for the course (e.g. 10):",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_SET_GRADING
        try:
            total_marks = float(text)
            if total_marks <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid positive number.")
            return PROF_SET_GRADING

        course_code = context.user_data.get("grading_course")
        total_lectures = context.user_data.get("grading_lectures")
        points_per_lecture = round(total_marks / total_lectures, 4)
        api_payload = {
            "telegram_id": user_id,
            "course_code": course_code,
            "total_lectures": total_lectures,
            "total_marks": total_marks,
        }

        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(f"{API_URL}/professor/set-lecture-grading", json=api_payload)
            if r.status_code == 200:
                resp = r.json()
                await update.message.reply_text(
                    f"✅ **Attendance & Grades Configured!**\n\n"
                    f"Course: **{course_code}**\n"
                    f"Total Lectures: **{total_lectures}**\n"
                    f"Total Attendance Marks: **{total_marks}**\n"
                    f"Points per Lecture: **{points_per_lecture}** _(auto)_\n\n"
                    f"📊 Excel grade sheet is ready.\n"
                    f"Use **📊 Download Grade Sheet** to get the file.",
                    reply_markup=get_prof_attendance_keyboard(),
                    parse_mode="Markdown"
                )
            else:
                await update.message.reply_text(f"❌ {r.json().get('detail', 'Failed.')}", reply_markup=get_professor_menu_keyboard())
        except Exception as e:
            await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())

        for k in ["grading_course", "grading_lectures", "grading_step"]:
            context.user_data.pop(k, None)
        return PROF_MENU

    return PROF_SET_GRADING


# ---------- Feature 4: Excel Attendance Gradebook Export ----------

async def prof_gradebook_export_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show course picker for gradebook export."""
    user_id = update.effective_user.id
    text = update.message.text.strip()

    # If the professor came from the menu button, show course list
    try:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        courses = prof.get("courses", []) if prof else []
        keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
        await update.message.reply_text(
            "📊 **Download Grade Sheet**\n\n"
            "Select a course to download the live Excel gradebook "
            "(attendance, quiz, assignments, midterm, final, total):",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        context.user_data["gradebook_step"] = "choose_course"
        return PROF_GRADEBOOK_MENU
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

async def prof_gradebook_course_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receive course selection and export gradebook."""
    text = update.message.text.strip()
    user_id = update.effective_user.id

    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    step = context.user_data.get("gradebook_step", "choose_course")

    if step == "choose_course":
        course_code = text
        context.user_data.pop("gradebook_course", None)
        context.user_data.pop("gradebook_step", None)
        await send_prof_grade_sheet(update, context, course_code, user_id)
        await update.message.reply_text(
            "Returned to Attendance & Grades menu.",
            reply_markup=get_prof_attendance_keyboard(),
        )
        return PROF_MENU

    elif step == "action":
        course_code = context.user_data.get("gradebook_course", "")
        if text in PROF_DOWNLOAD_GRADE_SHEET_BUTTONS or text == "📥 Export Attendance Gradebook":
            await send_prof_grade_sheet(update, context, course_code, user_id)
            await update.message.reply_text(
                "Returned to Attendance & Grades menu.",
                reply_markup=get_prof_attendance_keyboard(),
            )
            return PROF_MENU

        elif text in PROF_CONFIGURE_GRADING_BUTTONS:
            context.user_data["grading_course"] = course_code
            context.user_data["grading_step"] = "lectures"
            await update.message.reply_text(
                f"⚙️ Configure grading for **{course_code}**.\n\nHow many **total lectures** in this course?\n_(Pick a preset or choose ✏️ Custom to type your own)_",
                reply_markup=ReplyKeyboardMarkup([["14", "20", "28"], ["✏️ Custom"], ["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_SET_GRADING

    return PROF_GRADEBOOK_MENU


# ---------- Upload flow: integrated category CRUD helpers ----------

def _category_emoji(category: str) -> str:
    lower = category.lower()
    if any(k in lower for k in ("lecture", "محاض", "slide")):
        return "📂"
    if any(k in lower for k in ("exam", "midterm", "final", "امتح", "نصف", "نهائي")):
        return "📝"
    if any(k in lower for k in ("assignment", "homework", "واجب", "تكليف")):
        return "📋"
    if any(k in lower for k in ("quiz", "كويز", "اختبار")):
        return "🧩"
    return "📁"


def _short_file_label(filename: str, index: int, lang: str = "en") -> str:
    """Short button label — avoid long Arabic filenames on inline buttons."""
    import os
    base = os.path.splitext(filename or "file")[0].strip()
    if 1 <= len(base) <= 32:
        return base
    return f"File {index}" if lang == "en" else f"ملف {index}"


def _upload_course_hub_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    if lang == "ar":
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton("📤 رفع مادة", callback_data="upmat_hub_upload"),
                InlineKeyboardButton("🗑 حذف مادة", callback_data="upmat_hub_matdel"),
            ],
            [
                InlineKeyboardButton("➕ تصنيف جديد", callback_data="upmat_hub_create"),
                InlineKeyboardButton("✏️ إعادة تسمية", callback_data="upmat_hub_renpick"),
            ],
            [InlineKeyboardButton("🗑 حذف تصنيف", callback_data="upmat_hub_delpick")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="upmat_back_courses")],
        ])
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📤 Upload Material", callback_data="upmat_hub_upload"),
            InlineKeyboardButton("🗑 Delete Material", callback_data="upmat_hub_matdel"),
        ],
        [
            InlineKeyboardButton("➕ Create Category", callback_data="upmat_hub_create"),
            InlineKeyboardButton("✏️ Rename Category", callback_data="upmat_hub_renpick"),
        ],
        [InlineKeyboardButton("🗑 Delete Category", callback_data="upmat_hub_delpick")],
        [InlineKeyboardButton("🔙 Back", callback_data="upmat_back_courses")],
    ])


def _format_upload_hub_text(
    course_name: str,
    cats: list,
    lang: str,
    notice: str | None = None,
) -> str:
    """Build hub message with each category listed exactly once."""
    title = _md2(course_name)
    if lang == "en":
        lines = [f"📚 *{title}* — Materials \\& Categories", ""]
        empty = "📁 _No categories yet\\. Add one below\\._"
    else:
        lines = [f"📚 *{title}* — المواد والتصنيفات", ""]
        empty = "📁 _لا توجد تصنيفات بعد\\. أضف تصنيفًا أدناه\\._"

    if cats:
        for c in cats:
            name = _md2(c["category_name"])
            count = c.get("material_count", 0)
            emoji = _category_emoji(c["category_name"])
            if lang == "en":
                lines.append(f"{emoji} *{name}* — {_md2(count)} file\\(s\\)")
            else:
                lines.append(f"{emoji} *{name}* — {_md2(count)} ملف")
    else:
        lines.append(empty)

    if notice:
        lines.extend(["", notice])
    return "\n".join(lines)


def _fetch_category_materials_sync(course_code: str, category_name: str) -> list:
    """List materials in a category from both bot collections (deduped by _id)."""
    from app.db.database import db_instance

    course_filter = {"$or": [{"course_code": course_code}, {"course_name": course_code}]}
    filt = {**course_filter, "category": category_name}
    seen: dict[str, dict] = {}
    for coll in ("materials", "course_materials"):
        for doc in db_instance[coll].find(filt):
            seen[str(doc["_id"])] = doc
    return list(seen.values())


def _delete_material_by_id_sync(mat_id: str) -> dict | None:
    """Delete one material from materials and course_materials collections."""
    from bson import ObjectId
    from app.db.database import db_instance

    oid = ObjectId(mat_id)
    mat = db_instance.materials.find_one({"_id": oid})
    if not mat:
        mat = db_instance.course_materials.find_one({"_id": oid})
    file_id = mat.get("file_id") if mat else None

    db_instance.materials.delete_one({"_id": oid})
    db_instance.course_materials.delete_one({"_id": oid})
    if file_id:
        db_instance.materials.delete_many({"file_id": file_id})
        db_instance.course_materials.delete_many({"file_id": file_id})
    return mat


def _material_display_name(mat: dict) -> str:
    return mat.get("filename") or mat.get("file_name") or "Unknown"


async def _fetch_categories_detail(user_id: int, course_code: str) -> list:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(
            f"{API_URL}/professor/{user_id}/material-categories-detail/{course_code}"
        )
    if r.status_code == 200:
        return r.json()
    return []


def _clear_upload_categories_cache(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Drop cached category indices so the next hub render uses fresh API data."""
    material_data = context.user_data.get("upload_material_data")
    if not material_data:
        return
    material_data.pop("cats_detail", None)
    for key in list(material_data.keys()):
        if key.startswith("cat_"):
            material_data.pop(key, None)


async def _sync_upload_categories(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    course_name: str,
    *,
    force_refresh: bool = False,
) -> list:
    if force_refresh:
        _clear_upload_categories_cache(context)
    cats = await _fetch_categories_detail(user_id, course_name)
    material_data = context.user_data.setdefault("upload_material_data", {})
    material_data["course_name"] = course_name
    material_data["cats_detail"] = cats
    for key in list(material_data.keys()):
        if key.startswith("cat_") and key != "cats_detail":
            material_data.pop(key, None)
    if not cats:
        cats = [{"category_name": "General", "material_count": 0}]
        material_data["cats_detail"] = cats
    for i, c in enumerate(cats):
        material_data[f"cat_{i}"] = c["category_name"]
    return cats


async def _refresh_upload_course_hub(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    course_name: str,
    lang: str,
    notice: str | None = None,
) -> None:
    """Re-fetch categories from API and re-render the hub after a mutation."""
    cats = await _sync_upload_categories(context, user_id, course_name, force_refresh=True)
    text = _format_upload_hub_text(course_name, cats, lang, notice=notice)
    try:
        await query.message.edit_text(
            text,
            reply_markup=_upload_course_hub_keyboard(lang),
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"refresh upload hub markdown error: {e}")
        await query.message.edit_text(
            text,
            reply_markup=_upload_course_hub_keyboard(lang),
        )


async def _show_upload_course_picker(query, context, user_id: int, lang: str):
    """Return professor to the course-selection step."""
    from app.db.database import db_instance

    prof = await asyncio.to_thread(db_instance.professors.find_one, {"telegram_id": user_id})
    if prof and prof.get("courses"):
        courses_list = prof["courses"]
    else:
        courses_list = await asyncio.to_thread(
            lambda: [c["course_code"] for c in db_instance.courses.find()]
        )
    keyboard = [
        [InlineKeyboardButton(text=course, callback_data=f"upmat_crs_{course}")]
        for course in courses_list
    ]
    keyboard.append([InlineKeyboardButton(
        text="إلغاء / Cancel" if lang == "ar" else "❌ Cancel",
        callback_data="upmat_cancel",
    )])
    _clear_upload_material_state(context)
    await query.message.edit_text(
        "📚 اختر المقرر الدراسي لإدارة ملفاته:" if lang == "ar" else "📚 Select a Course to manage materials:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def _show_upload_course_hub(
    query,
    context,
    user_id: int,
    course_name: str,
    lang: str,
    notice: str = None,
    *,
    force_refresh: bool = False,
):
    if force_refresh:
        await _refresh_upload_course_hub(query, context, user_id, course_name, lang, notice=notice)
        return
    cats = await _sync_upload_categories(context, user_id, course_name)
    text = _format_upload_hub_text(course_name, cats, lang, notice=notice)
    await query.message.edit_text(
        text,
        reply_markup=_upload_course_hub_keyboard(lang),
        parse_mode=_MD2,
    )


async def _reply_upload_course_hub(update, context, user_id: int, course_name: str, lang: str, notice: str = None):
    cats = await _sync_upload_categories(context, user_id, course_name)
    text = _format_upload_hub_text(course_name, cats, lang, notice=notice)
    await update.message.reply_text(
        text,
        reply_markup=_upload_course_hub_keyboard(lang),
        parse_mode=_MD2,
    )


async def _show_category_picker(query, context, user_id: int, course_name: str, lang: str, action: str = "upload"):
    cats = await _sync_upload_categories(context, user_id, course_name)
    rows = [
        [InlineKeyboardButton(
            f"📁 {c['category_name']} ({c.get('material_count', 0)})",
            callback_data=f"upmat_cat_{i}",
        )]
        for i, c in enumerate(cats)
    ]
    rows.append([InlineKeyboardButton("🔙 Back", callback_data="upmat_hub_back")])
    label = "Select a category to upload into:" if action == "upload" else "Select a category:"
    await query.message.edit_text(
        f"📁 **{course_name}** — {label}",
        reply_markup=InlineKeyboardMarkup(rows),
        parse_mode="Markdown",
    )


# ---------- Feature 6 & 7: Professor Quiz Creation & Gradebook ----------

# ---------- AI Quiz helpers ----------

def _parse_ai_quiz_request(text: str) -> tuple[str, int]:
    """Parse topic and question count from free-text (e.g. '10 q about ai' → 10, 'about ai')."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "", 5

    start_match = re.search(
        r"^(\d+)\s*(?:q(?:uestions?)?|mcqs?)?\s*(?:about\s+)?(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if start_match:
        topic = start_match.group(2).strip()
        if topic:
            return topic, int(start_match.group(1))

    end_match = re.search(
        r"^(.+?)\s+(\d+)\s*(?:q(?:uestions?)?|mcqs?)?\s*$",
        cleaned,
        re.IGNORECASE,
    )
    if end_match:
        topic = re.sub(r"^(generate|create|make)\s+", "", end_match.group(1), flags=re.IGNORECASE).strip()
        if topic:
            return topic, int(end_match.group(2))

    anywhere = re.search(r"\b(\d+)\b", cleaned)
    if anywhere:
        num = int(anywhere.group(1))
        before = cleaned[:anywhere.start()].strip()
        after = cleaned[anywhere.end():].strip()
        topic = f"{before} {after}".strip()
        topic = re.sub(r"^(?:q(?:uestions?)?|mcqs?|about)\s+", "", topic, flags=re.IGNORECASE).strip()
        topic = re.sub(r"\s+(?:q(?:uestions?)?|mcqs?|about)\s+", " ", topic, flags=re.IGNORECASE).strip()
        if topic:
            return topic, num

    return cleaned, 5


def _get_quiz_source_text(context: ContextTypes.DEFAULT_TYPE) -> str | None:
    """Return uploaded document text from session (pdf_text primary key)."""
    return context.user_data.get("pdf_text") or context.user_data.get("extracted_pdf_text")


def _clear_cart_upload_memory(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Free shopping-cart / upload session keys after quiz generation."""
    for key in (
        "pdf_text",
        "extracted_pdf_text",
        "extracted_topics",
        "topic_counts",
        "quiz_cart_message_id",
    ):
        context.user_data.pop(key, None)


async def _extract_quiz_document_text(file_bytes: bytes, filename: str) -> str:
    from app.services.document_text_extractor import extract_text_from_file

    return await asyncio.to_thread(extract_text_from_file, file_bytes, filename)


def _quiz_ai_preview_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏳ Set Duration & Publish", callback_data="quizai_set_duration")],
        [InlineKeyboardButton("❌ Cancel", callback_data="quizai_cancel")],
    ])


def _quiz_duration_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("5 Mins", callback_data="quizai_dur_5"),
            InlineKeyboardButton("10 Mins", callback_data="quizai_dur_10"),
            InlineKeyboardButton("15 Mins", callback_data="quizai_dur_15"),
        ],
        [InlineKeyboardButton("Custom Time (Minutes)", callback_data="quizai_dur_custom")],
    ])


def _quiz_delivery_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Native Telegram Polls", callback_data="delivery_poll")],
        [InlineKeyboardButton("🛡️ Secure Web App", callback_data="delivery_webapp")],
    ])


def _quiz_user_data_keys() -> list[str]:
    return [
        "quiz_step", "quiz_course", "quiz_title", "quiz_questions",
        "quiz_q_text", "quiz_q_options", "quiz_ai_topic", "quiz_ai_num",
        "quiz_ai_context", "quiz_ai_topic_focus", "pdf_text", "extracted_pdf_text",
        "extracted_topics", "topic_counts", "quiz_cart_message_id",
        "quiz_preview_message_id", "quiz_preview_chat_id",
        "quiz_duration_minutes",
    ]


def _quiz_cart_keyboard(topics: list[str], topic_counts: dict) -> InlineKeyboardMarkup:
    """Shopping-cart inline keyboard for per-topic question counts."""
    rows = []
    for i, topic in enumerate(topics):
        display = topic.strip() if topic else f"Topic {i + 1}"
        if len(display) > 55:
            display = display[:52] + "..."
        count = int(topic_counts.get(i, 0) or 0)
        rows.append([InlineKeyboardButton(f"📘 {display}", callback_data="ignore")])
        rows.append([
            InlineKeyboardButton("➖", callback_data=f"sub_{i}"),
            InlineKeyboardButton(f" {count} Qs ", callback_data="ignore"),
            InlineKeyboardButton("➕", callback_data=f"add_{i}"),
        ])
    rows.append([InlineKeyboardButton("🚀 Generate Custom Quiz", callback_data="generate_cart_quiz")])
    return InlineKeyboardMarkup(rows)


_CART_MAX_TOTAL_QUESTIONS = 10


async def _present_quiz_preview_after_generation(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    bot,
    questions: list,
    *,
    total_questions: int,
    context_text: str | None = None,
    topic_summary: str = "AI Generated Quiz",
) -> None:
    """Send quiz preview + duration/publish inline keyboard after AI generation."""
    from app.services.ai_quiz_generator import build_ai_quiz_title
    context.user_data["quiz_title"] = build_ai_quiz_title(topic_summary)
    context.user_data["quiz_questions"] = questions
    context.user_data["quiz_ai_topic"] = topic_summary
    context.user_data["quiz_ai_num"] = total_questions
    context.user_data["quiz_ai_context"] = context_text
    context.user_data["quiz_ai_topic_focus"] = topic_summary
    _clear_cart_upload_memory(context)
    context.user_data["quiz_step"] = "more_or_publish"

    preview_body = _build_quiz_preview_text(questions)
    if len(preview_body) <= 4000:
        await bot.send_message(chat_id=chat_id, text=preview_body, parse_mode="Markdown")
    else:
        for i in range(0, len(preview_body), 4000):
            await bot.send_message(
                chat_id=chat_id,
                text=preview_body[i:i + 4000],
                parse_mode="Markdown",
            )
    preview_msg = await bot.send_message(
        chat_id=chat_id,
        text="Review the questions above, then choose an action:",
        reply_markup=_quiz_ai_preview_inline_keyboard(),
    )
    context.user_data["quiz_preview_message_id"] = preview_msg.message_id
    context.user_data["quiz_preview_chat_id"] = preview_msg.chat_id


async def _start_quiz_topic_cart(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    context_text: str,
    processing_msg,
) -> int:
    """Extract topics via Groq and show the shopping-cart UI."""
    from app.services.ai_quiz_generator import extract_topics_from_text

    try:
        await processing_msg.edit_text("📄 Reading your document…")
    except BadRequest:
        pass

    topics = await asyncio.to_thread(extract_topics_from_text, context_text)
    if not topics:
        await processing_msg.edit_text(
            "❌ Could not extract topics from this document. "
            "Try uploading again with a caption (e.g. '5 questions about chapter 1').",
        )
        return PROF_QUIZ_CREATE

    context.user_data["pdf_text"] = context_text
    context.user_data["extracted_topics"] = topics
    context.user_data["topic_counts"] = {i: 0 for i in range(len(topics))}

    try:
        await processing_msg.delete()
    except BadRequest:
        pass

    cart_msg = await safe_reply(
        update,
        "🛒 *Topics found!* Build your quiz:\n"
        "_Choose how many questions you want from each topic._",
        reply_markup=_quiz_cart_keyboard(topics, context.user_data["topic_counts"]),
        parse_mode="Markdown",
    )
    context.user_data["quiz_cart_message_id"] = cart_msg.message_id
    return WAITING_FOR_QUIZ_CART


async def prof_quiz_cart_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shopping-cart add/sub/generate callbacks for topic-based quiz building."""
    query = update.callback_query
    data = query.data or ""

    if data == "ignore":
        await query.answer()
        return WAITING_FOR_QUIZ_CART

    topics = context.user_data.get("extracted_topics") or []
    topic_counts: dict = context.user_data.setdefault(
        "topic_counts",
        {i: 0 for i in range(len(topics))},
    )

    if re.fullmatch(r"add_\d+", data):
        await query.answer()
        try:
            idx = int(data.replace("add_", ""))
        except ValueError:
            return WAITING_FOR_QUIZ_CART
        if idx < 0 or idx >= len(topics):
            return WAITING_FOR_QUIZ_CART
        if sum(int(topic_counts.get(i, 0) or 0) for i in topic_counts) >= _CART_MAX_TOTAL_QUESTIONS:
            await query.answer(
                f"Maximum {_CART_MAX_TOTAL_QUESTIONS} questions total.",
                show_alert=True,
            )
            return WAITING_FOR_QUIZ_CART
        topic_counts[idx] = int(topic_counts.get(idx, 0) or 0) + 1
        context.user_data["topic_counts"] = topic_counts
        try:
            await query.message.edit_reply_markup(
                reply_markup=_quiz_cart_keyboard(topics, topic_counts),
            )
        except BadRequest as e:
            logging.warning(f"Cart keyboard refresh failed: {e}")
        return WAITING_FOR_QUIZ_CART

    if re.fullmatch(r"sub_\d+", data):
        await query.answer()
        try:
            idx = int(data.replace("sub_", ""))
        except ValueError:
            return WAITING_FOR_QUIZ_CART
        if idx < 0 or idx >= len(topics):
            return WAITING_FOR_QUIZ_CART
        topic_counts[idx] = max(0, int(topic_counts.get(idx, 0) or 0) - 1)
        context.user_data["topic_counts"] = topic_counts
        try:
            await query.message.edit_reply_markup(
                reply_markup=_quiz_cart_keyboard(topics, topic_counts),
            )
        except BadRequest as e:
            logging.warning(f"Cart keyboard refresh failed: {e}")
        return WAITING_FOR_QUIZ_CART

    if data == "generate_cart_quiz":
        total_selected = sum(int(topic_counts.get(i, 0) or 0) for i in topic_counts)
        if total_selected < 1:
            await query.answer("Please select at least 1 question.", show_alert=True)
            return WAITING_FOR_QUIZ_CART

        context_text = _get_quiz_source_text(context)
        if not context_text or not topics:
            await query.answer("Session expired. Please upload the document again.", show_alert=True)
            return PROF_QUIZ_CREATE

        await query.answer()
        try:
            await query.message.edit_text("🤖 Generating your quiz from selected topics...")
        except BadRequest:
            pass

        from app.services.ai_quiz_generator import generate_ai_quiz_from_cart

        questions = await asyncio.to_thread(
            generate_ai_quiz_from_cart,
            context_text,
            topic_counts,
            topics,
        )
        if not questions:
            try:
                await query.message.edit_text(
                    "🛒 **Topics extracted! Build your quiz:**\n"
                    "*Use the controls to select the number of questions per topic.*\n\n"
                    "❌ Generation failed. Adjust your cart and try again.",
                    reply_markup=_quiz_cart_keyboard(topics, topic_counts),
                    parse_mode="Markdown",
                )
            except BadRequest:
                pass
            return WAITING_FOR_QUIZ_CART

        topic_summary = ", ".join(
            f"{topic_counts[i]}× {topics[i]}"
            for i in sorted(topic_counts.keys())
            if int(topic_counts.get(i, 0) or 0) > 0 and i < len(topics)
        )
        await _present_quiz_preview_after_generation(
            context,
            query.message.chat_id,
            context.bot,
            questions,
            total_questions=total_selected,
            context_text=context_text,
            topic_summary=topic_summary[:200],
        )
        return PROF_QUIZ_QUESTION

    await query.answer()
    return WAITING_FOR_QUIZ_CART


async def _process_ai_quiz_generation(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    topic: str,
    num_questions: int,
    context_text: str | None = None,
    topic_focus: str | None = None,
) -> int:
    """Generate AI quiz questions and show preview with duration/publish inline keyboard."""
    if context_text:
        status = (
            f"🤖 Generating {_md2(num_questions)} questions from uploaded material"
            f" about *{_md2(topic_focus or topic)}*\\.\\.\\."
            if topic_focus or topic else
            f"🤖 Generating {_md2(num_questions)} questions from uploaded material\\.\\.\\."
        )
    else:
        status = f"🤖 Generating {_md2(num_questions)} questions about *{_md2(topic)}*\\.\\.\\."
    processing = await update.message.reply_text(status, parse_mode=_MD2)
    from app.services.ai_quiz_generator import generate_ai_quiz

    questions = await asyncio.to_thread(
        generate_ai_quiz, topic, num_questions, context_text, topic_focus,
    )
    if not questions:
        await processing.edit_text("❌ Failed to generate AI quiz. Please try again.")
        return PROF_QUIZ_CREATE if context.user_data.get("extracted_topics") else (
            WAITING_FOR_QUIZ_CART if _get_quiz_source_text(context) else PROF_QUIZ_CREATE
        )

    from app.services.ai_quiz_generator import build_ai_quiz_title
    context.user_data["quiz_title"] = build_ai_quiz_title(topic_focus or topic)
    context.user_data["quiz_questions"] = questions
    context.user_data["quiz_ai_topic"] = topic
    context.user_data["quiz_ai_num"] = num_questions
    context.user_data["quiz_ai_context"] = context_text
    context.user_data["quiz_ai_topic_focus"] = topic_focus
    context.user_data.pop("pdf_text", None)
    context.user_data.pop("extracted_pdf_text", None)
    context.user_data["quiz_step"] = "more_or_publish"
    await processing.delete()

    await send_long_message(update, _build_quiz_preview_text(questions), parse_mode="Markdown")
    preview_msg = await update.message.reply_text(
        "Review the questions above, then choose an action:",
        reply_markup=_quiz_ai_preview_inline_keyboard(),
    )
    context.user_data["quiz_preview_message_id"] = preview_msg.message_id
    context.user_data["quiz_preview_chat_id"] = preview_msg.chat_id
    return PROF_QUIZ_QUESTION


async def broadcast_quiz_to_students(
    context: ContextTypes.DEFAULT_TYPE,
    quiz_id: str,
    questions: list,
    enrolled_students: list,
    *,
    delivery_method: str,
    duration_minutes: int | None = None,
) -> int:
    """Deliver a published quiz to enrolled students via polls or secure Web App."""
    sent_count = 0
    webapp_base = settings.QUIZ_WEBAPP_BASE_URL.rstrip("/")
    method = (delivery_method or "webapp").strip().lower()

    async with httpx.AsyncClient() as cl:
        if method == "webapp":
            for i in range(len(questions)):
                await cl.post(
                    f"{API_URL}/professor/quiz-add-poll-id",
                    params={"quiz_id": quiz_id, "poll_id": f"webapp_q{i}"},
                )

        open_period = min(max(int((duration_minutes or 10) * 60), 5), 600)

        for student in enrolled_students:
            student_chat_id = student["telegram_id"]
            internal_id = student.get("student_id")
            try:
                if method == "poll":
                    for q in questions:
                        correct_id = q.get("correct_option_index", q.get("correct_index", 0))
                        poll_msg = await context.bot.send_poll(
                            chat_id=student_chat_id,
                            question=q["question"][:300],
                            options=[opt[:100] for opt in (q.get("options") or [])[:10]],
                            type="quiz",
                            correct_option_id=correct_id,
                            is_anonymous=False,
                            open_period=open_period,
                        )
                        await cl.post(
                            f"{API_URL}/professor/quiz-add-poll-id",
                            params={"quiz_id": quiz_id, "poll_id": poll_msg.poll.id},
                        )
                    sent_count += 1
                else:
                    if internal_id is None:
                        logging.warning(
                            "Skipping Web App quiz for telegram_id=%s: missing student_id",
                            student_chat_id,
                        )
                        continue
                    student_id = int(internal_id)
                    quiz_id_clean = str(quiz_id).strip()
                    webapp_url = (
                        f"{webapp_base}/quiz.html?"
                        f"{urlencode({'quiz_id': quiz_id_clean, 'user_id': student_id})}"
                    )
                    keyboard = [[InlineKeyboardButton(
                        text="🚀 Start Secure Quiz",
                        web_app=WebAppInfo(url=webapp_url),
                    )]]
                    reply_markup = InlineKeyboardMarkup(keyboard)
                    await context.bot.send_message(
                        chat_id=student_chat_id,
                        text=(
                            "⚠️ **Strict Warning:** Switching apps, minimizing Telegram, "
                            "or leaving the screen will submit your quiz immediately "
                            "with a score of 0. Work fast!"
                        ),
                        reply_markup=reply_markup,
                        parse_mode="Markdown",
                    )
                    sent_count += 1
            except Exception as send_err:
                logging.warning(
                    "Could not deliver quiz (%s) to %s: %s",
                    method,
                    student_chat_id,
                    send_err,
                )

    return sent_count


async def _publish_prof_quiz(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    *,
    duration_minutes: int | None = None,
    delivery_method: str = "webapp",
) -> dict:
    """Create quiz in DB and broadcast to enrolled students."""
    course_code = context.user_data.get("quiz_course", "")
    title = context.user_data.get("quiz_title", "Quiz")
    questions = context.user_data.get("quiz_questions", [])

    from app.services.ai_quiz_generator import sanitize_quiz_questions
    ai_topic = context.user_data.get("quiz_ai_topic", "")
    questions = sanitize_quiz_questions(questions, topic=ai_topic)
    if not questions:
        raise ValueError("No valid questions to publish.")

    method = (delivery_method or "webapp").strip().lower()
    if method not in ("poll", "webapp"):
        method = "webapp"

    payload = {
        "telegram_id": user_id,
        "course_code": course_code,
        "title": title,
        "questions": questions,
        "delivery_method": method,
    }
    if duration_minutes is not None:
        payload["duration_minutes"] = duration_minutes

    async with httpx.AsyncClient() as client:
        r = await client.post(f"{API_URL}/professor/create-quiz", json=payload)
    if r.status_code != 200:
        detail = r.json().get("detail", "Failed to create quiz.")
        raise RuntimeError(detail)
    quiz_id = r.json().get("quiz_id")

    from app.db.database import db_instance
    course = db_instance.courses.find_one({"course_code": course_code})
    enrolled_students = []
    if course:
        enrollments = list(db_instance.enrollments.find({"course_id": course["course_id"]}))
        student_ids = [e["student_id"] for e in enrollments]
        enrolled_students = list(db_instance.students.find({
            "student_id": {"$in": student_ids},
            "telegram_id": {"$ne": None},
        }))

    sent_count = await broadcast_quiz_to_students(
        context,
        quiz_id,
        questions,
        enrolled_students,
        delivery_method=method,
        duration_minutes=duration_minutes,
    )

    return {
        "title": title,
        "course_code": course_code,
        "question_count": len(questions),
        "sent_count": sent_count,
        "duration_minutes": duration_minutes,
        "delivery_method": method,
    }


async def _prompt_delivery_method_selection(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    duration_minutes: int,
    *,
    query=None,
    status_message=None,
) -> int:
    """Store duration and ask professor to choose poll vs secure Web App delivery."""
    context.user_data["quiz_duration_minutes"] = duration_minutes
    prompt_text = (
        "⚙️ **Select Delivery Method:**\n"
        "Do you want to send this quiz as native Telegram Polls, "
        "or as a Secure Web App (Anti-Cheat)?"
    )
    keyboard = _quiz_delivery_inline_keyboard()

    if query:
        try:
            await query.message.edit_text(
                prompt_text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
        except BadRequest:
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text=prompt_text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
    elif status_message:
        try:
            await status_message.edit_text(
                prompt_text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
        except BadRequest:
            await context.bot.send_message(
                chat_id=status_message.chat_id,
                text=prompt_text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
    else:
        await context.bot.send_message(
            chat_id=user_id,
            text=prompt_text,
            reply_markup=keyboard,
            parse_mode="Markdown",
        )

    return WAITING_FOR_DELIVERY_METHOD


async def _finalize_ai_quiz_publish(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    duration_minutes: int,
    *,
    delivery_method: str = "webapp",
    query=None,
    status_message=None,
) -> int:
    """Publish quiz after delivery method selection; edit status or callback message on success."""
    try:
        result = await _publish_prof_quiz(
            context,
            user_id,
            duration_minutes=duration_minutes,
            delivery_method=delivery_method,
        )
        duration_line = f"\nDuration: *{_md2(result['duration_minutes'])} mins*"
        method_label = "Native Polls" if result["delivery_method"] == "poll" else "Secure Web App"
        method_line = f"\nDelivery: *{_md2(method_label)}*"
        success_text = (
            f"✅ *Quiz Published\\!*\n\n"
            f"Title: *{_md2(result['title'])}*\n"
            f"Course: *{_md2(result['course_code'])}*\n"
            f"Questions: *{_md2(result['question_count'])}*\n"
            f"Students reached: *{_md2(result['sent_count'])}*"
            f"{duration_line}"
            f"{method_line}\n\n"
            f"Results will appear in the 📊 Quiz Gradebook\\."
        )
        chat_id = None
        if query:
            chat_id = query.message.chat_id
            try:
                await query.message.edit_text(success_text, parse_mode=_MD2)
            except BadRequest:
                await context.bot.send_message(chat_id=chat_id, text=success_text, parse_mode=_MD2)
        elif status_message:
            chat_id = status_message.chat_id
            try:
                await status_message.edit_text(success_text, parse_mode=_MD2)
            except BadRequest:
                await context.bot.send_message(chat_id=chat_id, text=success_text, parse_mode=_MD2)
        if chat_id:
            await context.bot.send_message(
                chat_id=chat_id,
                text="Professor Portal:",
                reply_markup=get_professor_menu_keyboard(),
            )
    except Exception as e:
        logging.error(f"AI quiz publish error: {e}", exc_info=True)
        err_msg = user_friendly_error(e, lang="en", context="quiz")
        if query:
            try:
                await safe_edit(query.message, err_msg)
            except BadRequest:
                await context.bot.send_message(chat_id=query.message.chat_id, text=err_msg)
            return PROF_QUIZ_QUESTION
        if status_message:
            await safe_edit(status_message, err_msg)
            return WAITING_FOR_CUSTOM_DURATION
        return PROF_QUIZ_QUESTION

    for k in _quiz_user_data_keys():
        context.user_data.pop(k, None)
    return PROF_MENU


async def prof_quiz_delivery_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle delivery method selection after duration is set."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = update.effective_user.id

    if data not in ("delivery_poll", "delivery_webapp"):
        return WAITING_FOR_DELIVERY_METHOD

    delivery_method = "poll" if data == "delivery_poll" else "webapp"
    duration_minutes = context.user_data.get("quiz_duration_minutes")
    if duration_minutes is None:
        await query.answer("Duration not set. Please select duration again.", show_alert=True)
        return PROF_QUIZ_QUESTION

    try:
        await query.message.edit_text("🧩 Publishing quiz to students...")
    except BadRequest:
        pass

    return await _finalize_ai_quiz_publish(
        context,
        user_id,
        int(duration_minutes),
        delivery_method=delivery_method,
        query=query,
    )


async def prof_quiz_cart_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ignore stray text while professor uses the shopping-cart buttons."""
    text = (update.message.text or "").strip()
    if text == "🔙 Professor Menu":
        for k in _quiz_user_data_keys():
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    await update.message.reply_text(
        "🛒 Use the inline buttons on the cart message to add questions, then tap **Generate Quiz**.",
        parse_mode="Markdown",
    )
    return WAITING_FOR_QUIZ_CART


async def prof_quiz_file_command_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle post-upload command specifying question count and topic focus."""
    text = (update.message.text or "").strip()

    if text == "🔙 Professor Menu":
        for k in _quiz_user_data_keys():
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    extracted_text = _get_quiz_source_text(context)
    if not extracted_text:
        await update.message.reply_text(
            "❌ No processed file found. Please upload your document again.",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
        )
        context.user_data["quiz_step"] = "ai_topic"
        return PROF_QUIZ_CREATE

    topic, num_questions = _parse_ai_quiz_request(text)
    if not topic:
        await update.message.reply_text(
            "❌ Please include a topic (e.g. '10 questions about data security').",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
        )
        return WAITING_FOR_FILE_COMMAND

    return await _process_ai_quiz_generation(
        update,
        context,
        topic,
        num_questions,
        context_text=extracted_text,
        topic_focus=topic,
    )


async def prof_quiz_custom_duration_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Parse custom quiz duration in minutes and publish."""
    user_id = update.effective_user.id
    text = (update.message.text or "").strip()

    if text == "🔙 Professor Menu":
        for k in _quiz_user_data_keys():
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    match = re.search(r"\d+", text)
    if not match:
        await update.message.reply_text("❌ Please enter a valid number of minutes (e.g. 20).")
        return WAITING_FOR_CUSTOM_DURATION

    duration_minutes = int(match.group())
    if duration_minutes < 1 or duration_minutes > 180:
        await update.message.reply_text("❌ Please enter a duration between 1 and 180 minutes.")
        return WAITING_FOR_CUSTOM_DURATION

    processing = await update.message.reply_text("⏳ Duration saved. Choose delivery method...")
    return await _prompt_delivery_method_selection(
        context, user_id, duration_minutes, status_message=processing,
    )


async def prof_quiz_ai_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle AI quiz preview: duration selection and publish."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = update.effective_user.id

    if data == "quizai_cancel":
        for k in _quiz_user_data_keys():
            context.user_data.pop(k, None)
        try:
            await query.message.edit_text("❌ Quiz creation cancelled.")
        except BadRequest:
            pass
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text="Professor Portal:",
            reply_markup=get_professor_menu_keyboard(),
        )
        return PROF_MENU

    if data == "quizai_set_duration":
        try:
            await query.message.edit_text(
                "⏳ Select the quiz duration for students:",
                reply_markup=_quiz_duration_inline_keyboard(),
            )
        except BadRequest:
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text="⏳ Select the quiz duration for students:",
                reply_markup=_quiz_duration_inline_keyboard(),
            )
        return PROF_QUIZ_QUESTION

    if data == "quizai_dur_custom":
        try:
            await query.message.edit_text(
                "⌨️ Please type the custom duration in minutes (e.g., 20):",
            )
        except BadRequest:
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text="⌨️ Please type the custom duration in minutes (e.g., 20):",
            )
        return WAITING_FOR_CUSTOM_DURATION

    if data.startswith("quizai_dur_"):
        try:
            duration_minutes = int(data.replace("quizai_dur_", ""))
        except ValueError:
            await query.answer("Invalid duration.", show_alert=True)
            return PROF_QUIZ_QUESTION

        try:
            await query.message.edit_text("⏳ Duration saved. Choose delivery method...")
        except BadRequest:
            pass

        return await _prompt_delivery_method_selection(
            context, user_id, duration_minutes, query=query,
        )

    return PROF_QUIZ_QUESTION


async def prof_quiz_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show course picker for quiz creation."""
    user_id = update.effective_user.id
    try:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        courses = prof.get("courses", []) if prof else []
        keyboard = [[c] for c in courses] + [["📊 View Quiz Gradebook", "📈 Quiz Analytics"], ["🔙 Professor Menu"]]
        await update.message.reply_text(
            "🧩 **Quiz Manager**\n\nSelect a course to create a new quiz or view gradebook/analytics:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        context.user_data["quiz_step"] = "choose_course"
        context.user_data["quiz_questions"] = []
        return PROF_QUIZ_CREATE
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

def _build_quiz_preview_text(questions):
    """Render generated quiz questions for professor review (Issue #9)."""
    preview = f"🤖 *AI Quiz Preview* — {len(questions)} question(s)\n\n"
    for i, q in enumerate(questions, 1):
        preview += f"*Q{i}.* {q.get('question', '')}\n"
        correct = q.get("correct_index", q.get("correct_option_index", 0))
        for j, opt in enumerate(q.get("options", [])):
            marker = "✅" if j == correct else "▫️"
            preview += f"   {marker} {opt}\n"
        preview += "\n"
    preview += "_Review the questions above, then choose an action:_"
    return preview


def _quiz_preview_keyboard():
    return ReplyKeyboardMarkup([
        ["🚀 Publish Quiz", "🔄 Regenerate Quiz"],
        ["➕ Add Another Question"],
        ["🔙 Professor Menu"]
    ], resize_keyboard=True)


async def prof_quiz_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Multi-step quiz creation wizard."""
    user_id = update.effective_user.id
    step = context.user_data.get("quiz_step", "choose_course")

    if step == "ai_topic":
        if update.message.document:
            doc = update.message.document
            filename = doc.file_name or "upload.pdf"
            caption = (update.message.caption or "").strip()
            processing = await update.message.reply_text("📄 Reading uploaded document...")
            try:
                tg_file = await context.bot.get_file(doc.file_id)
                buffer = io.BytesIO()
                await tg_file.download_to_memory(buffer)
                context_text = await _extract_quiz_document_text(buffer.getvalue(), filename)
            except Exception as exc:
                logging.error(f"Quiz document extraction error: {exc}")
                await processing.edit_text(f"❌ {_md2(str(exc))}", parse_mode=_MD2)
                return PROF_QUIZ_CREATE
            if not context_text:
                await processing.edit_text("❌ Could not extract text from the document.")
                return PROF_QUIZ_CREATE

            if not caption:
                return await _start_quiz_topic_cart(update, context, context_text, processing)

            topic, num_questions = _parse_ai_quiz_request(caption)
            if not topic:
                topic = os.path.splitext(filename)[0] or "Uploaded Material"
            await processing.delete()
            return await _process_ai_quiz_generation(
                update,
                context,
                topic,
                num_questions,
                context_text=context_text,
                topic_focus=topic,
            )

        if not update.message.text:
            await update.message.reply_text(
                "Send the topic and number of questions, or upload a file (PDF, DOCX, PPTX, TXT).",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            )
            return PROF_QUIZ_CREATE

        text = update.message.text.strip()
        if text == "🔙 Professor Menu":
            for k in _quiz_user_data_keys():
                context.user_data.pop(k, None)
            await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
            return PROF_MENU

        topic, num_questions = _parse_ai_quiz_request(text)
        if not topic:
            await update.message.reply_text(
                "❌ Please enter a valid topic (e.g. '10 AI' or '10 q about ai').",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            )
            return PROF_QUIZ_CREATE
        return await _process_ai_quiz_generation(update, context, topic, num_questions)

    if not update.message.text:
        return PROF_QUIZ_CREATE

    text = update.message.text.strip()

    if text == "🔙 Professor Menu":
        for k in _quiz_user_data_keys():
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    step = context.user_data.get("quiz_step", "choose_course")

    if step == "choose_course":
        if text == "📊 View Quiz Gradebook":
            context.user_data["quiz_step"] = "gradebook_course"
            from app.db.database import db_instance
            prof = db_instance.professors.find_one({"telegram_id": user_id})
            courses = prof.get("courses", []) if prof else []
            keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
            await update.message.reply_text(
                "📊 Select course to view quiz gradebook:",
                reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
            )
            return PROF_QUIZ_CREATE
            
        elif text == "📈 Quiz Analytics":
            context.user_data["quiz_step"] = "analytics_course"
            from app.db.database import db_instance
            prof = db_instance.professors.find_one({"telegram_id": user_id})
            courses = prof.get("courses", []) if prof else []
            keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
            await update.message.reply_text(
                "📈 Select course to view quiz analytics:",
                reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
            )
            return PROF_QUIZ_CREATE

        context.user_data["quiz_course"] = text
        context.user_data["quiz_step"] = "method"
        await update.message.reply_text(
            f"🧩 Creating quiz for **{text}**.\n\nChoose creation method:",
            reply_markup=ReplyKeyboardMarkup([["📝 Manual Quiz", "🤖 AI Quiz"], ["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_QUIZ_CREATE

    elif step == "method":
        if text == "📝 Manual Quiz":
            context.user_data["quiz_step"] = "title"
            await update.message.reply_text(
                f"**Step 1:** Enter the quiz **title**:",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_QUIZ_CREATE
        elif text == "🤖 AI Quiz":
            context.user_data["quiz_step"] = "ai_topic"
            await update.message.reply_text(
                "🤖 **AI Quiz Generator**\n\n"
                "Send the topic and number of questions (e.g. '10 AI') "
                "OR upload a document (PDF, DOCX, PPTX, TXT) to generate questions from.",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown",
            )
            return PROF_QUIZ_CREATE
        else:
            await update.message.reply_text("Please choose a valid option.", reply_markup=ReplyKeyboardMarkup([["📝 Manual Quiz", "🤖 AI Quiz"], ["🔙 Professor Menu"]], resize_keyboard=True))
            return PROF_QUIZ_CREATE

    elif step == "gradebook_course":
        course_code = text
        processing = await update.message.reply_text("📊 Generating Quiz Gradebook...")
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                r = await client.get(f"{API_URL}/professor/{user_id}/quiz-gradebook/{course_code}")
            if r.status_code == 200:
                file_bytes = io.BytesIO(r.content)
                file_bytes.name = f"{course_code}_quiz_gradebook.xlsx"
                await processing.delete()
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=file_bytes,
                    filename=f"{course_code}_quiz_gradebook.xlsx",
                    caption=f"📊 **Quiz Gradebook — {course_code}**"
                )
            else:
                detail = r.json().get("detail", "No quiz data found.")
                await processing.edit_text(f"❌ {detail}")
        except Exception as e:
            await safe_edit(processing, user_friendly_error(e, lang=context.user_data.get("lang", "en")))
        await update.message.reply_text("Back to portal.", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    elif step == "analytics_course":
        course_code = text
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        quizzes = list(db_instance.prof_quizzes.find({"course_code": course_code, "professor_id": prof["professor_id"]}))
        
        if not quizzes:
            await update.message.reply_text("❌ No quizzes found for this course.", reply_markup=get_professor_menu_keyboard())
            return PROF_MENU
            
        context.user_data["quiz_step"] = "analytics_quiz"
        context.user_data["analytics_course"] = course_code
        
        # Create buttons for each quiz
        keyboard = []
        quiz_map = {}
        for q in quizzes:
            title = q.get("title", "Quiz")
            qid = str(q["_id"])
            label = title
            if label in quiz_map:
                label = f"{title} [{qid[-6:]}]"
            keyboard.append([label])
            quiz_map[label] = qid

        context.user_data["quiz_map"] = quiz_map
        keyboard.append(["🔙 Professor Menu"])
        
        await update.message.reply_text(
            f"📈 Select a quiz from **{course_code}**:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_QUIZ_CREATE
        
    elif step == "analytics_quiz":
        title = text
        quiz_map = context.user_data.get("quiz_map", {})
        if title not in quiz_map:
            await update.message.reply_text("❌ Invalid quiz selected.", reply_markup=get_professor_menu_keyboard())
            return PROF_MENU
            
        quiz_id = quiz_map[title]
        processing = await update.message.reply_text("📈 Fetching Analytics...")
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(f"{API_URL}/professor/quiz-analytics/{quiz_id}", params={"telegram_id": user_id})
            if r.status_code == 200:
                data = r.json()
                total_possible = data.get("total_possible_score", len(data.get("questions", [])))
                avg = data.get("average_score", 0)
                msg = f"📈 **Quiz Analytics: {data['title']}**\n"
                msg += f"👥 Total Students Participated: **{data['total_responses']}**\n"
                msg += (
                    f"📊 Average Score: **{avg}/{total_possible}** | "
                    f"High: **{data['highest_score']}** | Low: **{data['lowest_score']}**\n"
                )
                difficulty = data.get("estimated_difficulty", "N/A")
                msg += f"🌡️ Estimated Difficulty: **{difficulty}** (Based on responses)\n\n"
                
                for i, q in enumerate(data["questions"]):
                    msg += f"**Q{i+1}.** {q['question_text']}\n"
                    msg += f"✅ Correct: {q['correct_responses']} | ❌ Incorrect: {q['incorrect_responses']} ({q['correct_percentage']}% correct)\n"
                    for opt in q["options"]:
                        msg += f"   • {opt['option_text']}: {opt['percentage']}%\n"
                    msg += "\n"
                    
                await processing.edit_text(msg, parse_mode="Markdown")
            else:
                await processing.edit_text(f"❌ {r.json().get('detail', 'Could not fetch analytics.')}")
        except Exception as e:
            await safe_edit(processing, user_friendly_error(e, lang=context.user_data.get("lang", "en")))
            
        await update.message.reply_text("Back to portal.", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    elif step == "title":
        context.user_data["quiz_title"] = text
        context.user_data["quiz_step"] = "question"
        context.user_data["quiz_questions"] = []
        await update.message.reply_text(
            f"✅ Title: **{text}**\n\n**Step 2:** Enter **Question 1** text:\n_(Type the question)_",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_QUIZ_QUESTION

    return PROF_QUIZ_CREATE

async def prof_quiz_question_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle question text, options, and correct answer in sequence."""
    text = update.message.text.strip()
    user_id = update.effective_user.id

    if text == "🔙 Professor Menu":
        for k in ["quiz_step", "quiz_course", "quiz_title", "quiz_questions", "quiz_q_text", "quiz_q_options"]:
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    step = context.user_data.get("quiz_step", "question")
    questions = context.user_data.get("quiz_questions", [])
    q_num = len(questions) + 1

    if step == "question":
        context.user_data["quiz_q_text"] = text
        context.user_data["quiz_q_options"] = []
        context.user_data["quiz_step"] = "options"
        await update.message.reply_text(
            f"📝 Q{q_num}: **{text}**\n\n**Now enter 4 answer options**, one per message:\nSend **Option A** now:",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_QUIZ_QUESTION

    elif step == "options":
        options = context.user_data.get("quiz_q_options", [])
        options.append(text)
        context.user_data["quiz_q_options"] = options
        option_labels = ["A", "B", "C", "D"]
        if len(options) < 4:
            await update.message.reply_text(
                f"✅ Option {option_labels[len(options)-1]}: {text}\n\nNow enter **Option {option_labels[len(options)]}**:",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_QUIZ_QUESTION
        else:
            # All 4 options received — ask for correct one
            context.user_data["quiz_step"] = "correct"
            opts_display = "\n".join([f"**{option_labels[i]}**: {options[i]}" for i in range(4)])
            await update.message.reply_text(
                f"✅ All 4 options entered!\n\n{opts_display}\n\nWhich is the **correct answer**? Reply A, B, C, or D:",
                reply_markup=ReplyKeyboardMarkup([["A", "B", "C", "D"], ["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_QUIZ_QUESTION

    elif step == "correct":
        options = context.user_data.get("quiz_q_options", [])
        q_text = context.user_data.get("quiz_q_text", "")
        correct_map = {"A": 0, "B": 1, "C": 2, "D": 3}
        correct_idx = correct_map.get(text.upper(), 0)
        questions.append({
            "question": q_text,
            "options": options,
            "correct_index": correct_idx
        })
        context.user_data["quiz_questions"] = questions
        context.user_data["quiz_q_text"] = ""
        context.user_data["quiz_q_options"] = []

        # Ask if they want to add more questions or publish
        await update.message.reply_text(
            f"✅ Question {q_num} saved! Total: **{len(questions)} question(s)**.\n\nWhat next?",
            reply_markup=ReplyKeyboardMarkup([
                ["➕ Add Another Question", "🚀 Publish Quiz"],
                ["🔙 Professor Menu"]
            ], resize_keyboard=True),
            parse_mode="Markdown"
        )
        context.user_data["quiz_step"] = "more_or_publish"
        return PROF_QUIZ_QUESTION

    elif step == "more_or_publish":
        if text == "➕ Add Another Question":
            questions = context.user_data.get("quiz_questions", [])
            context.user_data["quiz_step"] = "question"
            await update.message.reply_text(
                f"📝 Enter **Question {len(questions)+1}** text:",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_QUIZ_QUESTION

        elif text == "🔄 Regenerate Quiz":
            topic = context.user_data.get("quiz_ai_topic", "")
            num_questions = context.user_data.get("quiz_ai_num", 5)
            context_text = context.user_data.get("quiz_ai_context")
            topic_focus = context.user_data.get("quiz_ai_topic_focus")
            if not topic and not context_text:
                await update.message.reply_text(
                    "ℹ️ Regenerate is only available for AI-generated quizzes.",
                    reply_markup=_quiz_preview_keyboard(),
                )
                return PROF_QUIZ_QUESTION
            processing = await update.message.reply_text(f"🔄 Regenerating {num_questions} questions...")
            from app.services.ai_quiz_generator import generate_ai_quiz
            questions = await asyncio.to_thread(
                generate_ai_quiz, topic, num_questions, context_text, topic_focus,
            )
            if not questions:
                await processing.edit_text("❌ Failed to regenerate. Please try again.")
                return PROF_QUIZ_QUESTION
            context.user_data["quiz_questions"] = questions
            await processing.delete()
            await send_long_message(update, _build_quiz_preview_text(questions), parse_mode="Markdown")
            preview_msg = await update.message.reply_text(
                "Review the questions above, then choose an action:",
                reply_markup=_quiz_ai_preview_inline_keyboard(),
            )
            context.user_data["quiz_preview_message_id"] = preview_msg.message_id
            context.user_data["quiz_preview_chat_id"] = preview_msg.chat_id
            return PROF_QUIZ_QUESTION

        elif text == "🚀 Publish Quiz":
            processing = await update.message.reply_text("🧩 Publishing quiz to students...")
            try:
                result = await _publish_prof_quiz(context, user_id)
                await processing.delete()
                await update.message.reply_text(
                    f"✅ **Quiz Published!**\n\n"
                    f"Title: **{result['title']}**\n"
                    f"Course: **{result['course_code']}**\n"
                    f"Questions: **{result['question_count']}**\n"
                    f"Students reached: **{result['sent_count']}**\n\n"
                    f"Results will appear in the 📊 Quiz Gradebook.",
                    reply_markup=get_professor_menu_keyboard(),
                    parse_mode="Markdown",
                )
            except Exception as e:
                logging.error(f"Quiz publish error: {e}", exc_info=True)
                await safe_edit(processing, user_friendly_error(e, lang="en", context="quiz"))
                return PROF_QUIZ_QUESTION

            for k in _quiz_user_data_keys():
                context.user_data.pop(k, None)
            return PROF_MENU

    return PROF_QUIZ_QUESTION


# ---------- Poll Answer Handler (tracks student quiz answers) ----------

async def poll_answer_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Records student answers to professor quizzes via PollAnswer updates."""
    poll_answer = update.poll_answer
    poll_id = poll_answer.poll_id
    user_id = poll_answer.user.id
    selected_options = poll_answer.option_ids
    user_first_name = poll_answer.user.first_name or ""
    user_last_name = poll_answer.user.last_name or ""
    student_name = f"{user_first_name} {user_last_name}".strip()

    if not selected_options:
        return  # User retracted their answer

    option_id = selected_options[0]
    try:
        async with httpx.AsyncClient() as client:
            await client.post(f"{API_URL}/professor/quiz-answer", json={
                "poll_id": poll_id,
                "telegram_id": user_id,
                "option_id": option_id,
                "student_name": student_name
            })
    except Exception as e:
        logging.error(f"Failed to record quiz answer: {e}")


# ---------- Feature 8: Assignment Management ----------

PROF_UPLOAD_ESCAPE_BUTTONS = (
    "🔙 Professor Menu", "📚 Course Management", "📊 Attendance & Grades",
    "📝 Assessments", "📢 Communication", "⚙️ Settings",
    "📤 Upload Course Materials", "📋 Manage Roster",
    "🏁 Start Class Session", "📊 View Active Sessions",
    "📝 Assignments", "📢 Announcements", "🧩 Create Quiz",
    "📊 Download Grade Sheet", "⚙️ Configure Attendance/Grades",
)


def _clear_upload_material_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("upload_material_data", None)


async def upload_material_escape_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Allow professor menu buttons to escape the material-upload state."""
    _clear_upload_material_state(context)
    return await professor_menu_handler(update, context)


def _assignment_mgmt_keyboard(course_code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Create New Assignment", callback_data=f"assignmgr_create_{course_code}")],
        [InlineKeyboardButton("✏️ Edit Assignment", callback_data=f"assignmgr_edit_{course_code}")],
        [InlineKeyboardButton("📋 View / Grade Submissions", callback_data=f"assignmgr_subs_{course_code}")],
        [InlineKeyboardButton("🗑 Delete Assignment", callback_data=f"assignmgr_delete_{course_code}")],
        [InlineKeyboardButton("❌ Cancel", callback_data="assignmgr_cancel")],
    ])


def _fetch_assignment_sync(assignment_id: str) -> dict | None:
    from bson import ObjectId
    from app.db.database import db_instance
    try:
        return db_instance.prof_assignments.find_one({"_id": ObjectId(assignment_id)})
    except Exception:
        return None


def _assignment_details_cache_key(assignment_id: str) -> str:
    return f"assignment_details_shown_{assignment_id}"


def _clear_assignment_details_cache(context: ContextTypes.DEFAULT_TYPE, assignment_id: str | None = None) -> None:
    aid = assignment_id or context.user_data.get("grading_assignment_id")
    if aid:
        context.user_data.pop(_assignment_details_cache_key(aid), None)


async def _send_assignment_details_to_prof(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    assignment_id: str,
    *,
    force: bool = False,
):
    """Send assignment prompt/description (and optional file) to the professor."""
    cache_key = _assignment_details_cache_key(assignment_id)
    if not force and context.user_data.get(cache_key):
        return

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{API_URL}/professor/{user_id}/assignment/{assignment_id}")
        if r.status_code != 200:
            await context.bot.send_message(chat_id=chat_id, text="❌ Could not load assignment details.")
            return
        a = r.json()
    except Exception as e:
        logging.error(f"assignment details error: {e}")
        await context.bot.send_message(chat_id=chat_id, text="❌ Error loading assignment details.")
        return

    remaining = _format_remaining_md2(a.get("due_date", ""))
    desc = _md2(a.get("description") or "No description provided.")
    md2_msg = (
        f"📄 *Assignment Details*\n\n"
        f"*Title:* {_md2(a.get('title', 'N/A'))}\n"
        f"*Course:* {_md2(a.get('course_code', 'N/A'))}\n"
        f"*Due Date:* {_md2(a.get('due_date', 'N/A'))}\n"
        f"{remaining}\n\n"
        f"*Instructions:*\n{desc}"
    )
    plain_msg = (
        f"📄 Assignment Details\n\n"
        f"Title: {a.get('title', 'N/A')}\n"
        f"Course: {a.get('course_code', 'N/A')}\n"
        f"Due Date: {a.get('due_date', 'N/A')}\n\n"
        f"Instructions:\n{a.get('description') or 'No description provided.'}"
    )
    try:
        await context.bot.send_message(chat_id=chat_id, text=md2_msg, parse_mode=_MD2)
    except BadRequest as e:
        logging.error(f"assignment details markdown error: {e}")
        await context.bot.send_message(chat_id=chat_id, text=plain_msg)

    context.user_data[cache_key] = True

    prompt_file_id = a.get("prompt_file_id") or a.get("assignment_file_id")
    if prompt_file_id:
        await context.bot.send_document(
            chat_id=chat_id,
            document=prompt_file_id,
            caption=a.get("prompt_file_name") or "Assignment attachment",
        )


async def _send_student_submission_file(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    submission_id: str,
):
    """Send the student's uploaded assignment file to the professor."""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{API_URL}/professor/{user_id}/submission/{submission_id}")
        if r.status_code != 200:
            await context.bot.send_message(chat_id=chat_id, text="❌ Could not load submission.")
            return
        sub = r.json()
    except Exception as e:
        logging.error(f"submission fetch error: {e}")
        await context.bot.send_message(chat_id=chat_id, text="❌ Error loading submission.")
        return

    file_id = sub.get("file_id")
    file_name = sub.get("file_name", "submission")
    student_name = sub.get("student_name", "Student")
    if not file_id:
        await context.bot.send_message(chat_id=chat_id, text="❌ No file attached to this submission.")
        return
    caption = (
        f"📎 Submission from *{_md2(student_name)}*\n"
        f"File: {_md2(file_name)}"
    )
    try:
        await context.bot.send_document(
            chat_id=chat_id,
            document=file_id,
            caption=caption,
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"submission file caption markdown error: {e}")
        await context.bot.send_document(
            chat_id=chat_id,
            document=file_id,
            caption=f"Submission from {student_name}\nFile: {file_name}",
        )


def _grading_options_keyboard(submission_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📎 View Student File", callback_data=f"viewsub_{submission_id}")],
        [InlineKeyboardButton("✏️ Manual Grade", callback_data=f"grademanual_{submission_id}")],
        [InlineKeyboardButton("🤖 AI-Assisted Grade", callback_data=f"gradeai_{submission_id}")],
    ])


def _ai_grade_result_keyboard(submission_id: str, suggested) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"✅ Apply AI Grade ({suggested})", callback_data=f"gradeaiapply_{submission_id}")],
        [InlineKeyboardButton("🎯 Target Grade & Regenerate", callback_data=f"gradeaitarget_{submission_id}")],
        [InlineKeyboardButton("✏️ Override Manually", callback_data=f"grademanual_{submission_id}")],
        [InlineKeyboardButton("📎 View Student File", callback_data=f"viewsub_{submission_id}")],
    ])


async def _send_ai_grade_result(
    context: ContextTypes.DEFAULT_TYPE,
    submission_id: str,
    suggested,
    review: str,
    *,
    send_fn=None,
    bot=None,
    edit_chat_id: int | None = None,
    edit_message_id: int | None = None,
) -> None:
    """Send or edit AI grading result with action keyboard (MarkdownV2-safe)."""
    context.user_data["grading_submission_id"] = submission_id
    context.user_data["ai_suggested_grade"] = suggested
    context.user_data["ai_review_text"] = review
    msg = f"🤖 *AI Suggested Grade: {_md2(suggested)}/100*\n\n{_md2(review)}"
    kb = _ai_grade_result_keyboard(submission_id, suggested)
    plain_msg = f"AI Suggested Grade: {suggested}/100\n\n{review}"
    try:
        if bot is not None and edit_chat_id is not None and edit_message_id is not None:
            await bot.edit_message_text(
                chat_id=edit_chat_id,
                message_id=edit_message_id,
                text=msg,
                reply_markup=kb,
                parse_mode=_MD2,
            )
        elif send_fn is not None:
            sent = await send_fn(msg, reply_markup=kb, parse_mode=_MD2)
            if sent is not None:
                context.user_data["ai_grade_result_chat_id"] = sent.chat_id
                context.user_data["ai_grade_result_message_id"] = sent.message_id
    except BadRequest as e:
        logging.error(f"ai grade result markdown error: {e}")
        if bot is not None and edit_chat_id is not None and edit_message_id is not None:
            await bot.edit_message_text(
                chat_id=edit_chat_id,
                message_id=edit_message_id,
                text=plain_msg,
                reply_markup=kb,
            )
        elif send_fn is not None:
            await send_fn(plain_msg, reply_markup=kb)


def _fetch_prof_assignments_sync(user_id: int, course_code: str) -> list:
    from app.db.database import db_instance
    prof = db_instance.professors.find_one({"telegram_id": user_id})
    if not prof:
        return []
    return list(db_instance.prof_assignments.find({
        "course_code": course_code,
        "professor_id": prof["professor_id"],
    }))


def _submission_counts_sync(assignment_ids: list) -> dict:
    from app.db.database import db_instance
    if not assignment_ids:
        return {}
    pipeline = [
        {"$match": {"assignment_id": {"$in": assignment_ids}}},
        {"$group": {"_id": "$assignment_id", "count": {"$sum": 1}}},
    ]
    return {
        row["_id"]: row["count"]
        for row in db_instance.assignment_submissions_prof.aggregate(pipeline)
    }


def format_remaining_time(due_date_str: str, lang: str = "en") -> str:
    """Human-readable countdown or overdue label for assignment deadlines."""
    if not due_date_str or due_date_str == "N/A":
        return "📅 Due: **N/A**"
    try:
        due = datetime.strptime(due_date_str, "%Y-%m-%d").replace(
            hour=23, minute=59, second=59, tzinfo=timezone.utc
        )
        now = datetime.now(timezone.utc)
        if now > due:
            return "⏰ **Overdue**" if lang == "en" else "⏰ **متأخر**"
        delta = due - now
        days, rem = divmod(int(delta.total_seconds()), 86400)
        hours = rem // 3600
        if lang == "en":
            return f"⏳ Remaining: **{days} Days, {hours} Hours**"
        return f"⏳ المتبقي: **{days} يوم، {hours} ساعة**"
    except ValueError:
        return f"📅 Due: **{due_date_str}**"


def _format_remaining_md2(due_date_str: str, lang: str = "en") -> str:
    """MarkdownV2-safe countdown label for assignment deadlines."""
    if not due_date_str or due_date_str == "N/A":
        return "📅 Due: *N/A*"
    try:
        due = datetime.strptime(due_date_str, "%Y-%m-%d").replace(
            hour=23, minute=59, second=59, tzinfo=timezone.utc
        )
        now = datetime.now(timezone.utc)
        if now > due:
            return "⏰ *Overdue*" if lang == "en" else "⏰ *متأخر*"
        delta = due - now
        days, rem = divmod(int(delta.total_seconds()), 86400)
        hours = rem // 3600
        if lang == "en":
            return f"⏳ Remaining: *{_md2(days)} Days, {_md2(hours)} Hours*"
        return f"⏳ المتبقي: *{_md2(days)} يوم، {_md2(hours)} ساعة*"
    except ValueError:
        return f"📅 Due: *{_md2(due_date_str)}*"


async def _send_assignment_submissions_picker(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    course_code: str,
    reply_fn,
):
    """Build inline keyboard of assignments with submission counts."""
    assignments = await asyncio.to_thread(_fetch_prof_assignments_sync, user_id, course_code)
    if not assignments:
        await reply_fn("📋 No assignments created for this course yet.")
        return

    assignment_ids = [str(a["_id"]) for a in assignments]
    counts = await asyncio.to_thread(_submission_counts_sync, assignment_ids)

    keyboard_rows = []
    msg = f"📋 **Submissions — {course_code}**\n\nSelect an assignment to review submissions:"
    for a in assignments:
        aid = str(a["_id"])
        subs = counts.get(aid, 0)
        keyboard_rows.append([InlineKeyboardButton(
            f"{a['title']} ({subs} submitted)",
            callback_data=f"profsubs_{aid}",
        )])
    await reply_fn(msg, reply_markup=InlineKeyboardMarkup(keyboard_rows))


async def prof_assignment_mgmt_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline assignment CRUD menu for professors."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = update.effective_user.id
    chat_id = query.message.chat_id

    if data == "assignmgr_cancel":
        await query.message.edit_text("Cancelled.")
        for k in ["assign_step", "assign_course", "assign_title", "assign_desc"]:
            context.user_data.pop(k, None)
        await context.bot.send_message(
            chat_id=chat_id,
            text="📋 Professor Portal:",
            reply_markup=get_professor_menu_keyboard(),
        )
        return PROF_MENU

    if data.startswith("assignmgr_back_"):
        course_code = data.replace("assignmgr_back_", "")
        await query.message.reply_text(
            f"📝 Course **{course_code}** — choose an action:",
            reply_markup=_assignment_mgmt_keyboard(course_code),
            parse_mode="Markdown",
        )
        return PROF_CREATE_ASSIGNMENT

    if data.startswith("assignmgr_create_"):
        course_code = data.replace("assignmgr_create_", "")
        context.user_data.update({"assign_step": "title", "assign_course": course_code})
        await query.message.reply_text(
            f"📝 Creating assignment for **{course_code}**.\n\n**Step 1:** Enter the assignment **title**:",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown",
        )
        return PROF_CREATE_ASSIGNMENT

    if data.startswith("assignmgr_subs_"):
        course_code = data.replace("assignmgr_subs_", "")

        async def _reply(text, reply_markup=None):
            await query.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")

        await _send_assignment_submissions_picker(context, chat_id, user_id, course_code, _reply)
        return PROF_MENU

    if data.startswith("assignmgr_edit_"):
        course_code = data.replace("assignmgr_edit_", "")
        assignments = await asyncio.to_thread(_fetch_prof_assignments_sync, user_id, course_code)
        if not assignments:
            await query.message.reply_text("📋 No assignments to edit for this course.")
            return PROF_MENU
        rows = [
            [InlineKeyboardButton(f"✏️ {a['title'][:38]}", callback_data=f"assignedit_{a['_id']}")]
            for a in assignments
        ]
        rows.append([InlineKeyboardButton("🔙 Back", callback_data=f"assignmgr_back_{course_code}")])
        await query.message.reply_text(
            f"✏️ Select an assignment to edit ({course_code}):",
            reply_markup=InlineKeyboardMarkup(rows),
            parse_mode="Markdown",
        )
        return PROF_CREATE_ASSIGNMENT

    if data.startswith("assignedit_") and not data.startswith("assigneditfld_"):
        assignment_id = data.replace("assignedit_", "")
        context.user_data["editing_assignment_id"] = assignment_id
        context.user_data["assign_course"] = await asyncio.to_thread(
            lambda: (_fetch_assignment_sync(assignment_id) or {}).get("course_code", "")
        )
        await query.message.reply_text(
            "✏️ What would you like to update?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📝 Title", callback_data=f"assigneditfld_{assignment_id}_title")],
                [InlineKeyboardButton("📄 Description", callback_data=f"assigneditfld_{assignment_id}_desc")],
                [InlineKeyboardButton("📅 Due Date", callback_data=f"assigneditfld_{assignment_id}_due")],
                [InlineKeyboardButton("🔙 Back", callback_data=f"assignmgr_back_{context.user_data.get('assign_course', '')}")],
            ]),
            parse_mode="Markdown",
        )
        return PROF_CREATE_ASSIGNMENT

    if data.startswith("assigneditfld_"):
        parts = data.replace("assigneditfld_", "").rsplit("_", 1)
        if len(parts) != 2:
            return PROF_CREATE_ASSIGNMENT
        assignment_id, field = parts[0], parts[1]
        context.user_data["editing_assignment_id"] = assignment_id
        field_map = {
            "title": ("edit_title", "Enter the new **title**:"),
            "desc": ("edit_desc", "Enter the new **description**:"),
            "due": ("edit_due", "Enter the new **due date** (`YYYY-MM-DD`):"),
        }
        if field not in field_map:
            return PROF_CREATE_ASSIGNMENT
        step, prompt = field_map[field]
        context.user_data["assign_step"] = step
        await query.message.reply_text(
            prompt,
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown",
        )
        return PROF_CREATE_ASSIGNMENT

    if data.startswith("assignmgr_delete_"):
        course_code = data.replace("assignmgr_delete_", "")
        assignments = await asyncio.to_thread(_fetch_prof_assignments_sync, user_id, course_code)
        if not assignments:
            await query.message.reply_text("📋 No assignments to delete for this course.")
            return PROF_MENU
        rows = [
            [InlineKeyboardButton(f"🗑 {a['title'][:40]}", callback_data=f"assigndel_{a['_id']}")]
            for a in assignments
        ]
        rows.append([InlineKeyboardButton("🔙 Back", callback_data=f"assignmgr_back_{course_code}")])
        await query.message.reply_text(
            f"🗑 Select an assignment to **permanently delete** ({course_code}):",
            reply_markup=InlineKeyboardMarkup(rows),
            parse_mode="Markdown",
        )
        return PROF_MENU

    if data.startswith("assigndel_"):
        assignment_id = data.replace("assigndel_", "")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(f"{API_URL}/professor/delete-assignment", json={
                    "telegram_id": user_id,
                    "assignment_id": assignment_id,
                })
            if r.status_code == 200:
                await query.message.reply_text(
                    "✅ Assignment and all related submissions deleted.",
                    reply_markup=get_professor_menu_keyboard(),
                )
            else:
                detail = r.json().get("detail", "Delete failed.")
                await query.message.reply_text(f"❌ {detail}", reply_markup=get_professor_menu_keyboard())
        except Exception as e:
            logging.error(f"assigndel error: {e}")
            await safe_send_text(
                query.message.reply_text,
                user_friendly_error(e, lang=context.user_data.get("lang", "en")),
                reply_markup=get_professor_menu_keyboard(),
            )
        return PROF_MENU

    return PROF_MENU

async def prof_assignment_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show course picker for assignment management."""
    user_id = update.effective_user.id
    try:
        from app.db.database import db_instance
        prof = await asyncio.to_thread(
            db_instance.professors.find_one, {"telegram_id": user_id}
        )
        courses = prof.get("courses", []) if prof else []
        keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
        await update.message.reply_text(
            "📝 **Assignment Management**\n\nSelect a course to manage assignments:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        context.user_data["assign_step"] = "choose_course"
        return PROF_CREATE_ASSIGNMENT
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

async def prof_assignment_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Multi-step assignment creation."""
    text = update.message.text.strip()
    user_id = update.effective_user.id

    if text == "🔙 Professor Menu":
        for k in ["assign_step", "assign_course", "assign_title", "assign_desc", "editing_assignment_id"]:
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    step = context.user_data.get("assign_step", "choose_course")
    editing_id = context.user_data.get("editing_assignment_id")

    if step in ("edit_title", "edit_desc", "edit_due") and editing_id:
        payload = {"telegram_id": user_id, "assignment_id": editing_id}
        if step == "edit_title":
            if not text:
                await update.message.reply_text("❌ Title cannot be empty.")
                return PROF_CREATE_ASSIGNMENT
            payload["title"] = text
        elif step == "edit_desc":
            payload["description"] = text
        elif step == "edit_due":
            try:
                due = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                await update.message.reply_text("❌ Invalid date format. Use YYYY-MM-DD.")
                return PROF_CREATE_ASSIGNMENT
            if due.date() < datetime.now(timezone.utc).date():
                await update.message.reply_text("❌ Due date must be today or in the future.")
                return PROF_CREATE_ASSIGNMENT
            payload["due_date"] = text

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(f"{API_URL}/professor/update-assignment", json=payload)
            if r.status_code == 200:
                updated = r.json().get("assignment", {})
                await update.message.reply_text(
                    f"✅ Assignment updated!\n\n"
                    f"**Title:** {updated.get('title', 'N/A')}\n"
                    f"**Due:** {updated.get('due_date', 'N/A')}\n"
                    f"{format_remaining_time(updated.get('due_date', ''))}",
                    reply_markup=get_professor_menu_keyboard(),
                    parse_mode="Markdown",
                )
            else:
                detail = r.json().get("detail", "Update failed.")
                await update.message.reply_text(f"❌ {detail}", reply_markup=get_professor_menu_keyboard())
        except Exception as e:
            await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())

        for k in ["assign_step", "editing_assignment_id"]:
            context.user_data.pop(k, None)
        return PROF_MENU

    step = context.user_data.get("assign_step", "choose_course")

    if step == "choose_course":
        context.user_data["assign_course"] = text
        await update.message.reply_text(
            f"📝 Course **{text}** — choose an action:",
            reply_markup=_assignment_mgmt_keyboard(text),
            parse_mode="Markdown",
        )
        return PROF_CREATE_ASSIGNMENT

    elif step == "action":
        course_code = context.user_data.get("assign_course", "")
        if text == "➕ Create Assignment":
            context.user_data["assign_step"] = "title"
            await update.message.reply_text(
                f"📝 Creating assignment for **{course_code}**.\n\n**Step 1:** Enter the assignment **title**:",
                reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
                parse_mode="Markdown"
            )
            return PROF_CREATE_ASSIGNMENT

        elif text == "📋 View Submissions":
            async def _reply(msg, reply_markup=None):
                await update.message.reply_text(msg, reply_markup=reply_markup, parse_mode="Markdown")

            await _send_assignment_submissions_picker(
                context, update.effective_chat.id, user_id, course_code, _reply
            )
            return PROF_MENU

    elif step == "title":
        context.user_data["assign_title"] = text
        context.user_data["assign_step"] = "desc"
        await update.message.reply_text(
            f"✅ Title: **{text}**\n\n**Step 2:** Enter the assignment **description/instructions**:",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_CREATE_ASSIGNMENT

    elif step == "desc":
        context.user_data["assign_desc"] = text
        context.user_data["assign_step"] = "due_date"
        await update.message.reply_text(
            f"✅ Description saved.\n\n**Step 3:** Enter the **due date** in format `YYYY-MM-DD`\n_(e.g. 2025-07-15)_:",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_CREATE_ASSIGNMENT

    elif step == "due_date":
        try:
            due = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            await update.message.reply_text("❌ Invalid date format. Please enter like: 2025-07-15")
            return PROF_CREATE_ASSIGNMENT

        if due.date() < datetime.now(timezone.utc).date():
            await update.message.reply_text("❌ Due date must be today or in the future.")
            return PROF_CREATE_ASSIGNMENT

        course_code = context.user_data.get("assign_course", "")
        title = context.user_data.get("assign_title", "")
        desc = context.user_data.get("assign_desc", "")

        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(f"{API_URL}/professor/create-assignment", json={
                    "telegram_id": user_id,
                    "course_code": course_code,
                    "title": title,
                    "description": desc,
                    "due_date": text
                })

            if r.status_code == 200:
                assignment_id = r.json().get("assignment_id")
                from app.db.database import db_instance
                course = await asyncio.to_thread(
                    db_instance.courses.find_one, {"course_code": course_code}
                )
                notified = 0
                if course:
                    enrollments = await asyncio.to_thread(
                        lambda: list(db_instance.enrollments.find({"course_id": course["course_id"]}))
                    )
                    student_ids = [e["student_id"] for e in enrollments]
                    enrolled_students = await asyncio.to_thread(
                        lambda: list(db_instance.students.find({
                            "student_id": {"$in": student_ids},
                            "telegram_id": {"$ne": None}
                        }))
                    )
                    remaining_label = format_remaining_time(text)
                    for student in enrolled_students:
                        try:
                            lang = student.get("language_pref", "en")
                            notif_msg = (
                                f"📝 **New Assignment Posted!**\n\n"
                                f"Course: **{course_code}**\n"
                                f"Title: **{title}**\n"
                                f"Description: {desc[:200]}\n"
                                f"Due Date: **{text}**\n"
                                f"{remaining_label}\n\n"
                                f"Submit via **📝 Assignments** → tap **📤 Submit File**."
                            )
                            await context.bot.send_message(
                                chat_id=student["telegram_id"],
                                text=notif_msg,
                                parse_mode="Markdown"
                            )
                            notified += 1
                        except Exception as notify_err:
                            logging.warning(f"Could not notify student {student['telegram_id']}: {notify_err}")

                await update.message.reply_text(
                    f"✅ **Assignment Created & Published!**\n\n"
                    f"Title: **{title}**\n"
                    f"Course: **{course_code}**\n"
                    f"Due Date: **{text}**\n"
                    f"Students notified: **{notified}**",
                    reply_markup=get_professor_menu_keyboard(),
                    parse_mode="Markdown"
                )
            else:
                await update.message.reply_text(f"❌ {r.json().get('detail', 'Failed.')}", reply_markup=get_professor_menu_keyboard())
        except Exception as e:
            logging.error(f"Assignment creation error: {e}")
            await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())

        for k in ["assign_step", "assign_course", "assign_title", "assign_desc"]:
            context.user_data.pop(k, None)
        return PROF_MENU

    return PROF_CREATE_ASSIGNMENT


# ---------- Feature 8: Student Assignment View & Submit ----------

async def _fetch_student_assignments(user_id: int) -> list | None:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{API_URL}/student/{user_id}/assignments")
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        logging.error(f"_fetch_student_assignments error: {e}")
    return None


def _student_assignment_list_text(lang: str) -> str:
    return "📚 *Your Pending Assignments:*" if lang == "en" else "📚 *مهامك المعلّقة:*"


def _student_assignment_list_keyboard(assignments: list) -> InlineKeyboardMarkup:
    rows = []
    for a in assignments:
        assign_id = a.get("id") or a.get("_id")
        title = a.get("title", "Untitled")
        label = title if len(title) <= 36 else f"{title[:33]}…"
        rows.append([InlineKeyboardButton(f"📝 {label}", callback_data=f"stassign_pick_{assign_id}")])
    return InlineKeyboardMarkup(rows)


def _format_student_assignment_detail(a: dict, lang: str) -> str:
    title = _md2(a.get("title", "Untitled"))
    course = _md2(a.get("course_code", "N/A"))
    due = _md2(a.get("due_date", "N/A"))
    remaining = _format_remaining_md2(a.get("due_date", "N/A"), lang)
    desc_raw = a.get("description") or ("No instructions provided." if lang == "en" else "لا توجد تعليمات.")
    desc = _md2(desc_raw)
    if lang == "ar":
        return (
            f"📝 *{title}*\n"
            f"📚 المقرر: *{course}*\n"
            f"{remaining}\n"
            f"📅 الموعد النهائي: *{due}*\n\n"
            f"📋 *التعليمات:*\n{desc}"
        )
    return (
        f"📝 *{title}*\n"
        f"📚 Course: *{course}*\n"
        f"{remaining}\n"
        f"📅 Due Date: *{due}*\n\n"
        f"📋 *Instructions:*\n{desc}"
    )


def _student_assignment_detail_keyboard(assign_id: str, lang: str) -> InlineKeyboardMarkup:
    submit_lbl = "📤 Submit Assignment" if lang == "en" else "📤 تسليم المهمة"
    back_lbl = "🔙 Back to List" if lang == "en" else "🔙 العودة للقائمة"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(submit_lbl, callback_data=f"submit_assign_{assign_id}")],
        [InlineKeyboardButton(back_lbl, callback_data="stassign_back")],
    ])


async def _show_student_assignment_list(query, context, user_id: int, lang: str) -> bool:
    """Edit message to assignment list view. Returns False if fetch failed."""
    assignments = await _fetch_student_assignments(user_id)
    if assignments is None:
        await query.message.edit_text(
            "❌ Could not fetch assignments." if lang == "en" else "❌ تعذّر جلب المهام.",
        )
        return False
    if not assignments:
        await query.message.edit_text(
            "📝 No assignments posted yet for your courses."
            if lang == "en" else
            "📝 لم يتم نشر أي مهام لمقرراتك حتى الآن.",
        )
        return False
    context.user_data["student_assignments"] = assignments
    try:
        await query.message.edit_text(
            _student_assignment_list_text(lang),
            reply_markup=_student_assignment_list_keyboard(assignments),
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"student assignment list markdown error: {e}")
        await query.message.edit_text(
            "Your Pending Assignments:" if lang == "en" else "مهامك المعلّقة:",
            reply_markup=_student_assignment_list_keyboard(assignments),
        )
    return True


async def student_view_assignments(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Student views assignments — list first, drill down for details."""
    user_id = update.effective_user.id
    lang = context.user_data.get("lang", "en")
    assignments = await _fetch_student_assignments(user_id)
    if assignments is None:
        await update.message.reply_text(
            "❌ Could not fetch assignments." if lang == "en" else "❌ تعذّر جلب المهام.",
            reply_markup=get_academic_menu_keyboard(lang),
        )
        return ACADEMIC_SUB_MENU
    if not assignments:
        msg = (
            "📝 No assignments posted yet for your courses."
            if lang == "en" else
            "📝 لم يتم نشر أي مهام لمقرراتك حتى الآن."
        )
        await update.message.reply_text(msg, reply_markup=get_academic_menu_keyboard(lang))
        return ACADEMIC_SUB_MENU

    context.user_data["student_assignments"] = assignments
    try:
        await update.message.reply_text(
            _student_assignment_list_text(lang),
            reply_markup=_student_assignment_list_keyboard(assignments),
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"student_view_assignments markdown error: {e}")
        await update.message.reply_text(
            "Your Pending Assignments:" if lang == "en" else "مهامك المعلّقة:",
            reply_markup=_student_assignment_list_keyboard(assignments),
        )
    return ACADEMIC_SUB_MENU


# ---------- Student Announcements History (drill-down) ----------

def _announcement_type_label(announcement_type: str, lang: str) -> str:
    labels = {
        "lecture_cancel": ("🚫 Lecture Cancelled", "🚫 إلغاء محاضرة"),
        "section_cancel": ("🚫 Section Cancelled", "🚫 إلغاء سكشن"),
        "general": ("📣 General Announcement", "📣 إعلان عام"),
        "urgent": ("🚨 Urgent", "🚨 عاجل"),
    }
    en, ar = labels.get(announcement_type, ("📢 Announcement", "📢 إعلان"))
    return ar if lang == "ar" else en


def _announcement_type_button_label(announcement_type: str, lang: str) -> str:
    short = {
        "lecture_cancel": ("Lecture Cancel", "إلغاء محاضرة"),
        "section_cancel": ("Section Cancel", "إلغاء سكشن"),
        "general": ("General", "عام"),
        "urgent": ("Urgent", "عاجل"),
    }
    en, ar = short.get(announcement_type, ("Notice", "إعلان"))
    return ar if lang == "ar" else en


def _format_announcement_date_md2(created_at: str | None, lang: str) -> str:
    if not created_at:
        return _md2("N/A")
    try:
        raw = created_at.replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        return _md2(dt.strftime("%Y-%m-%d %H:%M"))
    except Exception:
        return _md2(str(created_at)[:16] if created_at else "N/A")


async def _fetch_student_announcements(user_id: int) -> list | None:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{API_URL}/student/{user_id}/announcements")
        if r.status_code == 200:
            return r.json()[:10]
    except Exception as e:
        logging.error(f"_fetch_student_announcements error: {e}")
    return None


def _student_announcements_list_text(lang: str, notice: str | None = None) -> str:
    if lang == "ar":
        text = "📢 *أحدث إعلانات المقررات:*"
    else:
        text = "📢 *Recent Course Announcements:*"
    if notice:
        text = f"{text}\n\n{notice}"
    return text


def _student_announcements_list_keyboard(announcements: list, lang: str) -> InlineKeyboardMarkup:
    rows = []
    for a in announcements:
        ann_id = a.get("id") or a.get("_id")
        course = a.get("course_code", "N/A")
        type_lbl = _announcement_type_button_label(a.get("announcement_type", "general"), lang)
        btn_text = f"📢 {course} - {type_lbl}"
        if len(btn_text) > 64:
            btn_text = btn_text[:61] + "…"
        rows.append([InlineKeyboardButton(btn_text, callback_data=f"stann_pick_{ann_id}")])
    return InlineKeyboardMarkup(rows)


def _format_student_announcement_detail(a: dict, lang: str) -> str:
    type_lbl = _md2(_announcement_type_label(a.get("announcement_type", "general"), lang))
    course = _md2(a.get("course_code", "N/A"))
    professor = _md2(a.get("professor_name", "Professor"))
    date_str = _format_announcement_date_md2(a.get("created_at"), lang)
    body = _md2(a.get("message", ""))
    if lang == "ar":
        return (
            f"{type_lbl}\n\n"
            f"📚 *المقرر:* {course}\n"
            f"👨‍🏫 *الأستاذ:* {professor}\n"
            f"📅 *التاريخ:* {date_str}\n\n"
            f"💬 *الرسالة:*\n{body}"
        )
    return (
        f"{type_lbl}\n\n"
        f"📚 *Course:* {course}\n"
        f"👨‍🏫 *Professor:* {professor}\n"
        f"📅 *Date:* {date_str}\n\n"
        f"💬 *Message:*\n{body}"
    )


def _student_announcement_detail_keyboard(
    lang: str,
    ann_id: str | None = None,
    *,
    is_owner: bool = False,
) -> InlineKeyboardMarkup:
    rows = []
    if is_owner and ann_id:
        delete_lbl = "🗑 Delete Announcement" if lang == "en" else "🗑 حذف الإعلان"
        rows.append([InlineKeyboardButton(delete_lbl, callback_data=f"del_ann_{ann_id}")])
    back_lbl = "🔙 Back to Announcements" if lang == "en" else "🔙 العودة للإعلانات"
    rows.append([InlineKeyboardButton(back_lbl, callback_data="stann_back")])
    return InlineKeyboardMarkup(rows)


def _fetch_announcement_by_id_sync(ann_id: str) -> dict | None:
    """Load a single active announcement from MongoDB by string id."""
    from bson import ObjectId
    from app.db.database import db_instance

    try:
        doc = db_instance.course_announcements.find_one({
            "_id": ObjectId(ann_id),
            "is_deleted": {"$ne": True},
        })
    except Exception:
        return None
    if not doc:
        return None
    formatted = dict(doc)
    formatted["id"] = str(formatted.pop("_id"))
    return formatted


def _creator_telegram_id_for_announcement_sync(item: dict) -> int | None:
    """Resolve the creating professor's Telegram ID from an announcement document."""
    from app.db.database import db_instance

    stored_tid = item.get("professor_telegram_id") or item.get("telegram_id")
    if stored_tid is not None:
        return int(stored_tid)

    prof_key = item.get("professor_id")
    if prof_key is None:
        return None

    prof = db_instance.professors.find_one({"professor_id": prof_key})
    if not prof:
        try:
            prof = db_instance.professors.find_one({"professor_id": int(prof_key)})
        except (TypeError, ValueError):
            prof = None
    if prof and prof.get("telegram_id") is not None:
        return int(prof["telegram_id"])
    return None


def _announcement_is_owned_by_telegram_user_sync(ann_id: str, user_id: int) -> bool:
    doc = _fetch_announcement_by_id_sync(ann_id)
    if not doc:
        return False
    creator_tid = _creator_telegram_id_for_announcement_sync(doc)
    return creator_tid is not None and creator_tid == int(user_id)


async def _announcement_owned_by_user(user_id: int, ann_id: str) -> bool:
    return await asyncio.to_thread(_announcement_is_owned_by_telegram_user_sync, ann_id, user_id)


def _course_enrolled_telegram_ids_sync(course_code: str) -> list:
    from app.db.database import db_instance

    course = db_instance.courses.find_one({"course_code": course_code})
    if not course:
        return []
    enrollments = list(db_instance.enrollments.find({"course_id": course["course_id"]}))
    student_ids = [e["student_id"] for e in enrollments if e.get("student_id") is not None]
    if not student_ids:
        return []
    return [
        s["telegram_id"]
        for s in db_instance.students.find({
            "student_id": {"$in": student_ids},
            "telegram_id": {"$ne": None},
        })
        if s.get("telegram_id")
    ]


def _delete_announcement_sync(ann_id: str, user_id: int) -> dict | None:
    """Soft-delete an announcement if the telegram user owns it."""
    from bson import ObjectId
    from app.db.database import db_instance

    prof = db_instance.professors.find_one({"telegram_id": user_id})
    if not prof:
        return None
    try:
        oid = ObjectId(ann_id)
    except Exception:
        return None
    ann = db_instance.course_announcements.find_one({
        "_id": oid,
        "is_deleted": {"$ne": True},
    })
    if not ann or ann.get("professor_id") != prof.get("professor_id"):
        return None
    db_instance.course_announcements.update_one(
        {"_id": oid},
        {"$set": {
            "is_deleted": True,
            "deleted_at": datetime.utcnow().isoformat(),
        }},
    )
    return ann


async def _broadcast_announcement_retraction(
    bot,
    course_code: str,
    telegram_ids: list,
    *,
    simple: bool = False,
    announcement_type: str = "general",
) -> int:
    if simple:
        retraction_msg = (
            f"⚠️ *Notice:* The announcement regarding *{_md2(course_code)}* has been retracted\\."
        )
    else:
        type_lbl = _announcement_type_button_label(announcement_type, "en")
        retraction_msg = (
            f"⚠️ *Notice:* The previous announcement regarding "
            f"*{_md2(course_code)} \\- {_md2(type_lbl)}* has been retracted/cancelled by the professor\\."
        )
    sent = 0
    for tid in telegram_ids:
        try:
            if await safe_push_notification(bot, tid, retraction_msg, parse_mode=_MD2):
                sent += 1
        except Exception as exc:
            logging.warning(f"Could not send announcement retraction to {tid}: {exc}")
        await asyncio.sleep(0.05)
    return sent


async def _show_student_announcements_list(
    query,
    context,
    user_id: int,
    lang: str,
    notice: str | None = None,
) -> None:
    announcements = await _fetch_student_announcements(user_id)
    if announcements is None:
        await query.message.edit_text(
            "❌ Could not fetch announcements." if lang == "en" else "❌ تعذّر جلب الإعلانات.",
        )
        return
    if not announcements:
        await query.message.edit_text(
            "📢 No announcements for your courses yet."
            if lang == "en" else
            "📢 لا توجد إعلانات لمقرراتك حتى الآن.",
        )
        return
    context.user_data["student_announcements"] = announcements
    list_text = _student_announcements_list_text(lang, notice=notice)
    try:
        await query.message.edit_text(
            list_text,
            reply_markup=_student_announcements_list_keyboard(announcements, lang),
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"student announcements list markdown error: {e}")
        await query.message.edit_text(
            "Recent Course Announcements:" if lang == "en" else "أحدث إعلانات المقررات:",
            reply_markup=_student_announcements_list_keyboard(announcements, lang),
        )


async def student_view_announcements(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Student views announcement history — list first, drill down for details."""
    user_id = update.effective_user.id
    lang = context.user_data.get("lang", "en")
    announcements = await _fetch_student_announcements(user_id)
    if announcements is None:
        await update.message.reply_text(
            "❌ Could not fetch announcements." if lang == "en" else "❌ تعذّر جلب الإعلانات.",
            reply_markup=get_academic_menu_keyboard(lang),
        )
        return ACADEMIC_SUB_MENU
    if not announcements:
        await update.message.reply_text(
            "📢 No announcements for your courses yet."
            if lang == "en" else
            "📢 لا توجد إعلانات لمقرراتك حتى الآن.",
            reply_markup=get_academic_menu_keyboard(lang),
        )
        return ACADEMIC_SUB_MENU

    context.user_data["student_announcements"] = announcements
    try:
        await update.message.reply_text(
            _student_announcements_list_text(lang),
            reply_markup=_student_announcements_list_keyboard(announcements, lang),
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"student_view_announcements markdown error: {e}")
        await update.message.reply_text(
            "Recent Course Announcements:" if lang == "en" else "أحدث إعلانات المقررات:",
            reply_markup=_student_announcements_list_keyboard(announcements, lang),
        )
    return ACADEMIC_SUB_MENU


async def student_announcements_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle announcement list/detail navigation for students."""
    query = update.callback_query
    await query.answer()
    data = query.data
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    if data == "stann_back":
        await _show_student_announcements_list(query, context, user_id, lang)
        return ACADEMIC_SUB_MENU

    if data.startswith("stann_pick_"):
        ann_id = data.replace("stann_pick_", "")
        item = await asyncio.to_thread(_fetch_announcement_by_id_sync, ann_id)
        if not item:
            announcements = context.user_data.get("student_announcements")
            if not announcements:
                announcements = await _fetch_student_announcements(user_id)
                if announcements:
                    context.user_data["student_announcements"] = announcements
            item = next(
                (x for x in (announcements or []) if str(x.get("id") or x.get("_id")) == ann_id),
                None,
            )
        if not item:
            await query.answer(
                "Announcement not found." if lang == "en" else "الإعلان غير موجود.",
                show_alert=True,
            )
            return ACADEMIC_SUB_MENU
        detail_text = _format_student_announcement_detail(item, lang)
        is_owner = await _announcement_owned_by_user(user_id, ann_id)
        detail_kb = _student_announcement_detail_keyboard(lang, ann_id, is_owner=is_owner)
        try:
            await query.message.edit_text(
                detail_text,
                reply_markup=detail_kb,
                parse_mode=_MD2,
            )
        except BadRequest as e:
            logging.error(f"stann_pick markdown error: {e}")
            await query.message.edit_text(
                item.get("message", ""),
                reply_markup=detail_kb,
            )
        return ACADEMIC_SUB_MENU

    if data.startswith("del_ann_"):
        ann_id = data.replace("del_ann_", "")
        item = await asyncio.to_thread(_fetch_announcement_by_id_sync, ann_id)
        if not item:
            await query.answer(
                "Announcement not found." if lang == "en" else "الإعلان غير موجود.",
                show_alert=True,
            )
            return ACADEMIC_SUB_MENU
        if not await _announcement_owned_by_user(user_id, ann_id):
            await query.answer(
                "Not authorized to delete this announcement."
                if lang == "en" else
                "غير مصرح لك بحذف هذا الإعلان.",
                show_alert=True,
            )
            return ACADEMIC_SUB_MENU

        course_code = item.get("course_code", "")
        announcement_type = item.get("announcement_type", "general")
        telegram_ids = await asyncio.to_thread(_course_enrolled_telegram_ids_sync, course_code)
        deleted = await asyncio.to_thread(_delete_announcement_sync, ann_id, user_id)
        if not deleted:
            await query.answer(
                "Delete failed." if lang == "en" else "فشل الحذف.",
                show_alert=True,
            )
            return ACADEMIC_SUB_MENU

        await _broadcast_announcement_retraction(
            context.bot,
            course_code,
            telegram_ids,
            announcement_type=announcement_type,
        )
        notice = (
            "✅ Announcement deleted and students notified\\!"
            if lang == "en" else
            "✅ تم حذف الإعلان وإخطار الطلاب\\!"
        )
        await _show_student_announcements_list(query, context, user_id, lang, notice=notice)
        return ACADEMIC_SUB_MENU

    return ACADEMIC_SUB_MENU


# ---------- Professor Announcements (manage / undo drill-down) ----------

def _announcement_button_date(created_at: str | None) -> str:
    if not created_at:
        return "N/A"
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return str(created_at)[:10] if created_at else "N/A"


def _fetch_prof_course_announcements_sync(user_id: int, course_code: str) -> list:
    from app.db.database import db_instance

    prof = db_instance.professors.find_one({"telegram_id": user_id})
    if not prof:
        return []
    prof_id = prof.get("professor_id")
    cursor = db_instance.course_announcements.find({
        "professor_id": prof_id,
        "course_code": course_code,
        "is_deleted": {"$ne": True},
    }).sort("created_at", -1).limit(10)
    result = []
    for doc in cursor:
        formatted = dict(doc)
        formatted["id"] = str(formatted.pop("_id"))
        if "professor_name" not in formatted:
            formatted["professor_name"] = prof.get("name", "Professor")
        result.append(formatted)
    return result


def _prof_announcements_list_text(lang: str, course_code: str, notice: str | None = None) -> str:
    course = _md2(course_code)
    if lang == "ar":
        text = f"📢 *إعلاناتك الأخيرة للمقرر {course}:*"
    else:
        text = f"📢 *Your Recent Announcements:*\n\n📚 *Course:* {course}"
    if notice:
        text = f"{text}\n\n{notice}"
    return text


def _prof_announcements_list_keyboard(announcements: list, lang: str) -> InlineKeyboardMarkup:
    rows = []
    for a in announcements:
        ann_id = a.get("id")
        type_lbl = _announcement_type_button_label(a.get("announcement_type", "general"), lang)
        date_str = _announcement_button_date(a.get("created_at"))
        btn_text = f"📢 {type_lbl} - {date_str}"
        if len(btn_text) > 64:
            btn_text = btn_text[:61] + "…"
        rows.append([InlineKeyboardButton(btn_text, callback_data=f"proann_pick_{ann_id}")])
    back_lbl = "🔙 Back" if lang == "en" else "🔙 رجوع"
    rows.append([InlineKeyboardButton(back_lbl, callback_data="proann_course_back")])
    return InlineKeyboardMarkup(rows)


def _prof_announcement_detail_keyboard(lang: str, ann_id: str) -> InlineKeyboardMarkup:
    delete_lbl = "🗑 Delete Announcement" if lang == "en" else "🗑 حذف الإعلان"
    back_lbl = "🔙 Back to List" if lang == "en" else "🔙 العودة للقائمة"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(delete_lbl, callback_data=f"del_ann_{ann_id}")],
        [InlineKeyboardButton(back_lbl, callback_data="proann_back_list")],
    ])


def _prof_broadcast_success_keyboard(ann_id: str, lang: str) -> InlineKeyboardMarkup:
    undo_lbl = "🗑 Undo/Delete Announcement" if lang == "en" else "🗑 تراجع/حذف الإعلان"
    menu_lbl = "🔙 Back to Menu" if lang == "en" else "🔙 العودة للقائمة"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(undo_lbl, callback_data=f"del_ann_{ann_id}")],
        [InlineKeyboardButton(menu_lbl, callback_data="proann_prof_menu")],
    ])


def _prof_announcement_deleted_keyboard(lang: str, back_callback: str) -> InlineKeyboardMarkup:
    back_lbl = "🔙 Back" if lang == "en" else "🔙 رجوع"
    return InlineKeyboardMarkup([[InlineKeyboardButton(back_lbl, callback_data=back_callback)]])


def _prof_announcement_course_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup([
        ["📢 Manage Announcements"],
        ["➕ New Announcement"],
        ["🔙 Professor Menu"],
    ], resize_keyboard=True)


async def _show_prof_announcements_list(
    query,
    context,
    user_id: int,
    course_code: str,
    lang: str,
    notice: str | None = None,
) -> None:
    announcements = await asyncio.to_thread(
        _fetch_prof_course_announcements_sync, user_id, course_code,
    )
    context.user_data["prof_ann_course"] = course_code
    context.user_data["prof_announcements"] = announcements
    if not announcements:
        empty = (
            "📢 No announcements for this course yet."
            if lang == "en" else
            "📢 لا توجد إعلانات لهذا المقرر حتى الآن."
        )
        await query.message.edit_text(empty)
        return
    list_text = _prof_announcements_list_text(lang, course_code, notice=notice)
    try:
        await query.message.edit_text(
            list_text,
            reply_markup=_prof_announcements_list_keyboard(announcements, lang),
            parse_mode=_MD2,
        )
    except BadRequest as e:
        logging.error(f"prof announcements list markdown error: {e}")
        await query.message.edit_text(
            "Your Recent Announcements:" if lang == "en" else "إعلاناتك الأخيرة:",
            reply_markup=_prof_announcements_list_keyboard(announcements, lang),
        )


async def prof_announcements_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Professor announcement manage list, detail, undo/delete, and navigation."""
    query = update.callback_query
    await query.answer()
    data = query.data
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    if data == "proann_prof_menu":
        for k in ["announce_step", "announce_course", "announce_type", "prof_ann_delete_source"]:
            context.user_data.pop(k, None)
        try:
            await query.message.edit_text(
                "🔙 Returned to professor menu." if lang == "en" else "🔙 العودة لقائمة الأستاذ.",
            )
        except BadRequest:
            pass
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text="Professor Portal:" if lang == "en" else "بوابة الأستاذ:",
            reply_markup=get_professor_menu_keyboard(),
        )
        return PROF_MENU

    if data == "proann_back_list":
        course_code = context.user_data.get("prof_ann_course") or context.user_data.get("announce_course", "")
        if not course_code:
            await query.answer("Course not found.", show_alert=True)
            return PROF_ANNOUNCEMENT
        await _show_prof_announcements_list(query, context, user_id, course_code, lang)
        return PROF_ANNOUNCEMENT

    if data == "proann_course_back":
        course_code = context.user_data.get("prof_ann_course") or context.user_data.get("announce_course", "")
        context.user_data["announce_step"] = "course_menu"
        if course_code:
            context.user_data["announce_course"] = course_code
        try:
            await query.message.edit_text(
                f"📢 Course *{_md2(course_code)}* — use the keyboard below."
                if lang == "en" else
                f"📢 المقرر *{_md2(course_code)}* — استخدم لوحة المفاتيح أدناه.",
                parse_mode=_MD2,
            )
        except BadRequest:
            await query.message.edit_text(f"📢 Course {course_code}")
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text="Select an option:" if lang == "en" else "اختر خيارًا:",
            reply_markup=_prof_announcement_course_menu_keyboard(),
        )
        return PROF_ANNOUNCEMENT

    if data.startswith("proann_pick_"):
        ann_id = data.replace("proann_pick_", "")
        item = await asyncio.to_thread(_fetch_announcement_by_id_sync, ann_id)
        if not item:
            announcements = context.user_data.get("prof_announcements")
            item = next(
                (x for x in (announcements or []) if str(x.get("id")) == ann_id),
                None,
            )
        if not item:
            await query.answer(
                "Announcement not found." if lang == "en" else "الإعلان غير موجود.",
                show_alert=True,
            )
            return PROF_ANNOUNCEMENT
        context.user_data["prof_ann_delete_source"] = "detail"
        detail_text = _format_student_announcement_detail(item, lang)
        detail_kb = _prof_announcement_detail_keyboard(lang, ann_id)
        try:
            await query.message.edit_text(
                detail_text,
                reply_markup=detail_kb,
                parse_mode=_MD2,
            )
        except BadRequest as e:
            logging.error(f"proann_pick markdown error: {e}")
            await query.message.edit_text(
                item.get("message", ""),
                reply_markup=detail_kb,
            )
        return PROF_ANNOUNCEMENT

    if data.startswith("del_ann_"):
        ann_id = data.replace("del_ann_", "")
        item = await asyncio.to_thread(_fetch_announcement_by_id_sync, ann_id)
        if not item:
            await query.answer(
                "Announcement not found." if lang == "en" else "الإعلان غير موجود.",
                show_alert=True,
            )
            return PROF_MENU
        if not await _announcement_owned_by_user(user_id, ann_id):
            await query.answer(
                "Not authorized to delete this announcement."
                if lang == "en" else
                "غير مصرح لك بحذف هذا الإعلان.",
                show_alert=True,
            )
            return PROF_MENU

        course_code = item.get("course_code", "")
        delete_source = context.user_data.get("prof_ann_delete_source", "broadcast")
        telegram_ids = await asyncio.to_thread(_course_enrolled_telegram_ids_sync, course_code)
        deleted = await asyncio.to_thread(_delete_announcement_sync, ann_id, user_id)
        if not deleted:
            await query.answer(
                "Delete failed." if lang == "en" else "فشل الحذف.",
                show_alert=True,
            )
            return PROF_MENU

        await _broadcast_announcement_retraction(
            context.bot,
            course_code,
            telegram_ids,
            simple=True,
        )
        back_cb = "proann_back_list" if delete_source in ("detail", "list") else "proann_prof_menu"
        success_text = (
            "✅ Announcement successfully deleted/retracted\\."
            if lang == "en" else
            "✅ تم حذف/سحب الإعلان بنجاح\\."
        )
        try:
            await query.message.edit_text(
                success_text,
                reply_markup=_prof_announcement_deleted_keyboard(lang, back_cb),
                parse_mode=_MD2,
            )
        except BadRequest as e:
            logging.error(f"prof del_ann success markdown error: {e}")
            await query.message.edit_text(
                "✅ Announcement successfully deleted/retracted.",
                reply_markup=_prof_announcement_deleted_keyboard(lang, back_cb),
            )
        next_state = PROF_ANNOUNCEMENT if back_cb == "proann_back_list" else PROF_MENU
        return next_state

    return PROF_ANNOUNCEMENT


# ---------- Feature 10: Course Announcements ----------

async def prof_announcement_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show course picker for announcements."""
    user_id = update.effective_user.id
    try:
        from app.db.database import db_instance
        prof = db_instance.professors.find_one({"telegram_id": user_id})
        courses = prof.get("courses", []) if prof else []
        keyboard = [[c] for c in courses] + [["🔙 Professor Menu"]]
        await update.message.reply_text(
            "📢 **Course Announcements**\n\nSelect a course to send an announcement:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="Markdown"
        )
        context.user_data["announce_step"] = "choose_course"
        return PROF_ANNOUNCEMENT
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

async def prof_announcement_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Multi-step announcement: course → type → message → broadcast."""
    text = update.message.text.strip()
    user_id = update.effective_user.id

    if text == "🔙 Professor Menu":
        for k in [
            "announce_step", "announce_course", "announce_type",
            "prof_ann_course", "prof_ann_delete_source", "prof_announcements",
        ]:
            context.user_data.pop(k, None)
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    step = context.user_data.get("announce_step", "choose_course")

    if step == "choose_course":
        context.user_data["announce_course"] = text
        context.user_data["prof_ann_course"] = text
        context.user_data["announce_step"] = "course_menu"
        await update.message.reply_text(
            f"📢 Course **{text}** selected.\n\nWhat would you like to do?",
            reply_markup=_prof_announcement_course_menu_keyboard(),
            parse_mode="Markdown",
        )
        return PROF_ANNOUNCEMENT

    if step == "course_menu":
        course_code = context.user_data.get("announce_course", "")
        if text == "📢 Manage Announcements":
            lang = context.user_data.get("lang", "en")
            announcements = await asyncio.to_thread(
                _fetch_prof_course_announcements_sync, user_id, course_code,
            )
            context.user_data["prof_announcements"] = announcements
            context.user_data["prof_ann_delete_source"] = "list"
            if not announcements:
                await update.message.reply_text(
                    "📢 No announcements for this course yet."
                    if lang == "en" else
                    "📢 لا توجد إعلانات لهذا المقرر حتى الآن.",
                    reply_markup=_prof_announcement_course_menu_keyboard(),
                )
                return PROF_ANNOUNCEMENT
            list_text = _prof_announcements_list_text(lang, course_code)
            try:
                await update.message.reply_text(
                    list_text,
                    reply_markup=_prof_announcements_list_keyboard(announcements, lang),
                    parse_mode=_MD2,
                )
            except BadRequest as e:
                logging.error(f"prof manage announcements markdown error: {e}")
                await update.message.reply_text(
                    "Your Recent Announcements:",
                    reply_markup=_prof_announcements_list_keyboard(announcements, lang),
                )
            return PROF_ANNOUNCEMENT
        if text == "➕ New Announcement":
            context.user_data["announce_step"] = "type"
            keyboard = ReplyKeyboardMarkup([
                ["🚫 Lecture Cancelled", "🚫 Section Cancelled"],
                ["📣 General", "🚨 Urgent"],
                ["🔙 Professor Menu"],
            ], resize_keyboard=True)
            await update.message.reply_text(
                f"📢 Course **{course_code}** selected.\n\nSelect announcement **type**:",
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
            return PROF_ANNOUNCEMENT
        await update.message.reply_text(
            "Please use the menu buttons below.",
            reply_markup=_prof_announcement_course_menu_keyboard(),
        )
        return PROF_ANNOUNCEMENT

    if step == "type":
        type_map = {
            "🚫 Lecture Cancelled": "lecture_cancel",
            "🚫 Section Cancelled": "section_cancel",
            "📣 General": "general",
            "🚨 Urgent": "urgent"
        }
        announce_type = type_map.get(text, "general")
        context.user_data["announce_type"] = announce_type
        context.user_data["announce_step"] = "message"
        await update.message.reply_text(
            f"📢 Type: **{text}**\n\nNow enter the **announcement message** to broadcast to all enrolled students:",
            reply_markup=ReplyKeyboardMarkup([["🔙 Professor Menu"]], resize_keyboard=True),
            parse_mode="Markdown"
        )
        return PROF_ANNOUNCEMENT

    if step == "message":
        course_code = context.user_data.get("announce_course", "")
        announce_type = context.user_data.get("announce_type", "general")

        processing = await update.message.reply_text("📢 Broadcasting announcement to enrolled students...")
        try:
            prof = await get_professor_db_info(user_id)
            professor_name = (prof or {}).get("name") or "Professor"

            async with httpx.AsyncClient(timeout=30.0) as client:
                r = await client.post(f"{API_URL}/professor/send-announcement", json={
                    "telegram_id": user_id,
                    "course_code": course_code,
                    "announcement_type": announce_type,
                    "message": text
                })

            if r.status_code == 200:
                data = r.json()
                telegram_ids = data.get("enrolled_telegram_ids", [])

                type_emoji = {
                    "lecture_cancel": "🚫 Lecture Cancelled",
                    "section_cancel": "🚫 Section Cancelled",
                    "general": "📣 Announcement",
                    "urgent": "🚨 URGENT"
                }
                announcement_label = type_emoji.get(announce_type, "📢 Announcement")

                broadcast_msg = (
                    f"*{_md2(announcement_label)}*\n\n"
                    f"📚 Course: *{_md2(course_code)}*\n"
                    f"👨‍🏫 *{_md2(professor_name)}*\n\n"
                    f"{_md2(text)}"
                )

                sent_count = 0
                for tid in telegram_ids:
                    try:
                        if await safe_push_notification(
                            context.bot,
                            tid,
                            broadcast_msg,
                            parse_mode=_MD2,
                        ):
                            sent_count += 1
                    except Exception as br_err:
                        logging.warning(f"Could not broadcast announcement to {tid}: {br_err}")
                    await asyncio.sleep(0.05)

                target_count = data.get("target_student_count", len(telegram_ids))
                lang = context.user_data.get("lang", "en")
                announcement_id = data.get("announcement_id")
                context.user_data["prof_ann_course"] = course_code
                context.user_data["prof_ann_delete_source"] = "broadcast"
                success_kb = (
                    _prof_broadcast_success_keyboard(announcement_id, lang)
                    if announcement_id else None
                )
                try:
                    await processing.edit_text(
                        f"✅ *Announcement Broadcasted\\!*\n\n"
                        f"Type: *{_md2(announcement_label)}*\n"
                        f"Course: *{_md2(course_code)}*\n"
                        f"Professor: *{_md2(professor_name)}*\n"
                        f"Students reached: *{_md2(sent_count)}/{_md2(target_count)}*",
                        reply_markup=success_kb,
                        parse_mode=_MD2,
                    )
                except BadRequest as e:
                    logging.error(f"announcement success message markdown error: {e}")
                    await processing.edit_text(
                        f"✅ Announcement Broadcasted!\n\n"
                        f"Type: {announcement_label}\n"
                        f"Course: {course_code}\n"
                        f"Professor: {professor_name}\n"
                        f"Students reached: {sent_count}/{target_count}",
                        reply_markup=success_kb,
                    )
            else:
                detail = r.json().get("detail", "Failed to send announcement.")
                await processing.edit_text(f"❌ {detail}")
        except Exception as e:
            logging.error(f"Announcement broadcast error: {e}")
            await safe_edit(processing, user_friendly_error(e, lang=context.user_data.get("lang", "en")))

        for k in ["announce_step", "announce_type"]:
            context.user_data.pop(k, None)
        return PROF_MENU

    return PROF_ANNOUNCEMENT


# ---------- Callback handler for student assignment submission ----------

async def student_assignment_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle assignment list/detail navigation and submit callbacks."""
    query = update.callback_query
    await query.answer()
    data = query.data
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    if data == "stassign_back":
        await _show_student_assignment_list(query, context, user_id, lang)
        return ACADEMIC_SUB_MENU

    if data.startswith("stassign_pick_"):
        assign_id = data.replace("stassign_pick_", "")
        assignments = context.user_data.get("student_assignments")
        if not assignments:
            assignments = await _fetch_student_assignments(user_id)
            if assignments:
                context.user_data["student_assignments"] = assignments
        a = next(
            (x for x in (assignments or []) if str(x.get("id") or x.get("_id")) == assign_id),
            None,
        )
        if not a:
            await query.answer(
                "Assignment not found." if lang == "en" else "المهمة غير موجودة.",
                show_alert=True,
            )
            return ACADEMIC_SUB_MENU
        detail_text = _format_student_assignment_detail(a, lang)
        try:
            await query.message.edit_text(
                detail_text,
                reply_markup=_student_assignment_detail_keyboard(assign_id, lang),
                parse_mode=_MD2,
            )
        except BadRequest as e:
            logging.error(f"stassign_pick markdown error: {e}")
            title = a.get("title", "Untitled")
            await query.message.edit_text(
                f"{title}\n\n{a.get('description', '')}",
                reply_markup=_student_assignment_detail_keyboard(assign_id, lang),
            )
        return ACADEMIC_SUB_MENU

    if data.startswith("submit_assign_"):
        assignment_id = data.replace("submit_assign_", "")
        context.user_data["submitting_assignment_id"] = assignment_id
        await query.message.reply_text(
            "📤 **Submit Assignment**\n\nSend your assignment file now (PDF, Word, image, etc.).\n"
            "Tap **🔙 Cancel Submission** to abort."
            if lang == "en" else
            "📤 **تسليم المهمة**\n\nأرسل ملف المهمة الآن (PDF، Word، صورة، إلخ).\n"
            "اضغط **🔙 Cancel Submission** للإلغاء.",
            reply_markup=ReplyKeyboardMarkup([["🔙 Cancel Submission"]], resize_keyboard=True),
            parse_mode="Markdown",
        )
        return STUDENT_ASSIGNMENT_SUBMIT
    return ACADEMIC_SUB_MENU


async def student_submit_assignment_doc_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle file submission for an assignment."""
    user_id = update.effective_user.id
    lang = context.user_data.get("lang", "en")
    assignment_id = context.user_data.get("submitting_assignment_id")

    if update.message.text and "Cancel Submission" in update.message.text:
        context.user_data.pop("submitting_assignment_id", None)
        await update.message.reply_text(
            "Submission cancelled." if lang == "en" else "تم إلغاء التسليم.",
            reply_markup=get_academic_menu_keyboard(lang)
        )
        return ACADEMIC_SUB_MENU

    if not assignment_id:
        return ACADEMIC_SUB_MENU

    doc = update.message.document
    file_id = None
    file_name = None
    if doc:
        file_id = doc.file_id
        file_name = doc.file_name
    elif update.message.photo:
        photo = update.message.photo[-1]
        file_id = photo.file_id
        file_name = "submission_photo.jpg"

    if not file_id:
        await update.message.reply_text(
            "❌ Please send a file or photo to submit." if lang == "en" else "❌ يرجى إرسال ملف أو صورة للتسليم."
        )
        return STUDENT_ASSIGNMENT_SUBMIT

    processing = await update.message.reply_text(
        "📤 Submitting your assignment..." if lang == "en" else "📤 جاري تسليم مهمتك..."
    )
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{API_URL}/student/submit-assignment", json={
                "telegram_id": user_id,
                "assignment_id": assignment_id,
                "file_id": file_id,
                "file_name": file_name,
            })
        if r.status_code == 200:
            res = r.json()
            msg = f"✅ {res.get('message', 'Submitted successfully!')}"
        else:
            detail = r.json().get("detail", "Submission failed.")
            msg = f"❌ {detail}"
        await processing.edit_text(msg)
    except Exception as e:
        await safe_edit(processing, user_friendly_error(e, lang=context.user_data.get("lang", "en")))

    context.user_data.pop("submitting_assignment_id", None)
    await update.message.reply_text(
        "Returned to Academic Services." if lang == "en" else "العودة للخدمات الأكاديمية.",
        reply_markup=get_academic_menu_keyboard(lang),
    )
    return ACADEMIC_SUB_MENU


async def prof_assignment_submissions_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Professor: submissions list, view files, manual/AI grading."""
    query = update.callback_query
    data = query.data
    user_id = update.effective_user.id
    chat_id = query.message.chat_id

    try:
        await query.answer()
    except Exception:
        pass

    if data.startswith("assigndetail_"):
        assignment_id = data.replace("assigndetail_", "")
        try:
            await _send_assignment_details_to_prof(context, chat_id, user_id, assignment_id)
        except Exception as e:
            logging.error(f"assigndetail callback error: {e}")
            await query.message.reply_text("❌ Error loading assignment details.")
        return PROF_MENU

    if data.startswith("viewsub_"):
        submission_id = data.replace("viewsub_", "")
        try:
            await _send_student_submission_file(context, chat_id, user_id, submission_id)
        except Exception as e:
            logging.error(f"viewsub callback error: {e}")
            await query.message.reply_text("❌ Error sending student file.")
        return PROF_MENU

    if data.startswith("profsubs_"):
        assignment_id = data.replace("profsubs_", "")
        context.user_data["grading_assignment_id"] = assignment_id
        context.user_data.pop(_assignment_details_cache_key(assignment_id), None)
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(
                    f"{API_URL}/professor/{user_id}/assignment-submissions/{assignment_id}"
                )
            if r.status_code != 200:
                await query.message.reply_text("❌ Could not load submissions.")
                return PROF_MENU
            subs = r.json()
            if not subs:
                await query.message.reply_text("📭 No submissions yet for this assignment.")
                return PROF_MENU

            keyboard_rows = [
                [InlineKeyboardButton(
                    "📄 View Assignment Details",
                    callback_data=f"assigndetail_{assignment_id}",
                )]
            ]
            msg = "📋 *Submissions:*\n\n"
            for s in subs:
                sid = s.get("id")
                name = _md2(s.get("student_name", "Student"))
                grade = s.get("grade")
                grade_txt = f" — Grade: *{_md2(grade)}*" if grade is not None else " — Not graded"
                msg += f"• *{name}*{grade_txt}\n"
                keyboard_rows.append([InlineKeyboardButton(
                    f"📝 Review: {s.get('student_name', 'Student')[:18]}",
                    callback_data=f"gradesel_{sid}",
                )])
            await query.message.reply_text(
                msg,
                reply_markup=InlineKeyboardMarkup(keyboard_rows),
                parse_mode=_MD2,
            )
        except BadRequest as e:
            logging.error(f"profsubs markdown error: {e}")
            await query.message.reply_text("❌ Could not format submissions list.")
        except Exception as e:
            logging.error(f"profsubs callback error: {e}")
            await query.message.reply_text("❌ Error loading submissions.")
        return PROF_MENU

    if data.startswith("gradesel_"):
        submission_id = data.replace("gradesel_", "")
        context.user_data["grading_submission_id"] = submission_id
        assignment_id = context.user_data.get("grading_assignment_id")
        try:
            if assignment_id:
                await _send_assignment_details_to_prof(
                    context, chat_id, user_id, assignment_id
                )
            await query.message.reply_text(
                "Choose how to grade this submission:",
                reply_markup=_grading_options_keyboard(submission_id),
            )
        except Exception as e:
            logging.error(f"gradesel callback error: {e}")
            await query.message.reply_text("❌ Error opening grading options.")
        return PROF_MENU

    if data.startswith("grademanual_"):
        submission_id = data.replace("grademanual_", "")
        context.user_data["grading_submission_id"] = submission_id
        context.user_data.pop("awaiting_target_grade", None)
        assignment_id = context.user_data.get("grading_assignment_id")
        try:
            if assignment_id:
                await _send_assignment_details_to_prof(
                    context, chat_id, user_id, assignment_id
                )
            await _send_student_submission_file(context, chat_id, user_id, submission_id)
            await query.message.reply_text(
                "✏️ Enter the *grade* for this submission \\(0\\-100\\):",
                parse_mode=_MD2,
            )
        except BadRequest as e:
            logging.error(f"grademanual markdown error: {e}")
            await query.message.reply_text("❌ Could not format grading prompt. Enter a grade (0-100):")
        except Exception as e:
            logging.error(f"grademanual callback error: {e}")
            await query.message.reply_text("❌ Error preparing manual grading.")
        return PROF_GRADE_SUBMISSION

    if data.startswith("gradeaitarget_"):
        submission_id = data.replace("gradeaitarget_", "")
        context.user_data["grading_submission_id"] = submission_id
        context.user_data["awaiting_target_grade"] = True
        context.user_data["ai_grade_result_chat_id"] = query.message.chat_id
        context.user_data["ai_grade_result_message_id"] = query.message.message_id
        try:
            await query.message.reply_text(
                "🎯 Enter the *target grade* \\(0\\-100\\)\\. "
                "AI will regenerate feedback to justify this exact score:",
                parse_mode=_MD2,
            )
        except BadRequest:
            await query.message.reply_text(
                "🎯 Enter the target grade (0-100). "
                "AI will regenerate feedback to justify this exact score:"
            )
        return PROF_GRADE_SUBMISSION

    if data.startswith("gradeaiapply_"):
        submission_id = data.replace("gradeaiapply_", "")
        suggested = context.user_data.get("ai_suggested_grade")
        if suggested is None:
            await query.message.reply_text("❌ No AI grade in context. Run AI grading again.")
            return PROF_MENU
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(f"{API_URL}/professor/grade-submission", json={
                    "telegram_id": user_id,
                    "submission_id": submission_id,
                    "grade": suggested,
                    "grading_mode": "ai_assisted",
                })
            if r.status_code == 200:
                res = r.json()
                await query.message.reply_text(
                    f"✅ *AI grade applied: {_md2(suggested)}*\n"
                    f"Student: *{_md2(res.get('student_name', 'N/A'))}*\n"
                    f"📊 Excel updated\\.",
                    reply_markup=get_professor_menu_keyboard(),
                    parse_mode=_MD2,
                )
            else:
                await query.message.reply_text(f"❌ {r.json().get('detail', 'Failed.')}")
        except BadRequest as e:
            logging.error(f"gradeaiapply markdown error: {e}")
            await query.message.reply_text(
                f"✅ AI grade applied: {suggested}\nExcel updated.",
                reply_markup=get_professor_menu_keyboard(),
            )
        except Exception as e:
            logging.error(f"gradeaiapply callback error: {e}")
            await safe_send_text(
                query.message.reply_text,
                user_friendly_error(e, lang=context.user_data.get("lang", "en")),
            )
        for k in ["grading_submission_id", "grading_assignment_id", "ai_suggested_grade", "ai_review_text"]:
            context.user_data.pop(k, None)
        _clear_assignment_details_cache(context)
        return PROF_MENU

    if data.startswith("gradeai_"):
        submission_id = data.replace("gradeai_", "")
        context.user_data.pop("awaiting_target_grade", None)
        assignment_id = context.user_data.get("grading_assignment_id")
        if not assignment_id:
            await query.message.reply_text("❌ Assignment context lost. Re-open submissions.")
            return PROF_MENU
        processing = await query.message.reply_text("🤖 AI is evaluating the submission...")
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                r = await client.post(f"{API_URL}/professor/ai-grade-submission", json={
                    "telegram_id": user_id,
                    "assignment_id": assignment_id,
                    "submission_id": submission_id,
                })
            await processing.delete()
            if r.status_code != 200:
                await query.message.reply_text(f"❌ {r.json().get('detail', 'AI grading failed.')}")
                return PROF_MENU
            result = r.json()
            suggested = result.get("suggested_grade", 0)
            review = result.get("review", "")
            await _send_ai_grade_result(
                context,
                submission_id,
                suggested,
                review,
                send_fn=lambda msg, **kw: query.message.reply_text(msg, **kw),
            )
        except BadRequest as e:
            logging.error(f"gradeai markdown error: {e}")
            try:
                await processing.delete()
            except Exception:
                pass
            suggested = context.user_data.get("ai_suggested_grade", 0)
            review = context.user_data.get("ai_review_text", "")
            await _send_ai_grade_result(
                context,
                submission_id,
                suggested,
                review,
                send_fn=lambda msg, **kw: query.message.reply_text(msg, **kw),
            )
        except Exception as e:
            logging.error(f"gradeai error: {e}")
            try:
                await processing.delete()
            except Exception:
                pass
            await query.message.reply_text(f"❌ AI error: {e}")
        return PROF_MENU

    return PROF_MENU


async def prof_grade_submission_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Professor enters numeric grade or target grade for AI regeneration."""
    text = update.message.text.strip()
    user_id = update.effective_user.id
    submission_id = context.user_data.get("grading_submission_id")

    if text == "🔙 Professor Menu":
        context.user_data.pop("grading_submission_id", None)
        context.user_data.pop("grading_assignment_id", None)
        context.user_data.pop("awaiting_target_grade", None)
        await update.message.reply_text("Cancelled.", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU

    if context.user_data.get("awaiting_target_grade"):
        if not submission_id:
            context.user_data.pop("awaiting_target_grade", None)
            return PROF_MENU
        try:
            target_grade = float(text)
            if target_grade < 0 or target_grade > 100:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a valid number between 0 and 100.")
            return PROF_GRADE_SUBMISSION

        assignment_id = context.user_data.get("grading_assignment_id")
        if not assignment_id:
            context.user_data.pop("awaiting_target_grade", None)
            await update.message.reply_text(
                "❌ Assignment context lost. Re-open submissions.",
                reply_markup=get_professor_menu_keyboard(),
            )
            return PROF_MENU

        processing = await update.message.reply_text(
            f"🤖 Regenerating AI feedback for target grade {target_grade}..."
        )
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                r = await client.post(f"{API_URL}/professor/ai-grade-submission", json={
                    "telegram_id": user_id,
                    "assignment_id": assignment_id,
                    "submission_id": submission_id,
                    "target_grade": target_grade,
                })
            await processing.delete()
            if r.status_code != 200:
                detail = r.json().get("detail", "AI regeneration failed.")
                await update.message.reply_text(f"❌ {detail}")
                return PROF_GRADE_SUBMISSION
            result = r.json()
            suggested = result.get("suggested_grade", target_grade)
            review = result.get("review", "")
            context.user_data.pop("awaiting_target_grade", None)
            await _send_ai_grade_result(
                context,
                submission_id,
                suggested,
                review,
                bot=context.bot,
                edit_chat_id=context.user_data.get("ai_grade_result_chat_id"),
                edit_message_id=context.user_data.get("ai_grade_result_message_id"),
                send_fn=lambda msg, **kw: update.message.reply_text(msg, **kw),
            )
        except Exception as e:
            logging.error(f"target grade AI error: {e}")
            try:
                await processing.delete()
            except Exception:
                pass
            await update.message.reply_text(f"❌ AI error: {e}")
        return PROF_MENU

    if not submission_id:
        return PROF_MENU

    try:
        grade = float(text)
        if grade < 0 or grade > 100:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Enter a valid number between 0 and 100.")
        return PROF_GRADE_SUBMISSION

    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{API_URL}/professor/grade-submission", json={
                "telegram_id": user_id,
                "submission_id": submission_id,
                "grade": grade,
                "grading_mode": "manual",
            })
        if r.status_code == 200:
            data = r.json()
            try:
                await update.message.reply_text(
                    f"✅ *Graded\\!*\n\n"
                    f"Student: *{_md2(data.get('student_name', 'N/A'))}*\n"
                    f"Course: *{_md2(data.get('course_code', 'N/A'))}*\n"
                    f"Grade: *{_md2(grade)}*\n\n"
                    f"📊 Excel *Assignment Score* column updated\\.",
                    reply_markup=get_professor_menu_keyboard(),
                    parse_mode=_MD2,
                )
            except BadRequest as e:
                logging.error(f"grade submission markdown error: {e}")
                await update.message.reply_text(
                    f"✅ Graded!\n\n"
                    f"Student: {data.get('student_name', 'N/A')}\n"
                    f"Course: {data.get('course_code', 'N/A')}\n"
                    f"Grade: {grade}\n\n"
                    f"Excel Assignment Score column updated.",
                    reply_markup=get_professor_menu_keyboard(),
                )
        else:
            await update.message.reply_text(
                f"❌ {r.json().get('detail', 'Grading failed.')}",
                reply_markup=get_professor_menu_keyboard(),
            )
    except Exception as e:
        await safe_reply(update, user_friendly_error(e, lang=context.user_data.get("lang", "en")), reply_markup=get_professor_menu_keyboard())

    context.user_data.pop("grading_submission_id", None)
    context.user_data.pop("grading_assignment_id", None)
    context.user_data.pop("ai_suggested_grade", None)
    context.user_data.pop("ai_review_text", None)
    _clear_assignment_details_cache(context)
    return PROF_MENU


async def student_document_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Route student document uploads to assignment submit or PDF QA."""
    if context.user_data.get("submitting_assignment_id"):
        return await student_submit_assignment_doc_handler(update, context)
    return await pdf_upload_handler(update, context)


# --- General Actions ---


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    await update.message.reply_text(
        "Operation cancelled." if lang == 'en' else "تم إلغاء العملية.", 
        reply_markup=get_main_menu_keyboard(lang)
    )
    return ConversationHandler.END

async def clear_chat_soft(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    current_msg_id = update.message.message_id
    
    # 1. Visual soft clear: Attempt to delete the last 20 messages in the chat
    deleted_count = 0
    for m_id in range(current_msg_id, max(1, current_msg_id - 20), -1):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=m_id)
            deleted_count += 1
        except Exception:
            pass

    # 2. Logic soft clear: Clear temporary conversation parameters from user_data & clear session history
    lang = context.user_data.get('lang', 'en')
    preserved_keys = {'lang', 'student_logged_in', 'prof_logged_in'}
    keys_to_delete = [k for k in context.user_data if k not in preserved_keys]
    for k in keys_to_delete:
        context.user_data.pop(k, None)
    try:
        from app.ml.pdf_qa import clear_session_history
        clear_session_history(user_id)
    except Exception as shex:
        logger.warning(f"Failed to clear session history: {shex}")


    # 3. Determine the user's role and send the corresponding clean menu
    student = await get_student_db_info(user_id)
    if student:
        context.user_data['lang'] = student.get('language_pref', 'en')
        msg = (
            "🧹 **Chat Soft Cleared!**\nStarted a clean new chat session (Student menu opened)."
            if lang == "en" else
            "🧹 **تم تنظيف المحادثة جزئياً!**\nتم بدء جلسة محادثة جديدة نظيفة (تفعيل قائمة الطالب)."
        )
        await context.bot.send_message(
            chat_id=chat_id, 
            text=msg, 
            reply_markup=get_main_menu_keyboard(context.user_data['lang']),
            parse_mode="Markdown"
        )
        return MAIN_MENU

    prof = await get_professor_db_info(user_id)
    if prof:
        msg = (
            "🧹 **Chat Soft Cleared!**\nStarted a clean new chat session (Faculty menu opened)."
            if lang == "en" else
            "🧹 **تم تنظيف المحادثة جزئياً!**\nتم بدء جلسة محادثة جديدة نظيفة (تفعيل قائمة الأستاذ)."
        )
        await context.bot.send_message(
            chat_id=chat_id, 
            text=msg, 
            reply_markup=get_professor_menu_keyboard(),
            parse_mode="Markdown"
        )
        return PROF_MENU

    msg = (
        "🧹 **Chat Soft Cleared!**\nStarted a clean new session."
        if lang == "en" else
        "🧹 **تم تنظيف المحادثة جزئياً!**\nتم بدء جلسة جديدة نظيفة."
    )
    await context.bot.send_message(chat_id=chat_id, text=msg, reply_markup=ReplyKeyboardRemove(), parse_mode="Markdown")
    await start(update, context)
    return ConversationHandler.END

async def clear_chat_hard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    current_msg_id = update.message.message_id
    lang = context.user_data.get('lang', 'en')
    
    # 1. Visual hard clear: Attempt to delete the last 100 messages in the chat
    deleted_count = 0
    for m_id in range(current_msg_id, max(1, current_msg_id - 100), -1):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=m_id)
            deleted_count += 1
        except Exception:
            pass

    # 2. Logic hard clear: Log out and remove database associations for this telegram_id
    async with httpx.AsyncClient() as client:
        try:
            await client.post(f"{API_URL}/auth/logout", json={"telegram_id": user_id})
        except Exception:
            pass

    # Wipe telegram_id from database
    try:
        from app.db.database import db_instance
        db_instance.students.update_many({"telegram_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
        db_instance.students.update_many({"telegram_chat_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
        db_instance.professors.update_many({"telegram_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
        db_instance.professors.update_many({"telegram_chat_id": user_id}, {"$set": {"telegram_id": None, "telegram_chat_id": None}})
    except Exception as e:
        logging.error(f"Error unlinking during hard clear: {e}")

    # 3. Completely clear user_data cache and session history
    try:
        from app.ml.pdf_qa import clear_session_history
        clear_session_history(user_id)
    except Exception as shex:
        logger.warning(f"Failed to clear session history: {shex}")
    context.user_data.clear()


    # 4. Notify user and reset to clean start
    msg = (
        "💥 **Chat Hard Cleared!**\nLogged out from all sessions and unlinked Telegram account. All settings reset."
        if lang == "en" else
        "💥 **تم تنظيف المحادثة بالكامل!**\nتم تسجيل الخروج وإلغاء ربط الحساب بالكامل وحذف جميع الإعدادات المحلية."
    )
    await context.bot.send_message(
        chat_id=chat_id, 
        text=msg, 
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )
    
    await start(update, context)
    return ConversationHandler.END

async def clear_all_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    from app.ml.pdf_qa import clear_all_history, clear_session_history
    clear_all_history(user_id)
    clear_session_history(user_id)
    await update.message.reply_text("🗑️ تم مسح ذاكرة المحادثة بالكامل. البوت الآن جاهز لموضوع جديد.")
    in_study_mode = 'study_courses_list' in context.user_data
    return STUDY_MODE if in_study_mode else MAIN_MENU

async def clear_last_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    from app.ml.pdf_qa import clear_last_qa
    success = clear_last_qa(user_id)
    if success:
        await update.message.reply_text("⏪ تم مسح آخر سؤال وإجابة من الذاكرة.")
    else:
        await update.message.reply_text("⚠️ لا يوجد أسئلة سابقة في الذاكرة لمسحها.")
    in_study_mode = 'study_courses_list' in context.user_data
    return STUDY_MODE if in_study_mode else MAIN_MENU

HELP_TEXT_EN = (
    "❓ **الأسئلة الشائعة ودليل استخدام البوت**\n\n"
    "أهلاً بك في الدليل السريع لاستخدام البوت! إليك كل الأوامر والخدمات المتاحة لك:\n\n"
    "🔐 **أوامر الحساب والتسجيل:**\n"
    "• `/start` - بدء تشغيل البوت واختيار اللغة.\n"
    "• `/login` - تسجيل الدخول الأكاديمي (للطلاب والدكاترة).\n"
    "• `/logout` - تسجيل الخروج ومسح بيانات الجلسة.\n\n"
    "🎓 **خدمات الطالب الأساسية (القائمة الرئيسية):**\n"
    "• 📑 **وضع الدراسة (Interactive Quiz):** لتوليد اختبارات تفاعلية ذكية بناءً على موادك الدراسية المسجلة.\n"
    "• 📊 **نتائج وعلامات المواد:** لعرض درجاتك الأكاديمية الحالية وتراكمي التقدير.\n"
    "• 📅 **الجدول الدراسي:** لعرض مواعيد المحاضرات والسكاشن الخاصة بك.\n\n"
    "🏛️ **خدمات شؤون الطلاب والكلية (الميزات المضافة حديثاً):**\n"
    "• 👨🏫 **دليل أعضاء هيئة التدريس:** للبحث عن مكاتب أعضاء هيئة التدريس وساعاتهم المكتبية.\n"
    "• ⚽ **الأنشطة الطلابية:** لاستكشاف الأسر، النوادي التقنية، والأنشطة الرياضية بالكلية.\n"
    "• 📚 **الماتريال والمحاضرات:** لتصفح وتحميل ملفات المواد (مقسمة حسب السنين الدراسية).\n"
    "• 📜 **لائحة الكلية والمتطلبات:** للاستفسار عن شروط الغياب والحرمان، أو لمعرفة متطلبات المواد (المواد التي تفتح مواد أخرى بناءً على لائحة 2020).\n\n"
    "💡 *ملحوظة:* يمكنك في أي وقت كتابة سؤالك بالعامية مباشرة للبوت (مثل: 'إيه متطلبات مادة الشبكات؟') وسيقوم المستشار الأكاديمي الذكي بالرد عليك فوراً بناءً على اللائحة الرسمية!"
)

HELP_TEXT_AR = HELP_TEXT_EN

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from app.services.telegram_session import ensure_professor_session, ensure_student_session

    user_id = update.effective_user.id
    await ensure_student_session(context, user_id)
    await ensure_professor_session(context, user_id)
    lang = context.user_data.get('lang', 'en')
    text = HELP_TEXT_AR if lang == 'ar' else HELP_TEXT_EN
    await update.message.reply_text(text, parse_mode='Markdown')
    in_study_mode = 'study_courses_list' in context.user_data
    in_pdf_qa = context.user_data.get('in_pdf_qa')
    if in_study_mode:
        return STUDY_MODE
    elif in_pdf_qa:
        return PDF_QA
    student_logged_in = await get_student_db_info(update.effective_user.id)
    if student_logged_in:
        return MAIN_MENU
    prof_logged_in = await get_professor_db_info(update.effective_user.id)
    if prof_logged_in:
        return PROF_MENU
    return ConversationHandler.END

# --- PDF QA Feature Handlers ---

async def pdf_upload_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')

    if context.user_data.get("submitting_assignment_id"):
        return await student_submit_assignment_doc_handler(update, context)
    
    logger.info(f"Student {user_id} initiated PDF upload.")
    
    # Check if student is logged in (restore session from MongoDB after restart)
    from app.services.telegram_session import ensure_student_session

    student = await ensure_student_session(context, user_id)
    if not student:
        logger.warning(f"Student {user_id} attempted PDF upload without login.")
        await update.message.reply_text(
            "❌ You must be logged in as a student to upload documents.\nType /login to authenticate."
            if lang == "en" else
            "❌ يجب عليك تسجيل الدخول كطالب أولاً لرفع الملفات.\nاكتب /login لبدء التحقق."
        )
        return ConversationHandler.END
        
    doc = update.message.document
    if not doc:
        logger.warning(f"Student {user_id} sent a message without a document in PDF upload handler.")
        await update.message.reply_text("❌ No document received.")
        return MAIN_MENU
        
    if not doc.file_name.lower().endswith('.pdf'):
        logger.warning(f"Student {user_id} uploaded a non-PDF file: {doc.file_name}")
        await update.message.reply_text(
            "❌ Only PDF documents are supported for QA analysis."
            if lang == "en" else
            "❌ يدعم النظام ملفات PDF فقط للتحليل والإجابة."
        )
        return MAIN_MENU if not context.user_data.get('in_pdf_qa') else PDF_QA
        
    processing_msg = await update.message.reply_text(
        "📄 Preparing your document…"
        if lang == "en"
        else "📄 جاري تجهيز الملف…"
    )
    
    try:
        # Get file from telegram
        file = await doc.get_file()
        
        # Temporary folder in the workspace
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_dir = os.path.join(base_dir, "temp_pdf")
        os.makedirs(temp_dir, exist_ok=True)
        file_path = os.path.join(temp_dir, f"{user_id}_{doc.file_name}")
        
        logger.info(f"Saving PDF to temporary path: {file_path}")
        # Download to disk
        await file.download_to_drive(file_path)
        logger.info(f"PDF downloaded successfully. Starting index processing...")
        
        # Process PDF
        from app.ml.pdf_qa import process_pdf_for_student
        chunk_count = await process_pdf_for_student(file_path, user_id)
        logger.info(f"PDF processed for student {user_id} ({chunk_count} segments).")
        
        # Clean up temp file
        if os.path.exists(file_path):
            os.remove(file_path)
            
        context.user_data['in_pdf_qa'] = True
        
        success_msg = (
            "✅ *Your document is ready!*\n\n"
            "💬 Ask any question about this PDF.\n"
            "🔙 Press the button below or type `/exit_pdf` to return to the main menu."
            if lang == "en"
            else
            "✅ *تم تجهيز الملف بنجاح!*\n\n"
            "💬 اكتب أي سؤال حول محتوى الملف.\n"
            "🔙 اضغط الزر أدناه أو اكتب `/exit_pdf` للرجوع للقائمة الرئيسية."
        )
        await safe_edit(processing_msg, success_msg, parse_mode="Markdown")
        
        await update.message.reply_text(
            "📚 PDF Q&A is active." if lang == "en" else "📚 تم تفعيل وضع الأسئلة والأجوبة.",
            reply_markup=get_pdf_qa_keyboard(lang)
        )
        return PDF_QA
        
    except Exception as e:
        logging.error(f"Error processing PDF: {e}", exc_info=True)
        await safe_edit(
            processing_msg,
            user_friendly_error(e, lang=lang, context="pdf_upload"),
        )
        return MAIN_MENU

async def pdf_qa_question_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    text = update.message.text.strip()
    
    print(f"[LOG] Received Question: {text}")
    
    if text in ["🔙 Exit PDF QA", "🔙 الخروج من الأسئلة والأجوبة", "/exit_pdf"]:
        return await exit_pdf_qa(update, context)
        
    # Visual typing cue
    await update.message.reply_chat_action(action="typing")
    
    from app.ml.pdf_qa import ask_pdf_question
    
    try:
        answer = await ask_pdf_question(user_id, text)
        from app.services.telegram_quiz_delivery import send_quiz_polls_from_llm_text

        polls_sent = await send_quiz_polls_from_llm_text(
            update, context, answer, lang=lang,
        )
        if not polls_sent:
            await send_long_message(update, answer, parse_mode="Markdown")
    except Exception as e:
        logging.error(f"PDF QA question error: {e}", exc_info=True)
        await safe_reply(
            update,
            user_friendly_error(e, lang=lang, context="pdf_question"),
        )
        
    return PDF_QA

async def exit_pdf_qa(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    
    # Clear index directory and conversation history
    from app.ml.pdf_qa import clear_all_student_data
    clear_all_student_data(user_id)
    
    context.user_data.pop('in_pdf_qa', None)
    
    msg = (
        "🔙 *Exited document Q&A.*\nBack to the main menu."
        if lang == "en"
        else "🔙 *تم الخروج من وضع الأسئلة والأجوبة.*\nالعودة للقائمة الرئيسية."
    )
    await safe_reply(
        update,
        msg,
        reply_markup=get_main_menu_keyboard(lang),
        parse_mode="Markdown",
    )
    return MAIN_MENU


async def my_academic_chart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    
    student = await get_student_db_info(user_id)
    if not student:
        await update.message.reply_text(
            "❌ You must be logged in to view your academic chart.\nType /login to authenticate."
            if lang == "en" else
            "❌ يجب تسجيل الدخول أولاً لعرض الرسم البياني الأكاديمي الخاص بك.\nاكتب /login لبدء التحقق."
        )
        return MAIN_MENU if context.user_data.get('lang') else ConversationHandler.END
        
    await update.message.reply_chat_action(action="upload_photo")
    
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{API_URL}/student/{user_id}/academic-chart")
            
        if r.status_code == 200:
            photo_bytes = io.BytesIO(r.content)
            photo_bytes.name = "academic_chart.png"
            
            caption = (
                "📈 **Your Academic Performance Chart**\n"
                "Here is a visual summary of your GPA history and current course grades."
                if lang == "en" else
                "📈 **الرسم البياني للأداء الأكاديمي الخاص بك**\n"
                "هذا ملخص مرئي لمعدلك التراكمي التاريخي ودرجاتك في المقررات الحالية."
            )
            await update.message.reply_photo(photo=photo_bytes, caption=caption, parse_mode="Markdown")
        else:
            err = r.json().get('detail', 'Could not generate chart.')
            await safe_reply(update, api_detail_message(err, lang=lang))
    except Exception as e:
        logging.error(f"Error getting academic chart: {e}")
        await safe_reply(update, user_friendly_error(e, lang=lang))
        
    return MAIN_MENU


# ---------- Student Materials: 3-level drill-down menu (mat_* callbacks) ----------

_MAT_CB_MAX_BYTES = 64


def _mat_cb(*parts: str) -> str:
    """Build callback_data staying within Telegram's 64-byte limit."""
    data = ":".join(parts)
    if len(data.encode("utf-8")) <= _MAT_CB_MAX_BYTES:
        return data
    raise ValueError(f"callback_data exceeds 64 bytes: {data!r}")


def _fetch_student_materials_grouped(student):
    """Return (course_codes_with_materials, grouped[course][category] -> [docs])."""
    from collections import defaultdict
    from app.db.database import db_instance

    enrollments = list(db_instance.enrollments.find({"student_id": student["student_id"]}))
    course_ids = [e["course_id"] for e in enrollments]
    courses = list(db_instance.courses.find({"course_id": {"$in": course_ids}}))
    course_codes = [c["course_code"] for c in courses if c.get("course_code")]

    materials = list(db_instance.course_materials.find({
        "$or": [
            {"course_name": {"$in": course_codes}},
            {"course_code": {"$in": course_codes}},
        ]
    }))
    if not materials:
        materials = list(db_instance.materials.find({
            "$or": [
                {"course_name": {"$in": course_codes}},
                {"course_code": {"$in": course_codes}},
            ]
        }))
    grouped = defaultdict(lambda: defaultdict(list))
    for m in materials:
        course_key = m.get("course_code") or m.get("course_name")
        if not course_key:
            continue
        grouped[course_key][m.get("category", "General")].append(m)
    return sorted(grouped.keys()), grouped


def _materials_courses_keyboard(course_codes, lang="en"):
    rows = [[InlineKeyboardButton(c, callback_data=_mat_cb("mat_crs", c))] for c in course_codes]
    return InlineKeyboardMarkup(rows)


def _materials_categories_keyboard(course_code, grouped, lang="en"):
    categories = sorted(grouped.get(course_code, {}).keys())
    rows = []
    for i, cat in enumerate(categories):
        try:
            cb = _mat_cb("mat_cat", course_code, cat)
        except ValueError:
            cb = _mat_cb("mat_cat", course_code, f"i{i}")
        label = f"{_category_emoji(cat)} {cat}"
        rows.append([InlineKeyboardButton(label, callback_data=cb)])
    back = "🔙 Back to Courses" if lang == "en" else "🔙 رجوع للمقررات"
    rows.append([InlineKeyboardButton(back, callback_data="mat_back:crs")])
    return InlineKeyboardMarkup(rows)


def _materials_files_keyboard(course_code, category, items, lang="en"):
    rows = []
    for i, item in enumerate(items, 1):
        mat_id = str(item["_id"])
        label = _short_file_label(item.get("file_name") or item.get("filename", ""), i, lang)
        rows.append([InlineKeyboardButton(
            f"📥 {label}",
            callback_data=_mat_cb("mat_file", mat_id)
        )])
    back = "🔙 Back to Categories" if lang == "en" else "🔙 رجوع للتصنيفات"
    rows.append([InlineKeyboardButton(back, callback_data=_mat_cb("mat_back", "cat", course_code))])
    return InlineKeyboardMarkup(rows)


def _resolve_category_from_callback(course_code, cat_part, grouped):
    """Resolve category name from callback segment (plain name or index iN)."""
    if cat_part.startswith("i") and cat_part[1:].isdigit():
        categories = sorted(grouped.get(course_code, {}).keys())
        idx = int(cat_part[1:])
        if 0 <= idx < len(categories):
            return categories[idx]
        return None
    return cat_part


async def _send_material_file(query, context, mat_id: str, lang="en"):
    """Fetch material from DB and send the file to the student chat."""
    from app.db.database import db_instance
    from bson.objectid import ObjectId
    import os

    try:
        material = db_instance.course_materials.find_one({"_id": ObjectId(mat_id)})
    except Exception:
        material = db_instance.course_materials.find_one({"file_id": mat_id})

    if not material:
        await query.message.reply_text(
            "❌ File not found." if lang == "en" else "❌ الملف غير موجود."
        )
        return

    file_path = material.get("file_path")
    display_name = material.get("file_name") or material.get("filename") or "material"

    try:
        if file_path and os.path.exists(file_path):
            with open(file_path, "rb") as f:
                await context.bot.send_document(
                    chat_id=query.message.chat_id,
                    document=f,
                    filename=display_name,
                )
        elif material.get("file_id"):
            await context.bot.send_document(
                chat_id=query.message.chat_id,
                document=material["file_id"],
                filename=display_name,
            )
        else:
            await query.message.reply_text(
                "❌ File temporarily unavailable."
                if lang == "en" else "❌ الملف غير متاح حالياً."
            )
    except Exception as e:
        logging.error(f"Error sending material file {mat_id}: {e}")
        await query.message.reply_text(
            "❌ Could not send file." if lang == "en" else "❌ تعذر إرسال الملف."
        )


async def student_materials_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle mat_* inline navigation: courses → categories → files → download."""
    query = update.callback_query
    await query.answer()
    data = query.data
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    from app.db.database import db_instance
    student = db_instance.students.find_one({"telegram_id": user_id})
    if not student:
        await query.message.reply_text(
            "❌ You must be logged in." if lang == "en" else "❌ يجب تسجيل الدخول أولاً."
        )
        return

    course_codes, grouped = _fetch_student_materials_grouped(student)

    # Level 1 — back to courses
    if data == "mat_back:crs":
        if not course_codes:
            await query.edit_message_text(
                "📚 No materials available." if lang == "en" else "📚 لا توجد مواد متاحة."
            )
            return
        text = "Please select a course:" if lang == "en" else "يرجى اختيار المقرر:"
        await query.edit_message_text(text, reply_markup=_materials_courses_keyboard(course_codes, lang))
        return

    # Level 2 — back to categories for a course
    if data.startswith("mat_back:cat:"):
        course_code = data[len("mat_back:cat:"):]
        if course_code not in grouped:
            await query.edit_message_text(
                "❌ Course not found." if lang == "en" else "❌ المقرر غير موجود."
            )
            return
        text = (
            f"Course **{course_code}** Materials. Select category:"
            if lang == "en" else
            f"مواد **{course_code}**. اختر التصنيف:"
        )
        await query.edit_message_text(
            text,
            reply_markup=_materials_categories_keyboard(course_code, grouped, lang),
            parse_mode="Markdown",
        )
        return

    # Level 1 → Level 2: course selected
    if data.startswith("mat_crs:"):
        course_code = data[len("mat_crs:"):]
        if course_code not in grouped:
            await query.edit_message_text(
                "❌ No materials for this course." if lang == "en" else "❌ لا توجد مواد لهذا المقرر."
            )
            return
        text = (
            f"Course **{course_code}** Materials. Select category:"
            if lang == "en" else
            f"مواد **{course_code}**. اختر التصنيف:"
        )
        await query.edit_message_text(
            text,
            reply_markup=_materials_categories_keyboard(course_code, grouped, lang),
            parse_mode="Markdown",
        )
        return

    # Level 2 → Level 3: category selected
    if data.startswith("mat_cat:"):
        payload = data[len("mat_cat:"):]
        if ":" not in payload:
            return
        course_code, cat_part = payload.split(":", 1)
        category = _resolve_category_from_callback(course_code, cat_part, grouped)
        if not category or course_code not in grouped:
            await query.edit_message_text(
                "❌ Category not found." if lang == "en" else "❌ التصنيف غير موجود."
            )
            return
        items = grouped[course_code][category]
        text = "Select a file to download:" if lang == "en" else "اختر ملفاً للتحميل:"
        await query.edit_message_text(
            text,
            reply_markup=_materials_files_keyboard(course_code, category, items, lang),
        )
        return

    # Level 3 action: send file (keep menu message; file sent separately)
    if data.startswith("mat_file:"):
        mat_id = data[len("mat_file:"):]
        await _send_material_file(query, context, mat_id, lang)
        return


async def get_materials(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    
    from app.db.database import db_instance
    student = db_instance.students.find_one({"telegram_id": user_id})
    if not student:
        await update.message.reply_text(
            "❌ You must be logged in as a student to download materials."
            if lang == "en" else
            "❌ يجب عليك تسجيل الدخول كطالب أولاً لتحميل المواد الدراسية."
        )
        return MAIN_MENU if context.user_data.get('lang') else ConversationHandler.END
        
    try:
        course_codes, grouped = _fetch_student_materials_grouped(student)
        
        if not course_codes:
            await update.message.reply_text(
                "📚 No materials are currently available for your enrolled courses."
                if lang == "en" else
                "📚 لا توجد مواد دراسية متوفرة لمقرراتك المسجلة حالياً."
            )
            return ACADEMIC_SUB_MENU

        text = "Please select a course:" if lang == "en" else "يرجى اختيار المقرر:"
        await update.message.reply_text(
            text,
            reply_markup=_materials_courses_keyboard(course_codes, lang),
        )
    except Exception as e:
        logging.error(f"Error in get_materials: {e}")
        await update.message.reply_text("Service connection error.")
        
    return ACADEMIC_SUB_MENU


async def prof_upload_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if text == "🔙 Professor Menu":
        await update.message.reply_text("Back to Portal:", reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
    
    context.user_data['upload_course_code'] = text
    
    await update.message.reply_text(
        f"Selected course: **{text}**\n\n"
        "Please upload/send the PDF document containing study materials for this course:",
        parse_mode="Markdown"
    )
    return PROF_UPLOAD_DOC


async def prof_upload_doc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    course_code = context.user_data.get('upload_course_code')
    
    logger.info(f"Professor {user_id} upload document handler invoked. Course code: {course_code}")
    doc = update.message.document
    if not doc:
        logger.warning(f"Professor {user_id} did not send a valid document.")
        await update.message.reply_text("❌ Please send a valid document file (PDF).")
        return PROF_UPLOAD_DOC
        
    if not doc.file_name.lower().endswith('.pdf'):
        logger.warning(f"Professor {user_id} uploaded non-PDF document: {doc.file_name}")
        await update.message.reply_text("❌ Only PDF documents are supported for course materials.")
        return PROF_UPLOAD_DOC
        
    processing_msg = await update.message.reply_text("📄 Uploading course material…")
    
    try:
        file = await doc.get_file()
        
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_dir = os.path.join(base_dir, "temp_pdf")
        os.makedirs(temp_dir, exist_ok=True)
        file_path = os.path.join(temp_dir, f"course_{course_code}_{doc.file_name}")
        
        logger.info(f"Saving course PDF to temporary path: {file_path}")
        await file.download_to_drive(file_path)
        logger.info(f"Course PDF downloaded successfully. Starting index processing...")
        
        # Index PDF for course
        from app.ml.pdf_qa import process_pdf_for_course
        chunk_count = await process_pdf_for_course(file_path, course_code)
        logger.info(f"Course PDF processed for {course_code} ({chunk_count} segments).")
        
        if os.path.exists(file_path):
            os.remove(file_path)
            
        async with httpx.AsyncClient() as client:
            r = await client.post(
                f"{API_URL}/professor/upload-material",
                json={
                    "telegram_id": user_id,
                    "course_code": course_code,
                    "filename": doc.file_name,
                    "file_id": doc.file_id
                }
            )
            
        if r.status_code == 200:
            await safe_edit(
                processing_msg,
                (
                    f"✅ *Material uploaded successfully!*\n"
                    f"Course: *{course_code}*\n"
                    f"File: {doc.file_name}"
                ),
                parse_mode="Markdown",
                reply_markup=get_professor_menu_keyboard(),
            )
        else:
            detail = r.json().get("detail", "Upload failed.")
            await safe_edit(
                processing_msg,
                api_detail_message(detail, lang="en"),
                reply_markup=get_professor_menu_keyboard(),
            )
            
        context.user_data.pop('upload_course_code', None)
        return PROF_MENU
        
    except Exception as e:
        logging.error(f"Error uploading course material: {e}", exc_info=True)
        await safe_edit(
            processing_msg,
            user_friendly_error(e, lang="en", context="upload"),
            reply_markup=get_professor_menu_keyboard(),
        )
        context.user_data.pop('upload_course_code', None)
        return PROF_MENU


async def show_academic_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    msg = "Academic Services Menu:" if lang == "en" else "قائمة الخدمات الأكاديمية:"
    await update.message.reply_text(msg, reply_markup=get_academic_menu_keyboard(lang))
    return ACADEMIC_SUB_MENU

async def show_college_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    msg = "College Services Menu:" if lang == "en" else "قائمة خدمات الكلية:"
    await update.message.reply_text(msg, reply_markup=get_college_menu_keyboard(lang))
    return COLLEGE_SUB_MENU

async def show_ai_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    msg = "AI & Help Menu:" if lang == "en" else "قائمة مساعدة وذكاء اصطناعي:"
    await update.message.reply_text(msg, reply_markup=get_ai_help_menu_keyboard(lang))
    return AI_SUB_MENU

async def back_to_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    msg = "Student Menu:" if lang == 'en' else "القائمة الرئيسية:"
    await update.message.reply_text(msg, reply_markup=get_main_menu_keyboard(lang))
    return MAIN_MENU

async def upload_material_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    user_id = update.effective_user.id
    from app.db.database import db_instance
    prof = await asyncio.to_thread(db_instance.professors.find_one, {"telegram_id": user_id})
    if prof and prof.get("courses"):
        courses_list = prof["courses"]
    else:
        courses_list = await asyncio.to_thread(
            lambda: [c["course_code"] for c in db_instance.courses.find()]
        )
        
    keyboard = []
    for course in courses_list:
        keyboard.append([InlineKeyboardButton(text=course, callback_data=f"upmat_crs_{course}")])
    keyboard.append([InlineKeyboardButton(text="إلغاء / Cancel", callback_data="upmat_cancel")])
    
    await update.message.reply_text(
        "📚 اختر المقرر الدراسي لإدارة ملفاته:" if lang == "ar" else "📚 Select a Course to manage materials:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return AWAITING_FORWARDED_FILE

async def upload_material_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    lang = context.user_data.get('lang', 'en')
    user_id = update.effective_user.id
    
    if data == "upmat_cancel" or data == "assign_cancel":
        await query.message.edit_text("❌ تم الإلغاء." if lang == "ar" else "❌ Cancelled.")
        _clear_upload_material_state(context)
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text="📋 Professor Portal:" if lang == "en" else "📋 بوابة الأستاذ:",
            reply_markup=get_professor_menu_keyboard(),
        )
        return PROF_MENU
        
    if data.startswith("upmat_crs_"):
        course_name = data.replace("upmat_crs_", "")
        context.user_data["upload_material_data"] = {"course_name": course_name}
        await _show_upload_course_hub(query, context, user_id, course_name, lang)
        return AWAITING_FORWARDED_FILE

    course_name = context.user_data.get("upload_material_data", {}).get("course_name", "")

    if data == "upmat_back_courses":
        await _show_upload_course_picker(query, context, user_id, lang)
        return AWAITING_FORWARDED_FILE

    if data == "upmat_hub_back":
        if course_name:
            await _show_upload_course_hub(query, context, user_id, course_name, lang)
        return AWAITING_FORWARDED_FILE

    if data == "upmat_hub_create":
        context.user_data.setdefault("upload_material_data", {})["creating_cat"] = True
        context.user_data["upload_material_data"]["hub_create"] = True
        await query.message.reply_text(
            "✏️ Enter the **new category name**:" if lang == "en" else "✏️ أدخل **اسم التصنيف الجديد**:",
            parse_mode="Markdown",
        )
        return AWAITING_FORWARDED_FILE

    if data == "upmat_hub_upload":
        await _show_category_picker(query, context, user_id, course_name, lang, action="upload")
        return AWAITING_FORWARDED_FILE

    if data == "upmat_hub_renpick":
        cats = await _sync_upload_categories(context, user_id, course_name)
        if not cats:
            await _show_upload_course_hub(
                query, context, user_id, course_name, lang,
                notice="📁 _No categories to manage\\._" if lang == "en" else "📁 _لا توجد تصنيفات للإدارة\\._",
            )
            return AWAITING_FORWARDED_FILE
        rows = [
            [InlineKeyboardButton(
                f"{c['category_name']} ({c.get('material_count', 0)})",
                callback_data=f"upmat_hub_ren_{i}",
            )]
            for i, c in enumerate(cats)
        ]
        rows.append([InlineKeyboardButton("🔙 Back", callback_data="upmat_hub_back")])
        await query.message.edit_text(
            f"✏️ Select a category to *rename*:" if lang == "en" else "✏️ اختر تصنيفًا لإعادة *التسمية*:",
            reply_markup=InlineKeyboardMarkup(rows),
            parse_mode=_MD2,
        )
        return AWAITING_FORWARDED_FILE

    if data == "upmat_hub_delpick":
        cats = await _sync_upload_categories(context, user_id, course_name)
        if not cats:
            await _show_upload_course_hub(
                query, context, user_id, course_name, lang,
                notice="📁 _No categories to manage\\._" if lang == "en" else "📁 _لا توجد تصنيفات للإدارة\\._",
            )
            return AWAITING_FORWARDED_FILE
        rows = [
            [InlineKeyboardButton(
                f"{c['category_name']} ({c.get('material_count', 0)})",
                callback_data=f"upmat_hub_del_{i}",
            )]
            for i, c in enumerate(cats)
        ]
        rows.append([InlineKeyboardButton("🔙 Back", callback_data="upmat_hub_back")])
        await query.message.edit_text(
            f"🗑 Select a category to *delete*:" if lang == "en" else "🗑 اختر تصنيفًا لـ*الحذف*:",
            reply_markup=InlineKeyboardMarkup(rows),
            parse_mode=_MD2,
        )
        return AWAITING_FORWARDED_FILE

    if data == "upmat_hub_matdel":
        cats = await _sync_upload_categories(context, user_id, course_name)
        if not cats:
            await _show_upload_course_hub(
                query, context, user_id, course_name, lang,
                notice="📁 _No categories available\\._" if lang == "en" else "📁 _لا توجد تصنيفات\\._",
            )
            return AWAITING_FORWARDED_FILE
        rows = [
            [InlineKeyboardButton(
                f"📁 {c['category_name']} ({c.get('material_count', 0)})",
                callback_data=f"upmat_hub_matdel_{i}",
            )]
            for i, c in enumerate(cats)
        ]
        rows.append([InlineKeyboardButton("🔙 Back", callback_data="upmat_hub_back")])
        label = (
            "🗑 Select a category to delete a *single file* from:"
            if lang == "en" else
            "🗑 اختر تصنيفًا لحذف *ملف واحد* منه:"
        )
        await query.message.edit_text(label, reply_markup=InlineKeyboardMarkup(rows), parse_mode=_MD2)
        return AWAITING_FORWARDED_FILE

    matdel_match = re.fullmatch(r"upmat_hub_matdel_(\d+)", data)
    if matdel_match:
        idx = int(matdel_match.group(1))
        cats = context.user_data.get("upload_material_data", {}).get("cats_detail", [])
        if idx >= len(cats):
            await _show_upload_course_hub(query, context, user_id, course_name, lang)
            return AWAITING_FORWARDED_FILE
        cat_name = cats[idx]["category_name"]
        context.user_data.setdefault("upload_material_data", {})["matdel_category"] = cat_name
        materials = await asyncio.to_thread(_fetch_category_materials_sync, course_name, cat_name)
        if not materials:
            await _show_upload_course_hub(
                query, context, user_id, course_name, lang,
                notice=(
                    f"📭 _No files in *{_md2(cat_name)}*\\._"
                    if lang == "en" else
                    f"📭 _لا توجد ملفات في *{_md2(cat_name)}*\\._"
                ),
            )
            return AWAITING_FORWARDED_FILE
        keyboard = []
        for i, mat in enumerate(materials, 1):
            file_name = _material_display_name(mat)
            mat_id = str(mat["_id"])
            label = _short_file_label(file_name, i, lang)
            keyboard.append([
                InlineKeyboardButton(
                    text=f"🗑 {label}",
                    callback_data=f"upmat_hub_matdelfile_{mat_id}",
                )
            ])
        keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="upmat_hub_matdel")])
        prompt = (
            f"🗑 *{_md2(cat_name)}* — tap a file to delete:"
            if lang == "en" else
            f"🗑 *{_md2(cat_name)}* — انقر على ملف لحذفه:"
        )
        await query.message.edit_text(
            prompt,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=_MD2,
        )
        return AWAITING_FORWARDED_FILE

    if data.startswith("upmat_hub_matdelfile_"):
        mat_id = data.replace("upmat_hub_matdelfile_", "")
        mat = await asyncio.to_thread(_delete_material_by_id_sync, mat_id)
        file_name = _material_display_name(mat) if mat else "file"
        cat_name = context.user_data.get("upload_material_data", {}).get("matdel_category", "")
        notice = (
            f"✅ Deleted *{_md2(file_name)}* from *{_md2(cat_name)}*\\."
            if lang == "en" else
            f"✅ تم حذف *{_md2(file_name)}* من *{_md2(cat_name)}*\\."
        )
        await _refresh_upload_course_hub(query, context, user_id, course_name, lang, notice=notice)
        return AWAITING_FORWARDED_FILE

    ren_match = re.fullmatch(r"upmat_hub_ren_(\d+)", data)
    if ren_match:
        idx = int(ren_match.group(1))
        cats = context.user_data.get("upload_material_data", {}).get("cats_detail", [])
        if idx >= len(cats):
            await _show_upload_course_hub(query, context, user_id, course_name, lang)
            return AWAITING_FORWARDED_FILE
        old_name = cats[idx]["category_name"]
        context.user_data["upload_material_data"]["category"] = old_name
        context.user_data["upload_material_data"]["renaming_cat"] = True
        context.user_data["upload_material_data"]["rename_idx"] = idx
        await query.message.reply_text(
            f"✏️ Enter the *new name* for *{_md2(old_name)}*:",
            parse_mode=_MD2,
        )
        return AWAITING_FORWARDED_FILE

    if data.startswith("upmat_hub_delok_"):
        idx = int(data.replace("upmat_hub_delok_", ""))
        cats = context.user_data.get("upload_material_data", {}).get("cats_detail", [])
        if idx < len(cats):
            name = cats[idx]["category_name"]
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    r = await client.post(f"{API_URL}/professor/delete-material-category", json={
                        "telegram_id": user_id,
                        "course_code": course_name,
                        "category_name": name,
                        "cascade": True,
                    })
                if r.status_code == 200:
                    deleted = r.json().get("materials_deleted", 0)
                    notice = (
                        f"✅ Deleted *{_md2(name)}* and *{_md2(deleted)}* file\\(s\\)\\."
                        if lang == "en" else
                        f"✅ تم حذف *{_md2(name)}* و*{_md2(deleted)}* ملف\\(ات\\)\\."
                    )
                else:
                    detail = r.json().get("detail", "Delete failed.")
                    notice = f"❌ {_md2(detail.get('message', detail) if isinstance(detail, dict) else detail)}"
            except Exception as e:
                notice = f"❌ {_md2(e)}"
            await _refresh_upload_course_hub(query, context, user_id, course_name, lang, notice=notice)
        return AWAITING_FORWARDED_FILE

    del_match = re.fullmatch(r"upmat_hub_del_(\d+)", data)
    if del_match:
        idx = int(del_match.group(1))
        cats = context.user_data.get("upload_material_data", {}).get("cats_detail", [])
        if idx >= len(cats):
            await _show_upload_course_hub(query, context, user_id, course_name, lang)
            return AWAITING_FORWARDED_FILE
        cat = cats[idx]
        name = cat["category_name"]
        count = cat.get("material_count", 0)
        if count > 0:
            await query.message.edit_text(
                (
                    f"⚠️ *{_md2(name)}* has *{_md2(count)}* file\\(s\\)\\.\n\n"
                    f"Cascade delete removes all files in this category\\."
                ) if lang == "en" else (
                    f"⚠️ *{_md2(name)}* يحتوي على *{_md2(count)}* ملف\\(ات\\)\\.\n\n"
                    f"الحذف المتسلسل يزيل كل الملفات في هذا التصنيف\\."
                ),
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🗑 Delete all", callback_data=f"upmat_hub_delok_{idx}")],
                    [InlineKeyboardButton("❌ Cancel", callback_data="upmat_hub_back")],
                ]),
                parse_mode=_MD2,
            )
        else:
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    r = await client.post(f"{API_URL}/professor/delete-material-category", json={
                        "telegram_id": user_id,
                        "course_code": course_name,
                        "category_name": name,
                        "cascade": False,
                    })
                notice = (
                    f"✅ Category *{_md2(name)}* deleted\\."
                    if r.status_code == 200 else
                    "❌ Delete failed\\."
                )
            except Exception as e:
                notice = f"❌ {_md2(e)}"
            await _refresh_upload_course_hub(query, context, user_id, course_name, lang, notice=notice)
        return AWAITING_FORWARDED_FILE

    if data.startswith("upmat_cat_"):
        idx = data.replace("upmat_cat_", "")
        material_data = context.user_data.get("upload_material_data", {})
        cat_name = material_data.get(f"cat_{idx}", "General")
        material_data["category"] = cat_name
        
        keyboard = [
            [InlineKeyboardButton(text="📤 Upload File", callback_data="upmat_action_upload")],
            [InlineKeyboardButton(text="🗑 View & Delete Files", callback_data="upmat_action_view")],
            [InlineKeyboardButton(text="🔙 Back", callback_data="upmat_hub_upload")],
            [InlineKeyboardButton(text="إلغاء / Cancel", callback_data="upmat_cancel")],
        ]
        await query.message.edit_text(
            f"📂 **{course_name} > {cat_name}**\nChoose an action:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
        return AWAITING_FORWARDED_FILE

    if data == "upmat_action_upload":
        await query.message.edit_text(
            "Please send or forward the file you want to upload:"
            if lang == "en" else "يرجى إرسال أو توجيه الملف المراد رفعه:"
        )
        return AWAITING_FORWARDED_FILE
        
    if data == "upmat_action_view":
        material_data = context.user_data.get("upload_material_data", {})
        cat_name = material_data.get("category")
        materials = await asyncio.to_thread(_fetch_category_materials_sync, course_name, cat_name)
        if not materials:
            await query.message.edit_text(
                "❌ No files in this category." if lang == "en" else "❌ لا توجد ملفات في هذا التصنيف."
            )
            await _show_upload_course_hub(query, context, user_id, course_name, lang)
            return AWAITING_FORWARDED_FILE

        keyboard = []
        for i, mat in enumerate(materials, 1):
            file_name = _material_display_name(mat)
            mat_id = str(mat.get("_id"))
            keyboard.append([
                InlineKeyboardButton(
                    text=f"🗑 {_short_file_label(file_name, i, lang)}",
                    callback_data=f"upmat_del_{mat_id}",
                )
            ])
        cats_detail = material_data.get("cats_detail", [])
        back_idx = next((i for i, c in enumerate(cats_detail) if c["category_name"] == cat_name), 0)
        keyboard.append([InlineKeyboardButton(text="🔙 Back", callback_data=f"upmat_cat_{back_idx}")])
        await query.message.edit_text(
            (
                f"🗑 *{_md2(cat_name)}* — tap a file to delete:"
                if lang == "en" else
                f"🗑 *{_md2(cat_name)}* — انقر على الملف لحذفه:"
            ),
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=_MD2,
        )
        return AWAITING_FORWARDED_FILE

    if data.startswith("upmat_del_"):
        mat_id = data.replace("upmat_del_", "")
        mat = await asyncio.to_thread(_delete_material_by_id_sync, mat_id)
        material_data = context.user_data.get("upload_material_data", {})
        cat_name = material_data.get("category", "")
        file_name = _material_display_name(mat) if mat else "file"
        await _refresh_upload_course_hub(
            query, context, user_id, course_name, lang,
            notice=(
                f"✅ Deleted *{_md2(file_name)}* from *{_md2(cat_name)}*\\."
                if lang == "en" else
                f"✅ تم حذف *{_md2(file_name)}* من *{_md2(cat_name)}*\\."
            ),
        )
        return AWAITING_FORWARDED_FILE

    if data == "upmat_newcat":
        context.user_data.setdefault("upload_material_data", {})["creating_cat"] = True
        await query.message.reply_text(
            "✍️ Type the new category name:" if lang == "en" else "✍️ أرسل اسم التصنيف الجديد:",
        )
        return AWAITING_FORWARDED_FILE

    return AWAITING_FORWARDED_FILE

async def upload_material_doc_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    text = update.message.text

    if text and text.strip() in PROF_UPLOAD_ESCAPE_BUTTONS:
        _clear_upload_material_state(context)
        return await professor_menu_handler(update, context)
    
    material_data = context.user_data.get('upload_material_data', {})
    
    if text:
        if material_data.get('renaming_cat'):
            old_name = material_data.get('category')
            new_name = text.strip()
            course_name = material_data.get('course_name')
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    await client.post(f"{API_URL}/professor/rename-material-category", json={
                        "telegram_id": user_id,
                        "course_code": course_name,
                        "old_name": old_name,
                        "new_name": new_name,
                    })
            except Exception as e:
                logging.error(f"Rename category error: {e}")
            material_data.pop('renaming_cat', None)
            material_data['category'] = new_name
            await _reply_upload_course_hub(
                update, context, user_id, course_name, lang,
                notice=f"✅ Category renamed to *{_md2(new_name)}*\\.",
            )
            return AWAITING_FORWARDED_FILE

        if material_data.get('creating_cat'):
            new_cat = text.strip()
            course_name = material_data.get('course_name')
            material_data['creating_cat'] = False
            material_data.pop('hub_create', None)
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    await client.post(f"{API_URL}/professor/create-material-category", json={
                        "telegram_id": user_id,
                        "course_code": course_name,
                        "category_name": new_cat,
                    })
            except Exception as e:
                logging.error(f"Create category error: {e}")
            material_data['category'] = new_cat
            await _reply_upload_course_hub(
                update, context, user_id, course_name, lang,
                notice=f"✅ Category *{_md2(new_cat)}* ready\\.",
            )
            return AWAITING_FORWARDED_FILE
        else:
            await update.message.reply_text("❌ Please select an option from the menu or send a file.")
            return AWAITING_FORWARDED_FILE
            
    doc = update.message.document
    if not doc:
        await update.message.reply_text(
            "❌ يرجى إرسال ملف صالح." if lang == "ar" else "❌ Please send a valid document."
        )
        return AWAITING_FORWARDED_FILE
        
    if not material_data.get('course_name') or not material_data.get('category'):
        await update.message.reply_text(
            "❌ Please select a course and category first.",
            reply_markup=get_professor_menu_keyboard(),
        )
        _clear_upload_material_state(context)
        return PROF_MENU
        
    course_name = material_data['course_name']
    cat_name = material_data['category']
    file_id = doc.file_id
    file_name = doc.file_name
    
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{API_URL}/professor/upload-material-categorized", json={
                "telegram_id": user_id,
                "course_code": course_name,
                "filename": file_name,
                "file_id": file_id,
                "category": cat_name
            })
        
        if r.status_code == 200:
            context.user_data["upload_material_data"] = {"course_name": course_name, "category": cat_name}
            safe_name = _md2(file_name or "file")
            notice = (
                f"✅ *{safe_name}* saved and is now available to students\\!"
                if lang == "en" else
                f"✅ تم حفظ *{safe_name}* وأصبح متاحاً للطلاب\\!"
            )
            await _reply_upload_course_hub(
                update, context, user_id, course_name, lang,
                notice=notice,
            )
        else:
            await update.message.reply_text(
                '❌ Failed to save file.' if lang == "en" else '❌ فشل حفظ الملف.',
                reply_markup=get_professor_menu_keyboard(),
            )
            return PROF_MENU
            
    except Exception as e:
        logging.error(f"Error saving material to DB: {e}")
        await safe_reply(update, user_friendly_error(e, lang="en"), reply_markup=get_professor_menu_keyboard())
        return PROF_MENU
        
    return AWAITING_FORWARDED_FILE


async def study_mode_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    from app.services.telegram_session import ensure_student_session

    student = await ensure_student_session(context, user_id)
    lang = context.user_data.get("lang", "en")

    if not student:
        await update.message.reply_text(
            "❌ You must be logged in as a student to access Study Mode.\nType /login to link your account."
            if lang == "en"
            else "❌ يجب عليك تسجيل الدخول كطالب أولاً لتفعيل وضع الدراسة.\nاكتب /login لربط حسابك.",
        )
        return MAIN_MENU

    from app.services.study_mode_routing import (
        build_year_level_keyboard,
        study_mode_entry_message,
    )

    await safe_reply(
        update,
        study_mode_entry_message(lang),
        reply_markup=build_year_level_keyboard(lang),
        parse_mode="Markdown",
    )
    return MAIN_MENU


async def study_mode_ai_tutor_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Existing AI course-tutor flow (unchanged behavior)."""
    user_id = update.effective_user.id
    lang = context.user_data.get("lang", "en")
    reply_target = update.message
    if reply_target is None and update.callback_query:
        reply_target = update.callback_query.message

    from app.services.telegram_session import ensure_student_session

    student = await ensure_student_session(context, user_id)
    if not student:
        msg = (
            "❌ You must be logged in as a student to access Study Mode.\nType /login to link your account."
            if lang == "en"
            else "❌ يجب عليك تسجيل الدخول كطالب أولاً لتفعيل وضع الدراسة.\nاكتب /login لربط حسابك."
        )
        if reply_target:
            await reply_target.reply_text(msg)
        elif update.effective_chat:
            await context.bot.send_message(update.effective_chat.id, msg)
        return MAIN_MENU

    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{API_URL}/student/{user_id}/courses")
        if r.status_code == 200:
            courses = r.json()
            context.user_data["study_courses_list"] = courses
            context.user_data["study_course"] = None

            msg = (
                "📖 **AI Study Assistant**\n"
                "Choose a course to query its materials via AI, "
                "or choose **General Study** for general academic tutoring:"
                if lang == "en"
                else
                "📖 **مساعد الدراسة الذكي**\n"
                "اختر مقرراً للاستعلام عن محتواه بالذكاء الاصطناعي، "
                "أو **دراسة عامة** للمساعدة الأكاديمية العامة:"
            )
            if reply_target:
                await reply_target.reply_text(
                    msg,
                    reply_markup=get_study_menu_keyboard(courses, lang),
                    parse_mode="Markdown",
                )
            elif update.effective_chat:
                await context.bot.send_message(
                    update.effective_chat.id,
                    msg,
                    reply_markup=get_study_menu_keyboard(courses, lang),
                    parse_mode="Markdown",
                )
            return STUDY_MODE
        err = "Failed to load courses for Study Mode."
        if reply_target:
            await reply_target.reply_text(err)
        elif update.effective_chat:
            await context.bot.send_message(update.effective_chat.id, err)
        return MAIN_MENU
    except Exception as e:
        logging.error(f"Error in study_mode_ai_tutor_start: {e}")
        err = "Service connection error."
        if reply_target:
            await reply_target.reply_text(err)
        elif update.effective_chat:
            await context.bot.send_message(update.effective_chat.id, err)
        return MAIN_MENU


async def study_mode_routing_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline keyboard: year levels → external bots; 4th year → term submenu; AI tutor."""
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    lang = context.user_data.get("lang", "en")

    from app.services.study_mode_routing import (
        CB_AI_TUTOR,
        CB_BACK_YEARS,
        CB_YEAR_PREFIX,
        build_fourth_year_term_keyboard,
        build_year_level_keyboard,
        fourth_year_prompt_message,
        study_mode_entry_message,
    )

    if data == CB_AI_TUTOR:
        return await study_mode_ai_tutor_start(update, context)

    if data == CB_BACK_YEARS:
        await safe_edit(
            query.message,
            study_mode_entry_message(lang),
            reply_markup=build_year_level_keyboard(lang),
            parse_mode="Markdown",
        )
        return MAIN_MENU

    if data.startswith(CB_YEAR_PREFIX):
        year_id = data[len(CB_YEAR_PREFIX):]
        if year_id == "4":
            await safe_edit(
                query.message,
                fourth_year_prompt_message(lang),
                reply_markup=build_fourth_year_term_keyboard(lang),
                parse_mode="Markdown",
            )
        return MAIN_MENU

    return MAIN_MENU


async def study_mode_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    from app.services.telegram_session import ensure_student_session

    student = await ensure_student_session(context, user_id)
    if not student:
        lang = context.user_data.get("lang", "en")
        await update.message.reply_text(
            "❌ You must be logged in as a student to access Study Mode.\nType /login to link your account."
            if lang == "en"
            else "❌ يجب عليك تسجيل الدخول كطالب أولاً لتفعيل وضع الدراسة.\nاكتب /login لربط حسابك.",
            reply_markup=get_main_menu_keyboard(lang),
        )
        return MAIN_MENU

    user_text = update.message.text.lower()
    quiz_keywords = ['quiz', 'test', 'كويز', 'امتحان', 'اختبار', 'اسئله', 'أسئلة']
    
    if any(keyword in user_text for keyword in quiz_keywords):
        await update.message.reply_text("⏳ جاري تجهيز الاختبار التفاعلي، لحظات...")
        await generate_and_send_interactive_quiz(update, context, custom_topic=user_text)
        return STUDY_MODE # or appropriate state

    lang = context.user_data.get('lang', 'en')
    text = update.message.text.strip()
    
    if text in ["🔙 Main Menu", "🔙 القائمة الرئيسية", "/exit_study"]:
        context.user_data.pop('study_course', None)
        context.user_data.pop('study_courses_list', None)
        context.user_data.pop('study_clear_pending', None)
        
        await update.message.reply_text(
            "Exited Study Mode. Opened student menu."
            if lang == "en" else
            "تم الخروج من وضع الدراسة. تفعيل قائمة الطالب.",
            reply_markup=get_main_menu_keyboard(lang)
        )
        return MAIN_MENU
        
    if text in ["🔙 Exit Study Mode", "🔙 إنهاء وضع الدراسة"]:
        context.user_data['study_course'] = None
        context.user_data['study_clear_pending'] = True
        courses = context.user_data.get('study_courses_list', [])
        
        msg = (
            "Select another course to study, or choose general study:"
            if lang == "en" else
            "اختر مساراً دراسياً آخر، أو اختر دراسة عامة:"
        )
        await update.message.reply_text(msg, reply_markup=get_study_menu_keyboard(courses, lang))
        return STUDY_MODE
        
    current_study = context.user_data.get('study_course')
    

            
    if current_study is None:
        courses = context.user_data.get('study_courses_list', [])
        if not courses:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    r = await client.get(f"{API_URL}/student/{user_id}/courses")
                if r.status_code == 200:
                    courses = r.json()
                    context.user_data["study_courses_list"] = courses
            except Exception as exc:
                logging.error("Failed to reload study courses after session restore: %s", exc)

        course_codes = [c["code"] for c in courses]
        
        if text in course_codes:
            context.user_data['study_course'] = text
            context.user_data['study_clear_pending'] = True
            msg = (
                f"📚 **Course Study Mode: {text}**\n"
                "I am now listening to your questions regarding this course's materials.\n"
                "Ask me anything!"
                if lang == "en" else
                f"📚 **وضع دراسة المقرر: {text}**\n"
                "أنا الآن مستعد للإجابة على أسئلتك حول المواد الدراسية الخاصة بهذا المقرر.\n"
                "تفضل بطرح سؤالك!"
            )
            await update.message.reply_text(msg, reply_markup=get_study_mode_keyboard(lang), parse_mode="Markdown")
            return STUDY_MODE
        elif text in ["🌐 General Study", "🌐 دراسة عامة"]:
            context.user_data['study_course'] = 'general'
            context.user_data['study_clear_pending'] = True
            msg = (
                "🌐 **General Academic Tutoring**\n"
                "I am ready to help you with general academic questions.\n"
                "What would you like to discuss?"
                if lang == "en" else
                "🌐 **المساعدة الأكاديمية العامة**\n"
                "أنا مستعد لمساعدتك في أي أسئلة أكاديمية عامة.\n"
                "ما الذي تود مناقشته؟"
            )
            await update.message.reply_text(msg, reply_markup=get_study_mode_keyboard(lang), parse_mode="Markdown")
            return STUDY_MODE
        else:
            msg = (
                "Please select an option from the menu keyboard to start."
                if lang == "en" else
                "يرجى تحديد خيار من لوحة المفاتيح للبدء."
            )
            await update.message.reply_text(msg)
            return STUDY_MODE
            
    await update.message.reply_chat_action(action="typing")
    
    try:
        if context.user_data.pop('study_clear_pending', False):
            from app.ml.pdf_qa import clear_session_history
            clear_session_history(user_id)

        if current_study == 'general':
            from app.ml.pdf_qa import ask_general_academic_question
            answer = await ask_general_academic_question(user_id, text)
        else:
            from app.ml.pdf_qa import ask_course_question
            answer = await ask_course_question(current_study, user_id, text)
            
        await send_long_message(update, answer, parse_mode='Markdown')
    except Exception as e:
        logging.error(f"Error handling question in study mode: {e}")
        await update.message.reply_text("❌ System error handling your question. Please try again.")
        
    return STUDY_MODE


async def voice_note_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Downloads voice message, transcribes it, and routes to Study Mode or general academic query."""
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    voice = update.message.voice
    
    # Check what state we should return (keep user in their current mode)
    in_study_mode = 'study_courses_list' in context.user_data
    current_return_state = STUDY_MODE if in_study_mode else MAIN_MENU

    if not voice:
        await update.message.reply_text("❌ No voice message received.")
        return current_return_state
        
    processing_msg = await update.message.reply_text(
        "🎙️ Listening…" if lang == "en" else "🎙️ جاري الاستماع…"
    )
    
    ogg_path = None
    wav_path = None
    try:
        # Download voice file
        file = await voice.get_file()
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_dir = os.path.join(base_dir, "temp_data", "voice")
        os.makedirs(temp_dir, exist_ok=True)
        
        ogg_path = os.path.join(temp_dir, f"voice_{user_id}.ogg")
        wav_path = os.path.join(temp_dir, f"voice_{user_id}.wav")
        
        await file.download_to_drive(ogg_path)
        
        # Convert audio to wav using pydub inside a thread to prevent blocking
        from pydub import AudioSegment
        def convert_audio():
            try:
                audio_seg = AudioSegment.from_ogg(ogg_path)
                audio_seg.export(wav_path, format="wav")
            except Exception as ex:
                err_str = str(ex).lower()
                if "ffmpeg" in err_str or "ffprobe" in err_str or isinstance(ex, FileNotFoundError):
                    logging.warning("WARNING: FFmpeg/FFprobe may be missing from the system PATH. Pydub requires FFmpeg for OGG conversion.")
                raise ex
            
        import asyncio
        await asyncio.to_thread(convert_audio)
        
        # Speech recognition inside a thread to prevent blocking
        import speech_recognition as sr
        recognizer = sr.Recognizer()
        
        def recognize_audio():
            with sr.AudioFile(wav_path) as source:
                audio_data = recognizer.record(source)
            
            # Dual-Transcription attempts
            try:
                text_ar = recognizer.recognize_google(audio_data, language="ar-EG")
            except Exception as ar_e:
                logging.warning(f"Arabic transcription attempt failed: {ar_e}")
                text_ar = ""
                
            try:
                text_en = recognizer.recognize_google(audio_data, language="en-US")
            except Exception as en_e:
                logging.warning(f"English transcription attempt failed: {en_e}")
                text_en = ""
                
            if not text_ar and not text_en:
                raise ValueError("Could not transcribe voice. Please speak clearly.")
                
            if text_ar and text_en:
                transcription_payload = f"The user might have said this in Arabic: '{text_ar}' or in English: '{text_en}'. Answer the valid underlying academic question."
            elif text_ar:
                transcription_payload = text_ar
            else:
                transcription_payload = text_en
                
            return transcription_payload
            
        transcribed_payload = await asyncio.to_thread(recognize_audio)
        logger.info(f"Transcribed Payload Context: {transcribed_payload}")
        await safe_edit(
            processing_msg,
            "✍️ Got it — preparing your answer…"
            if lang == "en"
            else "✍️ تم — جاري تجهيز الإجابة…",
        )
        
        # Clean up audio files immediately after transcription
        for path in [ogg_path, wav_path]:
            if path and os.path.exists(path):
                os.remove(path)
                
        # Send typing action
        await update.message.reply_chat_action(action="typing")
        
        # Check active study course in study mode
        current_study = context.user_data.get('study_course')
        
        if current_study == 'general' or current_study is None:
            if not in_study_mode:
                from app.ml.pdf_qa import ask_open_domain_gemini
                answer = await ask_open_domain_gemini(transcribed_payload, str(user_id))
            else:
                from app.ml.pdf_qa import ask_general_academic_question
                answer = await ask_general_academic_question(user_id, transcribed_payload)
        else:
            from app.ml.pdf_qa import ask_course_question
            answer = await ask_course_question(current_study, user_id, transcribed_payload)
            
        await processing_msg.delete()
        await send_long_message(update, answer, parse_mode='Markdown')
        
    except Exception as e:
        logger.exception("Voice processing failed")
        # Clean up files if they exist
        for path in [ogg_path, wav_path]:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass
        await safe_edit(
            processing_msg,
            user_friendly_error(e, lang=lang, context="voice"),
        )
        
    return current_return_state


# ---------- Lost & Found drill-down UI ----------

async def _fetch_lost_found_items() -> list | None:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{API_URL}/lost_found/items")
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        logging.error(f"_fetch_lost_found_items error: {e}")
    return None


def _lost_found_board_text(lang: str, item_count: int) -> str:
    if lang == "ar":
        if item_count:
            return f"🔍 *لوحة المفقودات:* — {_md2(item_count)} عنصر\\(ات\\) نشط\\(ة\\)"
        return "🔍 *لوحة المفقودات:*\n\n_لا توجد مفقودات معلنة حالياً\\._"
    if item_count:
        return f"🔍 *Lost & Found Board:* — {_md2(item_count)} active item\\(s\\)"
    return "🔍 *Lost & Found Board:*\n\n_No lost items reported yet\\._"


def _lost_found_board_keyboard(items: list, lang: str) -> InlineKeyboardMarkup:
    rows = []
    for item in items:
        item_id = item.get("id") or item.get("_id")
        title = item.get("item_name", "Item")
        label = title if len(title) <= 36 else f"{title[:33]}…"
        rows.append([InlineKeyboardButton(f"📌 {label}", callback_data=f"lf_item_{item_id}")])
    report_lbl = "➕ Report Lost Item" if lang == "en" else "➕ الإبلاغ عن مفقود"
    rows.append([InlineKeyboardButton(report_lbl, callback_data="lf_report")])
    return InlineKeyboardMarkup(rows)


def _format_lost_item_detail(item: dict, lang: str) -> str:
    name = _md2(item.get("item_name", "Unknown"))
    desc = _md2(item.get("description", ""))
    contact = _md2(item.get("contact_info", ""))
    if lang == "ar":
        return (
            f"📌 *{name}*\n\n"
            f"📋 *الوصف:*\n{desc}\n\n"
            f"📞 *التواصل:*\n{contact}"
        )
    return (
        f"📌 *{name}*\n\n"
        f"📋 *Description:*\n{desc}\n\n"
        f"📞 *Contact:*\n{contact}"
    )


def _lost_found_detail_keyboard(item: dict, lang: str, is_owner: bool) -> InlineKeyboardMarkup:
    rows = []
    if is_owner:
        item_id = item.get("id") or item.get("_id")
        resolve_lbl = "✅ Mark as Resolved" if lang == "en" else "✅ تم الإيجاد"
        rows.append([InlineKeyboardButton(resolve_lbl, callback_data=f"lf_resolve_{item_id}")])
    back_lbl = "🔙 Back to Board" if lang == "en" else "🔙 العودة للوحة"
    rows.append([InlineKeyboardButton(back_lbl, callback_data="lf_back")])
    return InlineKeyboardMarkup(rows)


async def _reply_lost_found_board(update: Update, context: ContextTypes.DEFAULT_TYPE, lang: str) -> None:
    items = await _fetch_lost_found_items()
    if items is None:
        await update.message.reply_text(
            "❌ Service unavailable." if lang == "en" else "❌ الخدمة غير متاحة."
        )
        return
    context.user_data["lost_found_items"] = items
    text = _lost_found_board_text(lang, len(items))
    kb = _lost_found_board_keyboard(items, lang)
    try:
        await update.message.reply_text(text, reply_markup=kb, parse_mode=_MD2)
    except BadRequest as e:
        logging.error(f"lost found board markdown error: {e}")
        await update.message.reply_text(
            "Lost & Found Board:" if lang == "en" else "لوحة المفقودات:",
            reply_markup=kb,
        )


async def _edit_lost_found_board(query, context: ContextTypes.DEFAULT_TYPE, lang: str) -> None:
    items = await _fetch_lost_found_items()
    if items is None:
        await query.message.edit_text(
            "❌ Service unavailable." if lang == "en" else "❌ الخدمة غير متاحة."
        )
        return
    context.user_data["lost_found_items"] = items
    text = _lost_found_board_text(lang, len(items))
    kb = _lost_found_board_keyboard(items, lang)
    try:
        await query.message.edit_text(text, reply_markup=kb, parse_mode=_MD2)
    except BadRequest as e:
        logging.error(f"lost found board edit markdown error: {e}")
        await query.message.edit_text(
            "Lost & Found Board:" if lang == "en" else "لوحة المفقودات:",
            reply_markup=kb,
        )


async def lost_found_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    if data == "lf_back":
        await _edit_lost_found_board(query, context, lang)
        return COLLEGE_SUB_MENU

    if data == "lf_report":
        msg = (
            "📝 *Reporting a Lost/Found Item*\n\nPlease enter the *Name* of the item:"
            if lang == "en" else
            "📝 *الإبلاغ عن مفقود جديد*\n\nيرجى إدخال *اسم* السلعة المفقودة:"
        )
        cancel_btn = "🔙 Cancel" if lang == "en" else "🔙 إلغاء"
        await query.message.reply_text(
            msg,
            reply_markup=ReplyKeyboardMarkup([[cancel_btn]], resize_keyboard=True),
            parse_mode=_MD2,
        )
        return REPORT_LOST_NAME

    if data.startswith("lf_resolve_"):
        item_id = data.replace("lf_resolve_", "")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(
                    f"{API_URL}/lost_found/resolve/{item_id}",
                    params={"telegram_id": user_id},
                )
            if r.status_code != 200:
                detail = r.json().get("detail", "Failed.")
                await query.answer(str(detail), show_alert=True)
                return COLLEGE_SUB_MENU
            await query.answer(
                "✅ Marked as resolved." if lang == "en" else "✅ تم تحديدها كـ تم الإيجاد.",
            )
        except Exception as e:
            logging.error(f"lf_resolve error: {e}")
            await query.answer("Service unavailable.", show_alert=True)
            return COLLEGE_SUB_MENU
        await _edit_lost_found_board(query, context, lang)
        return COLLEGE_SUB_MENU

    if data.startswith("lf_item_"):
        item_id = data.replace("lf_item_", "")
        items = context.user_data.get("lost_found_items")
        if not items:
            items = await _fetch_lost_found_items()
            if items:
                context.user_data["lost_found_items"] = items
        item = next(
            (x for x in (items or []) if str(x.get("id") or x.get("_id")) == item_id),
            None,
        )
        if not item:
            await query.answer(
                "Item not found." if lang == "en" else "العنصر غير موجود.",
                show_alert=True,
            )
            return COLLEGE_SUB_MENU
        student = await get_student_db_info(user_id)
        reporter_id = item.get("reporter_id")
        is_owner = bool(
            student
            and reporter_id is not None
            and str(student.get("student_id")) == str(reporter_id)
        )
        detail_text = _format_lost_item_detail(item, lang)
        kb = _lost_found_detail_keyboard(item, lang, is_owner)
        try:
            await query.message.edit_text(detail_text, reply_markup=kb, parse_mode=_MD2)
        except BadRequest as e:
            logging.error(f"lf_item detail markdown error: {e}")
            await query.message.edit_text(
                f"{item.get('item_name', '')}\n\n{item.get('description', '')}",
                reply_markup=kb,
            )
        return COLLEGE_SUB_MENU

    return COLLEGE_SUB_MENU


async def report_lost_name_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    text = update.message.text.strip() if update.message.text else ""
    
    if text in ["🔙 Cancel", "🔙 إلغاء"]:
        await update.message.reply_text(
            "Cancelled reporting." if lang == "en" else "تم إلغاء الإبلاغ.",
            reply_markup=get_main_menu_keyboard(lang)
        )
        return MAIN_MENU
        
    context.user_data['lost_item_name'] = text
    
    msg = (
        "Please enter a **Description** of the item (e.g., color, location, brand):"
        if lang == "en" else
        "يرجى إدخال **وصف** للسلعة (مثل: اللون، الموقع، الماركة):"
    )
    cancel_btn = "🔙 Cancel" if lang == "en" else "🔙 إلغاء"
    await update.message.reply_text(msg, reply_markup=ReplyKeyboardMarkup([[cancel_btn]], resize_keyboard=True))
    return REPORT_LOST_DESC

async def report_lost_desc_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    text = update.message.text.strip() if update.message.text else ""
    
    if text in ["🔙 Cancel", "🔙 إلغاء"]:
        await update.message.reply_text(
            "Cancelled reporting." if lang == "en" else "تم إلغاء الإبلاغ.",
            reply_markup=get_main_menu_keyboard(lang)
        )
        return MAIN_MENU
        
    context.user_data['lost_item_desc'] = text
    
    msg = (
        "Please enter your **Contact Info** (e.g., phone number or telegram handle):"
        if lang == "en" else
        "يرجى إدخال **بيانات التواصل** الخاصة بك (مثل: رقم الهاتف أو معرف التليجرام):"
    )
    cancel_btn = "🔙 Cancel" if lang == "en" else "🔙 إلغاء"
    await update.message.reply_text(msg, reply_markup=ReplyKeyboardMarkup([[cancel_btn]], resize_keyboard=True))
    return REPORT_LOST_CONTACT

async def report_lost_contact_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get('lang', 'en')
    text = update.message.text.strip() if update.message.text else ""
    
    if text in ["🔙 Cancel", "🔙 إلغاء"]:
        await update.message.reply_text(
            "Cancelled reporting." if lang == "en" else "تم إلغاء الإبلاغ.",
            reply_markup=get_main_menu_keyboard(lang)
        )
        return MAIN_MENU
        
    context.user_data['lost_item_contact'] = text
    
    msg = (
        "📸 **Optional Photo**\n\n"
        "Would you like to upload a photo of the item? Send a photo now, or click **Skip Photo** to submit without an image."
        if lang == "en" else
        "📸 **صورة اختيارية**\n\n"
        "هل تود رفع صورة للسلعة؟ يرجى إرسال الصورة الآن، أو اضغط على **تخطي الصورة** للتقديم بدون صورة."
    )
    skip_btn = "Skip Photo" if lang == "en" else "تخطي الصورة"
    cancel_btn = "🔙 Cancel" if lang == "en" else "🔙 إلغاء"
    keyboard = ReplyKeyboardMarkup([[skip_btn], [cancel_btn]], resize_keyboard=True)
    await update.message.reply_text(msg, reply_markup=keyboard)
    return REPORT_LOST_PHOTO

async def report_lost_photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    text = update.message.text.strip() if update.message.text else ""
    
    if text in ["🔙 Cancel", "🔙 إلغاء"]:
        await update.message.reply_text(
            "Cancelled reporting." if lang == "en" else "تم إلغاء الإبلاغ.",
            reply_markup=get_main_menu_keyboard(lang)
        )
        return MAIN_MENU
        
    image_file_id = None
    if update.message.photo:
        # Get largest photo size
        image_file_id = update.message.photo[-1].file_id
        logger.info(f"Received photo with file_id: {image_file_id} for lost item reporting.")
    elif text not in ["Skip Photo", "تخطي الصورة"]:
        # User sent text instead of photo (and it's not Skip)
        msg = (
            "❌ Please send a photo or click **Skip Photo**."
            if lang == "en" else
            "❌ يرجى إرسال صورة أو الضغط على **تخطي الصورة**."
        )
        await update.message.reply_text(msg)
        return REPORT_LOST_PHOTO
        
    name = context.user_data.get('lost_item_name')
    desc = context.user_data.get('lost_item_desc')
    contact = context.user_data.get('lost_item_contact')
    
    await update.message.reply_text(
        "🔄 Submitting report..." if lang == "en" else "🔄 جاري إرسال البلاغ..."
    )
    
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(
                f"{API_URL}/lost_found/report",
                json={
                    "telegram_id": user_id,
                    "name": name,
                    "description": desc,
                    "contact": contact,
                    "image_file_id": image_file_id
                }
            )
        if r.status_code == 200:
            success_msg = (
                "✅ **Lost item reported successfully!**"
                if lang == "en" else
                "✅ **تم تسجيل بلاغ المفقودات بنجاح!**"
            )
            await update.message.reply_text(success_msg, reply_markup=get_main_menu_keyboard(lang), parse_mode="Markdown")
        else:
            err = r.json().get('detail', 'Could not submit report.')
            await update.message.reply_text(f"❌ Failed to submit: {err}", reply_markup=get_main_menu_keyboard(lang))
    except Exception as e:
        logger.exception("Error reporting lost item")
        await update.message.reply_text("Service unavailable.", reply_markup=get_main_menu_keyboard(lang))
        
    return MAIN_MENU


async def global_chat_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_text = update.message.text.lower()
    quiz_keywords = ['quiz', 'test', 'كويز', 'امتحان', 'اختبار', 'اسئله', 'أسئلة']
    
    if any(keyword in user_text for keyword in quiz_keywords):
        import re
        raw_text = update.message.text.strip()
        topic_match = re.search(r'about\s+(.+)$', raw_text, re.IGNORECASE)
        custom_topic = topic_match.group(1).strip() if topic_match else raw_text
        custom_topic = re.sub(r'^(generate|create|make)\s+\d+\s*(?:mcq\s*)?(?:questions?\s*)?(?:about\s*)?', '', custom_topic, flags=re.IGNORECASE).strip() or custom_topic
        await update.message.reply_text("⏳ جاري تجهيز الاختبار التفاعلي، لحظات...")
        await generate_and_send_interactive_quiz(update, context, custom_topic=custom_topic)
        return MAIN_MENU

    text = update.message.text.strip() if update.message.text else ""
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')

    if context.user_data.get("submitting_assignment_id"):
        return await student_submit_assignment_doc_handler(update, context)
    
    # List of standard menu buttons
    buttons = [
        "✅ Record Attendance", "✅ تسجيل الحضور",
        "📋 Attendance", "📋 الحضور", "🎓 Grades", "🎓 درجاتي",
        "📅 Deadlines", "📅 المواعيد", "❓ FAQs", "❓ الأسئلة الشائعة",
        "🔍 Lost & Found", "🔍 المفقودات", "📖 Study Mode", "📖 وضع الدراسة",
        "🤖 ML Features", "🤖 الذكاء الاصطناعي", "⚙️ Settings", "⚙️ الإعدادات",
        "English", "العربية", "🔙 Main Menu", "🔙 القائمة الرئيسية",
        "🚪 Logout", "🚪 تسجيل الخروج", "🔔 Enable Notif.", "🔔 تفعيل التنبيهات",
        "🔕 Disable Notif.", "🔕 تعطيل التنبيهات", "⚠️ Check Risk Level",
        "⚠️ فحص مستوى الخطر", "📈 View Risk Trend", "📈 عرض منحنى المخاطر",
        "🧭 Academic Advisor", "🧭 المرشد الأكاديمي",
        "🗓️ Smart Study Plan", "🗓️ خطة مذاكرة ذكية",
        "🔔 Notifications", "🔔 التنبيهات",
        "📅 Schedule Assistant", "📅 مساعد الجدول",
        "📝 Assignments", "📢 Announcements",
        "➕ Report Lost Item", "➕ الإبلاغ عن مفقود",
        FACULTY_DIRECTORY_BUTTON_EN, FACULTY_DIRECTORY_BUTTON_AR,
        "👨🏫 Faculty Directory", "👨🏫 دليل الدكاترة",
        "⚽ Student Activities", "⚽ الأنشطة الطلابية",
        "📚 الخدمات الأكاديمية", "📚 Academic Services",
        "🏛️ خدمات الكلية", "🏛️ College Services",
        "🤖 مساعدة وذكاء اصطناعي", "🤖 AI & Help",
        "🔙 رجوع", "🔙 رجوع للقائمة الرئيسية", "🔙 Back", "🔙 Back to Main Menu",
        "📚 الماتريال والمحاضرات", "📚 Course Materials",
        "🔙 Cancel Submission"
    ]
    
    if text in buttons:
        return await menu_handler(update, context)

    await update.message.reply_text(
        "عفواً، لم أفهم. يرجى استخدام الأزرار المتاحة في القائمة للتعامل مع البوت."
    )
    return MAIN_MENU


async def prof_global_chat_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip() if update.message.text else ""
    user_id = update.effective_user.id
    
    prof_buttons = [
        "🏁 Start Class Session", "📊 View Active Sessions",
        "📤 Upload Course Materials", "🚪 Professor Logout",
        "🔙 Professor Menu",
        "📋 Manage Roster",
        "📊 Download Grade Sheet", "📊 Attendance Gradebook",
        "⚙️ Configure Attendance/Grades", "⚙️ Configure Grading",
        "📝 Assignments", "📢 Announcements",
        "🧩 Create Quiz",
        "📚 Course Management", "📊 Attendance & Grades",
        "📝 Assessments", "📢 Communication", "⚙️ Settings",
        "📥 Inbox", "📥 صندوق الرسائل الواردة",
    ]
    
    if text in prof_buttons:
        return await professor_menu_handler(update, context)
        
    # Visual typing cue
    await update.message.reply_chat_action(action="typing")
    temp_message = await update.message.reply_text("🧠 Thinking...")
    
    try:
        from app.ml.pdf_qa import ask_open_domain_gemini
        response = await ask_open_domain_gemini(text, str(user_id))
        try:
            await safe_edit(temp_message, response, parse_mode="Markdown")
        except Exception:
            await safe_edit(temp_message, response)
    except Exception as e:
        logger.exception("Professor global chat handler failed")
        await safe_edit(temp_message, user_friendly_error(e, lang="en"))
        
    return PROF_MENU


async def generate_and_send_interactive_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE, custom_topic=None):
    lang = context.user_data.get('lang', 'en')
    current_study = context.user_data.get('study_course')
    
    topic = custom_topic if custom_topic else (f"general topics in {current_study}" if current_study else "General academic knowledge")
    course_code = current_study

    user_id = update.effective_user.id
    from app.db.database import db_instance
    student_doc = db_instance.students.find_one({
        "$or": [
            {"telegram_id": user_id},
            {"telegram_chat_id": user_id}
        ]
    })
    
    courses = []
    if student_doc:
        enrollments = list(db_instance.enrollments.find({"student_id": student_doc["student_id"]}))
        course_ids = [e["course_id"] for e in enrollments]
        courses = list(db_instance.courses.find({"course_id": {"$in": course_ids}}))
        
    if not courses:
        await update.message.reply_text(
            'عفواً، لم أتمكن من العثور على مواد مسجلة لك لإنشاء الاختبار.'
        )
        return

    student_courses_str = ", ".join([f"{c['course_code']}: {c.get('name_en', '')} / {c.get('name_ar', '')}" for c in courses])
    system_prompt = (
        "You are a university professor. Generate a Telegram-compatible multiple-choice quiz "
        f"STRICTLY about the following subjects: {student_courses_str}. "
        "DO NOT generate questions about general topics, internet culture, or FAQs. "
        "Focus ONLY on academic concepts related to these specific courses."
    )
    
    processing_msg = await update.message.reply_text(
        "🧠 Preparing your quiz…" if lang == "en" else "🧠 جاري تجهيز الاختبار…"
    )
    
    from app.ml.pdf_qa import (
        get_course_vector_store_path,
        get_embeddings_model,
        FAISS,
        get_groq_api_key,
        Groq,
        build_retrieved_context,
        _context_has_educational_text,
    )
    import json
    import os
    import re
    
    context_str = ""
    if course_code and course_code != 'general':
        store_path = get_course_vector_store_path(course_code)
        if os.path.exists(store_path):
            try:
                embeddings = get_embeddings_model()
                vector_store = FAISS.load_local(store_path, embeddings, allow_dangerous_deserialization=True)
                context_str, _, _ = build_retrieved_context(
                    vector_store,
                    f"Key concepts and definitions: {topic}",
                    k=4,
                )
                if not _context_has_educational_text(context_str):
                    context_str = ""
            except Exception as e:
                logger.error(f"Error loading FAISS store for quiz: {e}")
                
    if not context_str.strip():
        context_str = "Use your general academic knowledge."
        
    try:
        api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
        if not api_key:
            await safe_edit(processing_msg, user_friendly_error(lang=lang, context="quiz"))
            return
        if Groq is None:
            await safe_edit(processing_msg, user_friendly_error(lang=lang, context="quiz"))
            return
        client = Groq(api_key=api_key)
        user_prompt = (
            f"Study material excerpts:\n{context_str}\n\n"
            f"Generate 5 multiple-choice questions about the SUBJECT MATTER in the excerpts "
            f"(topic focus: \"{topic}\"). "
            "Do NOT ask about page numbers, chunks, filenames, or document structure. "
            "Return ONLY a valid JSON array. Format strictly as: "
            "[{\"question\": \"...\", \"options\": [\"A\", \"B\", \"C\", \"D\"], \"correct_option_index\": 0}]. "
            "Ensure exactly 4 options per question."
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            temperature=0.4
        )
        
        prompt = (
            f"Context: {context_str}\n\n"
            f"You are a strict JSON-only API. Generate 5 multiple-choice questions focusing on the user's requested topic: \"{topic}\". "
            "Return ONLY a valid JSON array. DO NOT include greetings or conversational text. "
            "Format strictly as: [{\"question\": \"...\", \"options\": [\"A\", \"B\", \"C\", \"D\"], \"correct_option_index\": 0}]. "
            "Ensure exactly 4 options per question."
        )
        
        content = response.choices[0].message.content.strip()
        logger.info(f"Raw quiz LLM output: {content}")
        
        # Clean potential markdown wrapping using regex
        clean_content = content.strip()
        json_block_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', clean_content)
        if json_block_match:
            clean_content = json_block_match.group(1).strip()
        else:
            clean_content = re.sub(r'^```(?:json)?\s*', '', clean_content)
            clean_content = re.sub(r'\s*```$', '', clean_content)
        clean_content = clean_content.strip()
        logger.info(f"Cleaned quiz JSON content: {clean_content}")
        
        quiz_data = json.loads(clean_content)
        from app.services.ai_quiz_generator import sanitize_quiz_questions
        quiz_data = sanitize_quiz_questions(quiz_data, topic=topic)
        if not quiz_data:
            await processing_msg.edit_text(
                "❌ Could not generate valid quiz questions. Please try a more specific topic."
                if lang == "en" else
                "❌ تعذر إنشاء أسئلة صالحة. يرجى تجربة موضوع أكثر تحديداً."
            )
            return
        await processing_msg.delete()
        
        for q in quiz_data[:5]:
            correct_id = q.get("correct_option_index", q.get("correct_index", 0))
            await context.bot.send_poll(
                chat_id=update.effective_chat.id,
                question=q["question"][:300],
                options=[opt[:100] for opt in q["options"]],
                type="quiz",
                correct_option_id=correct_id,
                is_anonymous=False
            )
            
    except Exception as e:
        logger.error(f"Error generating quiz: {e}", exc_info=True)
        await safe_edit(
            processing_msg,
            user_friendly_error(e, lang=lang, context="quiz"),
        )

async def interactive_quiz_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generates an interactive native Telegram quiz using Gemini structured JSON response."""
    lang = context.user_data.get('lang', 'en')
    current_study = context.user_data.get('study_course')
    
    if not current_study:
        await update.message.reply_text(
            "❌ Please enter Course Study Mode first by selecting a course under `/study`."
            if lang == "en" else
            "❌ يرجى الدخول إلى وضع دراسة المقرر أولاً عن طريق اختيار مقرر دراسي تحت الأمر `/study`."
        )
        return STUDY_MODE
        
    topic = " ".join(context.args) if context.args else None
    await generate_and_send_interactive_quiz(update, context, custom_topic=topic)
    return STUDY_MODE


def _faculty_dept_intro(lang: str) -> str:
    if lang == "ar":
        return (
            "👨‍🏫 **دليل أعضاء هيئة التدريس**\n"
            "اختر القسم لعرض بيانات التواصل:"
        )
    return (
        "👨‍🏫 **Faculty Staff Directory**\n"
        "Select a department to view contact details:"
    )


async def _college_callback_debounced(query, context, bucket: str) -> bool:
    """Return True when the callback should be ignored (rapid repeat clicks)."""
    import time

    now = time.monotonic()
    ts_key = f"_cb_ts_{bucket}"
    if now - context.user_data.get(ts_key, 0.0) < COLLEGE_CALLBACK_DEBOUNCE_SEC:
        try:
            await query.answer()
        except Exception:
            pass
        return True
    context.user_data[ts_key] = now
    return False


def _faculty_dept_keyboard(lang: str = "ar") -> InlineKeyboardMarkup:
    if lang == "ar":
        row1 = [
            InlineKeyboardButton("💻 علوم الحاسب (CS)", callback_data="dept_CS"),
            InlineKeyboardButton("📊 نظم المعلومات (IS)", callback_data="dept_IS"),
        ]
        row2 = [
            InlineKeyboardButton("🌐 تكنولوجيا المعلومات (IT)", callback_data="dept_IT"),
            InlineKeyboardButton("🎨 الوسائط المتعددة (MM)", callback_data="dept_MM"),
        ]
    else:
        row1 = [
            InlineKeyboardButton("💻 Computer Science (CS)", callback_data="dept_CS"),
            InlineKeyboardButton("📊 Information Systems (IS)", callback_data="dept_IS"),
        ]
        row2 = [
            InlineKeyboardButton("🌐 Information Technology (IT)", callback_data="dept_IT"),
            InlineKeyboardButton("🎨 Multimedia (MM)", callback_data="dept_MM"),
        ]
    return InlineKeyboardMarkup([row1, row2])


def _parse_dept_callback_data(data: str) -> tuple[str, int]:
    """Parse dept_CS or dept_CS_page_2 into (dept_code, page_index)."""
    raw = data.replace("dept_", "", 1)
    if "_pageinfo_" in raw:
        dept_code, page_str = raw.split("_pageinfo_", 1)
        return dept_code, int(page_str)
    if "_page_" in raw:
        dept_code, page_str = raw.rsplit("_page_", 1)
        return dept_code, int(page_str)
    return raw, 0


def _faculty_dept_pagination_keyboard(
    dept_code: str,
    page: int,
    total: int,
    prof_id: Any,
    lang: str,
) -> InlineKeyboardMarkup:
    msg_btn = "📧 مراسلة الدكتور" if lang == "ar" else "📧 Message Professor"
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(msg_btn, callback_data=f"msgprof_{prof_id}")]
    ]
    if total > 1:
        nav_row: list[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(
                InlineKeyboardButton(
                    "◀️ السابق" if lang == "ar" else "◀️ Previous",
                    callback_data=f"dept_{dept_code}_page_{page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                f"{page + 1} / {total}",
                callback_data=f"dept_{dept_code}_pageinfo_{page}",
            )
        )
        if page < total - 1:
            nav_row.append(
                InlineKeyboardButton(
                    "التالي ▶️" if lang == "ar" else "Next ▶️",
                    callback_data=f"dept_{dept_code}_page_{page + 1}",
                )
            )
        rows.append(nav_row)
    rows.append([
        InlineKeyboardButton(
            "🔙 رجوع للأقسام" if lang == "ar" else "🔙 Back to Departments",
            callback_data="dept_back",
        )
    ])
    return InlineKeyboardMarkup(rows)


def _parse_act_callback_data(data: str) -> tuple[str | None, int]:
    """Parse act_tech, act_sports_page_1, act_tech_pageinfo_0, act_back_cats."""
    if data == "act_back_cats":
        return "__back_cats__", 0
    if not data.startswith("act_"):
        return None, 0
    raw = data[4:]
    if "_pageinfo_" in raw:
        category, page_str = raw.split("_pageinfo_", 1)
        return category, int(page_str)
    if "_page_" in raw:
        category, page_str = raw.rsplit("_page_", 1)
        return category, int(page_str)
    if raw in ("tech", "sports"):
        return raw, 0
    return None, 0


def _activity_category_title(category: str, lang: str) -> str:
    if lang == "ar":
        return "💻 أندية تقنية" if category == "tech" else "🏆 أنشطة رياضية"
    return "💻 Tech Clubs" if category == "tech" else "🏆 Sports Activities"


def _activity_pagination_keyboard(
    category: str,
    page: int,
    total: int,
    activity_id: str,
    lang: str,
    joined: bool,
) -> InlineKeyboardMarkup:
    join_label = (
        "✅ مسجل بالفعل" if joined and lang == "ar"
        else "✅ Already joined" if joined
        else "🙋‍♂️ انضمام للنشاط" if lang == "ar"
        else "🙋‍♂️ Join Activity"
    )
    ann_label = "📣 آخر الإعلانات" if lang == "ar" else "📣 Latest Announcements"
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                join_label,
                callback_data=f"join_act_{activity_id}" if not joined else f"joined_act_{activity_id}",
            )
        ],
        [InlineKeyboardButton(ann_label, callback_data=f"act_ann_{activity_id}")],
    ]
    if total > 1:
        nav_row: list[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(
                InlineKeyboardButton(
                    "◀️ السابق" if lang == "ar" else "◀️ Previous",
                    callback_data=f"act_{category}_page_{page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                f"{page + 1} / {total}",
                callback_data=f"act_{category}_pageinfo_{page}",
            )
        )
        if page < total - 1:
            nav_row.append(
                InlineKeyboardButton(
                    "التالي ▶️" if lang == "ar" else "Next ▶️",
                    callback_data=f"act_{category}_page_{page + 1}",
                )
            )
        rows.append(nav_row)
    rows.append([
        InlineKeyboardButton(
            "🔙 رجوع للتصنيفات" if lang == "ar" else "🔙 Back to Categories",
            callback_data="act_back_cats",
        )
    ])
    return InlineKeyboardMarkup(rows)


def _student_activities_keyboard(lang: str = "ar") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "💻 أندية تقنية" if lang == "ar" else "💻 Tech Clubs",
                callback_data="act_tech",
            ),
            InlineKeyboardButton(
                "🏆 أنشطة رياضية" if lang == "ar" else "🏆 Sports",
                callback_data="act_sports",
            ),
        ],
        [
            InlineKeyboardButton(
                "🔙 رجوع لقائمة الكلية" if lang == "ar" else "🔙 Back to College Menu",
                callback_data="act_back",
            )
        ],
    ])


def _mongo_professor_lookup_sync() -> dict:
    """Build email/name → MongoDB professor doc lookup for Faculty Directory enrichment."""
    from app.db.database import db_instance

    lookup: dict = {}
    try:
        for doc in db_instance.professors.find({}):
            if doc.get("email"):
                lookup[str(doc["email"]).lower()] = doc
            if doc.get("name"):
                lookup[str(doc["name"]).lower()] = doc
    except Exception as exc:
        logging.warning("MongoDB professor lookup skipped: %s", exc)
    return lookup


def _faculty_display_fields(prof, lang: str, mongo_lookup: dict | None = None) -> dict:
    """Resolve office, hours, and availability for a FacultyMember row."""
    mongo_lookup = mongo_lookup or {}
    mongo_prof = None
    if getattr(prof, "email", None):
        mongo_prof = mongo_lookup.get(str(prof.email).lower())
    if not mongo_prof and getattr(prof, "name", None):
        mongo_prof = mongo_lookup.get(str(prof.name).lower())

    office = None
    office_hours = None
    is_available = None
    if mongo_prof:
        office = mongo_prof.get("office") or mongo_prof.get("office_room")
        office_hours = mongo_prof.get("office_hours")
        if "is_available" in mongo_prof:
            is_available = bool(mongo_prof["is_available"])

    if not office:
        office = getattr(prof, "office_room", None) or getattr(prof, "office", None)
    if not office_hours:
        office_hours = getattr(prof, "office_hours", None)

    if is_available is None:
        is_available = check_availability(office_hours) if office_hours else False

    if lang == "ar":
        return {
            "office": office or "غير محدد",
            "hours": office_hours or "غير محدد",
            "status": "🟢 متاح الآن في المكتب" if is_available else "🔴 غير متاح حالياً",
        }
    return {
        "office": office or "Not specified",
        "hours": office_hours or "Not specified",
        "status": "🟢 Available Now" if is_available else "🔴 Not Available Now",
    }


async def staff_directory_search_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query_text = update.message.text.strip()
    lang = context.user_data.get('lang', 'en')
    
    if query_text in ["🔙 Main Menu", "🔙 القائمة الرئيسية", "🔙 College Menu", "🔙 قائمة الكلية"]:
        await update.message.reply_text(
            "Back to College Menu:" if lang == "en" else "الرجوع لقائمة الكلية:",
            reply_markup=get_college_menu_keyboard(lang)
        )
        return COLLEGE_SUB_MENU

    from app.services.college_services_data import search_faculty

    try:
        mongo_lookup = await asyncio.to_thread(_mongo_professor_lookup_sync)
        professors = search_faculty(query_text)

        if not professors:
            msg = (
                "❌ لم أتمكن من العثور على عضو هيئة تدريس مطابق لبحثك."
                if lang == "ar"
                else "❌ I could not find any faculty member matching your search."
            )
        else:
            from app.services.college_services_data import COLLEGE_CARD_PARSE_MODE, format_faculty_card

            msg = (
                "👨‍🏫 **نتائج البحث — دليل أعضاء هيئة التدريس**\n\n"
                if lang == "ar"
                else "👨‍🏫 **Search Results — Faculty Staff Directory**\n\n"
            )
            blocks = []
            for prof in professors:
                fields = _faculty_display_fields(prof, lang, mongo_lookup)
                blocks.append(format_faculty_card(prof, fields, lang))
            msg += "\n\n".join(blocks)

        await update.message.reply_text(
            msg,
            reply_markup=get_college_menu_keyboard(lang),
            parse_mode=COLLEGE_CARD_PARSE_MODE,
        )
        return COLLEGE_SUB_MENU
    except Exception as e:
        logging.error(f"Error in staff search: {e}")
        fallback = (
            "تعذر إكمال البحث حالياً. يرجى اختيار القسم من دليل أعضاء هيئة التدريس."
            if lang == "ar"
            else "Search is temporarily unavailable. Please pick a department from the Faculty Staff Directory."
        )
        await update.message.reply_text(fallback, reply_markup=get_college_menu_keyboard(lang))
        return COLLEGE_SUB_MENU


async def dept_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    lang = context.user_data.get("lang", "en")

    if await _college_callback_debounced(query, context, "faculty_dept"):
        if data == "dept_back" or ("_page_" not in data and "_pageinfo_" not in data):
            return WAITING_FOR_DEPT
        return COLLEGE_SUB_MENU

    from app.services.college_services_data import (
        COLLEGE_CARD_PARSE_MODE,
        DEPT_LABELS,
        format_faculty_card,
        get_faculty_for_department,
    )

    if data == "dept_back":
        try:
            await query.edit_message_text(
                _faculty_dept_intro(lang),
                reply_markup=_faculty_dept_keyboard(lang),
                parse_mode=COLLEGE_CARD_PARSE_MODE,
            )
        except Exception:
            await query.message.reply_text(
                _faculty_dept_intro(lang),
                reply_markup=_faculty_dept_keyboard(lang),
                parse_mode=COLLEGE_CARD_PARSE_MODE,
            )
        await query.answer()
        return WAITING_FOR_DEPT

    if "_pageinfo_" in data:
        dept_code, page = _parse_dept_callback_data(data)
        professors = get_faculty_for_department(dept_code)
        total = len(professors)
        await query.answer(f"{page + 1} / {total}" if total else "—")
        return COLLEGE_SUB_MENU

    dept_code, page = _parse_dept_callback_data(data)

    try:
        mongo_lookup = await asyncio.to_thread(_mongo_professor_lookup_sync)
        professors = get_faculty_for_department(dept_code)
        dept_label = DEPT_LABELS.get(dept_code, {}).get(
            "ar" if lang == "ar" else "en", dept_code
        )

        if not professors:
            msg = (
                f"لا توجد بيانات أعضاء هيئة تدريس مسجلة لقسم {dept_label} حالياً."
                if lang == "ar"
                else f"No faculty records are available for {dept_label} at the moment."
            )
            try:
                await query.edit_message_text(
                    msg,
                    reply_markup=_faculty_dept_keyboard(lang),
                )
            except Exception:
                await query.message.reply_text(msg, reply_markup=_faculty_dept_keyboard(lang))
            await query.answer()
            return WAITING_FOR_DEPT

        total = len(professors)
        page = max(0, min(page, total - 1))
        prof = professors[page]
        fields = _faculty_display_fields(prof, lang, mongo_lookup)
        card = format_faculty_card(
            prof,
            fields,
            lang,
            dept_label=dept_label,
            page=page,
            total=total,
        )
        keyboard = _faculty_dept_pagination_keyboard(
            dept_code, page, total, prof.id, lang
        )

        try:
            await query.edit_message_text(
                card,
                reply_markup=keyboard,
                parse_mode=COLLEGE_CARD_PARSE_MODE,
            )
        except Exception:
            await query.message.reply_text(
                card,
                reply_markup=keyboard,
                parse_mode=COLLEGE_CARD_PARSE_MODE,
            )
        await query.answer()

    except Exception as e:
        logging.error(f"Error querying departments: {e}")
        fallback = (
            "تعذر تحميل بيانات القسم. يرجى المحاولة مرة أخرى."
            if lang == "ar"
            else "Could not load department data. Please try again."
        )
        try:
            await query.edit_message_text(fallback, reply_markup=_faculty_dept_keyboard(lang))
        except Exception:
            await query.message.reply_text(fallback, reply_markup=_faculty_dept_keyboard(lang))
        await query.answer()

    return COLLEGE_SUB_MENU


def _prof_message_category_keyboard(lang: str) -> InlineKeyboardMarkup:
    from app.services.college_services_data import MESSAGE_CATEGORIES

    cancel_label = "🔙 إلغاء" if lang == "ar" else "🔙 Cancel"
    if lang == "ar":
        return InlineKeyboardMarkup([
            [InlineKeyboardButton(MESSAGE_CATEGORIES["scientific"]["ar"], callback_data="msgcat_scientific")],
            [InlineKeyboardButton(MESSAGE_CATEGORIES["absence"]["ar"], callback_data="msgcat_absence")],
            [InlineKeyboardButton(MESSAGE_CATEGORIES["grades"]["ar"], callback_data="msgcat_grades")],
            [InlineKeyboardButton(cancel_label, callback_data="msgprof_cancel")],
        ])
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(MESSAGE_CATEGORIES["scientific"]["en"], callback_data="msgcat_scientific")],
        [InlineKeyboardButton(MESSAGE_CATEGORIES["absence"]["en"], callback_data="msgcat_absence")],
        [InlineKeyboardButton(MESSAGE_CATEGORIES["grades"]["en"], callback_data="msgcat_grades")],
        [InlineKeyboardButton(cancel_label, callback_data="msgprof_cancel")],
    ])


async def _edit_college_flow_message(
    query,
    context,
    text: str,
    reply_markup=None,
    parse_mode: str | None = None,
) -> None:
    """Update the active college messaging UI message without stacking keyboards."""
    from app.services.college_services_data import COLLEGE_CARD_PARSE_MODE

    mode = parse_mode or COLLEGE_CARD_PARSE_MODE
    chat_id = query.message.chat_id
    flow_msg_id = context.user_data.get("college_flow_message_id")

    if flow_msg_id:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=flow_msg_id,
                text=text,
                reply_markup=reply_markup,
                parse_mode=mode,
            )
            return
        except Exception:
            pass

    try:
        await query.edit_message_text(
            text=text,
            reply_markup=reply_markup,
            parse_mode=mode,
        )
        context.user_data["college_flow_message_id"] = query.message.message_id
    except Exception:
        sent = await query.message.reply_text(
            text,
            reply_markup=reply_markup,
            parse_mode=mode,
        )
        context.user_data["college_flow_message_id"] = sent.message_id


def _professor_message_action_keyboard(message_id: str, lang: str) -> InlineKeyboardMarkup:
    if lang == "ar":
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ قبول", callback_data=f"promsg_accept_{message_id}"),
                InlineKeyboardButton("❌ رفض", callback_data=f"promsg_reject_{message_id}"),
            ],
            [
                InlineKeyboardButton(
                    "📅 راجع الساعات المكتبية",
                    callback_data=f"promsg_office_{message_id}",
                )
            ],
        ])
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Accept", callback_data=f"promsg_accept_{message_id}"),
            InlineKeyboardButton("❌ Reject", callback_data=f"promsg_reject_{message_id}"),
        ],
        [
            InlineKeyboardButton(
                "📅 See Office Hours",
                callback_data=f"promsg_office_{message_id}",
            )
        ],
    ])


async def show_professor_inbox(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from app.db.database import db_instance
    from app.services.college_services_data import (
        MESSAGE_CATEGORIES,
        get_grouped_inbox_messages,
    )

    user_id = update.effective_user.id
    lang = context.user_data.get("lang", "en")
    professor = await asyncio.to_thread(
        db_instance.professors.find_one,
        {"$or": [{"telegram_id": user_id}, {"telegram_chat_id": user_id}]},
    )
    if not professor:
        await update.message.reply_text(
            "Professor profile not found." if lang == "en" else "لم يتم العثور على ملف الأستاذ.",
            reply_markup=get_prof_communication_keyboard(),
        )
        return PROF_MENU

    from app.services.college_services_data import get_professor_inbox_query

    inbox_query = get_professor_inbox_query(professor)
    print(
        f"DEBUG: Searching inbox for prof_id={professor.get('professor_id')} "
        f"email={professor.get('email')} criteria={inbox_query}"
    )

    grouped = await asyncio.to_thread(get_grouped_inbox_messages, db_instance, professor)
    total = sum(len(items) for items in grouped.values())
    if total == 0:
        await update.message.reply_text(
            "📥 **Inbox is empty.** No student messages yet."
            if lang == "en"
            else "📥 **صندوق الرسائل فارغ.** لا توجد رسائل من الطلاب حتى الآن.",
            reply_markup=get_prof_communication_keyboard(),
            parse_mode="Markdown",
        )
        return PROF_MENU

    header = (
        "📥 **Inbox — grouped by category**"
        if lang == "en"
        else "📥 **صندوق الرسائل — مرتب حسب التصنيف**"
    )
    await update.message.reply_text(header, parse_mode="Markdown")

    for category_key, meta in MESSAGE_CATEGORIES.items():
        messages = grouped.get(category_key) or []
        if not messages:
            continue
        cat_title = meta["en"] if lang == "en" else meta["ar"]
        await update.message.reply_text(
            f"{'─' * 12}\n{cat_title} ({len(messages)})",
            parse_mode="Markdown",
        )
        for msg in messages[:10]:
            status = msg.get("status", "pending")
            status_icon = "🟡" if status == "pending" else "🟢" if status == "accepted" else "🔴"
            preview = (msg.get("message_text") or "")[:180]
            timestamp = (msg.get("timestamp") or "")[:16].replace("T", " ")
            card = (
                f"{status_icon} **{msg.get('student_name', 'Student')}**\n"
                f"🕒 {timestamp}\n"
                f"💬 {preview}"
            )
            keyboard = None
            if status == "pending":
                keyboard = _professor_message_action_keyboard(msg["message_id"], lang)
            await update.message.reply_text(
                card,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )

    await update.message.reply_text(
        "End of inbox." if lang == "en" else "نهاية صندوق الرسائل.",
        reply_markup=get_prof_communication_keyboard(),
    )
    return PROF_MENU


async def msgprof_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    lang = context.user_data.get("lang", "en")

    if data == "msgprof_cancel":
        await query.answer()
        context.user_data.pop("messaging_prof_id", None)
        context.user_data.pop("messaging_category", None)
        cancelled = "🔙 **تم الإلغاء.**" if lang == "ar" else "🔙 **Cancelled.**"
        await _edit_college_flow_message(query, context, cancelled, reply_markup=None)
        context.user_data.pop("college_flow_message_id", None)
        await query.message.reply_text(
            "College Services Menu:" if lang == "en" else "قائمة خدمات الكلية:",
            reply_markup=get_college_menu_keyboard(lang),
        )
        return COLLEGE_SUB_MENU

    await query.answer()

    prof_id = data.replace("msgprof_", "", 1)
    context.user_data["messaging_prof_id"] = prof_id
    context.user_data.pop("messaging_category", None)
    context.user_data["college_flow_message_id"] = query.message.message_id

    prompt = (
        "📬 **اختر تصنيف رسالتك للدكتور:**"
        if lang == "ar"
        else "📬 **Choose a message category for the professor:**"
    )
    await _edit_college_flow_message(
        query,
        context,
        prompt,
        reply_markup=_prof_message_category_keyboard(lang),
    )
    return COLLEGE_SUB_MENU


async def msgcat_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    category = query.data.replace("msgcat_", "", 1)
    lang = context.user_data.get("lang", "en")
    prof_id = context.user_data.get("messaging_prof_id")

    from app.services.college_services_data import MESSAGE_CATEGORIES

    if category not in MESSAGE_CATEGORIES or not prof_id:
        await _edit_college_flow_message(
            query,
            context,
            "Session expired. Open the faculty directory again."
            if lang == "en"
            else "انتهت الجلسة. يرجى فتح دليل أعضاء هيئة التدريس مرة أخرى.",
            reply_markup=None,
        )
        return COLLEGE_SUB_MENU

    context.user_data["messaging_category"] = category
    cat_label = MESSAGE_CATEGORIES[category]["en" if lang == "en" else "ar"]
    prompt = (
        f"✍️ **{cat_label}**\n\nاكتب رسالتك الآن (نص واضح ومختصر). سيتم حفظها في صندوق الدكتور دون إزعاجه مباشرة."
        if lang == "ar"
        else f"✍️ **{cat_label}**\n\nType your message now (clear and concise). It will be saved to the professor inbox."
    )
    cancel_label = "🔙 إلغاء" if lang == "ar" else "🔙 Cancel"
    compose_keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(cancel_label, callback_data="msgprof_cancel")]
    ])
    await _edit_college_flow_message(query, context, prompt, reply_markup=compose_keyboard)
    return EXPECTING_PROF_MESSAGE


async def handle_prof_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg_text = (update.message.text or "").strip()
    prof_id = context.user_data.get("messaging_prof_id")
    category = context.user_data.get("messaging_category")
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    if msg_text in ["🔙 إلغاء", "🔙 Cancel", "🔙 رجوع", "🔙 Back"]:
        context.user_data.pop("messaging_prof_id", None)
        context.user_data.pop("messaging_category", None)
        await update.message.reply_text(
            "College Services Menu:" if lang == "en" else "قائمة خدمات الكلية:",
            reply_markup=get_college_menu_keyboard(lang),
        )
        return COLLEGE_SUB_MENU

    if not prof_id or not category:
        await update.message.reply_text(
            "Session expired. Please open the faculty directory again."
            if lang == "en"
            else "انتهت الجلسة. يرجى فتح دليل أعضاء هيئة التدريس مرة أخرى.",
            reply_markup=get_college_menu_keyboard(lang),
        )
        return COLLEGE_SUB_MENU

    from app.db.database import db_instance
    from app.services.college_services_data import save_professor_message

    student = await asyncio.to_thread(
        db_instance.students.find_one,
        {"$or": [{"telegram_id": user_id}, {"telegram_chat_id": user_id}]},
    )
    student_id = student.get("student_id") if student else None
    student_name = (
        (student.get("full_name_ar") or student.get("full_name_en") or "Student")
        if student
        else (update.effective_user.full_name or "Student")
    )

    ok, reason, _saved = await asyncio.to_thread(
        save_professor_message,
        db_instance,
        prof_target_id=str(prof_id),
        student_id=student_id,
        student_name=student_name,
        student_telegram_id=user_id,
        category=category,
        message_text=msg_text,
        lang=lang,
    )

    if ok:
        context.user_data.pop("messaging_prof_id", None)
        context.user_data.pop("messaging_category", None)
        context.user_data.pop("college_flow_message_id", None)
        success = (
            "✅ **تم إرسال رسالتك إلى صندوق الدكتور بنجاح.**\n"
            "سيتم مراجعتها ضمن التصنيف الذي اخترته دون إرسالها كرسالة مباشرة."
            if lang == "ar"
            else "✅ **Your message was delivered to the professor inbox.**\n"
            "It will be reviewed under the category you selected."
        )
        await update.message.reply_text(success, parse_mode="Markdown")
    elif reason == "rate_limited":
        success = (
            "⏳ **لديك رسالة معلقة بنفس التصنيف.**\n"
            "يرجى انتظار رد الدكتور قبل إرسال رسالة أخرى من نفس النوع."
            if lang == "ar"
            else "⏳ **You already have a pending message in this category.**\n"
            "Please wait for the professor to respond before sending another."
        )
        cancel_kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "❌ إلغاء الرسالة المعلقة" if lang == "ar" else "❌ Cancel pending message",
                    callback_data=f"msgclear_{prof_id}_{category}",
                )
            ]
        ])
        await update.message.reply_text(success, reply_markup=cancel_kb, parse_mode="Markdown")
        context.user_data.pop("messaging_prof_id", None)
        context.user_data.pop("messaging_category", None)
        context.user_data.pop("college_flow_message_id", None)
    else:
        context.user_data.pop("messaging_prof_id", None)
        context.user_data.pop("messaging_category", None)
        context.user_data.pop("college_flow_message_id", None)
        success = (
            "❌ تعذر حفظ الرسالة. يرجى المحاولة لاحقاً."
            if lang == "ar"
            else "❌ Could not save your message. Please try again later."
        )
        await update.message.reply_text(success, parse_mode="Markdown")

    await update.message.reply_text(
        "Back to College Menu:" if lang == "en" else "الرجوع لقائمة الكلية:",
        reply_markup=get_college_menu_keyboard(lang),
    )
    return COLLEGE_SUB_MENU


async def msgclear_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    lang = context.user_data.get("lang", "en")
    data = query.data.replace("msgclear_", "", 1)

    from app.db.database import db_instance
    from app.services.college_services_data import (
        MESSAGE_CATEGORIES,
        clear_pending_professor_message,
    )

    prof_id = None
    category = None
    for cat_key in MESSAGE_CATEGORIES:
        suffix = f"_{cat_key}"
        if data.endswith(suffix):
            prof_id = data[: -len(suffix)]
            category = cat_key
            break

    if not prof_id or not category:
        await query.answer(
            "طلب غير صالح." if lang == "ar" else "Invalid request.",
            show_alert=True,
        )
        return COLLEGE_SUB_MENU

    cleared = await asyncio.to_thread(
        clear_pending_professor_message,
        db_instance,
        prof_target_id=prof_id,
        student_telegram_id=query.from_user.id,
        category=category,
    )

    if cleared > 0:
        note = (
            "✅ **تم إلغاء الرسالة المعلقة.**\nيمكنك الآن إرسال رسالة جديدة."
            if lang == "ar"
            else "✅ **Pending message cancelled.**\nYou can send a new message now."
        )
    else:
        note = (
            "ℹ️ **لم يتم العثور على رسالة معلقة.**"
            if lang == "ar"
            else "ℹ️ **No pending message was found.**"
        )

    try:
        await query.edit_message_text(note, parse_mode="Markdown")
    except Exception:
        await query.message.reply_text(note, parse_mode="Markdown")

    await query.message.reply_text(
        "College Services Menu:" if lang == "en" else "قائمة خدمات الكلية:",
        reply_markup=get_college_menu_keyboard(lang),
    )
    return COLLEGE_SUB_MENU


async def prof_inbox_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    if not data.startswith("promsg_"):
        return PROF_MENU

    parts = data.split("_", 2)
    if len(parts) < 3:
        return PROF_MENU
    action = parts[1]
    message_id = parts[2]
    lang = context.user_data.get("lang", "en")
    user_id = update.effective_user.id

    from app.db.database import db_instance
    from app.services.college_services_data import (
        PROFESSOR_INBOX_ACTIONS,
        apply_professor_message_action,
    )

    professor = await asyncio.to_thread(
        db_instance.professors.find_one,
        {"$or": [{"telegram_id": user_id}, {"telegram_chat_id": user_id}]},
    )
    if not professor:
        await query.answer("Unauthorized", show_alert=True)
        return PROF_MENU

    ok, msg_doc = await asyncio.to_thread(
        apply_professor_message_action,
        db_instance,
        message_id,
        action,
        professor,
    )
    if not ok or not msg_doc:
        await query.answer(
            "Message not found." if lang == "en" else "لم يتم العثور على الرسالة.",
            show_alert=True,
        )
        return PROF_MENU

    action_meta = PROFESSOR_INBOX_ACTIONS[action]
    action_label = action_meta["en"] if lang == "en" else action_meta["ar"]
    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text(
        f"✅ Response recorded: **{action_label}**"
        if lang == "en"
        else f"✅ تم تسجيل الرد: **{action_label}**",
        parse_mode="Markdown",
    )

    student_chat = msg_doc.get("student_telegram_id")
    if student_chat:
        if action == "accept":
            student_note = (
                "✅ تم **قبول** طلبك/رسالتك من قبل الدكتور."
                if lang == "ar"
                else "✅ Your message was **accepted** by the professor."
            )
        elif action == "reject":
            student_note = (
                "❌ تم **رفض** طلبك/رسالتك. يمكنك التواصل خلال الساعات المكتبية."
                if lang == "ar"
                else "❌ Your message was **declined**. You may follow up during office hours."
            )
        else:
            office = professor.get("office_hours") or professor.get("office") or ""
            student_note = (
                f"📅 يرجى **مراجعة الساعات المكتبية**:\n{office or 'راجع دليل أعضاء هيئة التدريس.'}"
                if lang == "ar"
                else f"📅 Please **check office hours**:\n{office or 'See the faculty directory.'}"
            )
        try:
            await safe_push_notification(
                context.bot,
                student_chat,
                student_note,
                parse_mode="Markdown",
            )
        except Exception as exc:
            logging.warning("Could not notify student about inbox action: %s", exc)

    return PROF_MENU


async def _show_activity_category_picker(query, lang: str) -> None:
    from app.services.college_services_data import COLLEGE_CARD_PARSE_MODE

    intro = (
        "⚽ **الأنشطة الطلابية**\n"
        "اختر التصنيف لاستكشاف النوادي والأنشطة:"
        if lang == "ar"
        else "⚽ **Student Activities**\n"
        "Choose a category to explore clubs and activities:"
    )
    try:
        await query.edit_message_text(
            intro,
            reply_markup=_student_activities_keyboard(lang),
            parse_mode=COLLEGE_CARD_PARSE_MODE,
        )
    except Exception:
        await query.message.reply_text(
            intro,
            reply_markup=_student_activities_keyboard(lang),
            parse_mode=COLLEGE_CARD_PARSE_MODE,
        )


async def _render_activity_page(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    category: str,
    page: int,
    lang: str,
) -> None:
    from app.db.database import db_instance
    from app.services.college_services_data import (
        COLLEGE_CARD_PARSE_MODE,
        activity_id_str,
        count_activity_participants,
        format_activity_card_text,
        get_activities_for_category,
        is_student_registered,
    )

    user_id = query.from_user.id
    student = await asyncio.to_thread(
        db_instance.students.find_one,
        {"$or": [{"telegram_id": user_id}, {"telegram_chat_id": user_id}]},
    )
    student_id = student.get("student_id") if student else None

    activities = get_activities_for_category(category)
    category_title = _activity_category_title(category, lang)

    if not activities:
        empty = (
            "لا توجد أنشطة في هذا التصنيف حالياً."
            if lang == "ar"
            else "No activities found in this category yet."
        )
        try:
            await query.edit_message_text(
                empty,
                reply_markup=_student_activities_keyboard(lang),
                parse_mode=COLLEGE_CARD_PARSE_MODE,
            )
        except Exception:
            await query.message.reply_text(
                empty,
                reply_markup=_student_activities_keyboard(lang),
                parse_mode=COLLEGE_CARD_PARSE_MODE,
            )
        return

    total = len(activities)
    page = max(0, min(page, total - 1))
    act = activities[page]
    act_id = activity_id_str(act)
    joined = is_student_registered(db_instance, act_id, student_id)
    count = count_activity_participants(db_instance, act_id)
    card = format_activity_card_text(
        act,
        count,
        lang,
        joined=joined,
        page=page,
        total=total,
        category_title=category_title,
    )
    keyboard = _activity_pagination_keyboard(category, page, total, act_id, lang, joined)
    try:
        await query.edit_message_text(
            card,
            reply_markup=keyboard,
            parse_mode=COLLEGE_CARD_PARSE_MODE,
        )
    except Exception:
        await query.message.reply_text(
            card,
            reply_markup=keyboard,
            parse_mode=COLLEGE_CARD_PARSE_MODE,
        )


async def student_activities_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    lang = context.user_data.get("lang", "en")

    if data.startswith("join_act_") or data.startswith("joined_act_"):
        if not data.startswith("join_act_"):
            await query.answer(
                "أنت مسجل بالفعل ✅" if lang == "ar" else "Already registered ✅",
                show_alert=True,
            )
            return STUDENT_ACTIVITIES_MENU

        if await _college_callback_debounced(query, context, "activity_join"):
            return STUDENT_ACTIVITIES_MENU

        activity_id = data.replace("join_act_", "", 1)
        from app.db.database import db_instance
        from app.services.college_services_data import (
            activity_id_str,
            get_activity_by_id,
            get_activities_for_category,
            join_activity,
        )

        user_id = query.from_user.id
        student = await asyncio.to_thread(
            db_instance.students.find_one,
            {"$or": [{"telegram_id": user_id}, {"telegram_chat_id": user_id}]},
        )
        student_id = student.get("student_id") if student else None
        student_name = (
            (student.get("full_name_ar") or student.get("full_name_en") or query.from_user.full_name)
            if student
            else (query.from_user.full_name or "Student")
        )

        ok, reason = await asyncio.to_thread(
            join_activity,
            db_instance,
            activity_id,
            student_id=student_id,
            student_telegram_id=user_id,
            student_name=student_name,
        )

        if ok:
            await query.answer(
                "تم تسجيلك بنجاح! 🎉" if lang == "ar" else "Registered successfully! 🎉",
                show_alert=True,
            )
        elif reason == "already_joined":
            await query.answer(
                "أنت مسجل بالفعل ✅" if lang == "ar" else "Already registered ✅",
                show_alert=True,
            )
        elif reason == "not_linked":
            await query.answer(
                "يرجى تسجيل الدخول من البوت أولاً." if lang == "ar" else "Please log in via the bot first.",
                show_alert=True,
            )
            return STUDENT_ACTIVITIES_MENU
        else:
            await query.answer(
                "تعذر التسجيل." if lang == "ar" else "Registration failed.",
                show_alert=True,
            )
            return STUDENT_ACTIVITIES_MENU

        act = get_activity_by_id(activity_id)
        if act:
            category = getattr(act, "category", None) or "tech"
            activities = get_activities_for_category(category)
            page = 0
            for idx, row in enumerate(activities):
                if activity_id_str(row) == str(activity_id):
                    page = idx
                    break
            await _render_activity_page(query, context, category, page, lang)
        return STUDENT_ACTIVITIES_MENU

    if data.startswith("act_ann_"):
        activity_id = data.replace("act_ann_", "", 1)
        from app.db.database import db_instance
        from app.services.college_services_data import get_activity_announcements, get_activity_by_id

        await query.answer()
        act = get_activity_by_id(activity_id)
        act_name = getattr(act, "name", "Activity") if act else activity_id
        announcements = get_activity_announcements(activity_id, db_instance)

        if not announcements:
            text = (
                f"📣 **{act_name}**\n\nلا توجد إعلانات حديثة."
                if lang == "ar"
                else f"📣 **{act_name}**\n\nNo recent announcements."
            )
        else:
            header = f"📣 **{act_name}** — " + ("آخر الإعلانات" if lang == "ar" else "Latest announcements")
            lines = [header, ""]
            for item in announcements[:5]:
                date = item.get("date", "")
                body = item.get("text_ar") if lang == "ar" else item.get("text_en")
                lines.append(f"• **{date}** — {body}")
            text = "\n".join(lines)

        await query.message.reply_text(text, parse_mode="Markdown")
        return STUDENT_ACTIVITIES_MENU

    if await _college_callback_debounced(query, context, "activity_nav"):
        return STUDENT_ACTIVITIES_MENU

    if data == "act_back":
        try:
            await query.message.delete()
        except Exception:
            pass
        await query.message.reply_text(
            "College Services Menu:" if lang == "en" else "قائمة خدمات الكلية:",
            reply_markup=get_college_menu_keyboard(lang),
        )
        return COLLEGE_SUB_MENU

    if data == "act_back_cats":
        await _show_activity_category_picker(query, lang)
        await query.answer()
        return STUDENT_ACTIVITIES_MENU

    if "_pageinfo_" in data and data.startswith("act_"):
        category, page = _parse_act_callback_data(data)
        from app.services.college_services_data import get_activities_for_category

        total = len(get_activities_for_category(category or ""))
        await query.answer(f"{page + 1} / {total}" if total else "—")
        return STUDENT_ACTIVITIES_MENU

    category, page = _parse_act_callback_data(data)
    if category == "__back_cats__":
        await _show_activity_category_picker(query, lang)
        await query.answer()
        return STUDENT_ACTIVITIES_MENU

    if category in ("tech", "sports"):
        await _render_activity_page(query, context, category, page, lang)
        await query.answer()
        return STUDENT_ACTIVITIES_MENU

    await query.answer()
    return STUDENT_ACTIVITIES_MENU


# --- Background Scheduler Tasks ---


is_first_run_for_deadlines = True


def _load_deadline_reminders_map(db) -> dict[str, set[int]]:
    """Map deadline_id -> student_ids who opted in via the Remind Me button."""
    mapping: dict[str, set[int]] = {}
    try:
        for doc in db.deadline_reminders.find({}):
            deadline_id = str(doc.get("deadline_id") or "")
            student_id = doc.get("student_id")
            if deadline_id and student_id is not None:
                mapping.setdefault(deadline_id, set()).add(int(student_id))
    except Exception as exc:
        logging.error("Failed to load deadline_reminders: %s", exc)
    return mapping


def _notification_already_sent(db, telegram_id: int, notification_id: str) -> bool:
    try:
        return (
            db.sent_notifications_log.find_one(
                {"student_id": telegram_id, "notification_id": notification_id}
            )
            is not None
        )
    except Exception as exc:
        logging.error("Failed to query sent_notifications_log: %s", exc)
        return False


def _log_notification_sent(db, telegram_id: int, notification_id: str) -> None:
    try:
        db.sent_notifications_log.insert_one(
            {
                "student_id": telegram_id,
                "notification_id": notification_id,
                "timestamp": datetime.now().isoformat(),
            }
        )
    except Exception as exc:
        logging.error("Failed to log sent notification: %s", exc)


async def check_deadlines_job(bot):
    global is_first_run_for_deadlines
    logging.info("Running background job: check_deadlines_job")
    try:
        from app.db.database import db_instance

        students = list(
            db_instance.students.find(
                {"telegram_id": {"$ne": None}, "notifications_enabled": True}
            )
        )
        reminders_map = _load_deadline_reminders_map(db_instance)
        now = datetime.now()

        for s in students:
            telegram_id = s["telegram_id"]
            student_id = s["student_id"]
            lang = s.get("language_pref", "en")

            enrollments = list(db_instance.enrollments.find({"student_id": student_id}))
            course_ids = [e["course_id"] for e in enrollments]
            courses = list(db_instance.courses.find({"course_id": {"$in": course_ids}}))
            course_codes = [c["course_code"] for c in courses]

            deadlines = list(db_instance.deadlines.find({"course_code": {"$in": course_codes}}))

            for d in deadlines:
                d_date = datetime.strptime(d["date"], "%Y-%m-%d")
                d_time = d_date.replace(hour=23, minute=59, second=59)
                diff = d_time - now
                diff_hours = diff.total_seconds() / 3600.0
                if diff_hours <= 0:
                    continue

                deadline_id = str(d["_id"])
                window = None
                window_label_en = ""
                window_label_ar = ""
                is_opted_in = student_id in reminders_map.get(deadline_id, set())

                new_notification_id = f"{deadline_id}_new"
                if is_first_run_for_deadlines:
                    if not _notification_already_sent(
                        db_instance, telegram_id, new_notification_id
                    ):
                        _log_notification_sent(
                            db_instance, telegram_id, new_notification_id
                        )
                elif not _notification_already_sent(
                    db_instance, telegram_id, new_notification_id
                ):
                    window = "new"
                    window_label_en = "🆕 New Deadline Added!"
                    window_label_ar = "🆕 تم إضافة موعد تسليم جديد!"

                if not window:
                    if 47.0 <= diff_hours <= 48.5:
                        window = "48h"
                        window_label_en = "48 hours remaining"
                        window_label_ar = "48 ساعة متبقية"
                    elif 23.0 <= diff_hours <= 24.5:
                        if is_opted_in:
                            window = "24h_custom"
                            window_label_en = "🔔 Custom reminder: 24 hours remaining ⚠️"
                            window_label_ar = "🔔 تذكير مخصص: 24 ساعة متبقية ⚠️"
                        else:
                            window = "24h"
                            window_label_en = "24 hours remaining ⚠️"
                            window_label_ar = "24 ساعة متبقية ⚠️"
                    elif 1.8 <= diff_hours <= 2.2:
                        window = "2h"
                        window_label_en = "URGENT: Only 2 hours remaining! 🚨"
                        window_label_ar = "عاجل: ساعتان فقط متبقيتان! 🚨"

                if not window:
                    continue

                notification_id = f"{deadline_id}_{window}"
                if _notification_already_sent(db_instance, telegram_id, notification_id):
                    continue

                countdown = get_countdown_string(d["date"], lang)
                if lang == "en":
                    msg = (
                        f"📅 **Deadline Countdown Alert! ({window_label_en})**\n\n"
                        f"Course: **{d['course_code']}**\n"
                        f"Task: *{d['subject']}* ({d['type']})\n"
                        f"Due Date: **{d['date']}**\n"
                        f"Countdown: **{countdown}**\n\n"
                        f"⚠️ Make sure to complete and submit on time!"
                    )
                else:
                    msg = (
                        f"📅 **تنبيه وقت العد التنازلي للتسليم! ({window_label_ar})**\n\n"
                        f"المادة: **{d['course_code']}**\n"
                        f"المهمة: *{d['subject']}* ({d['type']})\n"
                        f"تاريخ التسليم: **{d['date']}**\n"
                        f"الوقت المتبقي: **{countdown}**\n\n"
                        f"⚠️ تأكد من إنهاء العمل والتسليم قبل فوات الأوان!"
                    )

                try:
                    await bot.send_message(
                        chat_id=telegram_id, text=msg, parse_mode="Markdown"
                    )
                    _log_notification_sent(db_instance, telegram_id, notification_id)
                    logging.info(
                        "Sent %s deadline alert to student %s (%s)",
                        window,
                        s.get("full_name_en"),
                        telegram_id,
                    )
                except Exception as ex:
                    logging.error(f"Failed to push message to {telegram_id}: {ex}")

        is_first_run_for_deadlines = False
    except Exception as e:
        logging.error(f"Error in check_deadlines_job: {e}")


async def check_attendance_job(bot):
    logging.info("Running background job: check_attendance_job")
    try:
        from app.db.database import db_instance
        
        students = list(db_instance.students.find({"telegram_id": {"$ne": None}, "notifications_enabled": True}))
        
        for s in students:
            telegram_id = s["telegram_id"]
            lang = s.get("language_pref", "en")
            
            # Calculate dynamic attendance
            att_pct = calculate_attendance_pct(s["student_id"], db_instance)
            
            # If below 75%, trigger warning
            if att_pct < 75.0:
                if lang == "en":
                    msg = (
                        f"⚠️ **Low Attendance Warning!**\n\n"
                        f"Dear {s['full_name_en']},\n"
                        f"Your current overall attendance is **{att_pct}%**, which is below the minimum required **75%**.\n\n"
                        f"Please attend upcoming classes regularly to avoid academic warnings and risk of course failure."
                    )
                else:
                    msg = (
                        f"⚠️ **تنبيه انخفاض نسبة الحضور!**\n\n"
                        f"عزيزي الطالب {s['full_name_ar']},\n"
                        f"نسبة حضورك الإجمالية الحالية هي **{att_pct}%**، وهي أقل من النسبة المطلوبة بالكلية وهي **75%**.\n\n"
                        f"يرجى الحرص على حضور المحاضرات القادمة بانتظام لتجنب الحرمان والإنذارات الأكاديمية."
                    )
                try:
                    await bot.send_message(chat_id=telegram_id, text=msg, parse_mode="Markdown")
                    logging.info(f"Sent low attendance warning to student {s['full_name_en']} ({telegram_id})")
                except Exception as ex:
                    logging.error(f"Failed to push attendance message to {telegram_id}: {ex}")
    except Exception as e:
        logging.error(f"Error in check_attendance_job: {e}")

# Helper to keep track of already broadcasted items to prevent double spamming
last_checked_lost_found_time = datetime.utcnow() - timedelta(minutes=60)

async def check_lost_found_job(bot):
    global last_checked_lost_found_time
    logging.info("Running background job: check_lost_found_job")
    try:
        from app.db.database import db_instance
        
        # Query new lost items reported since last check
        new_items = list(db_instance.lost_and_found.find({
            "status": "Lost"
        }))
        
        valid_items = []
        for item in new_items:
            created_at = datetime.fromisoformat(item["created_at"])
            if created_at > last_checked_lost_found_time:
                valid_items.append(item)
                
        if not valid_items:
            last_checked_lost_found_time = datetime.utcnow()
            return
            
        students = list(db_instance.students.find({"telegram_id": {"$ne": None}, "notifications_enabled": True}))
        
        for item in valid_items:
            img_id = item.get("image_file_id")
            for s in students:
                telegram_id = s["telegram_id"]
                lang = s.get("language_pref", "en")
                
                if lang == "en":
                    msg = (
                        f"🔍 **New Lost Item Posted!**\n\n"
                        f"Item: **{item['item_name']}**\n"
                        f"Details: {item['description']}\n"
                        f"Contact: *{item['contact_info']}*\n\n"
                        f"Please contact the reporter if this belongs to you."
                    )
                else:
                    msg = (
                        f"🔍 **إعلان عن مفقود جديد!**\n\n"
                        f"السلعة المفقودة: **{item['item_name']}**\n"
                        f"التفاصيل: {item['description']}\n"
                        f"بيانات التواصل: *{item['contact_info']}*\n\n"
                        f"يرجى التواصل مع معلن المفقود في حال كانت السلعة تخصك."
                    )
                try:
                    if img_id:
                        await bot.send_photo(chat_id=telegram_id, photo=img_id, caption=msg, parse_mode="Markdown")
                    else:
                        await bot.send_message(chat_id=telegram_id, text=msg, parse_mode="Markdown")
                except Exception as ex:
                    logging.error(f"Failed to broadcast lost found message to {telegram_id}: {ex}")
                    
        last_checked_lost_found_time = datetime.utcnow()
    except Exception as e:
        logging.error(f"Error in check_lost_found_job: {e}")

# Helper dynamic attendance calculation for jobs
def calculate_attendance_pct(student_id: int, db) -> float:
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

async def check_academic_risk_job(bot):
    logging.info("Running background job: check_academic_risk_job")
    try:
        from app.db.database import db_instance
        
        students = list(db_instance.students.find({"telegram_id": {"$ne": None}, "notifications_enabled": True}))
        
        for s in students:
            telegram_id = s["telegram_id"]
            lang = s.get("language_pref", "en")
            student_id = s["student_id"]
            
            grades_list = list(db_instance.grades.find({"student_id": student_id}))
            if grades_list:
                grade_avg = round(sum([g["score"] for g in grades_list]) / len(grades_list), 1)
            else:
                grade_avg = 85.0
                
            attendance_pct = calculate_attendance_pct(student_id, db_instance)
            
            total_assignments = db_instance.assignment_submissions.count_documents({"student_id": student_id})
            submitted_assignments = db_instance.assignment_submissions.count_documents({"student_id": student_id, "status": "Submitted"})
            submission_rate = submitted_assignments / total_assignments if total_assignments > 0 else 1.0
            
            consecutive_abs = 0
            records = list(db_instance.attendance.find({"student_id": student_id}).sort("date", -1))
            for r in records:
                if r["status"] == "Absent":
                    consecutive_abs += 1
                else:
                    break
                    
            if grade_avg < 60.0 or (grade_avg < 70.0 and attendance_pct < 75.0):
                risk_level = "High Risk"
            elif 60.0 <= grade_avg <= 70.0 or attendance_pct < 75.0:
                risk_level = "At Risk"
            else:
                risk_level = "Safe"
                
            score = int((grade_avg * 0.5) + (attendance_pct * 0.3) + (submission_rate * 20.0))
            score = max(0, min(100, score))
            
            weak_subjects = []
            for g in grades_list:
                course_code = g["course_code"]
                score_val = g["score"]
                course_info = db_instance.courses.find_one({"course_code": course_code})
                course_name_en = course_info["name_en"] if course_info else course_code
                course_name_ar = course_info["name_ar"] if course_info else course_code
                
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
                
            prev_calc = db_instance.risk_history.find_one({"student_id": student_id}, sort=[("timestamp", -1)])
            prev_level = prev_calc["risk_level"] if prev_calc else "Safe"
            
            calc_doc = {
                "student_id": student_id,
                "timestamp": datetime.utcnow().isoformat(),
                "grade_average": grade_avg,
                "attendance_pct": attendance_pct,
                "submitted_assignments": submitted_assignments,
                "total_assignments": total_assignments,
                "consecutive_absences": consecutive_abs,
                "risk_level": risk_level,
                "score": score,
                "weak_subjects": diagnosed_subjects
            }
            db_instance.risk_history.insert_one(calc_doc)
            
            if prev_level != risk_level and risk_level in ["At Risk", "High Risk"]:
                msg = (
                    "🚨 **CRITICAL NOTICE: Your academic risk level has changed!**\n\n"
                    if lang == "en" else
                    "🚨 **تنبيه عاجل: لقد تغير مستوى الخطورة الأكاديمية الخاص بك!**\n\n"
                )
                msg += format_risk_diagnostic_report(calc_doc, lang)
                
                try:
                    await bot.send_message(chat_id=telegram_id, text=msg, parse_mode="Markdown")
                    logging.info(f"Pushed warning risk alert to student {s['full_name_en']} ({telegram_id})")
                except Exception as ex:
                    logging.error(f"Failed to push risk warning to {telegram_id}: {ex}")
    except Exception as e:
        logging.error(f"Error in check_academic_risk_job: {e}")

# --- App Initialization & Polling Run ---

async def academic_advisor_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    try:
        await update.message.reply_chat_action(action="typing")
        thinking_msg = await update.message.reply_text("🧠 Generating your personalised academic advisor report...")
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.get(f"{API_URL}/student/{user_id}/academic-advisor")
        await thinking_msg.delete()
        if r.status_code != 200:
            await update.message.reply_text("Could not build your academic advisor report. Please login first.")
            return MAIN_MENU
        data = r.json()
        if data.get("report"):
            await send_long_message(update, data["report"])
        else:
            msg = "**Academic Advisor**\n\n"
            msg += f"Risk level: `{data.get('risk_level', 'Unknown')}`\n\n"
            msg += "**Recommendations**\n" + "\n".join([f"- {x}" for x in data.get("recommendations", [])])
            msg += "\n\n**Study Advice**\n" + "\n".join([f"- {x}" for x in data.get("study_advice", [])])
            msg += "\n\n**Improvement Plan**\n" + "\n".join([f"- {x}" for x in data.get("improvement_plan", [])])
            await update.message.reply_text(msg, parse_mode="Markdown")
    except Exception as e:
        logging.error(f"Academic advisor command failed: {e}")
        await update.message.reply_text("Service connection error.")
    return MAIN_MENU

async def schedule_assistant_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    fallback_msg = (
        "عذراً، لم أستطع فهم سؤالك. يرجى كتابة السؤال بشكل أوضح (مثال: متى محاضرتي القادمة؟) 🤔"
        if lang == "ar"
        else "Sorry, I couldn't understand your question. Please write it more clearly (e.g. When is my next lecture?) 🤔"
    )

    if text in ["🔙 Back", "🔙 رجوع"]:
        await update.message.reply_text("Returned." if lang == "en" else "تم الرجوع.", reply_markup=get_main_menu_keyboard(lang))
        return MAIN_MENU

    processing = await update.message.reply_text("🤖 Thinking..." if lang == "en" else "🤖 جاري التفكير...")
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{API_URL}/student/schedule-assistant",
                json={"telegram_id": user_id, "query": text},
            )

        if r.status_code == 200:
            data = r.json()
            resp_text = data.get("response") or fallback_msg
            if data.get("status") == "error":
                resp_text = fallback_msg
            try:
                await processing.edit_text(resp_text, parse_mode="Markdown")
            except Exception:
                await processing.edit_text(resp_text)
        else:
            await processing.edit_text(fallback_msg)
    except httpx.TimeoutException:
        logging.error("Schedule assistant request timed out for user %s", user_id)
        await processing.edit_text(fallback_msg)
    except httpx.HTTPError as e:
        logging.error(f"Schedule assistant HTTP error: {e}")
        await processing.edit_text(fallback_msg)
    except Exception as e:
        logging.error(f"Error in schedule assistant: {e}")
        await processing.edit_text(fallback_msg)

    return AWAITING_SCHEDULE_QUERY

async def smart_study_plan_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = context.user_data.get('lang', 'en')
    timeout_msg = (
        "عذراً، توليد خطة المذاكرة يستغرق وقتاً طويلاً حالياً. يرجى المحاولة لاحقاً. ⏳"
        if lang == "ar"
        else "Sorry, generating your study plan is taking too long right now. Please try again later. ⏳"
    )
    processing = await update.message.reply_text("🤖 Generating your Smart Study Plan...")
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(f"{API_URL}/student/study-plan", json={"telegram_id": user_id, "days": 7})
        if r.status_code != 200:
            await processing.edit_text("Could not build your study plan. Please login first.")
            return MAIN_MENU
        data = r.json()
        msg = "**Smart Study Plan**\n\n"
        for item in data.get("weekly_schedule", []):
            msg += f"- {item['date']}: {item['course_code']} - {item['focus']} ({item['recommended_minutes']} min)\n"
        msg += "\n**Exam Preparation**\n" + "\n".join([f"- {x}" for x in data.get("exam_preparation", [])])

        # FEATURE 7: Append AI Exam Study Plan
        try:
            from app.services.ai_schedule_assistant import generate_exam_study_plan
            ai_exam_plan = generate_exam_study_plan(user_id)
            if "I couldn't find any courses" not in ai_exam_plan and "no upcoming exams" not in ai_exam_plan:
                msg += "\n\n🤖 **AI Exam Strategy (Based on Schedule):**\n" + ai_exam_plan
        except Exception as ai_e:
            logging.getLogger(__name__).error(f"Failed to generate AI exam plan: {ai_e}")

        try:
            await processing.edit_text(msg, parse_mode="Markdown")
        except Exception:
            await processing.edit_text(msg)
    except httpx.TimeoutException:
        logging.error("Smart study plan request timed out for user %s", user_id)
        await processing.edit_text(timeout_msg)
    except Exception as e:
        logging.getLogger(__name__).error(f"Smart study plan command failed: {e}")
        await processing.edit_text("Service connection error.")
    return MAIN_MENU

async def notifications_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{API_URL}/student/{user_id}/notifications")
        if r.status_code != 200:
            await update.message.reply_text("Could not fetch notifications. Please login first.")
            return MAIN_MENU
        msg = r.json().get("notifications", "Notifications\n\n🔴 High Priority\n- No urgent notifications right now.\n\n🟡 Medium Priority\n- No medium priority notifications right now.\n\n🟢 Low Priority\n- No low priority notifications right now.\n\nExam Countdowns\n- No exams scheduled.\n\nDeadline Reminders\n- No pending deadlines.\n\nGrouped by Course\n- No pending items grouped by course.")
        await update.message.reply_text(msg)
    except Exception as e:
        logging.error(f"Notifications command failed: {e}")
        await update.message.reply_text("Service connection error.")
    return MAIN_MENU

async def post_init(application):
    """Register recurring alert jobs on PTB JobQueue (starts in application.start())."""
    # #region agent log
    _dbg_log(
        "bot_runner.py:post_init",
        "post_init entered",
        {
            "app_initialized": application._initialized,
            "bot_initialized": application.bot._initialized,
            "bot_user_set": application.bot._bot_user is not None,
        },
        "B",
    )
    # #endregion

    jq = application.job_queue
    if jq is None:
        logging.warning("JobQueue unavailable; scheduled alerts disabled.")
        return

    async def run_deadlines(ctx):
        await check_deadlines_job(ctx.application.bot)

    async def run_attendance(ctx):
        await check_attendance_job(ctx.application.bot)

    async def run_lost_found(ctx):
        await check_lost_found_job(ctx.application.bot)

    async def run_academic_risk(ctx):
        await check_academic_risk_job(ctx.application.bot)

    # Run deadlines warnings every 10 minutes to capture 48h, 24h, and 2h windows
    jq.run_repeating(run_deadlines, interval=600, first=60, name="deadlines")
    # Run attendance check warnings every 4 hours
    jq.run_repeating(run_attendance, interval=14400, first=120, name="attendance")
    # Run new lost found broadcast every 5 minutes
    jq.run_repeating(run_lost_found, interval=300, first=90, name="lost_found")
    # Run academic risk warning checks every 12 hours (nightly simulation)
    jq.run_repeating(run_academic_risk, interval=43200, first=180, name="academic_risk")

    # #region agent log
    _dbg_log(
        "bot_runner.py:post_init",
        "job_queue jobs registered",
        {"job_count": 4, "scheduler_running": jq.scheduler.running},
        "A",
    )
    # #endregion
    logging.info("Scheduled alert jobs via PTB JobQueue (active after application.start).")

if __name__ == '__main__':
    application = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()

    # Define unified robust conversation handler
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler('start', start),
            CommandHandler('login', login_start),
            CommandHandler('professor', professor_start),
            CommandHandler('clear', clear_chat_soft),
            CommandHandler('hardclear', clear_chat_hard),
            CommandHandler('get_materials', get_materials),
            CommandHandler('my_academic_chart', my_academic_chart),
            CommandHandler('study', study_mode_start),
            CommandHandler('clear_all', clear_all_command),
            CommandHandler('clear_last', clear_last_command),
            CommandHandler('help', help_command),
            CommandHandler('upload_material', upload_material_start),
            CommandHandler('academic_advisor', academic_advisor_command),
            CommandHandler('smart_study_plan', smart_study_plan_command),
            CommandHandler('notifications', notifications_command)
        ],
        states={
            # Student Login states
            LOGIN_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, login_code)],
            LOGIN_EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, login_email)],
            LOGIN_OTP: [MessageHandler(filters.TEXT & ~filters.COMMAND, login_otp)],
            
            # Professor Login states
            PROF_EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, prof_email)],
            PROF_OTP: [MessageHandler(filters.TEXT & ~filters.COMMAND, prof_otp)],
            
            # Core Menus
            MAIN_MENU: [
                # Commands
                CommandHandler('get_materials', get_materials),
                CommandHandler('my_academic_chart', my_academic_chart),
                CommandHandler('study', study_mode_start),
                CommandHandler('clear_all', clear_all_command),
                CommandHandler('clear_last', clear_last_command),
                CommandHandler('help', help_command),
                CommandHandler('upload_material', upload_material_start),
                CommandHandler('academic_advisor', academic_advisor_command),
                CommandHandler('smart_study_plan', smart_study_plan_command),
                CommandHandler('notifications', notifications_command),
                # New Button regex routes
                MessageHandler(filters.Regex(r'^📚 الخدمات الأكاديمية$|^📚 Academic Services$'), show_academic_menu),
                MessageHandler(filters.Regex(r'^🏛️ خدمات الكلية$|^🏛️ College Services$'), show_college_menu),
                MessageHandler(filters.Regex(r'^🤖 مساعدة وذكاء اصطناعي$|^🤖 AI & Help$'), show_ai_menu),
                # Catch location first if they press attendance
                MessageHandler(filters.LOCATION, student_attendance_location_handler),
                # Catch document/PDF uploads (routes assignment submit vs PDF QA)
                MessageHandler(filters.Document.ALL, student_document_router),
                # Catch voice notes in main menu
                MessageHandler(filters.VOICE, voice_note_handler),
                CallbackQueryHandler(study_mode_routing_callback, pattern=r"^study_"),
                CallbackQueryHandler(deadline_pagination_handler, pattern=r"^dl_page"),
                CallbackQueryHandler(deadline_reminder_handler, pattern=r"^dl_remind_"),
                # Catch other commands
                MessageHandler(filters.TEXT & ~filters.COMMAND, global_chat_handler)
            ],
            PROF_MENU: [
                # Commands
                CommandHandler('upload_material', upload_material_start),
                CallbackQueryHandler(prof_inbox_callback_handler, pattern=r"^promsg_"),
                CallbackQueryHandler(prof_assignment_mgmt_callback, pattern=r"^(assignmgr_|assigndel_|assignedit)"),
                CallbackQueryHandler(
                    prof_assignment_submissions_callback,
                    pattern=r"^(profsubs_|gradesel_|grademanual_|gradeai_|gradeaiapply_|gradeaitarget_|viewsub_|assigndetail_)",
                ),
                CallbackQueryHandler(
                    prof_callback_handler,
                    pattern=r"^(download_|extdo_|attclose_|attdel_|attdelok_|attdelno_)",
                ),
                CallbackQueryHandler(prof_announcements_callback_handler, pattern=r"^(proann_|del_ann_)"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_global_chat_handler)
            ],
            
            # Sub-flow states
            PROF_CHOOSE_COURSE: [MessageHandler(filters.TEXT & ~filters.COMMAND, prof_choose_course)],
            PROF_CHOOSE_LECTURE: [MessageHandler(filters.TEXT & ~filters.COMMAND, prof_choose_lecture)],
            STUDENT_ATTENDANCE_LOCATION: [
                MessageHandler(filters.LOCATION, student_attendance_location_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, student_attendance_location_handler)
            ],
            STUDENT_ATTENDANCE_OTP: [MessageHandler(filters.TEXT & ~filters.COMMAND, student_attendance_otp_handler)],
            DEEP_LINK_LOCATION: [
                MessageHandler(filters.LOCATION, deep_link_location_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, deep_link_location_handler)
            ],
            
            # PDF QA conversational state
            PDF_QA: [
                CommandHandler('exit_pdf', exit_pdf_qa),
                CommandHandler('clear_all', clear_all_command),
                CommandHandler('clear_last', clear_last_command),
                CommandHandler('help', help_command),
                MessageHandler(filters.Document.ALL, pdf_upload_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, pdf_qa_question_handler)
            ],
            
            # Professor upload materials states
            PROF_UPLOAD_COURSE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_upload_course)
            ],
            PROF_UPLOAD_DOC: [
                MessageHandler(filters.Document.ALL | (filters.TEXT & ~filters.COMMAND), prof_upload_doc)
            ],
            AWAITING_FORWARDED_FILE: [
                MessageHandler(
                    filters.Regex(
                        r"^(🔙 Professor Menu|📚 Course Management|📊 Attendance & Grades|"
                        r"📝 Assessments|📢 Communication|⚙️ Settings|📤 Upload Course Materials|"
                        r"📋 Manage Roster|🏁 Start Class Session|📊 View Active Sessions|"
                        r"📝 Assignments|📢 Announcements|🧩 Create Quiz|📊 Download Grade Sheet|"
                        r"⚙️ Configure Attendance/Grades)$"
                    ),
                    upload_material_escape_handler,
                ),
                MessageHandler(filters.Document.ALL | (filters.TEXT & ~filters.COMMAND), upload_material_doc_handler),
                CallbackQueryHandler(upload_material_callback_handler)
            ],
            
            # Study Mode conversational state
            STUDY_MODE: [
                CommandHandler('exit_study', study_mode_handler),
                CommandHandler('interactive_quiz', interactive_quiz_command),
                CommandHandler('clear_all', clear_all_command),
                CommandHandler('clear_last', clear_last_command),
                CommandHandler('help', help_command),
                CallbackQueryHandler(study_mode_routing_callback, pattern=r"^study_"),
                MessageHandler(filters.VOICE, voice_note_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, study_mode_handler)
            ],
            
            # Lost & Found reporting states
            REPORT_LOST_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, report_lost_name_handler)
            ],
            REPORT_LOST_DESC: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, report_lost_desc_handler)
            ],
            REPORT_LOST_CONTACT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, report_lost_contact_handler)
            ],
            REPORT_LOST_PHOTO: [
                MessageHandler(filters.PHOTO | (filters.TEXT & ~filters.COMMAND), report_lost_photo_handler)
            ],
            
            # Staff Directory search state
            STAFF_DIRECTORY_SEARCH: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, staff_directory_search_handler)
            ],
            
            # Student Activities state
            STUDENT_ACTIVITIES_MENU: [
                CallbackQueryHandler(student_activities_callback_handler, pattern=r"^(act_|join_act_|joined_act_)"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, menu_handler)
            ],
            ACADEMIC_SUB_MENU: [
                CommandHandler('get_materials', get_materials),
                CommandHandler('my_academic_chart', my_academic_chart),
                CommandHandler('study', study_mode_start),
                CommandHandler('clear_all', clear_all_command),
                CommandHandler('clear_last', clear_last_command),
                CommandHandler('help', help_command),
                CommandHandler('upload_material', upload_material_start),
                CallbackQueryHandler(student_assignment_callback_handler, pattern=r"^(submit_assign_|stassign_)"),
                CallbackQueryHandler(student_announcements_callback_handler, pattern=r"^(stann_|del_ann_)"),
                CallbackQueryHandler(study_mode_routing_callback, pattern=r"^study_"),
                CallbackQueryHandler(deadline_pagination_handler, pattern=r"^dl_page"),
                CallbackQueryHandler(deadline_reminder_handler, pattern=r"^dl_remind_"),
                MessageHandler(filters.Regex(r'^✅ تسجيل الحضور$|^✅ Record Attendance$|^📋 الحضور$|^📋 Attendance$'), menu_handler),
                MessageHandler(filters.Regex(r'^🎓 درجاتي$|^🎓 Grades$'), menu_handler),
                MessageHandler(filters.Regex(r'^📅 المواعيد$|^📅 Deadlines$'), menu_handler),
                MessageHandler(filters.Regex(r'^📖 وضع الدراسة$|^📖 Study Mode$'), study_mode_start),
                MessageHandler(filters.Regex(r'^📚 الماتريال والمحاضرات$|^📚 Course Materials$'), get_materials),
                MessageHandler(filters.Regex(r'^📝 Assignments$'), student_view_assignments),
                MessageHandler(filters.Regex(r'^📢 Announcements$'), student_view_announcements),
                MessageHandler(filters.Regex(r'^🔙 رجوع للقائمة الرئيسية$|^🔙 Back to Main Menu$|^🔙 Main Menu$|^🔙 القائمة الرئيسية$'), back_to_main_menu),
                MessageHandler(filters.TEXT & ~filters.COMMAND, global_chat_handler)
            ],
            COLLEGE_SUB_MENU: [
                CommandHandler('upload_material', upload_material_start),
                MessageHandler(
                    filters.Regex(
                        r".*(دليل أعضاء هيئة التدريس|دليل الدكاترة|Faculty Staff Directory|Faculty Directory).*"
                    ),
                    menu_handler,
                ),
                MessageHandler(filters.Regex(r'.*(الأنشطة الطلابية|Student Activities).*'), menu_handler),
                MessageHandler(filters.Regex(r'^🔍 المفقودات$|^🔍 Lost & Found$'), menu_handler),
                CallbackQueryHandler(lost_found_callback_handler, pattern=r"^lf_"),
                MessageHandler(filters.Regex(r'^🔙 رجوع$|^🔙 Back$|^🔙 Main Menu$|^🔙 القائمة الرئيسية$'), back_to_main_menu),
                CallbackQueryHandler(dept_callback_handler, pattern="^dept_"),
                CallbackQueryHandler(msgprof_callback_handler, pattern="^msgprof_"),
                CallbackQueryHandler(msgcat_callback_handler, pattern="^msgcat_"),
                CallbackQueryHandler(msgclear_callback_handler, pattern="^msgclear_"),
                CallbackQueryHandler(student_activities_callback_handler, pattern=r"^(act_|join_act_|joined_act_)"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, global_chat_handler)
            ],
            AI_SUB_MENU: [
                CommandHandler('upload_material', upload_material_start),
                MessageHandler(filters.Regex(r'^🤖 الذكاء الاصطناعي$|^🤖 ML Features$'), menu_handler),
                MessageHandler(filters.Regex(r'^📅 مساعد الجدول$|^📅 Schedule Assistant$'), menu_handler),
                MessageHandler(filters.Regex(r'^🧭 المرشد الأكاديمي$|^🧭 Academic Advisor$'), menu_handler),
                MessageHandler(filters.Regex(r'^🗓️ خطة مذاكرة ذكية$|^🗓️ Smart Study Plan$'), menu_handler),
                MessageHandler(filters.Regex(r'^🔔 التنبيهات$|^🔔 Notifications$'), menu_handler),
                MessageHandler(filters.Regex(r'^❓ الأسئلة الشائعة$|^❓ FAQs$'), menu_handler),
                MessageHandler(filters.Regex(r'^🔙 رجوع$|^🔙 Back$|^🔙 Main Menu$|^🔙 القائمة الرئيسية$'), back_to_main_menu),
                MessageHandler(filters.TEXT & ~filters.COMMAND, global_chat_handler)
            ],
            WAITING_FOR_DEPT: [
                CallbackQueryHandler(dept_callback_handler, pattern="^dept_"),
                CallbackQueryHandler(msgprof_callback_handler, pattern="^msgprof_"),
                CallbackQueryHandler(msgcat_callback_handler, pattern="^msgcat_"),
                CallbackQueryHandler(msgclear_callback_handler, pattern="^msgclear_"),
                MessageHandler(filters.Regex(r'^🔙'), menu_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, menu_handler)
            ],
            EXPECTING_PROF_MESSAGE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_prof_message),
                CallbackQueryHandler(msgprof_callback_handler, pattern="^msgprof_"),
                CallbackQueryHandler(msgclear_callback_handler, pattern="^msgclear_"),
                MessageHandler(filters.Regex(r'^🔙'), menu_handler)
            ],
            
            # --- NEW STATES FOR FEATURES 1-10 ---
            PROF_EXTEND_SESSION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_extend_session_confirm)
            ],
            PROF_ROSTER_UPLOAD: [
                MessageHandler(filters.Document.ALL, prof_roster_excel_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_roster_action)
            ],
            PROF_SET_GRADING: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_set_grading_handler)
            ],
            PROF_GRADEBOOK_MENU: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_gradebook_course_handler)
            ],
            PROF_QUIZ_CREATE: [
                MessageHandler(
                    (filters.TEXT | filters.Document.ALL) & ~filters.COMMAND,
                    prof_quiz_handler,
                ),
                CallbackQueryHandler(prof_quiz_ai_callback_handler, pattern=r"^quizai_"),
                CallbackQueryHandler(
                    prof_quiz_cart_callback_handler,
                    pattern=r"^(add_\d+|sub_\d+|generate_cart_quiz|ignore)$",
                ),
            ],
            PROF_QUIZ_QUESTION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_quiz_question_handler),
                CallbackQueryHandler(prof_quiz_ai_callback_handler, pattern=r"^quizai_"),
            ],
            WAITING_FOR_CUSTOM_DURATION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_quiz_custom_duration_handler),
                CallbackQueryHandler(prof_quiz_ai_callback_handler, pattern=r"^quizai_"),
            ],
            WAITING_FOR_DELIVERY_METHOD: [
                CallbackQueryHandler(prof_quiz_delivery_callback_handler, pattern=r"^delivery_"),
                CallbackQueryHandler(prof_quiz_ai_callback_handler, pattern=r"^quizai_"),
            ],
            WAITING_FOR_FILE_COMMAND: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_quiz_file_command_handler),
                CallbackQueryHandler(prof_quiz_ai_callback_handler, pattern=r"^quizai_"),
            ],
            WAITING_FOR_QUIZ_CART: [
                CallbackQueryHandler(
                    prof_quiz_cart_callback_handler,
                    pattern=r"^(add_\d+|sub_\d+|generate_cart_quiz|ignore)$",
                ),
                CallbackQueryHandler(prof_quiz_ai_callback_handler, pattern=r"^quizai_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_quiz_cart_text_handler),
            ],
            PROF_CREATE_ASSIGNMENT: [
                CallbackQueryHandler(prof_assignment_mgmt_callback, pattern=r"^(assignmgr_|assigndel_|assignedit)"),
                CallbackQueryHandler(
                    prof_assignment_submissions_callback,
                    pattern=r"^(profsubs_|gradesel_|grademanual_|gradeai_|gradeaiapply_|gradeaitarget_|viewsub_|assigndetail_)",
                ),
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_assignment_handler)
            ],
            PROF_ANNOUNCEMENT: [
                CallbackQueryHandler(prof_announcements_callback_handler, pattern=r"^(proann_|del_ann_)"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_announcement_handler),
            ],
            AWAITING_SCHEDULE_QUERY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, schedule_assistant_handler)
            ],
            STUDENT_ASSIGNMENT_SUBMIT: [
                MessageHandler(
                    filters.Document.ALL | filters.PHOTO | (filters.TEXT & ~filters.COMMAND),
                    student_submit_assignment_doc_handler,
                ),
            ],
            PROF_GRADE_SUBMISSION: [
                CallbackQueryHandler(
                    prof_assignment_submissions_callback,
                    pattern=r"^(gradesel_|grademanual_|gradeai_|gradeaiapply_|gradeaitarget_|viewsub_)",
                ),
                MessageHandler(filters.TEXT & ~filters.COMMAND, prof_grade_submission_handler),
            ],
        },
        fallbacks=[
            CommandHandler('cancel', cancel),
            CommandHandler('start', start),
            CommandHandler('clear', clear_chat_soft),
            CommandHandler('hardclear', clear_chat_hard),
            CommandHandler('exit_pdf', exit_pdf_qa),
            CommandHandler('exit_study', study_mode_handler),
            CommandHandler('interactive_quiz', interactive_quiz_command),
            CommandHandler('clear_all', clear_all_command),
            CommandHandler('clear_last', clear_last_command),
            CommandHandler('help', help_command),
            CommandHandler('academic_advisor', academic_advisor_command),
            CommandHandler('smart_study_plan', smart_study_plan_command),
            CommandHandler('notifications', notifications_command),
            MessageHandler(filters.Regex(r"^🔙 Professor Menu$"), upload_material_escape_handler),
        ]
    )

    application.add_handler(conv_handler)
    application.add_handler(CallbackQueryHandler(study_mode_routing_callback, pattern=r"^study_"))
    application.add_handler(CallbackQueryHandler(student_materials_callback_handler, pattern="^mat_"))
    application.add_handler(CallbackQueryHandler(
        prof_callback_handler,
        pattern=r"^(download_|extdo_|attclose_|attdel_|attdelok_|attdelno_)",
    ))
    application.add_handler(PollAnswerHandler(poll_answer_handler))

    # #region agent log
    _dbg_log(
        "bot_runner.py:main",
        "before run_polling",
        {
            "app_initialized": application._initialized,
            "bot_initialized": application.bot._initialized,
            "bot_user_set": application.bot._bot_user is not None,
        },
        "C",
    )
    # #endregion
    print("Bot is running...")
    application.run_polling()


