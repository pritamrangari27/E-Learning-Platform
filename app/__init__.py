from flask import Flask, render_template, request, redirect, url_for, session, flash, g, has_request_context
from flask.sessions import SecureCookieSessionInterface
from flask_sqlalchemy import SQLAlchemy
from functools import wraps
from datetime import datetime, timedelta
import os
import re
import secrets
from dotenv import load_dotenv
from app.models import db, User, Course, Enrollment, Lesson, Notification, Announcement, CourseBookmark, KanbanItem, student_lesson_completion

_TAB_ID_RE = re.compile(r'^[a-f0-9]{12}$')

def _extract_tab_id():
    """Return a validated per-tab session slot ID from query string or form data."""
    if not has_request_context():
        return None
    raw = request.args.get('_tab') or request.form.get('_tab')
    if raw and _TAB_ID_RE.match(raw):
        return raw
    return None

class TabSessionInterface(SecureCookieSessionInterface):
    """Stores each browser tab's signed HttpOnly session cookie under its own cookie name."""
    def get_cookie_name(self, app):
        base = super().get_cookie_name(app)
        tab_id = _extract_tab_id()
        if tab_id:
            return f"{base}_{tab_id}"
        return base

def create_app(config_name='development'):
    """
    Application factory function
    """
    # Get the base directory of the app
    base_dir = os.path.abspath(os.path.dirname(__file__))
    template_dir = os.path.join(base_dir, 'templates')
    static_dir = os.path.join(base_dir, 'static')
    
    # Project root (parent of app directory)
    project_root = os.path.dirname(base_dir)
    db_path = os.path.join(project_root, 'elearning.db')
    
    app = Flask(__name__, template_folder=template_dir, static_folder=static_dir)
    app.session_interface = TabSessionInterface()
    
    @app.before_request
    def _attach_tab_id():
        g.tab_id = _extract_tab_id()
    
    @app.url_defaults
    def _inject_tab_id(endpoint, values):
        if endpoint in ('static', 'favicon'):
            return
        tab_id = getattr(g, 'tab_id', None) or _extract_tab_id()
        if tab_id and '_tab' not in values:
            values['_tab'] = tab_id
    
    # Load environment variables from .env if present
    load_dotenv()
    
    # Configuration
    secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
    app.config['SECRET_KEY'] = secret_key
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    # Hardened session cookie configuration
    app.config['SESSION_COOKIE_NAME'] = 'learnhub_session'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['SESSION_COOKIE_SECURE'] = (config_name == 'production')
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=8)
    
    if config_name == 'development':
        app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_path}'
    elif config_name == 'production':
        # For PostgreSQL in production: 'postgresql://user:password@localhost/elearning'
        app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', f'sqlite:///{db_path}')
    
    # Initialize extensions
    db.init_app(app)
    
    # Create database tables
    with app.app_context():
        db.create_all()
        
        # Ensure new optional columns exist on existing databases
        try:
            from sqlalchemy import inspect, text
            inspector = inspect(db.engine)
            if inspector.has_table('users'):
                user_cols = {col['name'] for col in inspector.get_columns('users')}
                if 'bio' not in user_cols:
                    with db.engine.begin() as conn:
                        conn.execute(text("ALTER TABLE users ADD COLUMN bio TEXT DEFAULT ''"))
            if inspector.has_table('enrollments'):
                enr_cols = {col['name'] for col in inspector.get_columns('enrollments')}
                if 'last_accessed_at' not in enr_cols:
                    with db.engine.begin() as conn:
                        conn.execute(text("ALTER TABLE enrollments ADD COLUMN last_accessed_at DATETIME"))
                        conn.execute(text("UPDATE enrollments SET last_accessed_at = enrolled_at WHERE last_accessed_at IS NULL"))
        except Exception as e:
            print(f"[MIGRATE] Could not ensure bio column: {str(e)}")
        
        # Auto-cleanup: Remove duplicate lessons if any exist
        try:
            from sqlalchemy import func
            # Find lessons with duplicate lesson_numbers within the same course
            duplicates = db.session.query(
                Lesson.course_id, 
                Lesson.lesson_number
            ).group_by(Lesson.course_id, Lesson.lesson_number).having(
                func.count(Lesson.id) > 1
            ).all()
            
            if duplicates:
                print("[CLEANUP] Found duplicate lessons, removing...")
                for course_id, lesson_num in duplicates:
                    # Get all lessons with this course_id and lesson_number, keep the oldest
                    dup_lessons = Lesson.query.filter_by(
                        course_id=course_id, 
                        lesson_number=lesson_num
                    ).order_by(Lesson.id).all()
                    
                    # Delete all except the first one
                    for dup in dup_lessons[1:]:
                        print(f"  Removing duplicate: Course {course_id}, Lesson {lesson_num} (ID: {dup.id})")
                        db.session.delete(dup)
                db.session.commit()
        except Exception as e:
            print(f"[CLEANUP] Error during cleanup: {str(e)}")
        
        # Auto-seed database if empty (no courses exist)
        if Course.query.first() is None:
            print("[SEED] Database is empty. Auto-seeding...")
            
            # Create instructors
            instructors_data = [
                {'username': 'dr_smith', 'email': 'smith@university.edu', 'full_name': 'Dr. John Smith', 'role': 'instructor'},
                {'username': 'prof_johnson', 'email': 'johnson@university.edu', 'full_name': 'Prof. Sarah Johnson', 'role': 'instructor'},
            ]
            
            for instr_data in instructors_data:
                if not User.query.filter_by(username=instr_data['username']).first():
                    instr = User(
                        username=instr_data['username'],
                        email=instr_data['email'],
                        full_name=instr_data['full_name'],
                        role=instr_data['role']
                    )
                    instr.set_password('password123')
                    db.session.add(instr)
            db.session.commit()
            
            # Get instructor IDs
            instructors = User.query.filter_by(role='instructor').all()
            instructor_ids = [i.id for i in instructors]
            
            # Create courses
            courses_data = [
                {'title': 'Python for Beginners', 'description': 'Learn Python from scratch', 'category': 'Programming'},
                {'title': 'Web Development with Django', 'description': 'Build web apps with Django framework', 'category': 'Programming'},
                {'title': 'JavaScript Essentials', 'description': 'Master JavaScript fundamentals', 'category': 'Programming'},
                {'title': 'React.js Advanced', 'description': 'Advanced React patterns and hooks', 'category': 'Frontend'},
                {'title': 'Data Science with Pandas', 'description': 'Data analysis and manipulation', 'category': 'Data Science'},
                {'title': 'Machine Learning Basics', 'description': 'Introduction to ML algorithms', 'category': 'Data Science'},
                {'title': 'Database Design & SQL', 'description': 'Master relational databases', 'category': 'Database'},
                {'title': 'Cloud Computing with AWS', 'description': 'Deploy apps on AWS', 'category': 'Cloud'},
                {'title': 'Docker & Kubernetes', 'description': 'Containerization and orchestration', 'category': 'DevOps'},
                {'title': 'Git & Version Control', 'description': 'Master Git workflows', 'category': 'Tools'},
                {'title': 'API Development REST', 'description': 'Build scalable REST APIs', 'category': 'Backend'},
                {'title': 'Mobile App Development', 'description': 'React Native mobile apps', 'category': 'Mobile'},
            ]
            
            for i, course_data in enumerate(courses_data):
                if not Course.query.filter_by(title=course_data['title']).first():
                    instructor_id = instructor_ids[i % len(instructor_ids)]
                    course = Course(
                        title=course_data['title'],
                        description=course_data['description'],
                        category=course_data['category'],
                        instructor_id=instructor_id,
                        is_active=True
                    )
                    db.session.add(course)
            db.session.commit()
            
            # Create lessons for each course
            lesson_templates = [
                {'title': 'Introduction & Setup', 'duration': 15},
                {'title': 'Core Concepts & Fundamentals', 'duration': 45},
                {'title': 'Practical Examples & Exercises', 'duration': 60},
                {'title': 'Advanced Techniques', 'duration': 50},
                {'title': 'Best Practices & Optimization', 'duration': 40},
                {'title': 'Project & Real-world Application', 'duration': 90},
            ]
            
            courses = Course.query.filter_by(is_active=True).all()
            for course in courses:
                # Only create lessons if course has fewer than 6 lessons
                existing_count = Lesson.query.filter_by(course_id=course.id, is_active=True).count()
                if existing_count < len(lesson_templates):
                    for i, lesson_template in enumerate(lesson_templates, 1):
                        # Check if this specific lesson_number already exists for this course
                        if not Lesson.query.filter_by(course_id=course.id, lesson_number=i).first():
                            lesson = Lesson(
                                course_id=course.id,
                                instructor_id=course.instructor_id,
                                title=f"{lesson_template['title']}",
                                content=f"<h3>{lesson_template['title']}</h3><p>Lesson {i} of {course.title}</p>",
                                lesson_number=i,
                                duration_minutes=lesson_template['duration'],
                                is_active=True
                            )
                            db.session.add(lesson)
            db.session.commit()
            print("[SEED] ✅ Database seeded successfully!")
    
    # ==================== Authentication Routes ====================
    
    @app.route('/register', methods=['GET', 'POST'])
    def register():
        """User registration"""
        if 'user_id' in session:
            return redirect(url_for('dashboard'))
        
        if request.method == 'POST':
            username = request.form.get('username')
            email = request.form.get('email')
            password = request.form.get('password')
            confirm_password = request.form.get('confirm_password')
            full_name = request.form.get('full_name')
            role = request.form.get('role', 'student')
            
            # Validation
            if not all([username, email, password, confirm_password, full_name]):
                flash('All fields are required', 'danger')
                return redirect(url_for('index'))
            
            if password != confirm_password:
                flash('Passwords do not match', 'danger')
                return redirect(url_for('index'))
            
            if len(password) < 6:
                flash('Password must be at least 6 characters', 'danger')
                return redirect(url_for('index'))
            
            if User.query.filter_by(username=username).first():
                flash('Username already exists', 'danger')
                return redirect(url_for('index'))
            
            if User.query.filter_by(email=email).first():
                flash('Email already registered', 'danger')
                return redirect(url_for('index'))
            
            # Create new user
            user = User(username=username, email=email, full_name=full_name, role=role)
            user.set_password(password)
            
            db.session.add(user)
            db.session.commit()
            
            flash(f'Account created successfully! Please login.', 'success')
            return redirect(url_for('login'))
        
        # Redirect to landing page with register modal (GET request)
        return redirect(url_for('index'))
    
    @app.route('/login', methods=['GET', 'POST'])
    def login():
        """User login"""
        print(f'[LOGIN ROUTE CALLED] Method: {request.method}, Session: {bool("user_id" in session)}')
        
        if 'user_id' in session:
            print(f'[LOGIN] User already in session, redirecting to dashboard')
            return redirect(url_for('dashboard'))
        
        if request.method == 'POST':
            try:
                username = request.form.get('username')
                password = request.form.get('password')
                print(f'[LOGIN] POST - Username: {username}, Password provided: {bool(password)}')
                print(f'[LOGIN] User-Agent: {request.headers.get("User-Agent")}')
                
                user = User.query.filter_by(username=username).first()
                print(f'[LOGIN] User query result: {user.username if user else "NOT FOUND"}')
                
                if user and user.check_password(password):
                    session.clear()
                    session.permanent = True
                    session['user_id'] = user.id
                    session['username'] = user.username
                    session['role'] = user.role
                    flash(f'Welcome back, {user.full_name}!', 'success')
                    print(f'[LOGIN] ✓ SUCCESS for {username} - Redirecting to dashboard')
                    return redirect(url_for('dashboard'))
                else:
                    flash('Invalid username or password', 'danger')
                    print(f'[LOGIN] ✗ FAILED for {username} - Redirecting to index with error')
            except Exception as e:
                print(f'[LOGIN] ERROR: {str(e)}')
                import traceback
                traceback.print_exc()
                flash('An error occurred during login. Please try again.', 'danger')
        
        print(f'[LOGIN] GET or failed POST - Redirecting to index')
        return redirect(url_for('index'))
    
    @app.route('/logout')
    def logout():
        """User logout"""
        session.clear()
        flash('You have been logged out', 'info')
        return redirect(url_for('index'))
    
    # ==================== Streak & Notification Helpers ====================
    
    def _compute_student_streak(user_id):
        """Return (current_streak, longest_streak, heatmap_days) for a student."""
        from sqlalchemy import text
        rows = db.session.execute(
            text("""
                SELECT DATE(completed_at) AS d, COUNT(*) AS cnt
                FROM student_lesson_completion
                WHERE student_id = :uid AND completed_at IS NOT NULL
                GROUP BY DATE(completed_at)
            """),
            {'uid': user_id}
        ).fetchall()
        
        counts = {}
        for row in rows:
            raw_d = row[0]
            if not raw_d:
                continue
            d_str = str(raw_d)[:10]
            counts[d_str] = int(row[1] or 0)
        
        today = datetime.utcnow().date()
        # Current streak: consecutive days ending today or yesterday
        current = 0
        cursor = today
        if cursor.isoformat() not in counts:
            cursor = today - timedelta(days=1)
        while cursor.isoformat() in counts:
            current += 1
            cursor = cursor - timedelta(days=1)
        
        # Longest streak across all recorded dates
        longest = 0
        if counts:
            sorted_dates = sorted(datetime.strptime(k, '%Y-%m-%d').date() for k in counts.keys())
            run = 1
            longest = 1
            for i in range(1, len(sorted_dates)):
                if (sorted_dates[i] - sorted_dates[i - 1]).days == 1:
                    run += 1
                    if run > longest:
                        longest = run
                else:
                    run = 1
        
        # 12-week (84-day) GitHub-style heatmap ending today
        start_day = today - timedelta(days=83)
        heatmap = []
        for i in range(84):
            day = start_day + timedelta(days=i)
            key = day.isoformat()
            cnt = counts.get(key, 0)
            if cnt == 0:
                level = 0
            elif cnt == 1:
                level = 1
            elif cnt == 2:
                level = 2
            elif cnt <= 4:
                level = 3
            else:
                level = 4
            heatmap.append({
                'date': key,
                'label': day.strftime('%b %d, %Y'),
                'count': cnt,
                'level': level,
            })
        
        return current, longest, heatmap
    
    def _compute_student_badges(user, current_streak=0, longest_streak=0):
        """Compute GitHub-style achievement badges for a student."""
        completed_lessons = user.completed_lessons or []
        lessons_done = len(completed_lessons)
        completed_courses = sum(
            1 for e in user.enrollments if e.is_completed or (e.progress or 0) >= 100
        )
        categories_done = {
            (l.course.category or 'General')
            for l in completed_lessons
            if l.course
        }
        bookmarks_count = CourseBookmark.query.filter_by(user_id=user.id).count()
        best_streak = max(current_streak, longest_streak)
        
        defs = [
            {
                'name': 'First Step',
                'desc': 'Complete your first lesson',
                'icon': 'bi-rocket-takeoff-fill',
                'color': '#1D4ED8',
                'bg': '#EFF6FF',
                'unlocked': lessons_done >= 1,
                'progress': f"{min(lessons_done, 1)}/1",
            },
            {
                'name': 'Course Finisher',
                'desc': 'Complete 100% of a course',
                'icon': 'bi-patch-check-fill',
                'color': '#0F766E',
                'bg': '#F0FDFA',
                'unlocked': completed_courses >= 1,
                'progress': f"{min(completed_courses, 1)}/1",
            },
            {
                'name': 'Fast Learner',
                'desc': 'Complete 5 lessons',
                'icon': 'bi-lightning-charge-fill',
                'color': '#D97706',
                'bg': '#FFFBEB',
                'unlocked': lessons_done >= 5,
                'progress': f"{min(lessons_done, 5)}/5",
            },
            {
                'name': 'Bookworm',
                'desc': 'Bookmark a course to save for later',
                'icon': 'bi-bookmark-star-fill',
                'color': '#6D28D9',
                'bg': '#F5F3FF',
                'unlocked': bookmarks_count >= 1,
                'progress': f"{min(bookmarks_count, 1)}/1",
            },
            {
                'name': 'Scholar',
                'desc': 'Complete 10 lessons',
                'icon': 'bi-mortarboard-fill',
                'color': '#0F172A',
                'bg': '#F1F5F9',
                'unlocked': lessons_done >= 10,
                'progress': f"{min(lessons_done, 10)}/10",
            },
            {
                'name': 'Hat Trick',
                'desc': 'Complete 3 courses',
                'icon': 'bi-trophy-fill',
                'color': '#B45309',
                'bg': '#FEF3C7',
                'unlocked': completed_courses >= 3,
                'progress': f"{min(completed_courses, 3)}/3",
            },
            {
                'name': 'Polyglot',
                'desc': 'Finish lessons across 3 categories',
                'icon': 'bi-compass-fill',
                'color': '#0284C7',
                'bg': '#E0F2FE',
                'unlocked': len(categories_done) >= 3,
                'progress': f"{min(len(categories_done), 3)}/3",
            },
            {
                'name': 'Streak Starter',
                'desc': 'Reach a 3-day study streak',
                'icon': 'bi-fire',
                'color': '#EA580C',
                'bg': '#FFF7ED',
                'unlocked': best_streak >= 3,
                'progress': f"{min(best_streak, 3)}/3",
            },
            {
                'name': 'Dedicated',
                'desc': 'Reach a 7-day study streak',
                'icon': 'bi-gem',
                'color': '#047857',
                'bg': '#ECFDF5',
                'unlocked': best_streak >= 7,
                'progress': f"{min(best_streak, 7)}/7",
            },
        ]
        unlocked_count = sum(1 for b in defs if b['unlocked'])
        return defs, unlocked_count
    
    def _notify_user(user_id, title, message, notif_type='info', link_url=None):
        """Create an in-app notification for a user."""
        notif = Notification(
            user_id=user_id,
            title=title[:160],
            message=message,
            notif_type=notif_type,
            link_url=link_url,
        )
        db.session.add(notif)
    
    def _ensure_inactivity_nudges(user_id):
        """Create gentle reminder notifications for incomplete courses idle 5+ days."""
        now = datetime.utcnow()
        cutoff = now - timedelta(days=5)
        enrollments = Enrollment.query.filter_by(student_id=user_id, is_completed=False).all()
        created = False
        for enr in enrollments:
            if (enr.progress or 0) >= 100:
                continue
            last_seen = enr.last_accessed_at or enr.enrolled_at
            if not last_seen or last_seen > cutoff:
                continue
            link = f"/course/{enr.course_id}"
            existing = Notification.query.filter_by(
                user_id=user_id,
                notif_type='nudge',
                link_url=link,
                is_read=False,
            ).first()
            if not existing:
                days_idle = max(5, (now - last_seen).days)
                _notify_user(
                    user_id,
                    "Pick up where you left off?",
                    f"{enr.course.title} — {int(enr.progress or 0)}% done, idle {days_idle}d. Resume now.",
                    notif_type='nudge',
                    link_url=link,
                )
                created = True
        if created:
            db.session.commit()
    
    @app.context_processor
    def inject_topbar_data():
        """Inject unread notifications, student study streak, and undo action into all templates."""
        uid = session.get('user_id')
        if not uid:
            return {'nav_notifications': [], 'nav_unread_count': 0, 'nav_streak': 0, 'pending_undo': None}
        try:
            if session.get('role') == 'student':
                _ensure_inactivity_nudges(uid)
            nav_notifs = (
                Notification.query
                .filter_by(user_id=uid)
                .order_by(Notification.created_at.desc())
                .limit(8)
                .all()
            )
            nav_unread = Notification.query.filter_by(user_id=uid, is_read=False).count()
            nav_streak = 0
            if session.get('role') == 'student':
                nav_streak, _, _ = _compute_student_streak(uid)
            pending_undo = None
            raw_undo = session.get('last_undo')
            if raw_undo and not raw_undo.get('shown'):
                pending_undo = dict(raw_undo)
                raw_undo['shown'] = True
                session['last_undo'] = raw_undo
                session.modified = True
            return {
                'nav_notifications': nav_notifs,
                'nav_unread_count': nav_unread,
                'nav_streak': nav_streak,
                'pending_undo': pending_undo,
            }
        except Exception:
            return {'nav_notifications': [], 'nav_unread_count': 0, 'nav_streak': 0, 'pending_undo': None}
    
    # ==================== Decorators ====================
    
    def login_required(f):
        """Decorator to check if user is logged in"""
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash('Please log in first', 'warning')
                return redirect(url_for('login'))
            return f(*args, **kwargs)
        return decorated_function
    
    def instructor_required(f):
        """Decorator to check if user is an instructor"""
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash('Please log in first', 'warning')
                return redirect(url_for('login'))
            user = User.query.get(session['user_id'])
            if user.role != 'instructor':
                flash('You do not have permission to access this page', 'danger')
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)
        return decorated_function
    
    # ==================== Dashboard Routes ====================
    
    @app.route('/')
    def index():
        """Landing page"""
        if 'user_id' in session:
            return redirect(url_for('dashboard'))
        return render_template('landing.html')
    
    @app.route('/dashboard')
    @login_required
    def dashboard():
        """Main dashboard"""
        try:
            print(f'[DASHBOARD] Starting dashboard route')
            user = User.query.get(session['user_id'])
            print(f'[DASHBOARD] User: {user.username}, Role: {user.role}')
            
            if user.role == 'student':
                print(f'[DASHBOARD] Loading student dashboard')
                # Display all courses and student's enrollments
                all_courses = Course.query.filter_by(is_active=True).all()
                print(f'[DASHBOARD] Found {len(all_courses)} active courses')
                
                enrolled_courses = db.session.query(Course).join(Enrollment).filter(
                    Enrollment.student_id == user.id
                ).all()
                print(f'[DASHBOARD] Student enrolled in {len(enrolled_courses)} courses')
                
                # Get list of course IDs student is already enrolled in
                enrolled_course_ids = [e.course_id for e in user.enrollments]
                
                # Calculate available courses (excluding enrolled ones)
                available_courses = [course for course in all_courses if course.id not in enrolled_course_ids]
                
                # Calculate in-progress enrollments
                in_progress_count = len([e for e in user.enrollments if not e.is_completed])
                
                # Calculate completed enrollments
                completed_count = len([e for e in user.enrollments if e.is_completed])
                
                print(f'[DASHBOARD] Available courses: {len(available_courses)}, In progress: {in_progress_count}, Completed: {completed_count}')
                print(f'[DASHBOARD] Rendering student_dashboard.html')
                return render_template('student_dashboard.html', 
                                     user=user, 
                                     enrolled_courses=enrolled_courses,
                                     available_courses=available_courses,
                                     enrolled_course_ids=enrolled_course_ids,
                                     in_progress_count=in_progress_count,
                                     completed_count=completed_count)
            else:  # instructor
                print(f'[DASHBOARD] Loading instructor dashboard')
                # Display instructor's courses
                courses = Course.query.filter_by(instructor_id=user.id).all()
                total_students = sum(len(c.enrollments) for c in courses)
                total_lessons = sum(len(c.lessons) for c in courses)
                completed_enrollments = sum(
                    1 for c in courses for e in c.enrollments if e.is_completed
                )
                print(f'[DASHBOARD] Found {len(courses)} courses for instructor')
                
                print(f'[DASHBOARD] Rendering instructor_dashboard.html')
                return render_template(
                    'instructor_dashboard.html',
                    user=user,
                    courses=courses,
                    total_students=total_students,
                    total_lessons=total_lessons,
                    completed_enrollments=completed_enrollments,
                )
        except Exception as e:
            print(f'[DASHBOARD] ERROR: {str(e)}')
            print(f'[DASHBOARD] Type: {type(e).__name__}')
            import traceback
            traceback.print_exc()
            return f'Error loading dashboard: {str(e)}', 500
    
    # ==================== Course Routes ====================
    
    @app.route('/courses')
    @login_required
    def view_courses():
        """View all available courses"""
        try:
            user = User.query.get(session['user_id'])
            print(f'[COURSES] User: {user.username}')
            
            if user.role == 'instructor':
                courses = Course.query.filter_by(is_active=True, instructor_id=user.id).all()
            else:
                courses = Course.query.filter_by(is_active=True).all()
            print(f'[COURSES] Found {len(courses)} active courses')
            
            # Get list of courses user is already enrolled in
            enrolled_course_ids = [e.course_id for e in user.enrollments]
            bookmarked_course_ids = [
                b.course_id for b in CourseBookmark.query.filter_by(user_id=user.id).all()
            ]
            print(f'[COURSES] User enrolled in {len(enrolled_course_ids)} courses')
            
            print(f'[COURSES] Rendering template...')
            return render_template(
                'courses.html',
                courses=courses,
                enrolled_course_ids=enrolled_course_ids,
                bookmarked_course_ids=bookmarked_course_ids,
            )
        except Exception as e:
            print(f'[COURSES] ERROR: {str(e)}')
            print(f'[COURSES] Type: {type(e).__name__}')
            import traceback
            traceback.print_exc()
            return f'Error loading courses: {str(e)}', 500
    
    @app.route('/course/<int:course_id>')
    @login_required
    def view_course(course_id):
        """View course details"""
        try:
            course = Course.query.get_or_404(course_id)
            user = User.query.get(session['user_id'])
            enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course_id).first()
            if enrollment and user.role == 'student':
                enrollment.last_accessed_at = datetime.utcnow()
                Notification.query.filter_by(
                    user_id=user.id,
                    notif_type='nudge',
                    link_url=f"/course/{course_id}",
                    is_read=False,
                ).update({'is_read': True})
                db.session.commit()
            lessons = Lesson.query.filter_by(course_id=course_id, is_active=True).order_by(Lesson.lesson_number).all()
            is_bookmarked = CourseBookmark.query.filter_by(user_id=user.id, course_id=course_id).first() is not None
            
            print(f'Course Detail Route - Course: {course.title}, Lessons: {len(lessons)}, User Agent: {request.headers.get("User-Agent")}')
            return render_template('course_detail.html', course=course, lessons=lessons, enrollment=enrollment, is_bookmarked=is_bookmarked)
        except Exception as e:
            print(f'Course Detail Route Error: {str(e)}')
            print(f'Course ID: {course_id}, User Agent: {request.headers.get("User-Agent")}')
            import traceback
            traceback.print_exc()
            raise
    
    @app.route('/course/create', methods=['GET', 'POST'])
    @instructor_required
    def create_course():
        """Create a new course (instructor only)"""
        if request.method == 'POST':
            title = request.form.get('title')
            description = request.form.get('description')
            category = request.form.get('category')
            
            if not all([title, description, category]):
                flash('All fields are required', 'danger')
                return redirect(url_for('dashboard'))
            
            course = Course(
                title=title,
                description=description,
                category=category,
                instructor_id=session['user_id']
            )
            
            db.session.add(course)
            db.session.commit()
            
            flash('Course created successfully!', 'success')
            return redirect(url_for('dashboard'))
        
        # For GET requests, redirect to dashboard where the modal is
        return redirect(url_for('dashboard'))
    
    # ==================== Enrollment Routes ====================
    
    @app.route('/enroll/<int:course_id>', methods=['POST'])
    @login_required
    def enroll(course_id):
        """Enroll student in a course"""
        course = Course.query.get_or_404(course_id)
        user = User.query.get(session['user_id'])
        
        if user.role != 'student':
            flash('Instructors cannot enroll in courses.', 'warning')
            return redirect(url_for('view_course', course_id=course_id))
        
        # Check if already enrolled
        existing_enrollment = Enrollment.query.filter_by(
            student_id=user.id, 
            course_id=course_id
        ).first()
        
        if existing_enrollment:
            flash('You are already enrolled in this course', 'info')
        else:
            enrollment = Enrollment(student_id=user.id, course_id=course_id)
            db.session.add(enrollment)
            db.session.commit()
            flash(f'Successfully enrolled in {course.title}!', 'success')
        
        return redirect(url_for('view_course', course_id=course_id))
    
    @app.route('/unenroll/<int:course_id>', methods=['POST'])
    @login_required
    def unenroll(course_id):
        """Unenroll student from a course"""
        user = User.query.get(session['user_id'])
        enrollment = Enrollment.query.filter_by(
            student_id=user.id, 
            course_id=course_id
        ).first_or_404()
        
        course = Course.query.get(course_id)
        session['last_undo'] = {
            'type': 'unenroll',
            'label': f"Unenrolled from {course.title if course else 'course'}.",
            'course_id': enrollment.course_id,
            'progress': float(enrollment.progress or 0.0),
            'is_completed': bool(enrollment.is_completed),
            'enrolled_at': enrollment.enrolled_at.isoformat() if enrollment.enrolled_at else None,
            'completed_at': enrollment.completed_at.isoformat() if enrollment.completed_at else None,
        }
        db.session.delete(enrollment)
        db.session.commit()
        
        return redirect(url_for('dashboard'))
    
    # ==================== Lesson Routes ====================
    
    @app.route('/lesson/add/<int:course_id>', methods=['GET', 'POST'])
    @instructor_required
    def add_lesson(course_id):
        """Add a new lesson to a course (instructor only)"""
        course = Course.query.get_or_404(course_id)
        
        # Verify instructor owns this course
        if course.instructor_id != session['user_id']:
            flash('You do not have permission to add lessons to this course', 'danger')
            return redirect(url_for('dashboard'))
        
        if request.method == 'POST':
            title = request.form.get('title')
            content = request.form.get('content')
            duration = request.form.get('duration_minutes', 0)
            
            if not all([title, content]):
                flash('Title and content are required', 'danger')
                return redirect(url_for('add_lesson', course_id=course_id))
            
            # Get the next lesson number
            last_lesson = Lesson.query.filter_by(course_id=course_id).order_by(Lesson.lesson_number.desc()).first()
            lesson_number = (last_lesson.lesson_number + 1) if last_lesson else 1
            
            lesson = Lesson(
                course_id=course_id,
                instructor_id=session['user_id'],
                title=title,
                content=content,
                lesson_number=lesson_number,
                duration_minutes=int(duration) if duration else 0
            )
            
            db.session.add(lesson)
            db.session.flush()
            
            # Notify enrolled students about the new lesson
            for enr in course.enrollments:
                _notify_user(
                    enr.student_id,
                    f"New lesson in {course.title}",
                    f"Lesson {lesson.lesson_number}: {lesson.title} is now available.",
                    notif_type='lesson',
                    link_url=f"/lesson/{lesson.id}",
                )
            
            db.session.commit()
            
            flash('Lesson added successfully!', 'success')
            return redirect(url_for('view_course', course_id=course_id))
        
        return render_template('add_lesson.html', course=course)
    
    @app.route('/lesson/<int:lesson_id>')
    @login_required
    def view_lesson(lesson_id):
        """View a lesson"""
        lesson = Lesson.query.get_or_404(lesson_id)
        course = lesson.course
        user = User.query.get(session['user_id'])
        
        # Check if user is enrolled or is the instructor
        enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course.id).first()
        is_instructor = user.id == course.instructor_id
        
        if not (enrollment or is_instructor):
            flash('You do not have permission to view this lesson', 'danger')
            return redirect(url_for('dashboard'))
        
        # Mark lesson as completed if user is a student (not instructor)
        if enrollment and not is_instructor:
            enrollment.last_accessed_at = datetime.utcnow()
            Notification.query.filter_by(
                user_id=user.id,
                notif_type='nudge',
                link_url=f"/course/{course.id}",
                is_read=False,
            ).update({'is_read': True})
            was_completed = bool(enrollment.is_completed or (enrollment.progress or 0) >= 100)
            # Check if lesson already completed by checking if it's in user's completed_lessons
            if lesson not in user.completed_lessons:
                # Add lesson to user's completed lessons
                user.completed_lessons.append(lesson)
                
                # Calculate and update enrollment progress
                enrollment.calculate_progress()
                
                # Notify student once when they hit 100% completion
                if not was_completed and (enrollment.is_completed or (enrollment.progress or 0) >= 100):
                    _notify_user(
                        user.id,
                        f"Certificate unlocked!",
                        f"You completed 100% of {course.title}. View and download your certificate.",
                        notif_type='certificate',
                        link_url=f"/course/{course.id}/certificate",
                    )
                
                # Commit changes
                db.session.commit()
        
        return render_template('lesson_detail.html', lesson=lesson, course=course)
    
    @app.route('/course/<int:course_id>/certificate')
    @login_required
    def course_certificate(course_id):
        """Render printable certificate of completion for a finished course"""
        course = Course.query.get_or_404(course_id)
        user = User.query.get_or_404(session['user_id'])
        enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course.id).first()
        
        if not enrollment or not (enrollment.is_completed or (enrollment.progress or 0) >= 100):
            flash('Complete 100% of this course to unlock your certificate.', 'warning')
            return redirect(url_for('view_course', course_id=course_id))
        
        completed_date = enrollment.completed_at or datetime.utcnow()
        certificate_id = f"LH-{completed_date.strftime('%Y')}-C{course.id:03d}-U{user.id:03d}"
        total_lessons = len(course.lessons)
        total_minutes = sum((l.duration_minutes or 0) for l in course.lessons)
        
        return render_template(
            'certificate.html',
            user=user,
            course=course,
            enrollment=enrollment,
            completed_date=completed_date,
            certificate_id=certificate_id,
            total_lessons=total_lessons,
            total_minutes=total_minutes,
        )
    
    @app.route('/course/<int:course_id>/certificate/download')
    @login_required
    def download_certificate(course_id):
        """Generate and download a landscape A4 PDF certificate for a completed course"""
        from io import BytesIO
        from flask import send_file
        from reportlab.lib.pagesizes import landscape, A4
        from reportlab.lib import colors
        from reportlab.pdfgen import canvas
        
        course = Course.query.get_or_404(course_id)
        user = User.query.get_or_404(session['user_id'])
        enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course.id).first()
        
        if not enrollment or not (enrollment.is_completed or (enrollment.progress or 0) >= 100):
            flash('Complete 100% of this course to download your certificate.', 'warning')
            return redirect(url_for('view_course', course_id=course_id))
        
        completed_date = enrollment.completed_at or datetime.utcnow()
        certificate_id = f"LH-{completed_date.strftime('%Y')}-C{course.id:03d}-U{user.id:03d}"
        total_lessons = len(course.lessons)
        total_minutes = sum((l.duration_minutes or 0) for l in course.lessons)
        
        buf = BytesIO()
        w, h = landscape(A4)
        pdf = canvas.Canvas(buf, pagesize=(w, h))
        pdf.setTitle(f"Certificate - {course.title}")
        
        navy = colors.HexColor('#0F172A')
        cobalt = colors.HexColor('#1D4ED8')
        teal = colors.HexColor('#0F766E')
        slate = colors.HexColor('#64748B')
        border_light = colors.HexColor('#CBD5E1')
        muted = colors.HexColor('#94A3B8')
        
        # White background
        pdf.setFillColor(colors.white)
        pdf.rect(0, 0, w, h, stroke=0, fill=1)
        
        # Outer & inner frames
        m_out = 28
        m_in = 36
        pdf.setStrokeColor(navy)
        pdf.setLineWidth(2)
        pdf.rect(m_out, m_out, w - 2 * m_out, h - 2 * m_out, stroke=1, fill=0)
        
        pdf.setStrokeColor(border_light)
        pdf.setLineWidth(1)
        pdf.rect(m_in, m_in, w - 2 * m_in, h - 2 * m_in, stroke=1, fill=0)
        
        # Cobalt corner accents
        c_off = 44
        c_len = 22
        pdf.setStrokeColor(cobalt)
        pdf.setLineWidth(2.5)
        for (x, y, dx, dy) in [
            (c_off, h - c_off, c_len, -c_len),
            (w - c_off, h - c_off, -c_len, -c_len),
            (c_off, c_off, c_len, c_len),
            (w - c_off, c_off, -c_len, c_len),
        ]:
            pdf.line(x, y, x + dx, y)
            pdf.line(x, y, x, y + dy)
        
        cx = w / 2.0
        
        # Brand header
        pdf.setFillColor(cobalt)
        pdf.roundRect(cx - 58, h - 98, 22, 22, 5, stroke=0, fill=1)
        pdf.setFillColor(colors.white)
        pdf.setFont('Helvetica-Bold', 11)
        pdf.drawCentredString(cx - 47, h - 91, 'L')
        pdf.setFillColor(navy)
        pdf.setFont('Helvetica-Bold', 16)
        pdf.drawString(cx - 30, h - 92, 'LearnHub')
        
        pdf.setFillColor(cobalt)
        pdf.setFont('Helvetica-Bold', 9)
        pdf.drawCentredString(cx, h - 122, 'E-LEARNING PLATFORM')
        
        # Heading
        pdf.setFillColor(navy)
        pdf.setFont('Times-Bold', 38)
        pdf.drawCentredString(cx, h - 166, 'Certificate of Completion')
        
        pdf.setFillColor(slate)
        pdf.setFont('Helvetica', 12)
        pdf.drawCentredString(cx, h - 196, 'This certifies that')
        
        # Recipient name
        pdf.setFillColor(navy)
        pdf.setFont('Times-BoldItalic', 40)
        pdf.drawCentredString(cx, h - 252, user.full_name)
        pdf.setStrokeColor(border_light)
        pdf.setLineWidth(1.2)
        pdf.line(cx - 210, h - 264, cx + 210, h - 264)
        
        # Statement & course title
        pdf.setFillColor(colors.HexColor('#475569'))
        pdf.setFont('Helvetica', 12)
        pdf.drawCentredString(cx, h - 296, 'has successfully completed 100% of the coursework and requirements for')
        
        pdf.setFillColor(cobalt)
        pdf.setFont('Helvetica-Bold', 24)
        pdf.drawCentredString(cx, h - 332, course.title)
        
        dur_str = f"{total_minutes // 60}h {total_minutes % 60}m" if total_minutes >= 60 else (f"{total_minutes} min" if total_minutes > 0 else "")
        meta_parts = [course.category or 'General', f"{total_lessons} lesson{'s' if total_lessons != 1 else ''}"]
        if dur_str:
            meta_parts.append(dur_str)
        pdf.setFillColor(slate)
        pdf.setFont('Helvetica', 10.5)
        pdf.drawCentredString(cx, h - 358, '  •  '.join(meta_parts))
        
        # Verified seal (center)
        seal_y = 122
        pdf.setFillColor(teal)
        pdf.circle(cx, seal_y, 34, stroke=0, fill=1)
        pdf.setStrokeColor(colors.white)
        pdf.setLineWidth(1.5)
        pdf.circle(cx, seal_y, 29, stroke=1, fill=0)
        pdf.setFillColor(colors.white)
        pdf.setFont('Helvetica-Bold', 14)
        pdf.drawCentredString(cx, seal_y + 3, '✓')
        pdf.setFont('Helvetica-Bold', 7)
        pdf.drawCentredString(cx, seal_y - 12, 'VERIFIED')
        
        # Signatures left & right
        sig_y = 112
        left_x = cx - 220
        right_x = cx + 220
        
        pdf.setFillColor(navy)
        pdf.setFont('Helvetica-Bold', 13)
        pdf.drawCentredString(left_x, sig_y + 8, course.instructor.full_name)
        pdf.setStrokeColor(muted)
        pdf.setLineWidth(0.9)
        pdf.line(left_x - 105, sig_y, left_x + 105, sig_y)
        pdf.setFillColor(slate)
        pdf.setFont('Helvetica-Bold', 8)
        pdf.drawCentredString(left_x, sig_y - 14, 'COURSE INSTRUCTOR')
        
        pdf.setFillColor(navy)
        pdf.setFont('Helvetica-Bold', 13)
        pdf.drawCentredString(right_x, sig_y + 8, completed_date.strftime('%B %d, %Y'))
        pdf.setStrokeColor(muted)
        pdf.setLineWidth(0.9)
        pdf.line(right_x - 105, sig_y, right_x + 105, sig_y)
        pdf.setFillColor(slate)
        pdf.setFont('Helvetica-Bold', 8)
        pdf.drawCentredString(right_x, sig_y - 14, 'DATE COMPLETED')
        
        # Certificate ID
        pdf.setFillColor(muted)
        pdf.setFont('Courier', 8.5)
        pdf.drawCentredString(cx, 56, f"CERTIFICATE ID: {certificate_id}")
        
        # Vector QR code (bottom-right inside inner frame) pointing to /verify/<certificate_id>
        try:
            from reportlab.graphics.barcode import qr
            from reportlab.graphics.shapes import Drawing
            from reportlab.graphics import renderPDF
            verify_url = f"{request.url_root.rstrip('/')}/verify/{certificate_id}"
            qr_widget = qr.QrCodeWidget(verify_url)
            bounds = qr_widget.getBounds()
            qr_w = bounds[2] - bounds[0]
            qr_h = bounds[3] - bounds[1]
            size = 56.0
            d = Drawing(size, size, transform=[size / qr_w, 0, 0, size / qr_h, 0, 0])
            d.add(qr_widget)
            renderPDF.draw(d, pdf, w - 108, 48)
            pdf.setFillColor(slate)
            pdf.setFont('Helvetica', 6.5)
            pdf.drawCentredString(w - 80, 41, 'SCAN TO VERIFY')
        except Exception as e:
            print(f"[CERT QR] Could not render QR in PDF: {e}")
        
        pdf.showPage()
        pdf.save()
        buf.seek(0)
        
        safe_title = re.sub(r'[^A-Za-z0-9]+', '_', course.title).strip('_') or 'Course'
        filename = f"LearnHub_Certificate_{safe_title}.pdf"
        return send_file(buf, mimetype='application/pdf', as_attachment=True, download_name=filename)
    
    # ==================== Public Certificate Verification ====================
    
    _CERT_ID_RE = re.compile(r'^LH-(\d{4})-C(\d+)-U(\d+)$', re.IGNORECASE)
    
    def _resolve_certificate(cert_id):
        """Parse and validate a certificate ID like LH-2026-C001-U003."""
        match = _CERT_ID_RE.match((cert_id or '').strip())
        if not match:
            return None
        year_str, course_id_str, user_id_str = match.groups()
        course_id = int(course_id_str)
        user_id = int(user_id_str)
        enrollment = Enrollment.query.filter_by(student_id=user_id, course_id=course_id).first()
        if not enrollment or not (enrollment.is_completed or (enrollment.progress or 0) >= 100):
            return None
        completed_date = enrollment.completed_at or enrollment.enrolled_at or datetime.utcnow()
        if completed_date.strftime('%Y') != year_str:
            return None
        user = User.query.get(user_id)
        course = Course.query.get(course_id)
        if not user or not course:
            return None
        canonical_id = f"LH-{completed_date.strftime('%Y')}-C{course.id:03d}-U{user.id:03d}"
        return {
            'certificate_id': canonical_id,
            'user': user,
            'course': course,
            'enrollment': enrollment,
            'completed_date': completed_date,
            'total_lessons': len(course.lessons),
            'total_minutes': sum((l.duration_minutes or 0) for l in course.lessons),
        }
    
    @app.route('/verify')
    def verify_lookup():
        """Public certificate verification lookup page."""
        q = (request.args.get('id') or '').strip().upper()
        if q:
            return redirect(url_for('verify_certificate', cert_id=q))
        return render_template('verify_certificate.html', query='', cert=None, searched=False)
    
    @app.route('/verify/<cert_id>')
    def verify_certificate(cert_id):
        """Public certificate verification result page."""
        clean_id = (cert_id or '').strip().upper()
        cert = _resolve_certificate(clean_id)
        return render_template('verify_certificate.html', query=clean_id, cert=cert, searched=True)
    
    @app.route('/verify/<cert_id>/qr')
    def certificate_qr(cert_id):
        """Serve a crisp vector SVG QR code pointing to /verify/<cert_id>."""
        from flask import Response
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderSVG
        
        clean_id = (cert_id or '').strip().upper()
        verify_url = f"{request.url_root.rstrip('/')}/verify/{clean_id}"
        qr_widget = qr.QrCodeWidget(verify_url)
        bounds = qr_widget.getBounds()
        qr_w = bounds[2] - bounds[0]
        qr_h = bounds[3] - bounds[1]
        size = 120.0
        d = Drawing(size, size, transform=[size / qr_w, 0, 0, size / qr_h, 0, 0])
        d.add(qr_widget)
        svg_bytes = renderSVG.drawToString(d)
        return Response(svg_bytes, mimetype='image/svg+xml', headers={'Cache-Control': 'public, max-age=3600'})
    
    # ==================== Notification & Announcement Routes ====================
    
    @app.route('/notifications/mark-read', methods=['POST'])
    @login_required
    def mark_notifications_read():
        """Mark all of the current user's notifications as read."""
        Notification.query.filter_by(user_id=session['user_id'], is_read=False).update({'is_read': True})
        db.session.commit()
        return redirect(request.referrer or url_for('dashboard'))
    
    @app.route('/notifications/<int:notif_id>/open')
    @login_required
    def open_notification(notif_id):
        """Mark a notification as read and redirect to its target link."""
        notif = Notification.query.filter_by(id=notif_id, user_id=session['user_id']).first_or_404()
        if not notif.is_read:
            notif.is_read = True
            db.session.commit()
        target = notif.link_url or url_for('dashboard')
        if g.tab_id and '_tab=' not in target and target.startswith('/'):
            sep = '&' if '?' in target else '?'
            target = f"{target}{sep}_tab={g.tab_id}"
        return redirect(target)
    
    @app.route('/course/<int:course_id>/announce', methods=['POST'])
    @instructor_required
    def post_announcement(course_id):
        """Broadcast an announcement to all students enrolled in a course."""
        course = Course.query.get_or_404(course_id)
        if course.instructor_id != session['user_id']:
            flash('You can only post announcements to courses you teach.', 'danger')
            return redirect(url_for('view_course', course_id=course_id))
        
        title = (request.form.get('title') or '').strip()
        message = (request.form.get('message') or '').strip()
        if not title or not message:
            flash('Announcement title and message are required.', 'danger')
            return redirect(url_for('view_course', course_id=course_id))
        
        ann = Announcement(
            course_id=course.id,
            instructor_id=session['user_id'],
            title=title[:160],
            message=message,
        )
        db.session.add(ann)
        
        # Notify all enrolled students
        for enrollment in course.enrollments:
            _notify_user(
                enrollment.student_id,
                f"Announcement: {title}",
                f"{course.title} — {message[:120]}",
                notif_type='announcement',
                link_url=f"/course/{course.id}",
            )
        
        db.session.commit()
        flash(f'Announcement sent to {len(course.enrollments)} enrolled student(s).', 'success')
        return redirect(request.referrer or url_for('view_course', course_id=course_id))
    
    @app.route('/announcements/<int:ann_id>/edit', methods=['POST'])
    @instructor_required
    def edit_announcement(ann_id):
        """Edit an announcement authored by the logged-in instructor."""
        ann = Announcement.query.get_or_404(ann_id)
        if ann.instructor_id != session['user_id']:
            flash('You can only edit your own announcements.', 'danger')
            return redirect(url_for('announcements_page'))
        
        title = (request.form.get('title') or '').strip()
        message = (request.form.get('message') or '').strip()
        if not title or not message:
            flash('Announcement title and message are required.', 'danger')
            return redirect(request.referrer or url_for('announcements_page'))
        
        old_title = f"Announcement: {ann.title}"
        ann.title = title[:160]
        ann.message = message
        Notification.query.filter_by(
            notif_type='announcement',
            title=old_title,
            link_url=f"/course/{ann.course_id}",
        ).update({
            'title': f"Announcement: {ann.title}"[:160],
            'message': f"{ann.course.title} — {ann.message[:120]}",
        })
        db.session.commit()
        flash('Announcement updated.', 'success')
        return redirect(request.referrer or url_for('announcements_page'))
    
    @app.route('/announcements/<int:ann_id>/delete', methods=['POST'])
    @instructor_required
    def delete_announcement(ann_id):
        """Delete an announcement authored by the logged-in instructor."""
        ann = Announcement.query.get_or_404(ann_id)
        if ann.instructor_id != session['user_id']:
            flash('You can only delete your own announcements.', 'danger')
            return redirect(url_for('announcements_page'))
        
        session['last_undo'] = {
            'type': 'delete_announcement',
            'label': f"Deleted announcement \"{ann.title}\".",
            'course_id': ann.course_id,
            'title': ann.title,
            'message': ann.message,
        }
        Notification.query.filter_by(
            notif_type='announcement',
            title=f"Announcement: {ann.title}"[:160],
            link_url=f"/course/{ann.course_id}",
        ).delete()
        db.session.delete(ann)
        db.session.commit()
        return redirect(request.referrer or url_for('announcements_page'))
    
    # ==================== Sidebar Feature Routes ====================
    
    @app.route('/certificates')
    @login_required
    def my_certificates():
        """Gallery of all earned certificates for the logged-in user."""
        user = User.query.get_or_404(session['user_id'])
        enrollments = (
            Enrollment.query
            .filter_by(student_id=user.id)
            .order_by(Enrollment.completed_at.desc(), Enrollment.enrolled_at.desc())
            .all()
        )
        certs = []
        for e in enrollments:
            if e.is_completed or (e.progress or 0) >= 100:
                completed_date = e.completed_at or e.enrolled_at or datetime.utcnow()
                cert_id = f"LH-{completed_date.strftime('%Y')}-C{e.course.id:03d}-U{user.id:03d}"
                total_mins = sum((l.duration_minutes or 0) for l in e.course.lessons)
                certs.append({
                    'course': e.course,
                    'enrollment': e,
                    'completed_date': completed_date,
                    'certificate_id': cert_id,
                    'total_lessons': len(e.course.lessons),
                    'total_minutes': total_mins,
                })
        return render_template('certificates.html', user=user, certificates=certs)
    
    @app.route('/activity')
    @login_required
    def learning_activity():
        """Expanded study streak calendar and completed lessons timeline."""
        from sqlalchemy import text
        user = User.query.get_or_404(session['user_id'])
        current_streak, longest_streak, heatmap_days = _compute_student_streak(user.id)
        active_days = sum(1 for d in heatmap_days if d['count'] > 0)
        badges, badges_unlocked = _compute_student_badges(user, current_streak, longest_streak)
        
        rows = db.session.execute(
            text("""
                SELECT l.id, l.title, l.lesson_number, l.duration_minutes,
                       c.id AS course_id, c.title AS course_title, c.category,
                       slc.completed_at
                FROM student_lesson_completion slc
                INNER JOIN lessons l ON slc.lesson_id = l.id
                INNER JOIN courses c ON l.course_id = c.id
                WHERE slc.student_id = :uid
                ORDER BY slc.completed_at DESC
                LIMIT 40
            """),
            {'uid': user.id}
        ).fetchall()
        
        timeline = []
        for r in rows:
            raw_ts = r[7]
            ts_str = ''
            if raw_ts:
                try:
                    dt = raw_ts if hasattr(raw_ts, 'strftime') else datetime.fromisoformat(str(raw_ts).replace('Z', ''))
                    ts_str = dt.strftime('%b %d, %Y · %H:%M')
                except Exception:
                    ts_str = str(raw_ts)[:16]
            timeline.append({
                'lesson_id': r[0],
                'lesson_title': r[1],
                'lesson_number': r[2],
                'duration_minutes': r[3] or 0,
                'course_id': r[4],
                'course_title': r[5],
                'category': r[6] or 'General',
                'completed_label': ts_str,
            })
        
        return render_template(
            'activity.html',
            user=user,
            current_streak=current_streak,
            longest_streak=longest_streak,
            active_days=active_days,
            total_completed=len(user.completed_lessons),
            heatmap_days=heatmap_days,
            timeline=timeline,
            badges=badges,
            badges_unlocked=badges_unlocked,
        )
    
    @app.route('/saved')
    @login_required
    def saved_courses():
        """List all saved/bookmarked courses for the logged-in user."""
        user = User.query.get_or_404(session['user_id'])
        bookmarks = (
            CourseBookmark.query
            .filter_by(user_id=user.id)
            .order_by(CourseBookmark.created_at.desc())
            .all()
        )
        enrolled_course_ids = [e.course_id for e in user.enrollments]
        return render_template(
            'saved.html',
            user=user,
            bookmarks=bookmarks,
            enrolled_course_ids=enrolled_course_ids,
        )
    
    @app.route('/course/<int:course_id>/bookmark', methods=['POST'])
    @login_required
    def toggle_bookmark(course_id):
        """Toggle bookmark/save status for a course."""
        course = Course.query.get_or_404(course_id)
        existing = CourseBookmark.query.filter_by(user_id=session['user_id'], course_id=course.id).first()
        if existing:
            session['last_undo'] = {
                'type': 'unbookmark',
                'label': f"Removed {course.title} from Saved.",
                'course_id': course.id,
            }
            db.session.delete(existing)
            db.session.commit()
        else:
            db.session.add(CourseBookmark(user_id=session['user_id'], course_id=course.id))
            db.session.commit()
            flash(f'Saved {course.title} to your bookmarks.', 'success')
        return redirect(request.referrer or url_for('view_course', course_id=course_id))
    
    @app.route('/announcements')
    @login_required
    def announcements_page():
        """Full announcements inbox for students and broadcast hub for instructors."""
        user = User.query.get_or_404(session['user_id'])
        if user.role == 'instructor':
            my_courses = Course.query.filter_by(instructor_id=user.id).order_by(Course.title.asc()).all()
            course_ids = [c.id for c in my_courses]
            anns = (
                Announcement.query
                .filter(Announcement.course_id.in_(course_ids))
                .order_by(Announcement.created_at.desc())
                .all()
            ) if course_ids else []
            return render_template('announcements.html', user=user, announcements=anns, my_courses=my_courses)
        else:
            enrolled_ids = [e.course_id for e in user.enrollments]
            anns = (
                Announcement.query
                .filter(Announcement.course_id.in_(enrolled_ids))
                .order_by(Announcement.created_at.desc())
                .all()
            ) if enrolled_ids else []
            return render_template('announcements.html', user=user, announcements=anns, my_courses=[])
    
    @app.route('/students')
    @instructor_required
    def instructor_students():
        """Cross-course directory of students enrolled in the instructor's courses."""
        user = User.query.get_or_404(session['user_id'])
        my_courses = Course.query.filter_by(instructor_id=user.id).order_by(Course.title.asc()).all()
        course_ids = [c.id for c in my_courses]
        
        enrollments = (
            Enrollment.query
            .filter(Enrollment.course_id.in_(course_ids))
            .order_by(Enrollment.enrolled_at.desc())
            .all()
        ) if course_ids else []
        
        unique_students = len({e.student_id for e in enrollments})
        completed_count = sum(1 for e in enrollments if e.is_completed or (e.progress or 0) >= 100)
        avg_progress = round(sum((e.progress or 0) for e in enrollments) / len(enrollments), 1) if enrollments else 0
        
        return render_template(
            'students.html',
            user=user,
            enrollments=enrollments,
            my_courses=my_courses,
            unique_students=unique_students,
            total_enrollments=len(enrollments),
            completed_count=completed_count,
            avg_progress=avg_progress,
        )
    
    @app.route('/analytics')
    @instructor_required
    def course_analytics():
        """Visual analytics for enrollments, categories, and completion rates."""
        user = User.query.get_or_404(session['user_id'])
        my_courses = Course.query.filter_by(instructor_id=user.id).order_by(Course.title.asc()).all()
        course_ids = [c.id for c in my_courses]
        
        enrollments = (
            Enrollment.query
            .filter(Enrollment.course_id.in_(course_ids))
            .all()
        ) if course_ids else []
        
        total_enrollments = len(enrollments)
        total_lessons = sum(len(c.lessons) for c in my_courses)
        completed_enrollments = sum(1 for e in enrollments if e.is_completed or (e.progress or 0) >= 100)
        avg_completion = round((completed_enrollments / total_enrollments) * 100) if total_enrollments else 0
        
        # Enrollments over the last 6 months
        today = datetime.utcnow().date()
        month_buckets = []
        month_counts = {}
        cur_y, cur_m = today.year, today.month
        for offset in range(5, -1, -1):
            m = cur_m - offset
            y = cur_y
            while m <= 0:
                m += 12
                y -= 1
            key = f"{y:04d}-{m:02d}"
            label = datetime(y, m, 1).strftime('%b %y')
            month_buckets.append({'key': key, 'label': label})
            month_counts[key] = 0
        
        for e in enrollments:
            if e.enrolled_at:
                k = e.enrolled_at.strftime('%Y-%m')
                if k in month_counts:
                    month_counts[k] += 1
        
        max_month = max(month_counts.values()) if month_counts else 0
        monthly_trend = []
        for b in month_buckets:
            cnt = month_counts[b['key']]
            pct = round((cnt / max_month) * 100) if max_month > 0 else 0
            monthly_trend.append({'label': b['label'], 'count': cnt, 'pct': pct})
        
        # Category breakdown (by enrollment count, fallback to course count)
        cat_map = {}
        for c in my_courses:
            cat = c.category or 'General'
            if cat not in cat_map:
                cat_map[cat] = {'category': cat, 'courses': 0, 'enrollments': 0}
            cat_map[cat]['courses'] += 1
            cat_map[cat]['enrollments'] += len(c.enrollments)
        
        categories = sorted(cat_map.values(), key=lambda x: (x['enrollments'], x['courses']), reverse=True)
        max_cat_val = max((x['enrollments'] for x in categories), default=0)
        for x in categories:
            if max_cat_val > 0:
                x['pct'] = round((x['enrollments'] / max_cat_val) * 100)
            else:
                x['pct'] = round((x['courses'] / max(c['courses'] for c in categories)) * 100) if categories else 0
        
        # Per-course performance breakdown
        course_stats = []
        for c in my_courses:
            enr_n = len(c.enrollments)
            comp_n = sum(1 for e in c.enrollments if e.is_completed or (e.progress or 0) >= 100)
            rate = round((comp_n / enr_n) * 100) if enr_n else 0
            course_stats.append({
                'course': c,
                'enrollments': enr_n,
                'completed': comp_n,
                'rate': rate,
                'lessons': len(c.lessons),
            })
        course_stats.sort(key=lambda x: (x['enrollments'], x['rate']), reverse=True)
        
        return render_template(
            'analytics.html',
            user=user,
            total_enrollments=total_enrollments,
            total_lessons=total_lessons,
            completed_enrollments=completed_enrollments,
            avg_completion=avg_completion,
            monthly_trend=monthly_trend,
            categories=categories,
        )
    
    @app.route('/completion-rates')
    @instructor_required
    def completion_rates():
        """Dedicated page showing completion rates across each course taught by the instructor."""
        user = User.query.get_or_404(session['user_id'])
        my_courses = Course.query.filter_by(instructor_id=user.id).order_by(Course.title.asc()).all()
        
        course_stats = []
        total_enrollments = 0
        total_completed = 0
        for c in my_courses:
            enr_n = len(c.enrollments)
            comp_n = sum(1 for e in c.enrollments if e.is_completed or (e.progress or 0) >= 100)
            rate = round((comp_n / enr_n) * 100) if enr_n else 0
            total_enrollments += enr_n
            total_completed += comp_n
            course_stats.append({
                'course': c,
                'enrollments': enr_n,
                'completed': comp_n,
                'rate': rate,
                'lessons': len(c.lessons),
            })
        course_stats.sort(key=lambda x: (x['enrollments'], x['rate']), reverse=True)
        overall_rate = round((total_completed / total_enrollments) * 100) if total_enrollments else 0
        
        return render_template(
            'completion_rates.html',
            user=user,
            course_stats=course_stats,
            total_courses=len(my_courses),
            total_enrollments=total_enrollments,
            total_completed=total_completed,
            overall_rate=overall_rate,
        )
    
    @app.route('/whats-new')
    @login_required
    def whats_new():
        """Shared live changelog feed of recent courses, lessons, and announcements."""
        user = User.query.get_or_404(session['user_id'])
        events = []
        
        recent_courses = Course.query.filter_by(is_active=True).order_by(Course.created_at.desc()).limit(8).all()
        for c in recent_courses:
            events.append({
                'kind': 'course',
                'title': f"New course: {c.title}",
                'detail': f"{c.category or 'General'} · by {c.instructor.full_name}",
                'timestamp': c.created_at,
                'url': url_for('view_course', course_id=c.id),
            })
        
        recent_lessons = Lesson.query.filter_by(is_active=True).order_by(Lesson.created_at.desc()).limit(10).all()
        for l in recent_lessons:
            events.append({
                'kind': 'lesson',
                'title': f"Lesson {l.lesson_number}: {l.title}",
                'detail': f"Added to {l.course.title}",
                'timestamp': l.created_at,
                'url': url_for('view_course', course_id=l.course_id),
            })
        
        if user.role == 'instructor':
            my_cids = [c.id for c in Course.query.filter_by(instructor_id=user.id).all()]
            anns = Announcement.query.filter(Announcement.course_id.in_(my_cids)).order_by(Announcement.created_at.desc()).limit(8).all() if my_cids else []
        else:
            enr_cids = [e.course_id for e in user.enrollments]
            anns = Announcement.query.filter(Announcement.course_id.in_(enr_cids)).order_by(Announcement.created_at.desc()).limit(8).all() if enr_cids else []
        
        for a in anns:
            events.append({
                'kind': 'announcement',
                'title': a.title,
                'detail': f"{a.course.title} · {a.message[:110]}",
                'timestamp': a.created_at,
                'url': url_for('announcements_page'),
            })
        
        events.sort(key=lambda x: x['timestamp'] or datetime.min, reverse=True)
        return render_template('whats_new.html', user=user, events=events[:24])
    
    @app.route('/undo', methods=['POST'])
    @login_required
    def undo_last_action():
        """Reverse the user's most recent reversible action (unbookmark, unenroll, delete announcement)."""
        payload = session.pop('last_undo', None)
        if not payload:
            flash('Nothing to undo.', 'info')
            return redirect(request.referrer or url_for('dashboard'))
        
        kind = payload.get('type')
        uid = session['user_id']
        
        if kind == 'unbookmark':
            cid = payload.get('course_id')
            if cid and not CourseBookmark.query.filter_by(user_id=uid, course_id=cid).first():
                db.session.add(CourseBookmark(user_id=uid, course_id=cid))
                db.session.commit()
                flash('Bookmark restored.', 'success')
        elif kind == 'unenroll':
            cid = payload.get('course_id')
            if cid and not Enrollment.query.filter_by(student_id=uid, course_id=cid).first():
                enr = Enrollment(
                    student_id=uid,
                    course_id=cid,
                    progress=payload.get('progress', 0.0),
                    is_completed=payload.get('is_completed', False),
                )
                if payload.get('enrolled_at'):
                    enr.enrolled_at = datetime.fromisoformat(payload['enrolled_at'])
                if payload.get('completed_at'):
                    enr.completed_at = datetime.fromisoformat(payload['completed_at'])
                db.session.add(enr)
                db.session.commit()
                flash('Enrollment restored.', 'success')
        elif kind == 'delete_announcement':
            cid = payload.get('course_id')
            course = Course.query.get(cid)
            if course and course.instructor_id == uid:
                db.session.add(Announcement(
                    course_id=cid,
                    instructor_id=uid,
                    title=payload.get('title', 'Announcement')[:160],
                    message=payload.get('message', ''),
                ))
                db.session.commit()
                flash('Announcement restored.', 'success')
        
        return redirect(request.referrer or url_for('dashboard'))
    
    @app.route('/board')
    @login_required
    def study_board():
        """Drag-and-drop personal Kanban board for enrolled and saved courses."""
        user = User.query.get_or_404(session['user_id'])
        enrollments = {e.course_id: e for e in user.enrollments}
        bookmarks = {b.course_id: b for b in CourseBookmark.query.filter_by(user_id=user.id).all()}
        saved_cols = {k.course_id: k.column_name for k in KanbanItem.query.filter_by(user_id=user.id).all()}
        
        course_ids = list(dict.fromkeys(list(enrollments.keys()) + list(bookmarks.keys())))
        courses = Course.query.filter(Course.id.in_(course_ids)).all() if course_ids else []
        
        columns = {'to_learn': [], 'studying': [], 'completed': []}
        for c in courses:
            enr = enrollments.get(c.id)
            if c.id in saved_cols and saved_cols[c.id] in columns:
                col = saved_cols[c.id]
            elif enr and (enr.is_completed or (enr.progress or 0) >= 100):
                col = 'completed'
            elif enr and (enr.progress or 0) > 0:
                col = 'studying'
            else:
                col = 'to_learn'
            columns[col].append({
                'course': c,
                'enrollment': enr,
                'progress': int(enr.progress or 0) if enr else 0,
                'is_enrolled': enr is not None,
                'is_bookmarked': c.id in bookmarks,
            })
        
        return render_template('board.html', user=user, columns=columns)
    
    @app.route('/board/move', methods=['POST'])
    @login_required
    def move_board_card():
        """Persist a Kanban card drag-and-drop column change."""
        from flask import jsonify
        data = request.get_json(silent=True) or {}
        course_id = data.get('course_id')
        column_name = data.get('column')
        if not course_id or column_name not in ('to_learn', 'studying', 'completed'):
            return jsonify({'ok': False, 'error': 'Invalid payload'}), 400
        
        item = KanbanItem.query.filter_by(user_id=session['user_id'], course_id=int(course_id)).first()
        if item:
            item.column_name = column_name
        else:
            item = KanbanItem(user_id=session['user_id'], course_id=int(course_id), column_name=column_name)
            db.session.add(item)
        db.session.commit()
        return jsonify({'ok': True, 'course_id': int(course_id), 'column': column_name})
    
    # ==================== Profile Routes ====================
    
    @app.route('/profile')
    @login_required
    def profile():
        """User profile page for both students and instructors"""
        user = User.query.get_or_404(session['user_id'])
        
        if user.role == 'instructor':
            created_courses = Course.query.filter_by(instructor_id=user.id).order_by(Course.created_at.desc()).all()
            total_students = sum(len(c.enrollments) for c in created_courses)
            total_lessons = sum(len(c.lessons) for c in created_courses)
            stats = {
                'courses_count': len(created_courses),
                'total_students': total_students,
                'total_lessons': total_lessons,
            }
            return render_template(
                'profile.html',
                user=user,
                stats=stats,
                created_courses=created_courses,
                enrollments=[],
            )
        else:
            enrollments = (
                Enrollment.query
                .filter_by(student_id=user.id)
                .order_by(Enrollment.enrolled_at.desc())
                .all()
            )
            in_progress_count = sum(1 for e in enrollments if 0 < (e.progress or 0) < 100)
            completed_count = sum(1 for e in enrollments if e.is_completed or (e.progress or 0) >= 100)
            completed_lessons_count = len(user.completed_lessons)
            current_streak, longest_streak, heatmap_days = _compute_student_streak(user.id)
            badges, badges_unlocked = _compute_student_badges(user, current_streak, longest_streak)
            stats = {
                'enrolled_count': len(enrollments),
                'in_progress_count': in_progress_count,
                'completed_count': completed_count,
                'completed_lessons_count': completed_lessons_count,
                'current_streak': current_streak,
                'longest_streak': longest_streak,
            }
            return render_template(
                'profile.html',
                user=user,
                stats=stats,
                enrollments=enrollments,
                created_courses=[],
                heatmap_days=heatmap_days,
                badges=badges,
                badges_unlocked=badges_unlocked,
            )
    
    @app.route('/profile/edit', methods=['POST'])
    @login_required
    def edit_profile():
        """Update user profile information"""
        user = User.query.get_or_404(session['user_id'])
        full_name = (request.form.get('full_name') or '').strip()
        username = (request.form.get('username') or '').strip()
        email = (request.form.get('email') or '').strip()
        bio = (request.form.get('bio') or '').strip()
        
        if not full_name or not username or not email:
            flash('Full name, username, and email are required.', 'danger')
            return redirect(url_for('profile'))
        
        existing_username = User.query.filter(User.username == username, User.id != user.id).first()
        if existing_username:
            flash('That username is already taken by another account.', 'danger')
            return redirect(url_for('profile'))
        
        existing_email = User.query.filter(User.email == email, User.id != user.id).first()
        if existing_email:
            flash('That email address is already registered to another account.', 'danger')
            return redirect(url_for('profile'))
        
        user.full_name = full_name
        user.username = username
        user.email = email
        user.bio = bio[:500]
        db.session.commit()
        
        # Keep sidebar session username in sync
        session['username'] = user.username
        
        flash('Profile updated.', 'success')
        return redirect(url_for('profile'))
    
    @app.route('/profile/password', methods=['POST'])
    @login_required
    def change_password():
        """Change logged-in user's password"""
        user = User.query.get_or_404(session['user_id'])
        current_password = request.form.get('current_password') or ''
        new_password = request.form.get('new_password') or ''
        confirm_password = request.form.get('confirm_password') or ''
        
        if not user.check_password(current_password):
            flash('Current password is incorrect.', 'danger')
            return redirect(url_for('profile'))
        
        if len(new_password) < 6:
            flash('New password must be at least 6 characters.', 'danger')
            return redirect(url_for('profile'))
        
        if new_password != confirm_password:
            flash('New passwords do not match.', 'danger')
            return redirect(url_for('profile'))
        
        user.set_password(new_password)
        db.session.commit()
        
        flash('Password updated.', 'success')
        return redirect(url_for('profile'))
    
    # ==================== Static Assets ====================
    
    @app.route('/favicon.ico')
    def favicon():
        """Return empty favicon to suppress 404 errors"""
        from flask import send_file
        from io import BytesIO
        # Return a 1x1 transparent PNG favicon
        favicon_data = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
        return send_file(BytesIO(favicon_data), mimetype='image/x-icon')
    
    @app.route('/seed-database')
    def seed_database():
        """Seed database with courses and lessons - visit this URL once on deployment"""
        try:
            # Seed instructors
            instructors = [
                {'username': 'dr_smith', 'email': 'smith@university.edu', 'full_name': 'Dr. John Smith', 'role': 'instructor'},
                {'username': 'prof_johnson', 'email': 'johnson@university.edu', 'full_name': 'Prof. Sarah Johnson', 'role': 'instructor'},
            ]
            
            for instr_data in instructors:
                existing = User.query.filter_by(username=instr_data['username']).first()
                if not existing:
                    instr = User(
                        username=instr_data['username'],
                        email=instr_data['email'],
                        full_name=instr_data['full_name'],
                        role=instr_data['role']
                    )
                    instr.set_password('password123')
                    db.session.add(instr)
            
            db.session.commit()
            
            # Retrieve instructor IDs after commit
            instructor_ids = [u.id for u in User.query.filter_by(role='instructor').all()]
            
            # Seed courses
            courses_data = [
                {'title': 'Python for Beginners', 'description': 'Learn Python from scratch', 'category': 'Programming'},
                {'title': 'Web Development with Django', 'description': 'Build web apps with Django framework', 'category': 'Programming'},
                {'title': 'JavaScript Essentials', 'description': 'Master JavaScript fundamentals', 'category': 'Programming'},
                {'title': 'React.js Advanced', 'description': 'Advanced React patterns and hooks', 'category': 'Frontend'},
                {'title': 'Data Science with Pandas', 'description': 'Data analysis and manipulation', 'category': 'Data Science'},
                {'title': 'Machine Learning Basics', 'description': 'Introduction to ML algorithms', 'category': 'Data Science'},
                {'title': 'Database Design & SQL', 'description': 'Master relational databases', 'category': 'Database'},
                {'title': 'Cloud Computing with AWS', 'description': 'Deploy apps on AWS', 'category': 'Cloud'},
                {'title': 'Docker & Kubernetes', 'description': 'Containerization and orchestration', 'category': 'DevOps'},
                {'title': 'Git & Version Control', 'description': 'Master Git workflows', 'category': 'Tools'},
                {'title': 'API Development REST', 'description': 'Build scalable REST APIs', 'category': 'Backend'},
                {'title': 'Mobile App Development', 'description': 'React Native mobile apps', 'category': 'Mobile'},
            ]
            
            for i, course_data in enumerate(courses_data):
                existing = Course.query.filter_by(title=course_data['title']).first()
                if not existing:
                    instructor_id = instructor_ids[i % len(instructor_ids)]
                    course = Course(
                        title=course_data['title'],
                        description=course_data['description'],
                        category=course_data['category'],
                        instructor_id=instructor_id,
                        is_active=True
                    )
                    db.session.add(course)
            
            db.session.commit()
            
            # Seed lessons
            courses = Course.query.filter_by(is_active=True).all()
            lesson_templates = [
                {'title': 'Introduction & Setup', 'duration': 15},
                {'title': 'Core Concepts & Fundamentals', 'duration': 45},
                {'title': 'Practical Examples & Exercises', 'duration': 60},
                {'title': 'Advanced Techniques', 'duration': 50},
                {'title': 'Best Practices & Optimization', 'duration': 40},
                {'title': 'Project & Real-world Application', 'duration': 90},
            ]
            
            for course in courses:
                if Lesson.query.filter_by(course_id=course.id).count() == 0:
                    for i, lesson_template in enumerate(lesson_templates, 1):
                        lesson = Lesson(
                            course_id=course.id,
                            instructor_id=course.instructor_id,
                            title=f"{lesson_template['title']}",
                            content=f"<h3>{lesson_template['title']}</h3><p>Lesson {i} of {course.title}</p>",
                            lesson_number=i,
                            duration_minutes=lesson_template['duration'],
                            is_active=True
                        )
                        db.session.add(lesson)
            
            db.session.commit()
            return '<h1>✅ Database seeded successfully!</h1><p><a href="/"><button>Go Home</button></a></p>', 200
        except Exception as e:
            return f'<h1>❌ Error: {str(e)}</h1>', 500
    
    # ==================== Error Handlers ====================
    
    @app.errorhandler(404)
    def not_found(e):
        return render_template('404.html'), 404
    
    @app.errorhandler(500)
    def server_error(e):
        return render_template('500.html'), 500
    
    return app


if __name__ == '__main__':
    app = create_app('development')
    app.run(debug=True, host='0.0.0.0', port=5000)
