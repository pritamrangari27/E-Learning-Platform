# LearnHub — E-Learning Platform

A modern, full-featured e-learning platform built with **Flask**, **SQLAlchemy**, and **ReportLab**. Designed with a clean sidebar workspace, separate student and instructor experiences, verifiable PDF certificates with vector QR codes, study streaks, achievement badges, a drag-and-drop Kanban board, and real-time in-app notifications.

---

## Features

### For Students
- **Focused Student Dashboard (`/dashboard`):** KPI summary strip (`Enrolled`, `Available`, `In progress`, `Completed`) and active enrolled courses.
- **Course Catalog (`/courses`):** Instant search, category filter pills, curriculum preview modals, one-click enrollment, and one-click **Save / Bookmark** buttons.
- **Lesson Player (`/lesson/<id>`):** Distraction-free reader with sticky syllabus sidebar, automatic progress tracking, and `←` / `→` keyboard navigation.
- **Study Board (`/board`):** Drag-and-drop personal Kanban board (`To Learn` · `Studying` · `Completed`) synced to the database for organizing enrolled and saved courses.
- **Saved Courses (`/saved`):** Dedicated bookmark collection with quick enroll/continue actions.
- **Study Activity (`/activity`):** Daily study streak counter, 12-week GitHub-style activity heatmap, and **9 Achievement Badges** (*First Step*, *Course Finisher*, *Fast Learner*, *Bookworm*, *Scholar*, *Hat Trick*, *Polyglot*, *Streak Starter*, *Dedicated*).
- **Certificates & PDF Download (`/certificates`):** Complete any course to 100% to unlock a printable A4 landscape certificate with a **vector QR code** and one-click **Download PDF** (powered by ReportLab).
- **Public Certificate Verification (`/verify` & `/verify/<cert_id>`):** Anyone can scan the QR code or enter a Certificate ID (e.g., `LH-2026-C001-U003`) to verify authenticity.
- **Inactivity Nudges:** Incomplete courses idle for 5+ days trigger a gentle *"Pick up where you left off?"* reminder inside the notification bell.
- **Announcements Inbox (`/announcements`):** View broadcasts from instructors across all enrolled courses.

### For Instructors
- **Instructor Dashboard (`/dashboard`):** Live KPI strip (`Courses`, `Total students`, `Total lessons`, `Student completions`), search & category filter pills, course creation modal, and add-lesson modal.
- **Scoped Course View (`/courses`):** Instructors see only their own authored courses and cannot enroll as students.
- **My Students (`/students`):** Cross-course directory of enrolled students with search, course filter, inline progress bars, and completion status.
- **Announcements (`/announcements`):** Broadcast updates to students enrolled in any course you teach—with full **Edit** and **Delete** support synced directly to students' notification bells.
- **Course Analytics (`/analytics`):** 6-month enrollments chart and category breakdown.
- **Completion Rates (`/completion-rates`):** Dedicated searchable table tracking student completion percentages across each course.

### Shared, Productivity & Security
- **User Profiles (`/profile`):** Edit full name, username, email, and bio (role locked), plus a secure **Change password** modal with show/hide eye toggles.
- **What's New (`/whats-new`):** Filterable changelog feed of newly published courses, lessons, and announcements.
- **Global Keyboard Shortcuts & Command Palette:** Press **`Ctrl+K`** for Quick Jump, **`?`** for shortcuts help, **`←` / `→`** to switch lessons, and **`Esc`** to close modals.
- **Global Undo Toast:** Floating top-right toast with a 5-second **Undo** button after unbookmarking, unenrolling, or deleting an announcement.
- **Hardened Per-Tab Sessions:** Strong `.env` `SECRET_KEY`, `HttpOnly`, `SameSite=Lax`, `Secure` (in production), 8-hour session expiry, and per-tab cookie isolation (`_tab`) so you can test student and instructor accounts side-by-side in separate tabs of the same browser window.

---

## Tech Stack

- **Backend:** Python, Flask 3, Flask-SQLAlchemy, SQLAlchemy 2, Werkzeug
- **Database:** SQLite (local development) / PostgreSQL (production via `DATABASE_URL`)
- **PDF & QR Codes:** ReportLab (`QrCodeWidget` vector QR codes + landscape A4 PDFs)
- **Frontend:** Jinja2, Bootstrap 5, Bootstrap Icons, Plus Jakarta Sans & Inter

---

## Project Structure

```text
E-Learning-Platform/
├── app/
│   ├── __init__.py                  # App factory, routes, PDF/QR, streaks, badges, per-tab sessions
│   ├── models.py                    # User, Course, Enrollment, Lesson, Notification, Announcement, CourseBookmark, KanbanItem
│   └── templates/
│       ├── base.html                # Sidebar shell, topbar, streak pill, notifications, shortcuts, undo toast
│       ├── landing.html             # Public landing page with Sign in & Create account modals
│       ├── student_dashboard.html   # Student dashboard
│       ├── instructor_dashboard.html# Instructor dashboard
│       ├── courses.html             # Course catalog / instructor courses
│       ├── course_detail.html       # Course overview, curriculum accordion & announcements
│       ├── lesson_detail.html       # Lesson reader player
│       ├── profile.html             # Account details & password security
│       ├── certificates.html        # Earned certificates gallery
│       ├── certificate.html         # In-app certificate preview with QR code
│       ├── verify_certificate.html  # Public certificate verification page
│       ├── activity.html            # Streak heatmap & GitHub-style badges
│       ├── saved.html               # Bookmarked courses
│       ├── board.html               # Drag-and-drop Kanban study board
│       ├── announcements.html       # Announcements inbox & broadcast hub
│       ├── students.html            # Instructor student directory
│       ├── analytics.html           # Instructor analytics charts
│       ├── completion_rates.html    # Instructor completion rates table
│       ├── whats_new.html           # Filterable changelog feed
│       ├── 404.html
│       └── 500.html
├── run.py                           # Main entry point
├── requirements.txt                 # Python dependencies
├── Procfile                         # Production WSGI config (Gunicorn)
├── .env.example                     # Example environment variables
└── elearning.db                     # Local SQLite database (auto-created & gitignored)
```

---

## Getting Started (Local Development)

1. **Clone the repository**
   ```bash
   git clone https://github.com/pritamrangari27/E-Learning-Platform.git
   cd E-Learning-Platform
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   Copy `.env.example` to `.env` and set a strong `SECRET_KEY`:
   ```env
   FLASK_ENV=development
   SECRET_KEY=your-random-secret-key
   ```

4. **Run the application**
   ```bash
   python run.py
   ```
   *(On Windows if `python` is aliased, use `py3 run.py` or `py run.py`.)*

5. **Open in browser**
   Visit [http://localhost:5000](http://localhost:5000)

### Default Seeded Instructor Accounts
*(Login uses **username**, not email.)*

| Role | Username | Password |
| :--- | :--- | :--- |
| Instructor | `dr_smith` | `password123` |
| Instructor | `prof_johnson` | `password123` |

Students can create an account directly from the **Create account** modal on the landing page.

---

## Screenshots

<!-- Add your updated screenshots below -->
*Screenshots coming soon.*
