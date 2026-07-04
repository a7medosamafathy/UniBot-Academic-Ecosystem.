# Software Requirements Specification (SRS)

## College Assistant Telegram Bot

| Field | Value |
|-------|-------|
| **Document Version** | 1.0 |
| **Date** | June 26, 2026 |
| **Project Name** | College Assistant Chatbot |
| **Status** | Draft — derived from codebase analysis |

---

## Revision History

| Version | Date | Author | Description |
|---------|------|--------|-------------|
| 1.0 | 2026-06-26 | Systems Analysis | Initial SRS generated from repository analysis |

---

# 1. Introduction

## 1.1 Purpose

This Software Requirements Specification (SRS) defines the functional and nonfunctional requirements for the **College Assistant Telegram Bot** — an integrated academic support platform that delivers student and faculty services through Telegram, backed by a FastAPI REST API, MongoDB persistence, machine-learning risk analytics, and AI-powered study assistance.

The document is intended to serve as the authoritative reference for developers, testers, academic stakeholders, and technical writers involved in deployment, validation, and future enhancement of the system.

## 1.2 Document Conventions

| Convention | Meaning |
|------------|---------|
| **SHALL** | Mandatory requirement |
| **SHOULD** | Recommended requirement |
| **MAY** | Optional capability |
| `monospace` | Code identifiers, API paths, collection names, or UI button labels |
| *Italic emphasis in UI labels* | Telegram reply-keyboard or inline-keyboard button text as rendered to users |
| EN / AR | English and Arabic bilingual UI variants |

Priority labels used in Section 4:

| Priority | Definition |
|----------|------------|
| **P1 — Critical** | Core platform capability; system is unusable without it |
| **P2 — High** | Major feature expected in production |
| **P3 — Medium** | Important but deferrable |
| **P4 — Low** | Enhancement or administrative convenience |

## 1.3 Intended Audience and Reading Suggestions

| Audience | Recommended Sections |
|----------|---------------------|
| **Project managers / academic administrators** | 1, 2.1–2.3, 4 (feature summaries), 5.4 |
| **Developers** | 2.5, 3, 4 (all functional requirements), 5 |
| **QA / testers** | 3.1 (UI flows), 4 (stimulus/response), 5.1–5.3 |
| **DevOps / IT** | 2.4, 2.5, 3.3, 3.4, 5.2 |
| **End users (students/professors)** | 3.1, 4 (descriptions only) |

**Reading path for new team members:** Start with Section 2 (Overall Description), then Section 3.1 (User Interfaces), then Section 4 organized by role (Student features first, then Professor, then Admin).

## 1.4 Product Scope

The College Assistant is a **Telegram-first college services platform** comprising:

1. **Telegram Bot Client** (`app/bot_runner.py`) — primary user interface for students and professors via conversational menus, inline keyboards, polls, document uploads, GPS location sharing, and voice messages.
2. **FastAPI Backend** (`app/main.py`) — REST API exposing authentication, academic data, attendance, grading, materials, assignments, quizzes, announcements, and ML endpoints.
3. **MongoDB Database** (`college_bot`) — primary datastore for students, professors, courses, attendance, grades, materials, risk history, and sessions.
4. **Streamlit Admin Dashboard** (`admin_dashboard.py`) — web-based monitoring for student analytics, AI early-warning risk tracking, and course material inventory.
5. **ML & AI Services** — scikit-learn models for risk/GPA prediction; Groq LLM integration for academic advising, schedule Q&A, assignment grading, and PDF RAG; FAISS vector stores for document question-answering.
6. **Optional MySQL Module** (`app/db/mysql_db.py`) — faculty directory and student activities when `MYSQL_URI` is configured.

**In scope:** OTP-based account linking, QR/GPS attendance, course materials with RAG, interactive study mode, professor gradebook management, assignments, quizzes, announcements, lost & found, notifications, bilingual EN/AR UI.

**Out of scope (current implementation):** Native mobile apps, payment processing, official registrar integration, LMS (Moodle/Blackboard) sync, and production-grade SMTP email delivery (OTP currently prints to server console).

---

# 2. Overall Description

## 2.1 Product Perspective

The system is a **multi-tier distributed application** with Telegram as the presentation layer:

```mermaid
flowchart TB
    subgraph clients [Client Layer]
        TG[Telegram Bot UI]
        ADM[Streamlit Admin Dashboard]
    end

    subgraph services [Application Layer]
        API[FastAPI Backend<br/>app/main.py]
        BOT[Bot Runner<br/>app/bot_runner.py]
        ML[ML Services<br/>app/ml/]
        SVC[Business Services<br/>app/services/]
    end

    subgraph data [Data Layer]
        MONGO[(MongoDB<br/>college_bot)]
        MYSQL[(MySQL<br/>Optional)]
        FS[Local Filesystem<br/>FAISS indexes, Excel gradebooks]
    end

    subgraph external [External Services]
        TGAPI[Telegram Bot API]
        GROQ[Groq LLM API]
        HF[HuggingFace Embeddings]
    end

    TG --> BOT
    BOT --> API
    BOT --> TGAPI
    ADM --> MONGO
    API --> MONGO
    API --> MYSQL
    API --> SVC
    API --> ML
    ML --> GROQ
    ML --> HF
    ML --> FS
    SVC --> FS
    SVC --> GROQ
```

**Component relationships:**

| Component | Role |
|-----------|------|
| `bot_runner.py` | Orchestrates all Telegram UX; calls FastAPI via `httpx`; manages `ConversationHandler` state machine |
| `main.py` | Authoritative business logic, validation, geofencing, OTP, grading sync |
| `admin_dashboard.py` | Read-only analytics over MongoDB |
| `docker-compose.yml` | Orchestrates MongoDB, API, and Bot containers |

## 2.2 Product Functions

| # | Function | Primary Actor |
|---|----------|---------------|
| F1 | Student/professor OTP authentication and Telegram account linking | Student, Professor |
| F2 | Hierarchical bilingual menu navigation (Main → Academic / College / AI / Settings) | Student |
| F3 | GPS-verified QR attendance with professor session management | Student, Professor |
| F4 | Course grades, deadlines, and academic chart visualization | Student |
| F5 | AI study mode with course-specific RAG and interactive quizzes | Student |
| F6 | Academic risk analysis, advisor recommendations, study plans, notifications | Student |
| F7 | Faculty directory and student activities browsing | Student |
| F8 | Lost & found reporting, browsing, and push notifications | Student |
| F9 | Professor course materials upload (categorized), roster, gradebook | Professor |
| F10 | Professor assignments, quizzes (Telegram polls), AI grading | Professor |
| F11 | Professor announcements with course broadcast | Professor |
| F12 | Admin student insights, risk monitoring, material audit | Administrator |

## 2.3 User Classes and Characteristics

### 2.3.1 Student

| Attribute | Description |
|-----------|-------------|
| **Technical skill** | Low to moderate; familiar with Telegram |
| **Access** | Must complete `/login` with academic code + email + OTP |
| **Language** | English or Arabic (`language_pref` stored in MongoDB) |
| **Primary goals** | Check grades, record attendance, study with AI, track deadlines |
| **Constraints** | Must share live GPS for attendance; must be on campus (100 m geofence) |

### 2.3.2 Professor / Faculty

| Attribute | Description |
|-----------|-------------|
| **Technical skill** | Moderate |
| **Access** | `/professor` with institutional email + OTP |
| **Primary goals** | Open attendance sessions, upload materials, manage grades, create assessments |
| **UI pattern** | Four top-level portals: Course Management, Attendance & Grades, Assessments, Communication |

### 2.3.3 Administrator

| Attribute | Description |
|-----------|-------------|
| **Technical skill** | Moderate to high |
| **Access** | Streamlit dashboard with direct MongoDB connection |
| **Primary goals** | Monitor GPA distribution, attendance rates, AI risk flags, uploaded materials |
| **Note** | No role-based authentication implemented in dashboard (deployment must restrict access) |

### 2.3.4 System (Automated)

Background jobs (APScheduler via `post_init` in bot runner):

- Low-attendance warning push notifications (< 75%)
- Lost & found item broadcast to all notification-enabled students
- Periodic risk recalculation triggers

## 2.4 Operating Environment

| Layer | Requirement |
|-------|-------------|
| **Server OS** | Linux or Windows 10+ (development tested on Windows) |
| **Runtime** | Python 3.10+ |
| **Database** | MongoDB 6.0+ (local or containerized) |
| **Optional DB** | MySQL with SSL (Aiven-compatible per `mysql_db.py`) |
| **Client** | Telegram mobile/desktop client |
| **Admin UI** | Modern web browser for Streamlit |
| **Network** | Outbound HTTPS to `api.telegram.org`, Groq API; inbound port 8000 for API |
| **Deployment** | Docker Compose (`mongodb`, `api`, `bot` services) or manual `uvicorn` + `python -m app.bot_runner` |

## 2.5 Design and Implementation Constraints

| ID | Constraint |
|----|------------|
| DC-01 | `SECRET_KEY`, `TELEGRAM_BOT_TOKEN` SHALL be supplied via `.env`; no insecure defaults for secrets |
| DC-02 | Primary persistence SHALL use MongoDB database name `college_bot` |
| DC-03 | Bot SHALL communicate with API via configurable `API_BASE_URL` (default `http://127.0.0.1:8000/api`) |
| DC-04 | OTP validity: 5 minutes; max 5 failed attempts → 15-minute lockout |
| DC-05 | Attendance QR sessions expire after **120 seconds** |
| DC-06 | Campus geofence: center `(30.0444, 31.2357)`, radius **100 meters** (hardcoded in `main.py`) |
| DC-07 | AI features depend on `GROQ_API_KEY`; system SHALL degrade gracefully with rule-based fallbacks where implemented |
| DC-08 | FAISS vector indexes stored locally under `temp_data/vector_stores/{student_id}` |
| DC-09 | Excel gradebooks stored under `data/gradebooks/` per `GRADEBOOK_DIR` setting |
| DC-10 | Telegram `ConversationHandler` unifies all bot flows in a single state machine (41 states) |
| DC-11 | OTP delivery currently logs to **server console**; SMTP settings exist but are not the active path |

## 2.6 Assumptions and Dependencies

### Assumptions

1. Student and professor records are pre-seeded or provisioned administratively in MongoDB.
2. Students possess valid `@college.edu` email addresses matching database records.
3. Professors display QR codes or OTP codes during class; students have GPS enabled in Telegram.
4. FFmpeg is available on the host for voice-message transcription (OGG → WAV via `pydub`).
5. Admin dashboard is deployed on a trusted internal network.

### Dependencies

| Dependency | Purpose |
|------------|---------|
| `fastapi`, `uvicorn` | REST API |
| `python-telegram-bot` | Telegram bot framework |
| `pymongo` | MongoDB driver |
| `pydantic-settings` | Configuration |
| `bcrypt` / `passlib` | Password hashing (seed data) |
| `qrcode`, `pillow` | Attendance QR generation |
| `scikit-learn`, `joblib`, `pandas` | ML models |
| `langchain`, `faiss-cpu`, `sentence-transformers` | PDF RAG |
| `groq` | LLM completions |
| `matplotlib` | Academic charts |
| `streamlit` | Admin dashboard |
| `openpyxl` | Excel gradebook management |
| `SpeechRecognition`, `pydub` | Voice input |
| `sqlalchemy` | Optional MySQL |
| Telegram Bot API | Messaging, polls, file storage, location |
| Groq API (`llama-3.3-70b-versatile`) | AI advising, grading, schedule Q&A |
| HuggingFace `all-MiniLM-L6-v2` | Local embeddings |

---

# 3. External Interface Requirements

## 3.1 User Interfaces

The primary user interface is **Telegram**. Interaction patterns include reply keyboards (persistent bottom menus), inline keyboards (callback buttons), Telegram polls (quizzes), document/photo uploads, GPS location sharing, and voice messages.

### 3.1.1 Global UX Principles

| Principle | Implementation |
|-----------|----------------|
| **Bilingual** | All major menus offer EN and AR labels; language toggled via *العربية* / *English* on main menu |
| **Auto-login** | `/start` checks MongoDB for linked `telegram_id`; restores appropriate menu without re-authentication |
| **Progressive disclosure** | Main menu → sub-menus (Academic, College, AI) → feature-specific flows |
| **Feedback** | Typing indicators during AI queries; processing messages for file/grade operations |
| **Error recovery** | `/cancel`, `/clear`, `/hardclear`, `/logout`; back buttons on most sub-flows |
| **Long text handling** | `send_long_message()` splits responses > 4000 characters |

### 3.1.2 Application Entry & Authentication UI Flow

#### Flow A: First-time `/start`

```
User → /start
  → Bot displays welcome message with instructions:
      "Students: /login" | "Professors: /professor"
  → ConversationHandler.END (no menu until login)
```

#### Flow B: Returning student `/start`

```
User → /start
  → Bot queries students collection by telegram_id
  → "Welcome back, {name}! 🎓" + Main Menu keyboard (language-aware)
  → State: MAIN_MENU
```

#### Flow C: Student login (`/login`)

| Step | UI Prompt | User Action | Next State |
|------|-----------|-------------|------------|
| 1 | "Step 1/3: Academic Code" | Enter code | `LOGIN_CODE` → `LOGIN_EMAIL` |
| 2 | "Step 2/3: Academic Email" | Enter email | API `POST /api/auth/request-access` |
| 3 | "Step 3/3: Enter 4-digit OTP" | Enter OTP | API `POST /api/auth/verify` |
| Success | Welcome + Main Menu keyboard | — | `MAIN_MENU` |
| Failure | Error detail + "try /login again" | — | `ConversationHandler.END` |

**OTP UX note:** Bot informs user that OTP was "sent to college email"; actual OTP is printed to API server console in development.

#### Flow D: Professor login (`/professor`)

| Step | UI Prompt | User Action |
|------|-----------|-------------|
| 1 | Professor email | `PROF_EMAIL` |
| 2 | 6-digit OTP | `PROF_OTP` |
| Success | "Welcome Dr. {name}" + Professor Menu | `PROF_MENU` |

### 3.1.3 Student Main Menu Hierarchy

```
Main Menu (Reply Keyboard)
├── 📚 Academic Services
│   ├── ✅ Record Attendance      → OTP/GPS flow
│   ├── 🎓 Grades                 → Inline course grade list
│   ├── 📅 Deadlines              → Countdown-formatted deadline list
│   ├── 📖 Study Mode             → Course picker → AI Q&A
│   ├── 📝 Assignments            → Inline list → detail → submit document
│   ├── 📢 Announcements          → Inline list → detail (delete if owner)
│   └── 📚 Course Materials       → Course → Category → File download
├── 🏛️ College Services
│   ├── 👨🏫 Faculty Directory    → Dept inline buttons → search
│   ├── ⚽ Student Activities     → Category inline buttons → list
│   └── 🔍 Lost & Found           → Board inline list → detail/resolve
├── 🤖 AI & Help
│   ├── 🤖 ML Features
│   │   ├── ⚠️ Check Risk Level
│   │   └── 📈 View Risk Trend
│   ├── 🧭 Academic Advisor       → LLM structured report
│   ├── 🗓️ Smart Study Plan       → Weekly schedule output
│   ├── 📅 Schedule Assistant     → Free-text Q&A state
│   ├── 🔔 Notifications          → Priority-grouped report
│   └── ❓ FAQs                     → Static help text (Arabic)
└── ⚙️ Settings
    ├── 🔔 Enable Notif. / 🔕 Disable Notif.
    ├── 🔙 Main Menu
    └── 🚪 Logout
```

**Arabic menu variant:** Labels mirror English structure with Arabic button text (e.g., *📚 الخدمات الأكاديمية*). Note: Arabic academic submenu omits Assignments/Announcements buttons present in English.

### 3.1.4 Attendance UI Flow (Student)

**Path 1 — Menu button (*✅ Record Attendance*):**

```
1. Bot prompts: "Enter 6-digit attendance OTP"
   Keyboard: [🔙 Main Menu]
   State: STUDENT_ATTENDANCE_OTP

2a. (Optional) If location-first flow triggered:
    Bot requests GPS via KeyboardButton(request_location=True)
    State: STUDENT_ATTENDANCE_LOCATION

3. Student enters OTP (after GPS captured)
   → API POST /api/attendance {telegram_id, otp, lat, lon}

4. Success message includes grade sheet sync details:
   "Lecture N: X pts | Attendance total: Y pts"
   → Return to MAIN_MENU with main keyboard
```

**Path 2 — QR deep link (`t.me/{bot}?start=att_{otp}`):**

```
1. /start with att_{otp} argument
2. If not logged in → error, prompt /login
3. If logged in → GPS share keyboard [Share GPS Location] [Cancel]
   State: DEEP_LINK_LOCATION
4. On location received → auto-submit attendance with OTP from deep link
5. Return to MAIN_MENU
```

**Failure UX messages:**

| Condition | User-visible message |
|-----------|---------------------|
| Invalid/expired OTP | API detail echoed to user |
| Missing GPS | "GPS location is required..." |
| Outside geofence | Distance in meters vs allowed radius |
| Already marked | "Attendance already marked for this class session today" |

### 3.1.5 Study Mode UI Flow

```
📖 Study Mode
  → Fetch enrolled courses
  → Reply keyboard: [CS101] [MATH202] ... [🌐 General Study] [🔙 Main Menu]
  State: STUDY_MODE

Course selected:
  → "Course Study Mode: {code} — Ask me anything!"
  → Keyboard: [🔙 Exit Study Mode]
  → User free-text questions → RAG answer with citations + confidence
  → Keywords (quiz/test/كويز) → Interactive Telegram poll quiz

General Study:
  → Open-domain academic tutoring via Groq

Voice messages (global handler):
  → Transcribed via SpeechRecognition
  → Routed to study mode if active, else general academic query
```

### 3.1.6 Course Materials UI Flow (Student)

```
📚 Course Materials (/get_materials or menu)
  → Inline keyboard: course codes
  → User taps course → inline categories (with emoji prefixes)
  → User taps category → file list buttons
  → Tap file → bot sends Telegram document from stored file_id
```

Materials are grouped by academic year/category as returned by `GET /api/student/{id}/materials-categorized`.

### 3.1.7 Lost & Found UI Flow

```
🔍 Lost & Found
  → Inline board listing active items (paginated buttons)
  → Tap item → detail card with photo (if image_file_id), contact info
  → Owner sees [✅ Mark Resolved] button
  → Callback resolves via API

➕ Report Lost Item (from board context)
  → Step 1: Item name (REPORT_LOST_NAME)
  → Step 2: Description (REPORT_LOST_DESC)
  → Step 3: Contact info (REPORT_LOST_CONTACT)
  → Step 4: Optional photo (REPORT_LOST_PHOTO)
  → API POST /api/lost_found/report
```

**Push notification UX:** New items broadcast to all students with `notifications_enabled: true` via background job.

### 3.1.8 Professor Portal UI

```
Professor Menu
├── 📚 Course Management
│   ├── 📤 Upload Course Materials  → Course hub (inline) → category → document
│   └── 📋 Manage Roster            → Excel upload / manual entry
├── 📊 Attendance & Grades
│   ├── 🏁 Start Class Session      → Course picker → QR image + OTP sent
│   ├── 📊 View Active Sessions   → Inline [Close] [Extend] per session
│   ├── 📊 Download Grade Sheet     → Excel .xlsx document sent
│   └── ⚙️ Configure Attendance/Grades → lectures count + points per lecture
├── 📝 Assessments
│   ├── 📝 Assignments              → Create/edit/delete; view submissions; AI grade
│   └── 🧩 Create Quiz              → Manual or AI questions → Telegram polls
├── 📢 Communication
│   └── 📢 Announcements            → Type picker → message → course broadcast
└── ⚙️ Settings
    └── 🚪 Professor Logout
```

**Start Class Session UX:**

1. Professor selects course code from reply keyboard.
2. API generates 6-digit OTP, QR PNG (base64), deep link.
3. Bot sends QR image with OTP and expiry (2 minutes).
4. Students scan or enter OTP with GPS.

### 3.1.9 Admin Dashboard UI (Streamlit)

| Page | Layout | Components |
|------|--------|------------|
| **📊 Student Insights** | Wide layout, 3-column metrics | Total students, avg GPA, avg attendance %; GPA histogram; per-course attendance bar chart |
| **🚨 AI Early Warning** | Filter multiselect + dataframe | Risk directory: name, ID, risk level, GPA, attendance %, assignment completion, timestamp; High/At Risk counts |
| **📚 Course Materials** | Dataframe | Course code, filename, Telegram file ID, uploader, timestamp |

**Visual styling:** Light background (`#f7f9fc`), card-style metrics with shadow, Inter font for headings, sidebar MongoDB connection indicator (🟢/🔴).

### 3.1.10 Telegram Slash Commands

| Command | Behavior |
|---------|----------|
| `/start` | Entry, auto-login, QR deep-link attendance |
| `/login` | Student authentication flow |
| `/professor` | Faculty authentication flow |
| `/logout` | (via settings) Unlink account |
| `/study` | Enter study mode |
| `/get_materials` | Course materials browser |
| `/my_academic_chart` | Returns matplotlib GPA trend image |
| `/academic_advisor` | AI advisor report |
| `/smart_study_plan` | Weekly study plan |
| `/notifications` | Notification digest |
| `/upload_material` | Professor material upload entry |
| `/help` | FAQ / usage guide (Arabic) |
| `/clear`, `/hardclear`, `/clear_all`, `/clear_last` | Chat history management |

## 3.2 Hardware Interfaces

**Not Applicable** for direct hardware integration.

Indirect hardware interaction occurs only through the end user's mobile device:

- **GPS receiver** — required for campus attendance verification via Telegram location sharing.
- **Microphone** — optional for voice-note study queries (processed server-side after Telegram file download).
- **Camera** — optional for lost & found item photos.

No dedicated scanners, biometric devices, or campus IoT integrations are implemented.

## 3.3 Software Interfaces

### 3.3.1 MongoDB (`college_bot`)

**Connection:** `MONGO_URL` or `MONGO_URI` environment variable (default `mongodb://localhost:27017`).

| Collection | Purpose |
|------------|---------|
| `students` | Student profiles, `telegram_id`, `language_pref`, `notifications_enabled` |
| `professors` | Faculty profiles, assigned `courses`, OTP fields |
| `courses` | Course catalog (code, names EN/AR, credits, grading config) |
| `enrollments` | Student–course mappings |
| `grades` | Per-course scores |
| `gpa_history` | Semester GPA records |
| `attendance` | Daily attendance records with GPS metadata |
| `attendance_sessions` | Active professor QR/OTP sessions |
| `attendance_gradebook_config` | Per-course lecture grading parameters |
| `student_grades` | Aggregated grade components |
| `course_rosters` | Professor-uploaded rosters |
| `materials` / `course_materials` | Uploaded file metadata (`file_id`, category) |
| `material_categories` | Custom category definitions per course |
| `prof_assignments` | Assignment definitions |
| `assignment_submissions_prof` | Student submissions with Telegram `file_id` |
| `prof_quizzes` | Quiz definitions and `poll_ids` |
| `quiz_results` | Student poll answers |
| `course_announcements` | Professor announcements |
| `deadlines` | Academic deadlines by course |
| `academic_schedules` | Lecture/section/exam schedule entries |
| `lost_and_found` | Lost item reports |
| `advisors` | Academic advisor directory |
| `risk_history` | AI risk calculation audit trail |
| `financials` | Tuition/payment data (seeded; limited API exposure) |
| `rate_limits` | OTP rate-limiting counters |

### 3.3.2 MySQL (Optional)

**Connection:** `MYSQL_URI` with SSL required.

| Table | Purpose |
|-------|---------|
| `faculty_members` | Name, department, email, office room, office hours |
| `student_activities` | Clubs/activities with category, schedule, location |

Used by bot for Faculty Directory and Student Activities when MySQL is configured; bot also falls back to MongoDB professor records for office-hour availability checks.

### 3.3.3 FastAPI REST API

**Base URL:** `http://{host}:8000/api`  
**Documentation:** `http://{host}:8000/docs` (OpenAPI/Swagger)

**Endpoint groups:**

| Group | Sample Endpoints |
|-------|------------------|
| Auth | `POST /auth/request-access`, `/auth/verify`, `/auth/logout` |
| Student | `GET /student/{telegram_id}`, `/courses`, `/deadlines`, `/materials`, `/assignments`, `/announcements`, `/academic-chart` |
| Attendance | `POST /attendance` |
| ML/Advisory | `GET /ml/predict-risk/{id}`, `/student/{id}/risk-history`, `/academic-advisor`, `/notifications` |
| Professor | `POST /professor/start-session`, `/upload-material-categorized`, `/create-assignment`, `/ai-grade-submission`, etc. |
| Admin | `POST /admin/upload-schedule`, `/admin/cleanup-materials` |
| Lost & Found | `GET/POST /lost_found/*` |

### 3.3.4 Telegram Bot API

| Integration | Usage |
|-------------|-------|
| `ApplicationBuilder` + polling | Bot lifecycle |
| `ReplyKeyboardMarkup` / `InlineKeyboardMarkup` | Menus |
| `KeyboardButton(request_location=True)` | GPS attendance |
| `send_document` / `send_photo` | Materials, gradebooks, lost items |
| `send_poll` | Professor-created quizzes |
| `PollAnswerHandler` | Quiz response capture |
| Deep links | `t.me/{username}?start=att_{otp}` |

### 3.3.5 Groq LLM API

**Model:** `llama-3.3-70b-versatile`  
**Key:** `GROQ_API_KEY`

| Feature | Service File |
|---------|--------------|
| Academic advisor | `app/services/academic_advisor.py` |
| Schedule Q&A | `app/services/ai_schedule_assistant.py` |
| Assignment AI grading | `app/services/assignment_grading_service.py` |
| AI quiz generation | `app/services/ai_quiz_generator.py` |
| PDF RAG answers | `app/ml/pdf_qa.py` |

### 3.3.6 HuggingFace Embeddings (Local)

**Model:** `sentence-transformers/all-MiniLM-L6-v2` (CPU)  
**Storage:** FAISS indexes per student/course under `temp_data/vector_stores/`

### 3.3.7 scikit-learn Models (Local)

| Model | File | Algorithm |
|-------|------|-----------|
| Risk classifier | `app/ml/risk_model.joblib` | Decision Tree (max_depth=5) |
| GPA regressor | `app/ml/gpa_model.joblib` | Linear Regression |

### 3.3.8 Excel Gradebooks (Local Filesystem)

**Manager:** `app/services/excel_manager.py`  
**Path:** `data/gradebooks/{course_code}.xlsx`  
Columns: Lectures, Quiz, Assignment, Midterm, Final, Total (attendance cells highlighted green).

## 3.4 Communications Interfaces

| Interface | Protocol | Port | Data Format |
|-----------|----------|------|-------------|
| Bot ↔ Telegram | HTTPS long-polling | 443 outbound | Telegram Bot API JSON |
| Bot ↔ FastAPI | HTTP REST | 8000 (configurable) | JSON request/response |
| FastAPI ↔ MongoDB | MongoDB wire protocol | 27017 | BSON documents |
| FastAPI ↔ MySQL | TCP + SSL | 3306 (typical) | SQL via SQLAlchemy |
| FastAPI ↔ Groq | HTTPS | 443 | OpenAI-compatible chat completions JSON |
| Admin ↔ MongoDB | Direct pymongo | 27017 | BSON |
| SMTP (optional) | STARTTLS | 587 | Email OTP (configured but not active path) |
| Docker inter-service | HTTP bridge network | Internal | `api:8000`, `mongodb:27017` |

**Security transport:** All external API calls use HTTPS. MongoDB in Docker Compose is unauthenticated (deployment constraint for production hardening).

---

# 4. System Features

Features are organized by major modules/services found in the codebase.

---

## 4.1 Authentication & Session Management

| Attribute | Value |
|-----------|-------|
| **Module** | `app/main.py` (API), `app/bot_runner.py` (UI) |
| **Priority** | P1 |

### Description

Links Telegram accounts to pre-provisioned student or professor records using email-validated OTP. Supports logout (unlinking `telegram_id`), notification preferences, rate limiting, and OTP lockout.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| AUTH-01 | Student submits valid academic code + email | 4-digit OTP generated, stored, printed to console; `otp_sent` returned |
| AUTH-02 | Student submits correct OTP within 5 min | `telegram_id` linked; language preference returned; main menu shown |
| AUTH-03 | Student submits wrong OTP | Attempt counter incremented; remaining attempts shown; lock after 5 failures |
| AUTH-04 | >3 OTP requests in 60 seconds | HTTP 429 "Too many requests" |
| AUTH-05 | Professor email verified | 6-digit OTP; professor menu on success |
| AUTH-06 | User taps *🚪 Logout* | API unlink + local session cleared + PDF QA history cleared |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-AUTH-01 | The system SHALL validate student credentials against `academic_code` AND `email` in MongoDB. |
| FR-AUTH-02 | The system SHALL expire OTPs after 5 minutes. |
| FR-AUTH-03 | The system SHALL lock verification for 15 minutes after 5 failed OTP attempts. |
| FR-AUTH-04 | The system SHALL enforce rate limits: 3 requests/60s (request), 10 verifications/30s (verify). |
| FR-AUTH-05 | The system SHALL support toggling `notifications_enabled` via settings menu. |
| FR-AUTH-06 | The system SHALL restore student/professor session on `/start` when `telegram_id` is linked. |

---

## 4.2 Student Academic Services

| Attribute | Value |
|-----------|-------|
| **Module** | `app/bot_runner.py` (`menu_handler`), `app/main.py` |
| **Priority** | P1 |

### Description

Provides grades, deadlines, course materials, assignments, and announcements through hierarchical Telegram menus with bilingual support.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| ACAD-01 | Tap *🎓 Grades* | Markdown list of enrolled courses with scores |
| ACAD-02 | Tap *📅 Deadlines* | Deadlines with countdown strings; urgent warning if < 24 hours |
| ACAD-03 | Tap *📝 Assignments* | Inline list → detail view → submit document flow |
| ACAD-04 | Student uploads assignment file | `POST /api/student/submit-assignment` with Telegram `file_id` |
| ACAD-05 | Tap *📢 Announcements* | Course announcements with type labels (cancel, urgent, general) |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-ACAD-01 | The system SHALL return only deadlines for courses the student is enrolled in. |
| FR-ACAD-02 | The system SHALL display bilingual course names based on `language_pref`. |
| FR-ACAD-03 | The system SHALL allow assignment submission via Telegram documents linked to `assignment_id`. |
| FR-ACAD-04 | The system SHALL show remaining time until assignment due dates. |
| FR-ACAD-05 | The system SHALL allow announcement authors to delete their own announcements. |

---

## 4.3 Attendance & Geofencing

| Attribute | Value |
|-----------|-------|
| **Module** | `app/main.py`, `app/services/grading_service.py`, `app/bot_runner.py` |
| **Priority** | P1 |

### Description

Professors open time-limited attendance sessions with QR codes and numeric OTPs. Students confirm presence by providing live GPS coordinates within campus geofence. Attendance syncs to Excel gradebooks and MongoDB `student_grades`.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| ATT-01 | Professor starts session for CS101 | 6-digit OTP, QR PNG, 120s expiry; prior active sessions for course closed |
| ATT-02 | Student submits valid OTP + in-range GPS | Attendance recorded; gradebook lecture points awarded |
| ATT-03 | Student submits OTP outside 100 m radius | HTTP 400 with distance detail |
| ATT-04 | Student scans QR deep link | GPS prompt → attendance submission |
| ATT-05 | Professor extends session | New `expires_at` computed via `POST /api/professor/extend-session` |
| ATT-06 | Duplicate attendance same day | `already_marked` status returned |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-ATT-01 | The system SHALL require non-null `lat` and `lon` for attendance acceptance. |
| FR-ATT-02 | The system SHALL reject attendance when haversine distance exceeds `CAMPUS_RADIUS_METERS` (100 m). |
| FR-ATT-03 | The system SHALL expire QR sessions after 120 seconds. |
| FR-ATT-04 | The system SHALL prevent duplicate attendance per student/course/date. |
| FR-ATT-05 | The system SHALL assign sequential lecture numbers based on grading configuration. |
| FR-ATT-06 | The system SHALL sync attendance points to Excel gradebook when grading config exists. |
| FR-ATT-07 | The professor UI SHALL display QR image and OTP for in-class display. |

---

## 4.4 Professor Course & Grade Management

| Attribute | Value |
|-----------|-------|
| **Module** | `app/services/grading_service.py`, `app/services/excel_manager.py`, professor handlers in `bot_runner.py` |
| **Priority** | P2 |

### Description

Professors configure attendance grading (total lectures, points per lecture), manage rosters, export live Excel gradebooks, upload categorized materials, and close/extend sessions.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| PROF-01 | Configure 15 lectures × 2 pts | MongoDB config saved; Excel initialized with roster columns |
| PROF-02 | Upload roster Excel | Students parsed into `course_rosters` collection |
| PROF-03 | Download grade sheet | `.xlsx` file sent via Telegram document |
| PROF-04 | Upload material to category "Lecture Notes" | Stored in `materials` with `file_id`, indexed for RAG |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-PROF-01 | The system SHALL allow professors to create, rename, and delete material categories per course. |
| FR-PROF-02 | The system SHALL validate uploaded materials have valid Telegram `file_id` (min 10 chars). |
| FR-PROF-03 | The system SHALL support admin cleanup of orphaned materials (`material_integrity.py`). |
| FR-PROF-04 | The system SHALL export gradebooks with lecture-level attendance columns. |
| FR-PROF-05 | The system SHALL allow session close via inline callback buttons. |

---

## 4.5 Assessments (Assignments & Quizzes)

| Attribute | Value |
|-----------|-------|
| **Module** | `app/main.py`, `app/services/assignment_grading_service.py`, `app/services/ai_quiz_generator.py` |
| **Priority** | P2 |

### Description

Professors create assignments with due dates; students submit via Telegram. Professors review submissions with optional AI-suggested grades. Professors create quizzes delivered as Telegram polls with analytics.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| ASMT-01 | Professor creates assignment | Stored in `prof_assignments`; visible to enrolled students |
| ASMT-02 | Professor requests AI grade | Groq analyzes submission text; returns suggested grade + feedback JSON |
| ASMT-03 | Professor mandates exact grade | AI generates justification for specified score |
| QUIZ-01 | Professor creates quiz | Questions sent as Telegram polls; answers recorded on `PollAnswerHandler` |
| QUIZ-02 | Student answers poll | `POST /api/professor/quiz-answer`; correctness tracked; weak topics logged |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-ASMT-01 | The system SHALL store assignment submissions with Telegram `file_id` and `file_name`. |
| FR-ASMT-02 | The system SHALL support AI grading with PDF/text extraction from submitted files. |
| FR-ASMT-03 | The system SHALL sanitize AI-generated quiz questions against prompt-leak patterns. |
| FR-ASMT-04 | The system SHALL provide quiz analytics via `GET /api/professor/quiz-analytics/{quiz_id}`. |
| FR-ASMT-05 | The system SHALL update `student_grades` on manual or AI-confirmed grading. |

---

## 4.6 Announcements & Notifications

| Attribute | Value |
|-----------|-------|
| **Module** | `app/services/notification_engine.py`, announcement handlers, background jobs |
| **Priority** | P2 |

### Description

Professors broadcast typed announcements (lecture cancel, section cancel, general, urgent) to enrolled students. Automated jobs push attendance warnings and lost & found alerts.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| ANN-01 | Professor sends urgent announcement | Stored + pushed to enrolled students' Telegram chats |
| NOTIF-01 | Student requests *🔔 Notifications* | Priority-grouped report: High (≤48h), Medium (≤120h), Low, exam countdowns |
| JOB-01 | Scheduled attendance check | Students below 75% attendance receive push warning |
| JOB-02 | New lost item reported | Broadcast to all notification-enabled students |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-NOTIF-01 | The system SHALL respect `notifications_enabled` flag for push notifications. |
| FR-NOTIF-02 | The system SHALL classify deadline urgency by hours remaining. |
| FR-NOTIF-03 | The system SHALL support announcement types: `lecture_cancel`, `section_cancel`, `general`, `urgent`. |
| FR-NOTIF-04 | The system SHALL broadcast announcement retractions on professor delete. |

---

## 4.7 AI Study Mode & PDF RAG

| Attribute | Value |
|-----------|-------|
| **Module** | `app/ml/pdf_qa.py`, study handlers in `bot_runner.py` |
| **Priority** | P2 |

### Description

Students select a course or general study mode to ask questions answered via RAG over professor-uploaded materials and/or student-uploaded PDFs. Responses include page/chunk citations and confidence scores. Voice input is transcribed and routed to the same pipeline.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| RAG-01 | Student selects course CS101, asks question | FAISS retrieval from course materials → Groq answer + source footer |
| RAG-02 | Student uploads PDF in PDF QA mode | Text extracted, chunked, FAISS index built per student |
| RAG-03 | Student says "quiz me on loops" in study mode | AI-generated interactive Telegram poll quiz |
| RAG-04 | Student sends voice note | OGG→WAV→SpeechRecognition→routed query |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-RAG-01 | The system SHALL chunk PDFs with page-aware metadata for citations. |
| FR-RAG-02 | The system SHALL append source page/chunk references and confidence score to answers. |
| FR-RAG-03 | The system SHALL clear conversation history when switching study courses. |
| FR-RAG-04 | The system SHALL use `sentence-transformers/all-MiniLM-L6-v2` for embeddings. |
| FR-RAG-05 | The system SHALL fall back to error messages when `GROQ_API_KEY` is missing. |

---

## 4.8 Academic Advisory & ML Risk Analytics

| Attribute | Value |
|-----------|-------|
| **Module** | `app/services/academic_advisor.py`, `app/services/study_planner.py`, `app/ml/ml_services.py`, risk logic in `main.py` |
| **Priority** | P2 |

### Description

Combines rule-based and ML-driven risk assessment with LLM-generated personalized academic advice, smart weekly study plans, and historical risk trend visualization.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| ML-01 | Student taps *⚠️ Check Risk Level* | Risk recalculated from GPA, attendance, assignments; diagnostic report with weak subjects + YouTube resources |
| ML-02 | Student taps *🧭 Academic Advisor* | Groq structured report (risk, recommendations, study advice, weekly schedule, progress, improvement plan) |
| ML-03 | Student taps *🗓️ Smart Study Plan* | 7-day rotating schedule prioritizing weak courses |
| ML-04 | Admin views AI Early Warning | Filterable risk history dataframe |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-ML-01 | The system SHALL calculate risk level (`Safe`, `At Risk`, `High Risk`) from grade average, attendance %, assignment submission rate, and consecutive absences. |
| FR-ML-02 | The system SHALL persist each risk calculation to `risk_history`. |
| FR-ML-03 | The system SHALL provide scikit-learn risk model evaluation metrics via `/api/ml/evaluation`. |
| FR-ML-04 | The academic advisor SHALL fall back to deterministic rules when Groq is unavailable. |
| FR-ML-05 | The system SHALL identify weak subjects (score ≤ 70) with curated learning resources. |
| FR-ML-06 | The system SHALL generate `/my_academic_chart` as a matplotlib GPA trend image. |

---

## 4.9 Schedule Assistant

| Attribute | Value |
|-----------|-------|
| **Module** | `app/services/ai_schedule_assistant.py` |
| **Priority** | P3 |

### Description

Natural-language Q&A over the student's enrolled course schedule stored in `academic_schedules`, powered by Groq with schedule context injection.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| SCHED-01 | "When is my next CS101 lecture?" | Groq answer constrained to schedule records |
| SCHED-02 | No schedules found | "Ask your professor to upload the academic schedule" |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-SCHED-01 | The system SHALL load schedules only for courses the student is enrolled in. |
| FR-SCHED-02 | The system SHALL instruct the LLM to answer only from provided schedule data. |
| FR-SCHED-03 | The system SHALL support admin schedule upload via `POST /api/admin/upload-schedule`. |

---

## 4.10 College Services (Faculty Directory, Activities, Lost & Found)

| Attribute | Value |
|-----------|-------|
| **Module** | `app/db/mysql_db.py`, lost & found handlers in `bot_runner.py` |
| **Priority** | P3 |

### Description

Browse faculty by department with office-hour availability indicators; browse student activities by category; community lost & found board with image support.

### Stimulus/Response Sequences

| ID | Stimulus | Response |
|----|----------|----------|
| COLL-01 | Select department CS | Faculty list with office hours and availability badge |
| COLL-02 | Select Tech Clubs | Activities from MySQL `student_activities` filtered by category |
| COLL-03 | Free-text faculty search | Fuzzy name/department search across MySQL + MongoDB |

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-COLL-01 | The system SHALL display four departments: CS, IS, IT, MM via inline buttons. |
| FR-COLL-02 | The system SHALL compute office-hour availability from `office_hours` string (`check_availability()`). |
| FR-COLL-03 | Lost & found items SHALL support optional `image_file_id` from Telegram photos. |
| FR-COLL-04 | Only item owners SHALL be allowed to resolve or delete their posts. |

---

## 4.11 Admin Dashboard

| Attribute | Value |
|-----------|-------|
| **Module** | `admin_dashboard.py` |
| **Priority** | P3 |

### Description

Streamlit web dashboard for institutional monitoring without write operations.

### Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-ADM-01 | The dashboard SHALL display total registered students, average GPA, and average attendance percentage. |
| FR-ADM-02 | The dashboard SHALL render GPA distribution histogram and per-course attendance bar chart. |
| FR-ADM-03 | The dashboard SHALL list risk history with filterable risk categories. |
| FR-ADM-04 | The dashboard SHALL list all uploaded materials with metadata. |
| FR-ADM-05 | The dashboard SHALL indicate MongoDB connection status in the sidebar. |

---

# 5. Other Nonfunctional Requirements

## 5.1 Performance Requirements

| ID | Requirement |
|----|-------------|
| NFR-PERF-01 | Attendance session creation SHALL complete within 3 seconds under normal load (includes QR generation). |
| NFR-PERF-02 | Standard menu API calls (grades, deadlines) SHOULD return within 2 seconds. |
| NFR-PERF-03 | PDF indexing SHOULD process typical lecture PDFs (< 50 pages) within 30 seconds on CPU. |
| NFR-PERF-04 | AI queries (Groq) SHOULD return within 15 seconds; bot SHALL show typing indicator during wait. |
| NFR-PERF-05 | Gradebook Excel export SHOULD complete within 30 seconds for rosters up to 200 students. |
| NFR-PERF-06 | Bot SHALL split messages exceeding Telegram's 4096-character limit automatically. |
| NFR-PERF-07 | FAISS operations SHALL use per-course async locks to prevent concurrent index corruption. |

## 5.2 Security Requirements

| ID | Requirement |
|----|-------------|
| NFR-SEC-01 | Secrets (`SECRET_KEY`, `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`) SHALL NOT be hardcoded in source. |
| NFR-SEC-02 | OTP values SHALL be cryptographically random (`secrets.randbelow`). |
| NFR-SEC-03 | Attendance SHALL require live GPS coordinates to mitigate remote check-in fraud. |
| NFR-SEC-04 | QR sessions SHALL expire after 120 seconds to reduce replay attacks. |
| NFR-SEC-05 | Rate limiting SHALL protect OTP endpoints from brute-force and spam. |
| NFR-SEC-06 | Students SHALL only resolve/delete their own lost & found posts (ownership check on `reporter_id`). |
| NFR-SEC-07 | Professor operations SHALL verify `telegram_id` maps to authorized professor record. |
| NFR-SEC-08 | MySQL connections SHALL use SSL (`ssl_mode: REQUIRED`). |
| NFR-SEC-09 | Admin dashboard SHALL be deployed behind network access controls (no built-in auth). |
| NFR-SEC-10 | Password hashes in seed data use bcrypt; production passwords SHALL NOT be stored in plaintext. |

**Known security gaps (documented for remediation):**

- MongoDB in Docker Compose has no authentication enabled.
- OTP is logged to console (visible to server operators).
- Campus coordinates are hardcoded (not per-campus configurable via admin UI).

## 5.3 Software Quality Attributes

| Attribute | Requirement |
|-----------|-------------|
| **Availability** | Docker Compose services configured with `restart: always`; MongoDB healthcheck gates API startup. |
| **Reliability** | API returns HTTP 503 on database timeout; bot catches exceptions and shows user-friendly errors. |
| **Maintainability** | Pydantic models in `app/db/models.py`; service layer separation (`grading_service`, `academic_advisor`, etc.). |
| **Scalability** | Single-process rate limiter documented as suitable for graduation deployment; horizontal scaling would require distributed rate limiting. |
| **Usability** | Bilingual EN/AR keyboards; emoji-coded menus; inline buttons for complex flows. |
| **Interoperability** | REST API with OpenAPI docs; standard Telegram Bot API. |
| **Recoverability** | `seed_db.py` provides full database reinitialization for demo environments. |
| **AI Transparency** | RAG answers include citations and confidence; risk reports show contributing metrics. |

## 5.4 Business Rules

| ID | Rule |
|----|------|
| BR-01 | Minimum attendance threshold for warnings: **75%** overall. |
| BR-02 | Attendance accepted only once per student per course per calendar day. |
| BR-03 | Only one active attendance session per course at a time; starting a new session deactivates prior ones. |
| BR-04 | Risk levels: **High Risk** if GPA < 2.0 OR attendance < 60% OR ≥ 3 consecutive absences; **At Risk** if GPA < 2.5 OR attendance < 75% OR assignment submission rate < 50%; else **Safe**. |
| BR-05 | Weak subject threshold: course score ≤ 70. |
| BR-06 | Deadline urgency: High ≤ 48 hours; Medium ≤ 120 hours; else Low. |
| BR-07 | Student OTP is 4 digits; professor OTP is 6 digits; attendance OTP is 6 digits. |
| BR-08 | Assignment due dates use `YYYY-MM-DD` format. |
| BR-09 | Course materials must have valid professor `uploaded_by` ID and Telegram `file_id` to be considered legitimate. |
| BR-10 | AI academic advisor omits attendance alert line unless any course attendance is below 75%. |
| BR-11 | AI academic advisor adds urgent recommendation bullet only for **High Risk** students. |
| BR-12 | Default demo campus geofence: latitude 30.0444, longitude 31.2357, radius 100 m. |
| BR-13 | Study plan default horizon: 7 days (configurable 1–21 via API). |
| BR-14 | ML models use synthetic fallback training data when no real dataset path is provided (demo only). |

---

## Appendix A — Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SECRET_KEY` | Yes | JWT/signing secret |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram Bot API token |
| `TELEGRAM_BOT_USERNAME` | No | Bot username for deep links (default `anu2026_bot`) |
| `API_BASE_URL` | No | Bot-to-API URL |
| `MONGO_URL` / `MONGO_URI` | No | MongoDB connection string |
| `GROQ_API_KEY` | For AI | Groq LLM access |
| `MYSQL_URI` | For faculty/activities | MySQL with SSL |
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` | Optional | Alternate AI providers |
| `SMTP_*` | Optional | Email OTP (not active path) |
| `GRADEBOOK_DIR` | No | Excel gradebook directory |

---

## Appendix B — Deployment Architecture (Docker Compose)

| Service | Container | Port | Command |
|---------|-----------|------|---------|
| `mongodb` | `college_assistant_db` | 27017 | `mongo:6.0` |
| `api` | `college_assistant_api` | 8000 | `uvicorn app.main:app` |
| `bot` | `college_assistant_bot` | — | `python -m app.bot_runner` |

Shared volume `bot-data` mounts `temp_data` for FAISS indexes and temporary files.

---

*End of Software Requirements Specification*
