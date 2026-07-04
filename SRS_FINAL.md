# SOFTWARE REQUIREMENTS SPECIFICATION (SRS)

## Advanced Academic Micro-Services Ecosystem (UniBot)

**Version:** 1.0 Approved  
**Prepared by:** Ahmed Osama Fathy  
**Organization:** Faculty of Computers and Artificial Intelligence (FCAI), Assiut University  
**Class:** Class of 2026  

---

## Document Control

| Field | Value |
|-------|-------|
| Document Title | Software Requirements Specification — Advanced Academic Micro-Services Ecosystem (UniBot) |
| Version | 1.0 Approved |
| Status | Production-intent graduation deliverable |
| Primary Implementation Artifacts | `app/bot_runner.py`, `app/main.py`, `app/services/*`, `app/db/models.py` |
| Database | MongoDB (primary), MySQL (optional faculty/activities enrichment) |

---

## 1. INTRODUCTION

### 1.1 Purpose

The purpose of this Software Requirements Specification (SRS) is to establish a formal, verifiable, and implementation-aligned contract between the development team, academic evaluators, and operational stakeholders for **Version 1.0** of the Advanced Academic Micro-Services Ecosystem, herein referred to as **UniBot**. This document defines, with engineering precision, the complete set of **functional requirements**—what the system must do under specified stimuli—and **non-functional requirements**—how the system must behave with respect to performance, reliability, security, usability, and maintainability—for the production-intent release of the platform.

Version 1.0 is explicitly scoped as a **dual-runtime academic middleware** comprising three cooperating technical substrates. First, an **asynchronous communication broker** implemented through the **Telegram Bot API** using `python-telegram-bot` (async `Application`, `ConversationHandler` finite-state machines, `CallbackQueryHandler` pagination, and `JobQueue` background scheduling registered in `post_init()`). Second, a **localized high-performance REST API backend** implemented as a **FastAPI ASGI application** (`app/main.py`) exposing JSON endpoints under the `/api` namespace and serving Telegram Mini App static assets (`grades.html`, `quiz.html`, `attendance-live.html`). Third, a **unified MongoDB NoSQL persistence cluster** accessed synchronously from FastAPI route handlers and from bot background jobs via `app/db/database.py` (`db_instance`).

Together, these runtimes orchestrate student and faculty workflows including OTP-linked authentication, QR/GPS attendance, course materials with PDF RAG study mode, professor gradebook management, assignments and quizzes, structured professor messaging, paginated college services, ML-assisted academic risk analytics, lost-and-found broadcasting, and scheduled alert delivery. This SRS is the single authoritative reference for acceptance testing, Faculty of Computers and Artificial Intelligence committee evaluation, and future enhancement baselines. Every requirement stated herein is traceable to concrete modules in the repository unless explicitly marked as deferred or out-of-scope in Section 1.4.

### 1.2 Document Conventions

This specification adheres to the linguistic and structural conventions prescribed by **IEEE Std 830-1998** and extends them with project-specific typographical rules derived from the actual UniBot codebase.

The modal verbs **SHALL**, **SHOULD**, and **MAY** are used with normative force as defined in IEEE 830: **SHALL** denotes a mandatory requirement whose violation constitutes a specification non-conformance; **SHOULD** denotes a strongly recommended capability that may be deferred only with documented justification approved by the project supervisor; **MAY** denotes an optional capability that enhances user experience but is not required for Version 1.0 acceptance.

All code-level constructs—including Python module paths, FastAPI route identifiers, MongoDB collection names, environment variables, Telegram callback-data tokens, and `ConversationHandler` state constants—are rendered in **inline code** format. Representative examples include `students`, `professors`, `enrollments`, `courses`, `grades`, `deadlines`, `professor_messages`, `deadline_reminders`, `sent_notifications_log`, `activity_registrations`, `course_announcements`, `lost_and_found`, `risk_history`, `attendance_sessions`, `prof_assignments`, `assignment_submissions_prof`, `prof_quizzes`, `rate_limits`, `MONGO_URI`, `TELEGRAM_BOT_TOKEN`, and `API_BASE_URL`.

User-visible bilingual labels are presented in quotation marks when referring to Telegram reply-keyboard or inline-keyboard affordances as rendered to end users, for example `"📅 المواعيد"`, `"👨🏫 دليل أعضاء هيئة التدريس"`, `"📥 صندوق الرسائل الواردة"`, `"✅ قبول"`, `"❌ رفض"`, and `"🔔 تفعيل التنبيه"`. English and Arabic variants are denoted as **EN** and **AR** respectively throughout this document.

Parse-mode conventions in the Telegram presentation layer distinguish **Markdown**, **MarkdownV2**, and **HTML** rendering strategies. Faculty and activity cards employ Markdown via `COLLEGE_CARD_PARSE_MODE = "Markdown"` in `college_services_data.py`. Deadline paginated cards employ HTML via `ParseMode.HTML` and `reply_html()`. Announcement broadcasts employ MarkdownV2 (`_MD2 = ParseMode.MARKDOWN_V2`). Cross-references to behavioral descriptions in other sections use the pattern *See Section X.Y*.

Priorities for detailed functional requirements in Section 4 inherit hierarchically from the high-level feature sets enumerated in Section 2.2. A P1 (Critical) classification at the feature-set level propagates to all child REQ-* identifiers unless explicitly overridden.

### 1.3 Intended Audience and Reading Suggestions

This document is intended for multiple stakeholder classes, each interacting with UniBot from a distinct engineering, academic, or governance perspective.

**Evaluation committee professors** at Assiut University require a rigorous demonstration that the graduation project satisfies software-engineering standards prescribed by the Faculty of Computers and Artificial Intelligence. Committee members must understand how requirements map to implemented artifacts, how non-functional constraints such as faculty privacy, bilingual usability, and notification governance are enforced in code, and how the dual-runtime architecture compares favorably to unstructured communication channels currently used in academic settings. Committee members should begin with Section **2.1 Product Perspective** to internalize the four-tier architecture, proceed to Section **4 System Features** for executable functional traceability, and conclude with Section **5 Other Nonfunctional Requirements** and **Appendix B** for architectural synthesis.

**Software engineers and backend developers** require precise boundaries between the bot orchestration layer (`app/bot_runner.py`), domain service modules (`app/services/college_services_data.py`, `app/services/notification_engine.py`, `app/services/telegram_messaging.py`, `app/services/student_grades_portal.py`, `app/services/attendance_session_service.py`), and the FastAPI persistence gateway (`app/main.py`). Engineers should read Section **2.5 Design and Implementation Constraints** before implementing new handlers, Section **3 External Interface Requirements** before modifying API contracts, and Section **4** before altering ConversationHandler state transitions.

**Backend testers and quality-assurance analysts** require unambiguous stimulus–response definitions for `ConversationHandler` states (`MAIN_MENU`, `ACADEMIC_SUB_MENU`, `COLLEGE_SUB_MENU`, `WAITING_FOR_DEPT`, `STUDENT_ACTIVITIES_MENU`, `EXPECTING_PROF_MESSAGE`, `PROF_MENU`, and others defined in `bot_runner.py` lines 88–136), API contracts (`GET /api/student/{telegram_id}/deadlines`, `POST /api/settings/notifications`, `POST /api/professor/send-announcement`), and background `JobQueue` behaviors (`check_deadlines_job`, `check_attendance_job`, `check_lost_found_job`, `check_academic_risk_job`). Testers should validate Section **4** requirements against integration test scripts and manual Telegram walkthroughs.

**System administrators and DevOps personnel** require knowledge of runtime dependencies including MongoDB v6.0-compatible cluster connectivity via `MONGO_URI`, Python 3.10+ async runtime, Telegram Bot API long-polling connectivity, optional `MYSQL_URI` for faculty-directory enrichment, log surfaces including OTP console output from `send_otp_email()` and `DEBUG:` inbox query traces in `show_professor_inbox()`, and the `notifications_enabled` student preference flag stored in `students`. Administrators should prioritize Sections **2.4**, **2.7**, **3.4**, and **5.2**.

**Recommended strategic reading path for new team members:** (1) Section **2.1 Product Perspective** for architectural grounding; (2) Section **2.2 Product Functions** for capability inventory; (3) Section **3 External Interface Requirements** for integration boundaries; (4) Section **4 System Features** for detailed functional flows; (5) Section **5** for operational hardening; (6) **Appendices** for terminology and structural models.

### 1.4 Product Scope

The Advanced Academic Micro-Services Ecosystem Version 1.0 addresses a structurally recurring failure mode in faculty–student communication at large public universities: **manual, fragmented, and privacy-invasive coordination** conducted through unstructured external chat groups, ad-hoc messaging applications, and paper-based notice boards. These informal channels produce irrecoverable message loss, unbounded professor interruption, inconsistent deadline awareness, and right-to-left/left-to-right (RTL/LTR) rendering defects that disproportionately degrade Arabic-speaking students' comprehension of time-sensitive academic instructions.

The software product eliminates a measurable fraction of this overhead by introducing a **Telegram-native presentation layer** governed by explicit `ConversationHandler` finite-state machines and a **FastAPI-mediated data persistence layer** that transforms ephemeral chat interactions into **structured, queryable MongoDB documents**. Students authenticate via OTP-linked Telegram identities stored in `students.telegram_id` and `students.telegram_chat_id`; professors authenticate via parallel OTP flows into `professors`. Once linked, users interact exclusively through conversational menus, inline keyboards, polls, document uploads, GPS location sharing, voice messages, and Telegram Mini Apps; they do not interact directly with raw database interfaces.

**Faculty privacy** is enforced through the Smart Professor Inbox Queue & Action Matrix (صندوق الوارد الذكي للأستاذ). Student messages are categorized into `scientific` (سؤال علمي), `absence` (عذر غياب), and `grades` (مراجعة درجات) before persistence in `professor_messages`, rate-limited to one pending message per category per hour, and surfaced to professors as grouped inbox cards with transactional action buttons rather than unsolicited direct messages. Professors respond via structured state transitions (`accepted`, `rejected`, `office_hours`) that trigger gated push notifications through `safe_push_notification()` in `app/services/telegram_messaging.py`, which respects `students.notifications_enabled`.

**Academic failure prevention** is addressed through multiple complementary subsystems: the **Personalized Deadlines Engine (محرك فرز وإدارة المواعيد)** with paginated HTML cards, FastAPI-sorted deadline retrieval, and MongoDB-backed deduplication in `sent_notifications_log`; the **Asynchronous JobQueue & Server Persistence (نظام المهام المجدولة والـ Cron Pushes)** executing proactive alerts on PTB `JobQueue` intervals; ML-assisted risk analytics persisted in `risk_history` with escalation pushes from `check_academic_risk_job`; on-demand priority digests composed by `build_student_notifications()` in `notification_engine.py`; and student grades visualization via the `grades.html` Mini App backed by `student_grades_portal.py`.

The product scope further encompasses QR/GPS attendance capture via `attendance_sessions` and the `attendance-live.html` Mini App with one-second `JobQueue` PIN refresh (`schedule_attendance_live_refresh`); professor assignment publishing with automatic `deadlines` collection upsert from `POST /api/professor/create-assignment`; course announcement broadcast with `course_announcements` persistence; interactive quiz delivery via Telegram polls and `quiz.html` WebApp; lost-and-found reporting and broadcast discovery; PDF question-answering study mode (`app/ml/pdf_qa.py`); AI academic advisor and smart study plan endpoints; optional MySQL-backed faculty directory enrichment when `MYSQL_URI` is configured in `app/db/mysql_db.py`; and a Streamlit admin dashboard referenced in project documentation for analytics monitoring.

**Explicitly out of scope for Version 1.0** are native iOS or Android applications independent of Telegram; official registrar ERP integration or Banner/SIS synchronization; production-grade SMTP OTP email delivery (development mode prints OTP to server console via `send_otp_email()` unless `SMTP_HOST` and related variables are configured); payment processing; third-party LMS synchronization with Moodle or Blackboard; and multi-tenant deployment across multiple universities from a single codebase instance. These exclusions are architectural boundaries that delimit the graduation project's demonstrable deliverables rather than acknowledged deficiencies.

### 1.5 References

The following references constitute the normative and informative baseline for this specification:

1. **IEEE Std 830-1998**, *IEEE Recommended Practice for Software Requirements Specifications*, Institute of Electrical and Electronics Engineers, 1998. Primary structural and linguistic template for this document.

2. **FastAPI Documentation**, *FastAPI — A Modern, Fast Web Framework for Building APIs with Python*, informative reference for REST endpoint design and ASGI deployment implemented in `app/main.py`. URL: https://fastapi.tiangolo.com/

3. **python-telegram-bot Documentation**, *Version 20+ Application Architecture — async Application, ConversationHandler, CallbackQueryHandler, and JobQueue*, informative reference for the bot runtime in `app/bot_runner.py`. URL: https://docs.python-telegram-bot.org/

4. **MongoDB Manual**, *MongoDB Server Documentation — CRUD Operations, Indexing, and Aggregation*, version 6.0 or later, informative reference for document collections used throughout UniBot. URL: https://www.mongodb.com/docs/manual/

5. **Telegram Bot API Documentation**, *Bot API — sendMessage rate limits, callback queries, Web Apps, polls*, informative reference for delivery constraints documented in Section 2.5 and Section 5.1. URL: https://core.telegram.org/bots/api

6. **Pydantic Settings Documentation**, informative reference for environment-driven configuration in `app/core/config.py` (`Settings` class, `.env` loading).

7. **Project Repository Artifacts**: `README.md` (deployment overview), `seed_db.py` (reference data seeder), `app/db/models.py` (document schema annotations), `SRS_Documentation.md` (prior draft baseline).

---

## 2. OVERALL DESCRIPTION

### 2.1 Product Perspective

The Advanced Academic Micro-Services Ecosystem is a **dual-layered, self-contained product family** that occupies a deliberate middleware position between end users (students and faculty operating Telegram clients) and the institution's academic data plane (MongoDB documents representing enrollments, grades, deadlines, attendance, and communications). It is not a standalone mobile application; it is a **Telegram-hosted micro-client** backed by a **co-located FastAPI ASGI server** and a **unified MongoDB cluster**, optionally augmented by a MySQL read source for faculty-directory and student-activity rows when `MYSQL_URI` is present.

Architecturally, the system decomposes into four cooperating planes that embody a **decoupled architectural philosophy**: presentation concerns are isolated from orchestration logic, orchestration logic is isolated from authoritative persistence rules, and persistence is isolated from external AI and messaging service providers. This separation enables independent evolution of the FastAPI gateway (e.g., adding REST endpoints for future web clients) without rewriting Telegram handler state machines, and enables bot handler refactoring without altering MongoDB document schemas beyond backward-compatible optional fields defined in `app/db/models.py`.

**Presentation Plane (Telegram Client Layer).** Users interact exclusively through Telegram Desktop or Mobile clients. The bot runner (`app/bot_runner.py`) registers a monolithic `ConversationHandler` with entry points (`/start`, `/login`, `/professor`) and nested states spanning authentication, student main menu, academic submenu, college services submenu, AI help submenu, professor portal, quiz creation, assignment management, and announcement composition. User input arrives as text messages, callback queries (`dept_CS_page_0`, `msgcat_scientific`, `dl_remind_{id}`, `promsg_accept_{message_id}`, `join_act_{activity_id}`), documents, locations, voice notes, poll answers, and WebApp session data. Outbound rendering employs `reply_text`, `reply_html`, `edit_message_text`, `send_poll`, `send_photo`, and `safe_edit` with parse modes selected per feature.

**Application Orchestration Plane (Bot Logic Layer).** The bot composes workflows through three interaction patterns: (a) **REST delegation** via `httpx.AsyncClient` to FastAPI for authoritative reads and writes (`GET /api/student/{telegram_id}/deadlines`, `GET /api/student/{telegram_id}/notifications`, `POST /api/professor/send-announcement`); (b) **direct MongoDB access** via `db_instance` for latency-sensitive callback handlers and all `JobQueue` background jobs; (c) **service module invocation** for domain logic encapsulated in `college_services_data.py`, `notification_engine.py`, `telegram_messaging.py`, `student_grades_portal.py`, `attendance_session_service.py`, `telegram_quiz_delivery.py`, and ML modules under `app/ml/`. The orchestration plane does not duplicate business rules that already exist in FastAPI when a REST contract is established; instead it defers to the API for sorting, filtering, and cross-collection joins while retaining direct database access where HTTP round-trip latency would degrade pagination UX.

**API Gateway Plane (FastAPI ASGI Layer).** `app/main.py` exposes REST endpoints for authentication, student and professor profiles, courses, attendance submission, deadlines, notifications, lost and found, ML risk prediction, academic advisor recommendations, study plans, professor session management, assignment CRUD, quiz lifecycle, gradebook operations, and course announcements. FastAPI also serves static Mini App HTML at `/grades.html`, `/quiz.html`, and `/attendance-live.html`. Route handlers perform validation through Pydantic schemas in `app/db/schemas.py`, execute PyMongo CRUD, and return JSON serialized through `format_doc()` which converts MongoDB `ObjectId` fields to string `id` properties.

**Data Persistence Plane (MongoDB + Optional MySQL + Local Filesystem).** MongoDB stores all authoritative transactional state. Optional MySQL supplements faculty and activity catalogs. Local filesystem stores FAISS vector indexes for PDF RAG, Excel gradebook exports under `data/gradebooks`, and static web assets under `static/`. No Telegram client accesses Tier 4 directly.

```
┌─────────────────────────────────────────────────────────────────┐
│              TELEGRAM CLIENTS (Mobile / Desktop)                 │
└────────────────────────────┬────────────────────────────────────┘
                             │ HTTPS — Telegram Bot API
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  PRESENTATION + ORCHESTRATION: app/bot_runner.py                 │
│  Application · ConversationHandler · CallbackQueryHandler        │
│  JobQueue: check_deadlines_job | check_attendance_job | ...    │
└────────────┬───────────────────────────────┬────────────────────┘
             │ httpx AsyncClient              │ PyMongo (db_instance)
             ▼                                ▼
┌────────────────────────────┐   ┌────────────────────────────────┐
│  FastAPI ASGI: app/main.py │   │  MongoDB Cluster               │
│  REST /api/* · static HTML │◄──┤  students · deadlines ·         │
└────────────┬───────────────┘   │  professor_messages ·           │
             │                    │  sent_notifications_log · ...  │
             ▼                    └────────────────────────────────┘
┌────────────────────────────┐
│  Optional MySQL · FAISS ·  │
│  Local gradebook files     │
└────────────────────────────┘
```

Relative to legacy practice—unmoderated WhatsApp groups, unstructured Facebook posts, and hallway bulletin boards—UniBot acts as **centralized academic middleware**: every deadline alert, inbox response, and announcement broadcast is attributable to a document identifier, deduplicated in `sent_notifications_log`, and suppressible via `notifications_enabled`.

### 2.2 Product Functions

Version 1.0 delivers the following core capabilities organized by functional domain. Each item is traceable to implemented modules in the repository.

**Identity, Session, and Preferences**
- OTP-based student account linking via `POST /api/auth/request-access` and `POST /api/auth/verify` with Telegram ID binding in `students`.
- OTP-based professor account linking via `POST /api/professor/request-access` and `POST /api/professor/verify` with binding in `professors`.
- Session logout via `POST /api/auth/logout` clearing `telegram_id` fields.
- Bilingual language preference (`language_pref`, `context.user_data['lang']`) driving EN/AR keyboard layouts via `get_main_menu_keyboard`, `get_academic_menu_keyboard`, `get_college_menu_keyboard`, and `get_ai_help_menu_keyboard`.
- Notification preference governance via `POST /api/settings/notifications` updating `students.notifications_enabled`, enforced by scheduled `JobQueue` jobs and `safe_push_notification()`.

**Paginated Faculty Directory & Safe Interface (دليل أعضاء هيئة التدريس)**
- Department-scoped faculty listing with single-card pagination (`dept_{code}_page_{n}`, `edit_message_text`).
- Markdown-formatted contact cards with label/value line separation via `format_faculty_card()` and `_md_esc()`.
- Professor messaging initiation via `msgprof_{id}` through category selection to `EXPECTING_PROF_MESSAGE` compose flow.
- Faculty search via `STAFF_DIRECTORY_SEARCH` state and MySQL/mock data sources.
- Debouncing via `_college_callback_debounced()` (0.5-second `faculty_dept` bucket).

**Smart Professor Inbox Queue & Action Matrix (صندوق الوارد الذكي للأستاذ)**
- Category-gated message submission persisted to `professor_messages` with one-hour pending rate limit per category.
- Professor inbox grouped by `MESSAGE_CATEGORIES` with action keyboards (`promsg_accept_`, `promsg_reject_`, `promsg_office_`).
- MongoDB inbox queries matching `professor_mongo_id`, local-part `professor_email` regex, and `prof_target_id`.
- Student pending-message cancellation via `msgclear_{prof_id}_{category}` and `clear_pending_professor_message()`.

**Personalized Deadlines Engine (محرك فرز وإدارة المواعيد)**
- `GET /api/student/{telegram_id}/deadlines` returning sorted, non-expired deadlines from `deadlines` collection.
- Paginated HTML deadline cards (`format_deadline_card_html`, `dl_page_{n}`) stored in `context.user_data['deadlines_list']`.
- Per-deadline opt-in reminders via `deadline_reminders` and `dl_remind_{deadline_id}` callback.
- Countdown display via `get_countdown_string()` relative to 23:59:59 end-of-day boundary.

**Asynchronous JobQueue & Server Persistence (نظام المهام المجدولة والـ Cron Pushes)**
- PTB `JobQueue.run_repeating` registration in `post_init()`: deadlines (600s), attendance (14400s), lost & found (300s), academic risk (43200s).
- Persistent deduplication via `sent_notifications_log` replacing in-memory caches across bot restarts.
- Custom 24-hour reminders for opted-in students (`24h_custom` window with `🔔 تذكير مخصص:` prefix).
- On-demand priority digest via `notification_engine.build_student_notifications()` at `GET /api/student/{telegram_id}/notifications`.
- Live attendance PIN refresh JobQueue at 1-second interval (`schedule_attendance_live_refresh`).

**Campus Activities Micro-Service & Hybrid Counters (نظام الأنشطة والعدادات الحية)**
- Category-scoped activity browsing (`act_tech`, `act_sports`) with paginated single-card UI.
- Join workflow writing to `activity_registrations` with live participant counts via `count_activity_participants()`.
- Mock and MySQL-backed activity catalogs in `college_services_data.py`.

**Attendance, Grading, and Assessment**
- QR/GPS attendance sessions (`attendance_sessions`, `attendance-live.html` Mini App).
- Professor gradebook configuration, roster upload, and Excel export (`grading_service.py`, `excel_manager.py`).
- Assignment publishing with automatic `deadlines` upsert; student submission workflow.
- Interactive quiz delivery via Telegram polls and `quiz.html` WebApp (`broadcast_quiz_to_students`, `quiz_webapp_service.py`).
- Student grades Mini App (`grades.html`, weighted GPA in `student_grades_portal.py`).

**Communication and Discovery**
- Course announcement broadcast with `course_announcements` persistence and `safe_push_notification` gating.
- Lost & Found reporting (`lost_and_found` collection) and broadcast discovery via `check_lost_found_job`.
- Student and professor announcement history browsers with inline navigation.

**AI, ML, and Advisory**
- Academic risk prediction (`GET /api/ml/predict-risk/{telegram_id}`) with `risk_history` persistence.
- AI academic advisor (`GET /api/student/{telegram_id}/academic-advisor`) via `academic_advisor.py`.
- Smart study plan generation (`POST /api/student/study-plan`) via `study_planner.py`.
- PDF RAG study mode (`app/ml/pdf_qa.py`) with FAISS vector stores.
- AI quiz generation (`ai_quiz_generator.py`) and schedule Q&A (`ai_schedule_assistant.py`).

### 2.3 User Classes and Characteristics

**Student User.** Students constitute the highest-volume user class by message frequency and session count. They typically possess low explicit technical literacy relative to software engineers; their entire interaction surface is constrained to Telegram reply keyboards and inline pagination controls. Students require **strict RTL layout enforcement** for Arabic (`lang == "ar"`) because mixed-direction inline text causes perceptual parsing errors; the implementation places Arabic labels and Latin values on **separate lines** in faculty cards, deadline cards, and activity cards. Students depend on scheduled push notifications for deadline proximity awareness but may disable all pushes via `"🔔 تعطيل التنبيهات"` which sets `notifications_enabled: false`. Students interact with paginated discovery interfaces and consume on-demand notification digests without knowledge of underlying MongoDB collection names.

**Faculty/Professor User.** Professors interact primarily through an administrative inbox queue and course-management menus under `PROF_MENU`. Their workflows are transactional and low-latency: accepting or rejecting a student message via `"✅ قبول"` or `"❌ رفض"` must complete in a single callback round-trip with optional student notification when `notifications_enabled` permits. Professors demand absolute notification silencing and privacy filters: student messages SHALL NOT arrive as unstructured direct chat spam; they are persisted in `professor_messages` and reviewed in grouped inbox views. Professors further manage attendance sessions, assignments, quizzes, announcements, gradebooks, and course materials through dedicated submenu flows.

**System Administrator.** Administrators are technical operators who interact directly with MongoDB collections, `seed_db.py`, environment configuration (`.env`), server log files including OTP console output and `DEBUG:` inbox query traces, Uvicorn process health, and optionally the Streamlit admin dashboard. Administrators audit `sent_notifications_log` deduplication integrity, verify `deadline_reminders` opt-in records, and monitor `rate_limits` collection entries for OTP abuse patterns. Administrators do not use Telegram menus for routine operations.

### 2.4 Operating Environment

**Hardware Platform.** The reference deployment target is a cloud-hosted **Ubuntu Linux instance** (22.04 LTS or compatible) with sufficient RAM to concurrently host the FastAPI ASGI worker, the python-telegram-bot long-polling process, MongoDB, and optional MySQL. Minimum production guidance for graduation demonstration: 2 vCPU, 4 GB RAM, persistent SSD storage for MongoDB data files, FAISS indexes, and Excel gradebook exports.

**Runtime Environment.** **Python 3.10 or later** executing async/await coroutines across bot handlers and `httpx` client calls. FastAPI is served by an ASGI server (Uvicorn or equivalent) binding to port 8000 by default (`API_BASE_URL: http://127.0.0.1:8000/api` in `app/core/config.py`). The bot process loads environment variables via `pydantic_settings.BaseSettings`. Both processes may run concurrently on the same host or on separate containers sharing network access to MongoDB.

**Database Cluster.** **MongoDB v6.0 Server** (or compatible) accessed through `MONGO_URI` (default `mongodb://localhost:27017`). Optional **MySQL** connectivity via `MYSQL_URI` in `app/db/mysql_db.py` supplements `FacultyMember` and `StudentActivity` rows.

**Client-Side Host Environment.** End users require **Telegram Desktop or Telegram Mobile** official clients with network connectivity to Telegram data centers. Mini App features require WebView support within Telegram. No standalone browser authentication flow exists outside Telegram-initiated WebApp launches.

**External Service Dependencies.** Telegram Bot API (mandatory); optional Groq/Gemini/Google LLM APIs for AI features; optional HuggingFace embeddings for PDF RAG; public HTTPS endpoint for `QUIZ_WEBAPP_BASE_URL` during Mini App demonstrations (development may use ngrok tunnels).

### 2.5 Design and Implementation Constraints

**Corporate and Academic Data Protection.** Student grades, attendance records, and professor inbox messages are sensitive academic data. All persistence SHALL remain on institution-controlled MongoDB infrastructure. Telegram message payloads SHALL contain only the minimum necessary fields for workflow completion.

**NoSQL Document Structure Limitations.** MongoDB's schema-flexible document model does not enforce relational referential integrity at the database engine level. Application code MUST validate foreign-key-like relationships (e.g., `student_id` in `enrollments` referencing `students.student_id`) before insert or update. Legacy field aliases (`date` versus `due_date` in deadline documents) MUST be tolerated by normalization functions such as `_normalize_items()` in `notification_engine.py`.

**Telegram Bot API Rate Limits.** Outbound messaging is constrained by Telegram's approximate **30 messages per second** global limit per bot token. Broadcast loops implement `await asyncio.sleep(0.05)` throttling between recipients. JobQueue jobs iterate student cohorts sequentially.

**RTL/LTR Layout Constraint.** To prevent rendering distortion in Arabic interfaces, the system SHALL avoid mixing Arabic and English text on a single layout line in user-visible cards where course codes, dates, or Latin proper nouns appear adjacent to Arabic labels. Bold labels occupy one line; values occupy the subsequent line in `format_faculty_card`, `format_deadline_card_html`, and `format_activity_card_text`.

**Dual-Runtime Consistency.** Business rules affecting deadlines (sort order, expiry filtering) are implemented in FastAPI `get_deadlines()` for bot-consumed API responses; background `check_deadlines_job` reads MongoDB directly and MUST remain semantically aligned.

**Notification Gating Uniformity.** Real-time event alerts route through `safe_push_notification()` checking `notifications_enabled`. Scheduled JobQueue jobs pre-filter enabled students at query time.

### 2.6 User Documentation

The Version 1.0 deliverable documentation package includes: module-level docstrings in `college_services_data.py`, `notification_engine.py`, `telegram_messaging.py`, and `app/db/models.py`; system setup instructions in `README.md` covering Python virtual environment creation, `.env` configuration, MongoDB seeding via `seed_db.py`, and concurrent launch of Uvicorn and `bot_runner.py`; administrative API endpoint mappings in `app/main.py` route decorators; bilingual in-bot help text (`HELP_TEXT_AR`, `HELP_TEXT_EN`) and FAQ routes (`GET /api/faqs`); and self-documenting Mini App assets in `static/grades.html`, `static/quiz.html`, and `static/attendance-live.html`.

### 2.7 Assumptions and Dependencies

The correct operation of Version 1.0 depends on the following assumptions. Violation of any assumption MAY degrade or halt system functionality.

The system assumes **near-100% availability of Telegram Bot API servers** for all presentation-layer interactions. The system assumes **consistent JSON response schemas** from FastAPI endpoints consumed by bot handlers. The system assumes **MongoDB reachability** at `MONGO_URI` with write concern sufficient for demonstration deployment. The system assumes CPython's asyncio event loop can manage concurrent `ConversationHandler` sessions for demonstration-scale user counts with ephemeral `context.user_data` cleared on process restart without corrupting MongoDB authoritative state. The system assumes `application.job_queue` is non-null when `python-telegram-bot[job-queue]` extra is installed; otherwise scheduled alerts are disabled with a warning log. Account linking assumes operators can retrieve OTP codes from **server console output** via `send_otp_email()` terminal mode unless production SMTP variables are configured. Faculty directory and activities assume mock fallbacks when MySQL is unreachable. AI features assume valid API keys when demonstrated; absence triggers `user_friendly_error()` without crashing core workflows. Mini App URLs assume publicly reachable HTTPS in production demonstrations.

---

## 3. EXTERNAL INTERFACE REQUIREMENTS

### 3.1 User Interfaces

The primary user interface for Version 1.0 is the **Telegram chat surface** rendered by official Telegram clients. UniBot does not ship a standalone native GUI; all student and professor interactions occur within Telegram message threads, reply keyboards, and inline keyboards.

**Reply Keyboards** provide persistent button grids for high-level navigation. Student main menu buttons include `"📚 Academic Services"` / `"📚 الخدمات الأكاديمية"`, `"🏛️ College Services"` / `"🏛️ خدمات الكلية"`, and `"🤖 AI & Help"` / `"🤖 مساعدة وذكاء اصطناعي"`. Academic submenu buttons include `"✅ Record Attendance"` / `"✅ تسجيل الحضور"`, `"🎓 Grades"` / `"🎓 درجاتي"`, `"📅 Deadlines"` / `"📅 المواعيد"`, and `"📖 Study Mode"` / `"📖 وضع الدراسة"`. College submenu buttons include `"👨🏫 Faculty Staff Directory"` / `"👨🏫 دليل أعضاء هيئة التدريس"` and `"⚽ Student Activities"` / `"⚽ الأنشطة الطلابية"`. Professor menus include course management, attendance and grades, assessments, communication, and settings submenus under `get_professor_menu_keyboard()` and related keyboard factories.

**Inline Keyboards** provide contextual actions within individual messages. Callback data strings follow predictable prefixes: `dept_{DEPT}_page_{N}` for faculty pagination; `msgprof_{id}` and `msgcat_{category}` for professor messaging; `dl_page_{N}` and `dl_remind_{deadline_id}` for deadline cards; `act_{category}_page_{N}` and `join_act_{activity_id}` for activities; `promsg_{action}_{message_id}` for inbox actions. Page-info buttons use `_pageinfo_` suffixes for non-navigating tap feedback.

**Telegram Mini Apps (WebApps)** embed HTML/JavaScript applications launched via `WebAppInfo` buttons. `grades.html` displays weighted GPA and course breakdowns. `quiz.html` delivers secure timed quizzes with anti-cheat warnings. `attendance-live.html` displays live attendance PIN and QR refresh during active sessions. These assets are served by FastAPI at dedicated routes and referenced via `QUIZ_WEBAPP_BASE_URL`.

**Parse Mode Rendering** distinguishes Markdown faculty/activity cards, HTML deadline cards, and MarkdownV2 announcement broadcasts, each selected to optimize bilingual readability and escape safety.

### 3.2 Hardware Interfaces

**Server Hardware.** The deployment host requires persistent SSD storage for MongoDB data files, FAISS vector index files, Excel gradebook exports under `data/gradebooks`, and application logs. Network interface connectivity to Telegram API endpoints and optional LLM provider endpoints is mandatory. No specialized hardware accelerators are required for Version 1.0.

**Client Hardware.** End users require mobile smartphones or desktop computers capable of running official Telegram clients. GPS attendance submission requires devices with location services enabled and permission granted to Telegram. Document upload features require camera or file system access on the client device. Mini App features require WebView-capable Telegram clients.

No direct hardware interfaces (serial ports, GPIO, biometric scanners) are supported in Version 1.0.

### 3.3 Software Interfaces

**python-telegram-bot to Telegram Bot API.** The `Application` object in `bot_runner.py` communicates with Telegram servers via HTTPS long-polling (default) or webhook configuration. All `send_message`, `edit_message_text`, `answer_callback_query`, `send_poll`, and `send_photo` operations traverse this interface.

**bot_runner.py to FastAPI via httpx.** The bot invokes REST endpoints using `httpx.AsyncClient` with `API_URL` derived from `settings.API_BASE_URL`. Representative calls include student authentication, deadline retrieval, notification digest fetch, professor announcement dispatch, attendance session management, and ML risk queries. Request bodies conform to Pydantic schemas defined in `app/db/schemas.py`; responses are JSON objects with `format_doc()`-normalized identifiers.

**FastAPI to MongoDB via PyMongo.** Route handlers and service functions access `database.get_db()` dependency-injected `Database` objects or the singleton `db_instance` in the bot process. CRUD operations use `find`, `find_one`, `insert_one`, `update_one`, `update_many`, `count_documents`, and `aggregate` as appropriate. No ORM layer sits above PyMongo; document shapes are described in `app/db/models.py` as Pydantic reference models.

**college_services_data.py to Optional MySQL via SQLAlchemy.** When `MYSQL_URI` is configured, `SessionLocal` from `app/db/mysql_db.py` queries `FacultyMember` and `StudentActivity` tables. Connection failures trigger mock-data fallback without terminating bot flows.

**FastAPI to External AI Services.** `app/ml/pdf_qa.py`, `academic_advisor.py`, and `ai_quiz_generator.py` may invoke Groq, Gemini, or OpenAI-compatible APIs using keys from `Settings`. These interfaces are optional and degrade gracefully.

**Streamlit Admin Dashboard to MongoDB.** The optional `admin_dashboard.py` reads analytics collections directly for demonstration dashboards; it is not on the critical path for student/professor Telegram flows.

### 3.4 Communications Interfaces

**Telegram Bot API Protocol.** HTTPS JSON-RPC-style requests to `api.telegram.org` carrying bot token authentication. Inbound updates arrive as JSON update objects containing `message`, `callback_query`, `poll_answer`, or related fields. Outbound messages respect Telegram rate limits and parse mode specifications.

**Internal REST JSON Protocol.** Bot-to-FastAPI communication uses HTTP/1.1 or HTTP/2 over localhost or private network with `Content-Type: application/json`. Error responses follow FastAPI `HTTPException` format with `detail` string fields consumed by `api_detail_message()` for user-friendly bot error display.

**MongoDB Wire Protocol.** PyMongo driver communicates with MongoDB server over TCP using BSON-encoded commands. No application-level message queue (RabbitMQ, Redis) exists in Version 1.0; JobQueue scheduling is in-process.

**Development OTP Terminal Output.** `send_otp_email()` writes OTP codes to server stdout in development mode, constituting a human-readable communication channel between the authentication subsystem and the system operator during demonstrations.

**Debug Logging.** `logging` module output and explicit `print(f"DEBUG INSERT: ...")` and `print(f"DEBUG FETCH: ...")` statements in professor messaging and inbox flows provide operator-visible diagnostic communication without exposing message content to end users.

---

## 4. SYSTEM FEATURES (FUNCTIONAL REQUIREMENTS)

This section specifies externally observable behavior of Version 1.0 features using the IEEE template: **Description and Priority**, **Stimulus/Response Sequences**, and **Functional Requirements** as REQ-* identifiers.

---

### 4.1 Paginated Faculty Directory & Safe Interface (دليل أعضاء هيئة التدريس)

#### 4.1.1 Description and Priority

**Priority: High (P2).**

The Paginated Faculty Directory & Safe Interface constitutes a foundational College Services capability that replaces static, multi-message faculty listings with a **single-message, in-place mutating user interface** governed by Telegram `CallbackQueryHandler` events and `ConversationHandler` state transitions. Upon selection of `"👨🏫 دليل أعضاء هيئة التدريس"` / `"👨🏫 Faculty Staff Directory"` from the College Services menu, the system enters the `WAITING_FOR_DEPT` state and presents an inline keyboard of academic departments (`dept_CS`, `dept_IS`, `dept_IT`, `dept_MM`). Selecting a department triggers `dept_callback_handler`, which retrieves faculty records via `get_faculty_for_department()` in `college_services_data.py`—consulting optional MySQL `FacultyMember` rows when `MYSQL_URI` is configured, otherwise falling back to `MOCK_FACULTY_BY_DEPT`.

Rather than emitting one Telegram message per professor, the system renders **exactly one professor card per screen** and mutates that message through `query.edit_message_text()` with parse mode `COLLEGE_CARD_PARSE_MODE` (`"Markdown"`). Pagination controls and `"🔙 رجوع للأقسام"` (`dept_back`) are generated by `_faculty_dept_pagination_keyboard()`. The Smart Messaging sub-flow extends cards with `"📧 مراسلة الدكتور"` (`msgprof_{prof_target_id}`), initiating a multi-step flow through `msgcat_*` category selection to `EXPECTING_PROF_MESSAGE` text composition. UI transitions reuse `_edit_college_flow_message()` tracking `college_flow_message_id` in `context.user_data` to prevent duplicate category keyboards. Debouncing via `_college_callback_debounced()` suppresses rapid repeat pagination within 0.5 seconds.

#### 4.1.2 Stimulus/Response Sequences

**Sequence 4.1-S1: Department Selection and First Professor Card**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Student selects `"👨🏫 دليل أعضاء هيئة التدريس"` | `menu_handler` renders department inline keyboard; returns `WAITING_FOR_DEPT` |
| 2 | Student taps `dept_CS` | `dept_callback_handler` loads CS faculty, renders `format_faculty_card()` at page 0 via `edit_message_text` |
| 3 | Student taps `"التالي ▶️"` | Handler edits message in place; page clamped to valid range |

**Sequence 4.1-S2: Professor Messaging with Anti-Spam Gate**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Student taps `"📧 مراسلة الدكتور"` | `msgprof_callback_handler` edits message to category picker |
| 2 | Student selects `msgcat_scientific` | `msgcat_callback_handler` sets `messaging_category`; returns `EXPECTING_PROF_MESSAGE` |
| 3 | Student submits text | `handle_prof_message` calls `save_professor_message()`; persists to `professor_messages` or returns rate-limit error |

#### 4.1.3 Functional Requirements

**REQ-1 (Pagination Rendering).** The system SHALL render faculty directory results as a single Telegram message per active view with `◀️ السابق | {page+1}/{total} | التالي ▶️` navigation when total exceeds one. Page transitions SHALL use `edit_message_text` exclusively.

**REQ-2 (RTL/LTR-Safe Formatting).** Faculty cards SHALL use `format_faculty_card()` with Markdown parse mode. Each field SHALL place a bold label on one line and the escaped value on the next line via `_md_esc()`. Monospace HTML `<code>` blocks SHALL NOT be used on faculty cards in Version 1.0.

**REQ-3 (MongoDB Messaging Persistence).** Validated messages SHALL insert into `professor_messages` with `message_id`, `prof_target_id`, `professor_mongo_id`, `professor_email`, `student_id`, `student_telegram_id`, `category`, `message_text`, `status: "pending"`, and ISO-8601 `timestamp`.

**REQ-4 (One-Hour Anti-Spam Cooldown).** `save_professor_message()` SHALL reject duplicate pending messages per `(student_telegram_id, prof_target_id, category)` within one hour via `count_documents`. Students MAY cancel via `msgclear_{prof_id}_{category}`.

---

### 4.2 Smart Professor Inbox Queue & Action Matrix (صندوق الوارد الذكي للأستاذ)

#### 4.2.1 Description and Priority

**Priority: High (P2).**

The Smart Professor Inbox Queue & Action Matrix provides faculty with a structured, categorized message queue eliminating unstructured student Telegram spam. Professors access the inbox via `"📥 صندوق الرسائل الواردة"` under Communication (`show_professor_inbox()` in `PROF_MENU`). Messages are categorized as سؤال علمي (`scientific`), عذر غياب (`absence`), or مراجعة درجات (`grades`) per `MESSAGE_CATEGORIES` in `college_services_data.py`.

Student compose flows route through `EXPECTING_PROF_MESSAGE` state after `msgcat_{category}` selection. The one-hour anti-spam lock in `save_professor_message()` prevents duplicate pending submissions. Inbox retrieval uses `_professor_inbox_query()` with local-part email regex `{"professor_email": {"$regex": f"^{re.escape(email_lower.split('@')[0])}@", "$options": "i"}}` resolving cross-domain mismatches between faculty mock emails (`*.fc.edu`) and professor login emails (`*.college.edu`), complemented by `professor_mongo_id` and `prof_target_id` OR-clauses.

Transactional actions `"✅ قبول"`, `"❌ رفض"`, and `"📅 راجع الساعات المكتبية"` invoke `prof_inbox_callback_handler` → `apply_professor_message_action()` → `safe_push_notification()` for immediate student notification when enabled.

#### 4.2.2 Stimulus/Response Sequences

**Sequence 4.2-S1: Inbox Load**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Professor sends `"📥 صندوق الرسائل الواردة"` | `show_professor_inbox` queries `get_grouped_inbox_messages()` after DEBUG log |
| 2 | Messages exist | Category headers and cards with status icons emitted |
| 3 | No messages | Empty inbox message returned |

**Sequence 4.2-S2: Accept with Gated Push**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Professor taps `promsg_accept_{uuid}` | MongoDB status → `accepted`; keyboard removed |
| 2 | — | `safe_push_notification` sends acceptance note if `notifications_enabled` |

#### 4.2.3 Functional Requirements

**REQ-5 (Local-Part Inbox Query).** `_professor_inbox_query()` SHALL construct `$or` matching `professor_mongo_id`, local-part `professor_email` regex, and resolved `prof_target_id` values.

**REQ-6 (Transactional Status Update).** `apply_professor_message_action()` SHALL atomically update `professor_messages` status and `responded_at` for authorized professors only.

**REQ-7 (Safe Push Integration).** Post-action student notifications SHALL use `safe_push_notification()` enforcing `notifications_enabled`.

**REQ-8 (Inbox Observability).** `show_professor_inbox()` SHALL emit DEBUG criteria log before fetch execution.

---

### 4.3 Personalized Deadlines Engine (محرك فرز وإدارة المواعيد)

#### 4.3.1 Description and Priority

**Priority: High (P2).**

The Personalized Deadlines Engine delivers enrollment-scoped deadline awareness through hybrid FastAPI–Telegram architecture. `"📅 المواعيد"` triggers `GET /api/student/{telegram_id}/deadlines` which filters expired dates (due ≤ end-of-day `23:59:59`), sorts ascending, and returns `format_doc()` results. The bot stores `deadlines_list` in `context.user_data` and renders paginated HTML cards via `format_deadline_card_html()` and `reply_html()`. `get_countdown_string()` computes bilingual time-remaining strings. `"🔔 تفعيل التنبيه"` registers opt-ins in `deadline_reminders`.

#### 4.3.2 Stimulus/Response Sequences

**Sequence 4.3-S1: Fetch and First Card**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Student sends `"📅 المواعيد"` | HTTP GET deadlines API |
| 2 | Non-empty sorted list | HTML card page 1/N via `_send_deadline_card()` |
| 3 | Empty list | `"لا توجد مواعيد تسليم قادمة!"` |

**Sequence 4.3-S2: Reminder Opt-In**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Student taps `"🔔 تفعيل التنبيه"` | Insert into `deadline_reminders` if absent; alert confirmation |

#### 4.3.3 Functional Requirements

**REQ-9 (FastAPI Integration).** Deadlines menu flow SHALL retrieve data via `GET /api/student/{telegram_id}/deadlines` excluding expired entries sorted ascending by date.

**REQ-10 (Countdown Computation).** `get_countdown_string()` SHALL use end-of-day `23:59:59` boundary and return bilingual day/hour/minute decomposition or `"Expired"` / `"منتهي"`.

**REQ-11 (HTML Single-Card UI).** Deadline cards SHALL use HTML with bold label lines and `_html_esc()` value lines without `<code>` tags. Pagination via `dl_page_{n}` and `edit_message_text`.

**REQ-12 (Reminder Opt-In Persistence).** `deadline_reminder_handler` SHALL insert `{student_id, deadline_id, created_at}` into `deadline_reminders` idempotently.

---

### 4.4 Asynchronous JobQueue & Server Persistence (نظام المهام المجدولة والـ Cron Pushes)

#### 4.4.1 Description and Priority

**Priority: Critical (P1).**

The Asynchronous JobQueue subsystem implements proactive time-window-driven academic alerts via `python-telegram-bot` `JobQueue.run_repeating()` registered in `post_init()`. Four named jobs execute on independent intervals. Deadline deduplication persists in MongoDB `sent_notifications_log` with documents `{student_id: telegram_id, notification_id: f"{deadline_id}_{window}", timestamp}`, surviving server restarts unlike the former in-memory `sent_notifications_cache` set. `deadline_reminders` opt-ins trigger `24h_custom` alerts with `"🔔 تذكير مخصص:"` prefix during the 23.0–24.5 hour window.

#### 4.4.2 Stimulus/Response Sequences

**Sequence 4.4-S1: Deadline Job Cycle**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | JobQueue fires every 600s (first at 60s) | `check_deadlines_job(bot)` executes |
| 2 | — | Queries enabled students, loads `reminders_map`, evaluates deadline windows |
| 3 | — | Checks `sent_notifications_log`; sends and logs on success |

**Sequence 4.4-S2: Companion Job Schedule**

| Job Name | Interval | First Delay | Handler |
|----------|----------|-------------|---------|
| `deadlines` | 600 s | 60 s | `check_deadlines_job` |
| `attendance` | 14400 s | 120 s | `check_attendance_job` |
| `lost_found` | 300 s | 90 s | `check_lost_found_job` |
| `academic_risk` | 43200 s | 180 s | `check_academic_risk_job` |

#### 4.4.3 Functional Requirements

**REQ-13 (JobQueue Registration).** `post_init()` SHALL register four repeating jobs with specified intervals or log warning if `job_queue is None`.

**REQ-14 (MongoDB Deduplication Log).** `check_deadlines_job` SHALL query and insert `sent_notifications_log` before/after sends; in-memory dedup sets SHALL NOT be used.

**REQ-15 (Deadline Window Definitions).** Windows: `new` (post-seed), `48h` [47.0–48.5], `24h`/`24h_custom` [23.0–24.5], `2h` [1.8–2.2]. Expired deadlines skipped.

**REQ-16 (Custom 24-Hour Reminder).** Opted-in students receive `24h_custom` notification with localized custom prefix and distinct `notification_id`.

---

### 4.5 Campus Activities Micro-Service & Hybrid Counters (نظام الأنشطة والعدادات الحية)

#### 4.5.1 Description and Priority

**Priority: Medium (P3).**

Campus Activities exposes clubs and sports via `"⚽ الأنشطة الطلابية"` entering `STUDENT_ACTIVITIES_MENU`. Single-card pagination mirrors faculty patterns. Participant counts equal `base_participants + activity_registrations.count_documents()`. Join via `"🙋‍♂️ انضمام للنشاط"` inserts into `activity_registrations` and refreshes card in place.

#### 4.5.2 Stimulus/Response Sequences

**Sequence 4.5-S1: Browse and Join**

| Step | Stimulus | System Response |
|------|----------|-----------------|
| 1 | Student selects activities menu | Category keyboard displayed |
| 2 | Student taps `act_tech` | `_render_activity_page` shows first card with count |
| 3 | Student taps join | `join_activity()` persists; card refreshed with incremented count |

#### 4.5.3 Functional Requirements

**REQ-17 (Participant Count Aggregation).** `count_activity_participants()` SHALL return `base_participants + live MongoDB count`.

**REQ-18 (Registration Persistence).** `join_activity()` SHALL reject duplicates and unlinked students; successful join inserts registration document.

**REQ-19 (In-Place UI Refresh).** Post-join SHALL invoke `_render_activity_page()` via `edit_message_text` without new list messages.

---

## 5. OTHER NONFUNCTIONAL REQUIREMENTS

### 5.1 Performance Requirements

Version 1.0 SHALL exploit asynchronous non-blocking I/O throughout bot handlers and the FastAPI ASGI gateway. Bot handlers are `async def` and await Telegram API calls, `httpx.AsyncClient` REST invocations, and `asyncio.to_thread()` wrappers around synchronous PyMongo operations. FastAPI SHALL be deployed behind an ASGI server capable of concurrent request handling. Telegram outbound throughput SHALL respect approximately **30 messages per second** per bot token; broadcast loops in `prof_announcement_handler`, `_broadcast_announcement_retraction`, and `check_lost_found_job` SHALL insert `await asyncio.sleep(0.05)` between consecutive sends. Pagination `edit_message_text` transitions SHALL maintain sub-second perceived latency under demonstration loads. `_college_callback_debounced()` adds 500 ms deduplication for rapid callback suppression.

### 5.2 Safety Requirements

Failure recovery SHALL prioritize data durability over ephemeral convenience. Migration of deadline alert deduplication to MongoDB `sent_notifications_log` addresses mass spam after bot restarts. `_notification_already_sent()` returns true for previously delivered pairs regardless of process lifetime. `context.user_data` pagination state is volatile across restarts with limited safety impact. JobQueue first-run seeding (`is_first_run_for_deadlines`) prevents startup notification storms. Database write failures SHALL be caught, logged, and SHALL NOT crash the bot process.

### 5.3 Security Requirements

Authentication SHALL employ time-limited OTP via FastAPI (`OTP_EXPIRY_MINUTES = 5`, `OTP_MAX_FAILED_ATTEMPTS = 5`, MongoDB `rate_limits` collection). Successful verification binds `telegram_id` to academic records. Professor contact insulation: students communicate through bot-brokered `professor_messages` without receiving professor personal Telegram handles. API authorization verifies professor course ownership and student enrollment. Secrets load from `.env` via `Settings`; hard-coded tokens are prohibited in committed source.

### 5.4 Software Quality Attributes

**Maintainability:** Domain logic centralized in service modules; bot handlers orchestrate without duplicating query strings. **Usability:** Bilingual EN/AR with label/value line separation preventing RTL/LTR clash. **Reliability:** `safe_send_text()` and `safe_push_notification()` reduce formatting and notification failure modes. **Robustness:** Normalization functions tolerate legacy field aliases (`date`/`due_date`). **Testability:** DEBUG logging hooks support integration diagnostics.

### 5.5 Business Rules

**BR-1:** No background scheduled notification SHALL dispatch to students with `notifications_enabled` false. Scheduled jobs query `{notifications_enabled: True}`.

**BR-2:** No real-time event push SHALL dispatch unless `safe_push_notification()` confirms `notifications_enabled == True`.

**BR-3:** No more than one pending `professor_messages` document per `(prof_target_id, category, student)` within any rolling one-hour window.

**BR-4:** API and UI SHALL NOT present deadlines whose end-of-day datetime has passed.

**BR-5:** No duplicate `activity_registrations` for the same `(activity_id, student_id)` pair.

**BR-6:** Only professors matching `_professor_inbox_query()` MAY mutate inbox message status.

---

## APPENDICES

### Appendix A: Glossary

| Term | Definition |
|------|------------|
| **ASGI** | Asynchronous Server Gateway Interface — Python standard for async web servers (Uvicorn) hosting FastAPI alongside the bot asyncio event loop. |
| **ConversationHandler** | python-telegram-bot finite state machine mapping Telegram updates to handlers across states like `MAIN_MENU`, `WAITING_FOR_DEPT`, `EXPECTING_PROF_MESSAGE`, `PROF_MENU`. |
| **JobQueue** | PTB scheduler (APScheduler-backed) in `post_init()` executing `check_deadlines_job`, `check_attendance_job`, `check_lost_found_job`, `check_academic_risk_job` on timer intervals. |
| **RTL/LTR Alignment** | Right-to-Left / Left-to-Right text directionality; UniBot separates Arabic labels and Latin values onto distinct lines to prevent Telegram rendering corruption. |
| **MongoDB Collections** | Document stores including `students`, `professors`, `deadlines`, `professor_messages`, `deadline_reminders`, `sent_notifications_log`, `activity_registrations`, `course_announcements`, `enrollments`, `risk_history`, `attendance_sessions`, `prof_assignments`, `prof_quizzes`, `lost_and_found`, `rate_limits`. |
| **PTB** | python-telegram-bot — async library powering `app/bot_runner.py`. |
| **prof_target_id** | String faculty-directory identifier stored in `professor_messages` linking student messages to directory entries. |
| **safe_push_notification** | Async helper in `telegram_messaging.py` gating outbound pushes on `students.notifications_enabled`. |
| **WebApp / Mini App** | Telegram-embedded HTML (`grades.html`, `quiz.html`, `attendance-live.html`) launched via `WebAppInfo`. |
| **UniBot** | Product name for the Advanced Academic Micro-Services Ecosystem graduation project. |

### Appendix B: Analysis Models

#### B.1 System Architecture — Communication and Persistence Cascades

UniBot implements a **four-tier logical architecture** with Telegram as the sole end-user client.

**Tier 1 — Client Layer.** Students and professors interact through official Telegram clients generating Update objects: text messages, callback queries, documents, locations, voice notes, poll answers, and WebApp payloads.

**Tier 2 — Bot Orchestration Layer (`app/bot_runner.py`).** The `Application` receives updates via long-polling. The `ConversationHandler` dispatches to role-specific handlers. Async handlers use: (a) direct MongoDB via `db_instance`; (b) REST via `httpx.AsyncClient`; (c) Telegram API emission. `JobQueue` runs scheduled jobs concurrently within the same process.

**Tier 3 — API Gateway (`app/main.py`).** FastAPI exposes `/api/*` REST endpoints and serves Mini App static assets. Authoritative writes for OTP, deadlines filtering/sorting, announcements, and notification preferences occur here.

**Tier 4 — Data Persistence.** MongoDB stores transactional documents. Optional MySQL supplements faculty/activities. Local filesystem holds FAISS indexes and gradebook files.

**Primary Control Flows:**

1. **Menu read flow:** Telegram → Bot Handler → `httpx GET /api/...` → FastAPI → MongoDB → JSON → formatted card → `edit_message_text` → Client.

2. **Callback mutation flow:** Telegram → `CallbackQueryHandler` → service function → MongoDB write → optional `safe_push_notification` → Client.

3. **Scheduled alert flow:** JobQueue → `check_deadlines_job` → MongoDB (`students`, `deadlines`, `sent_notifications_log`, `deadline_reminders`) → dedup check → `bot.send_message` → Client.

4. **Professor broadcast flow:** Telegram → Professor handler → `POST /api/professor/send-announcement` → `course_announcements.insert_one` → `enrolled_telegram_ids` → `safe_push_notification` loop → Student Clients.

**Middleware Positioning:** UniBot replaces unstructured external chat by inserting Bot Orchestrator and FastAPI Gateway as mandatory intermediaries for categorized academic communication, deadline awareness, and event registration—transforming ephemeral chat into auditable MongoDB document lifecycles.

#### B.2 Professor Messaging State Machine (Informative)

```
[Faculty Card] --msgprof_{id}--> [Category Picker] --msgcat_{cat}--> [EXPECTING_PROF_MESSAGE]
       ^                                    |                                    |
       |                                    |                                    v
  dept_back                          msgprof_cancel                    [professor_messages INSERT]
       |                                    |                                    |
       v                                    v                                    v
[Department Picker]                  [Cancelled]                    [Professor Inbox Queue]
                                                                          |
                                                    promsg_accept/reject/office
                                                                          |
                                                                          v
                                                              [safe_push_notification --> Student]
```

#### B.3 Deadline Alert Deduplication Model (Informative)

```
JobQueue (600s) --> check_deadlines_job
                         |
                         +--> For each (student, deadline):
                                  |
                                  +--> Compute window (new|48h|24h|24h_custom|2h)
                                  |
                                  +--> Query sent_notifications_log(student_id, notification_id)
                                  |         |
                                  |         +-- EXISTS --> SKIP
                                  |         |
                                  |         +-- NOT EXISTS --> send_message --> INSERT log
```

---

## Revision History

| Version | Date | Author | Description |
|---------|------|--------|-------------|
| 1.0 | 2026 | Ahmed Osama Fathy | Approved SRS — complete IEEE 830-1998 structured specification for UniBot graduation project |

---

*End of Document — SOFTWARE REQUIREMENTS SPECIFICATION (SRS) Version 1.0 Approved*
