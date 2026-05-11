"""
Smart Tree Management System — app.py
University Major Project

KEY FIX: QR codes now encode the FULL network-accessible URL using
request.host_url so scanning from a phone on the same network works correctly.
"""

from flask import (Flask, render_template, request, redirect, url_for,
                   flash, session, jsonify, send_file)
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from functools import wraps
from datetime import datetime
import qrcode
import os
import io
import json
import socket
import shutil
import sqlite3
import time
from datetime import timezone
from sqlalchemy.exc import DatabaseError
import tempfile

# ──────────────────────────────────────────────────────────────
# Flask App Config
# ──────────────────────────────────────────────────────────────
def default_sqlite_uri():
    """
    Use a local temp directory by default because some synced/network drives
    can cause SQLite disk I/O errors.
    """
    data_dir = os.path.join(tempfile.gettempdir(), 'stms')
    os.makedirs(data_dir, exist_ok=True)
    db_path = os.path.join(data_dir, 'smart_tree.db').replace('\\', '/')
    return f"sqlite:///{db_path}"


app = Flask(__name__)
app.config['SECRET_KEY']                  = os.getenv('SECRET_KEY', 'stms-secret-2024')
app.config['SQLALCHEMY_DATABASE_URI']     = os.getenv('DATABASE_URL', default_sqlite_uri())
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER']              = os.path.join('static', 'uploads')
app.config['MAX_CONTENT_LENGTH']         = 16 * 1024 * 1024   # 16 MB

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

db = SQLAlchemy(app)


# ──────────────────────────────────────────────────────────────
# Models
# ──────────────────────────────────────────────────────────────
class User(db.Model):
    __tablename__ = 'users'
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80),  unique=True, nullable=False)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role          = db.Column(db.String(20),  nullable=False, default='officer')
    full_name     = db.Column(db.String(150))
    is_active     = db.Column(db.Boolean, default=True)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, pw):  self.password_hash = generate_password_hash(pw)
    def check_password(self, pw): return check_password_hash(self.password_hash, pw)

    def to_dict(self):
        return dict(id=self.id, username=self.username, email=self.email,
                    role=self.role, full_name=self.full_name,
                    is_active=self.is_active,
                    created_at=self.created_at.strftime('%Y-%m-%d'))


class Tree(db.Model):
    __tablename__ = 'trees'
    id              = db.Column(db.Integer, primary_key=True)
    tree_code       = db.Column(db.String(20),  unique=True, nullable=False)
    common_name     = db.Column(db.String(150), nullable=False)
    scientific_name = db.Column(db.String(200))
    species         = db.Column(db.String(150))
    location        = db.Column(db.String(300), nullable=False)
    latitude        = db.Column(db.Float)
    longitude       = db.Column(db.Float)
    age_years       = db.Column(db.Integer)
    height_m        = db.Column(db.Float)
    diameter_cm     = db.Column(db.Float)
    health_status   = db.Column(db.String(30), default='Healthy')
    condition_notes = db.Column(db.Text)
    planted_date    = db.Column(db.Date)
    image_path      = db.Column(db.String(300))
    qr_code_path    = db.Column(db.String(300))
    is_active       = db.Column(db.Boolean, default=True)
    created_by      = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at      = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    maintenance_records = db.relationship('MaintenanceRecord', backref='tree',
                                          lazy=True, cascade='all, delete-orphan')
    creator = db.relationship('User', backref='trees_created')

    def to_dict(self):
        return dict(id=self.id, tree_code=self.tree_code,
                    common_name=self.common_name, scientific_name=self.scientific_name,
                    species=self.species, location=self.location,
                    age_years=self.age_years, height_m=self.height_m,
                    diameter_cm=self.diameter_cm, health_status=self.health_status,
                    condition_notes=self.condition_notes, image_path=self.image_path,
                    created_at=self.created_at.strftime('%Y-%m-%d'))


class MaintenanceRecord(db.Model):
    __tablename__ = 'maintenance_records'
    id                    = db.Column(db.Integer, primary_key=True)
    tree_id               = db.Column(db.Integer, db.ForeignKey('trees.id'), nullable=False)
    maintenance_type      = db.Column(db.String(100), nullable=False)
    description           = db.Column(db.Text)
    health_before         = db.Column(db.String(30))
    health_after          = db.Column(db.String(30))
    performed_by          = db.Column(db.Integer, db.ForeignKey('users.id'))
    performed_date        = db.Column(db.Date, default=datetime.utcnow)
    next_maintenance_date = db.Column(db.Date)
    image_path            = db.Column(db.String(300))
    created_at            = db.Column(db.DateTime, default=datetime.utcnow)

    officer = db.relationship('User', backref='maintenance_done')

    def to_dict(self):
        return dict(id=self.id, tree_id=self.tree_id,
                    maintenance_type=self.maintenance_type,
                    description=self.description,
                    health_before=self.health_before, health_after=self.health_after,
                    performed_date=self.performed_date.strftime('%Y-%m-%d') if self.performed_date else None,
                    officer_name=self.officer.full_name if self.officer else 'N/A')


# ──────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_local_ip():
    """Return the machine's LAN IP so QR codes work on phones."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return '127.0.0.1'


def generate_tree_code():
    last = Tree.query.order_by(Tree.id.desc()).first()
    return f"TRE-{(last.id + 1 if last else 1):04d}"


def get_db_file_path():
    """Resolve SQLite database file path for local backup/recovery actions."""
    uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
    prefix = 'sqlite:///'
    if not uri.startswith(prefix):
        return None
    db_path = uri[len(prefix):]
    if os.path.isabs(db_path):
        return db_path
    return os.path.join(app.instance_path, db_path)


def recover_corrupted_sqlite():
    """
    Backup a corrupted SQLite database and remove the broken file so it can
    be recreated cleanly.
    """
    db_path = get_db_file_path()
    if not db_path or not os.path.exists(db_path):
        return False

    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    backup_path = f"{db_path}.corrupt_{timestamp}.bak"
    shutil.copy2(db_path, backup_path)

    # Retry a few times in case the previous DB attempt has not released
    # file handles immediately on Windows.
    removed = False
    for _ in range(5):
        try:
            os.remove(db_path)
            removed = True
            break
        except PermissionError:
            time.sleep(0.2)

    if not removed:
        print("Could not remove corrupted DB file (still locked).")
        return False

    # Clean up sidecar journal files that may keep stale state.
    for suffix in ('-wal', '-shm'):
        sidecar = f"{db_path}{suffix}"
        if os.path.exists(sidecar):
            os.remove(sidecar)

    print(f"Recovered corrupted DB. Backup saved at: {backup_path}")
    return True


def is_sqlite_healthy():
    """Quick integrity check to prevent startup crashes on corrupted SQLite files."""
    db_path = get_db_file_path()
    if not db_path or not os.path.exists(db_path):
        return True
    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute('PRAGMA integrity_check;').fetchone()
        return bool(row and row[0] == 'ok')
    except sqlite3.DatabaseError:
        return False


def generate_qr_code(tree_id, tree_code, base_url=None):
    """
    Generate a QR PNG that encodes the PUBLIC tree-detail URL.

    base_url — pass request.host_url from inside a request context
               so the QR points to the machine's real network address,
               not hard-coded localhost.  Falls back to LAN IP detection.
    """
    qr_dir = os.path.join(app.config['UPLOAD_FOLDER'], 'qr')
    os.makedirs(qr_dir, exist_ok=True)

    # ── Build the URL that will be scanned ──────────────────
    if base_url:
        # Strip trailing slash, then append the public route
        root = base_url.rstrip('/')
    else:
        ip = get_local_ip()
        root = f"http://{ip}:5000"

    public_url = f"{root}/tree/public/{tree_id}"
    # ────────────────────────────────────────────────────────

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,   # High error correction
        box_size=10,
        border=4,
    )
    qr.add_data(public_url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#1a1a2e", back_color="white")
    filename = f"qr_{tree_code}.png"
    filepath = os.path.join(qr_dir, filename)
    img.save(filepath)

    return f"uploads/qr/{filename}", public_url   # also return the URL for display


def save_upload(file, subfolder):
    """Save an uploaded file and return its static-relative path."""
    folder = os.path.join(app.config['UPLOAD_FOLDER'], subfolder)
    os.makedirs(folder, exist_ok=True)
    filename = secure_filename(f"{int(datetime.utcnow().timestamp())}_{file.filename}")
    file.save(os.path.join(folder, filename))
    return f"uploads/{subfolder}/{filename}"


def login_required(f):
    @wraps(f)
    def dec(*a, **kw):
        if 'user_id' not in session:
            flash('Please log in first.', 'warning')
            return redirect(url_for('login'))
        return f(*a, **kw)
    return dec


def admin_required(f):
    @wraps(f)
    def dec(*a, **kw):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        if session.get('role') != 'admin':
            flash('Admin access required.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*a, **kw)
    return dec


def current_user():
    return User.query.get(session['user_id']) if 'user_id' in session else None


# ──────────────────────────────────────────────────────────────
# Auth
# ──────────────────────────────────────────────────────────────
@app.route('/')
def index():
    return redirect(url_for('dashboard') if 'user_id' in session else url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        u = User.query.filter_by(username=request.form.get('username','').strip(),
                                  is_active=True).first()
        if u and u.check_password(request.form.get('password','')):
            session.update(user_id=u.id, username=u.username,
                           role=u.role, full_name=u.full_name)
            flash(f'Welcome back, {u.full_name}!', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('login'))


# ──────────────────────────────────────────────────────────────
# Dashboard
# ──────────────────────────────────────────────────────────────
@app.route('/dashboard')
@login_required
def dashboard():
    from sqlalchemy import func
    total   = Tree.query.filter_by(is_active=True).count()
    healthy = Tree.query.filter_by(health_status='Healthy',  is_active=True).count()
    moderate= Tree.query.filter_by(health_status='Moderate', is_active=True).count()
    critical= Tree.query.filter_by(health_status='Critical', is_active=True).count()
    maint_total = MaintenanceRecord.query.count()
    officers    = User.query.filter_by(role='officer', is_active=True).count()

    recent_trees = Tree.query.filter_by(is_active=True).order_by(Tree.created_at.desc()).limit(5).all()
    recent_maint = MaintenanceRecord.query.order_by(MaintenanceRecord.created_at.desc()).limit(5).all()

    health_data = {
        'labels': ['Healthy','Moderate','Critical','Dead'],
        'values': [healthy, moderate, critical,
                   Tree.query.filter_by(health_status='Dead', is_active=True).count()]
    }
    monthly = db.session.query(
        func.strftime('%Y-%m', Tree.created_at), func.count(Tree.id)
    ).filter_by(is_active=True).group_by(func.strftime('%Y-%m', Tree.created_at)).limit(6).all()

    return render_template('dashboard.html',
        total=total, healthy=healthy, moderate=moderate, critical=critical,
        maint_total=maint_total, officers=officers,
        recent_trees=recent_trees, recent_maint=recent_maint,
        health_data=json.dumps(health_data),
        monthly_data=json.dumps({'labels':[m[0] for m in monthly],
                                 'values':[m[1] for m in monthly]}),
        cu=current_user())


# ──────────────────────────────────────────────────────────────
# Tree CRUD
# ──────────────────────────────────────────────────────────────
@app.route('/trees')
@login_required
def tree_list():
    page   = request.args.get('page', 1, type=int)
    search = request.args.get('search', '')
    health = request.args.get('health', '')
    q = Tree.query.filter_by(is_active=True)
    if search:
        q = q.filter(Tree.common_name.ilike(f'%{search}%') |
                     Tree.tree_code.ilike(f'%{search}%') |
                     Tree.location.ilike(f'%{search}%'))
    if health:
        q = q.filter_by(health_status=health)
    trees = q.order_by(Tree.created_at.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template('tree_list.html', trees=trees,
                           search=search, health_filter=health, cu=current_user())


@app.route('/trees/add', methods=['GET','POST'])
@admin_required
def add_tree():
    if request.method == 'POST':
        cn  = request.form.get('common_name','').strip()
        loc = request.form.get('location','').strip()
        if not cn or not loc:
            flash('Common name and location are required.', 'danger')
            return render_template('add_tree.html', cu=current_user())

        t = Tree(
            tree_code       = generate_tree_code(),
            common_name     = cn,
            scientific_name = request.form.get('scientific_name',''),
            species         = request.form.get('species',''),
            location        = loc,
            latitude        = request.form.get('latitude', type=float),
            longitude       = request.form.get('longitude', type=float),
            age_years       = request.form.get('age_years', type=int),
            height_m        = request.form.get('height_m', type=float),
            diameter_cm     = request.form.get('diameter_cm', type=float),
            health_status   = request.form.get('health_status','Healthy'),
            condition_notes = request.form.get('condition_notes',''),
            created_by      = session['user_id'],
        )
        pd = request.form.get('planted_date','')
        if pd:
            t.planted_date = datetime.strptime(pd, '%Y-%m-%d').date()

        f = request.files.get('image')
        if f and allowed_file(f.filename):
            t.image_path = save_upload(f, 'trees')

        db.session.add(t)
        db.session.flush()   # need t.id before generating QR

        # ── Generate QR with the real host URL ──────────────
        qr_path, qr_url = generate_qr_code(t.id, t.tree_code,
                                            base_url=request.host_url)
        t.qr_code_path = qr_path
        db.session.commit()

        flash(f'Tree "{cn}" ({t.tree_code}) added & QR generated!', 'success')
        return redirect(url_for('tree_detail', tree_id=t.id))

    return render_template('add_tree.html', cu=current_user())


@app.route('/trees/edit/<int:tree_id>', methods=['GET','POST'])
@admin_required
def edit_tree(tree_id):
    t = Tree.query.get_or_404(tree_id)
    if request.method == 'POST':
        t.common_name     = request.form.get('common_name', t.common_name).strip()
        t.scientific_name = request.form.get('scientific_name','')
        t.species         = request.form.get('species','')
        t.location        = request.form.get('location', t.location).strip()
        t.latitude        = request.form.get('latitude', type=float)
        t.longitude       = request.form.get('longitude', type=float)
        t.age_years       = request.form.get('age_years', type=int)
        t.height_m        = request.form.get('height_m', type=float)
        t.diameter_cm     = request.form.get('diameter_cm', type=float)
        t.health_status   = request.form.get('health_status','Healthy')
        t.condition_notes = request.form.get('condition_notes','')
        t.updated_at      = datetime.utcnow()

        pd = request.form.get('planted_date','')
        if pd:
            t.planted_date = datetime.strptime(pd, '%Y-%m-%d').date()

        f = request.files.get('image')
        if f and allowed_file(f.filename):
            t.image_path = save_upload(f, 'trees')

        # Regenerate QR with updated host URL
        qr_path, _ = generate_qr_code(t.id, t.tree_code, base_url=request.host_url)
        t.qr_code_path = qr_path

        db.session.commit()
        flash(f'Tree "{t.common_name}" updated!', 'success')
        return redirect(url_for('tree_detail', tree_id=t.id))

    return render_template('edit_tree.html', tree=t, cu=current_user())


@app.route('/trees/delete/<int:tree_id>', methods=['POST'])
@admin_required
def delete_tree(tree_id):
    t = Tree.query.get_or_404(tree_id)
    t.is_active = False
    db.session.commit()
    return jsonify(success=True, message=f'Tree {t.tree_code} deleted.')


@app.route('/trees/<int:tree_id>')
@login_required
def tree_detail(tree_id):
    t = Tree.query.get_or_404(tree_id)
    maint = MaintenanceRecord.query.filter_by(tree_id=tree_id)\
                .order_by(MaintenanceRecord.performed_date.desc()).all()
    # Build the QR URL for display in the detail page
    qr_url = f"{request.host_url.rstrip('/')}/tree/public/{tree_id}"
    return render_template('tree_detail.html', tree=t, maintenance=maint,
                           qr_url=qr_url, cu=current_user())


# ──────────────────────────────────────────────────────────────
# PUBLIC TREE PAGE  ← This is what the QR code links to
# ──────────────────────────────────────────────────────────────
@app.route('/tree/public/<int:tree_id>')
def tree_public(tree_id):
    """
    No login required — this page is opened when someone scans the QR code.
    It shows all the essential tree information in a mobile-friendly layout.
    """
    t = Tree.query.get_or_404(tree_id)
    maint = MaintenanceRecord.query.filter_by(tree_id=tree_id)\
                .order_by(MaintenanceRecord.performed_date.desc()).limit(5).all()
    return render_template('tree_public.html', tree=t, maintenance=maint)


@app.route('/trees/<int:tree_id>/regenerate-qr', methods=['POST'])
@admin_required
def regenerate_qr(tree_id):
    """Admin can regenerate QR with correct current host."""
    t = Tree.query.get_or_404(tree_id)
    qr_path, qr_url = generate_qr_code(t.id, t.tree_code, base_url=request.host_url)
    t.qr_code_path = qr_path
    db.session.commit()
    return jsonify(success=True, qr_path=qr_path, qr_url=qr_url,
                   message='QR regenerated with current server address.')


@app.route('/trees/<int:tree_id>/qr')
@login_required
def download_qr(tree_id):
    t = Tree.query.get_or_404(tree_id)
    if not t.qr_code_path:
        qr_path, _ = generate_qr_code(t.id, t.tree_code, base_url=request.host_url)
        t.qr_code_path = qr_path
        db.session.commit()
    filepath = os.path.join('static', t.qr_code_path)
    return send_file(filepath, as_attachment=True,
                     download_name=f"QR_{t.tree_code}.png")


# ──────────────────────────────────────────────────────────────
# Maintenance
# ──────────────────────────────────────────────────────────────
@app.route('/maintenance')
@login_required
def maintenance_list():
    page    = request.args.get('page', 1, type=int)
    records = MaintenanceRecord.query.order_by(
                MaintenanceRecord.created_at.desc()).paginate(page=page, per_page=10)
    trees   = Tree.query.filter_by(is_active=True).all()
    return render_template('maintenance.html', records=records, trees=trees, cu=current_user())


@app.route('/maintenance/add', methods=['POST'])
@login_required
def add_maintenance():
    tid = request.form.get('tree_id', type=int)
    t   = Tree.query.get_or_404(tid)
    r   = MaintenanceRecord(
        tree_id          = tid,
        maintenance_type = request.form.get('maintenance_type',''),
        description      = request.form.get('description',''),
        health_before    = t.health_status,
        health_after     = request.form.get('health_after', t.health_status),
        performed_by     = session['user_id'],
    )
    pd = request.form.get('performed_date','')
    if pd: r.performed_date = datetime.strptime(pd, '%Y-%m-%d').date()
    nd = request.form.get('next_maintenance_date','')
    if nd: r.next_maintenance_date = datetime.strptime(nd, '%Y-%m-%d').date()

    f = request.files.get('maintenance_image')
    if f and allowed_file(f.filename):
        r.image_path = save_upload(f, 'maintenance')

    t.health_status = r.health_after
    t.updated_at    = datetime.utcnow()
    db.session.add(r)
    db.session.commit()
    flash('Maintenance record added!', 'success')
    return redirect(request.referrer or url_for('maintenance_list'))


@app.route('/maintenance/delete/<int:rid>', methods=['POST'])
@admin_required
def delete_maintenance(rid):
    r = MaintenanceRecord.query.get_or_404(rid)
    db.session.delete(r)
    db.session.commit()
    return jsonify(success=True)


# ──────────────────────────────────────────────────────────────
# Reports
# ──────────────────────────────────────────────────────────────
@app.route('/reports')
@login_required
def reports():
    from sqlalchemy import func
    health   = db.session.query(Tree.health_status, func.count(Tree.id))\
                   .filter_by(is_active=True).group_by(Tree.health_status).all()
    species  = db.session.query(Tree.species, func.count(Tree.id))\
                   .filter(Tree.is_active==True, Tree.species!='').group_by(Tree.species).limit(8).all()
    m_types  = db.session.query(MaintenanceRecord.maintenance_type, func.count(MaintenanceRecord.id))\
                   .group_by(MaintenanceRecord.maintenance_type).all()
    monthly  = db.session.query(func.strftime('%Y-%m', Tree.created_at), func.count(Tree.id))\
                   .filter_by(is_active=True).group_by(func.strftime('%Y-%m', Tree.created_at)).all()

    chart_data = {
        'health':   {'labels':[h[0] for h in health],   'values':[h[1] for h in health]},
        'species':  {'labels':[s[0] or 'Unknown' for s in species], 'values':[s[1] for s in species]},
        'maintenance':{'labels':[m[0] for m in m_types],'values':[m[1] for m in m_types]},
        'monthly':  {'labels':[m[0] for m in monthly],  'values':[m[1] for m in monthly]},
    }
    return render_template('reports.html',
        chart_data=json.dumps(chart_data),
        total_trees=Tree.query.filter_by(is_active=True).count(),
        total_maintenance=MaintenanceRecord.query.count(),
        cu=current_user())


# ──────────────────────────────────────────────────────────────
# Users
# ──────────────────────────────────────────────────────────────
@app.route('/users')
@admin_required
def user_list():
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template('user_list.html', users=users, cu=current_user())


@app.route('/users/add', methods=['POST'])
@admin_required
def add_user():
    un = request.form.get('username','').strip()
    em = request.form.get('email','').strip()
    if User.query.filter_by(username=un).first():
        return jsonify(success=False, message='Username already exists.')
    if User.query.filter_by(email=em).first():
        return jsonify(success=False, message='Email already exists.')
    u = User(username=un, email=em, role=request.form.get('role','officer'),
             full_name=request.form.get('full_name','').strip())
    u.set_password(request.form.get('password',''))
    db.session.add(u); db.session.commit()
    return jsonify(success=True, message=f'User {u.full_name} created!')


@app.route('/users/toggle/<int:uid>', methods=['POST'])
@admin_required
def toggle_user(uid):
    u = User.query.get_or_404(uid)
    if u.id == session['user_id']:
        return jsonify(success=False, message="Can't deactivate yourself.")
    u.is_active = not u.is_active; db.session.commit()
    return jsonify(success=True, is_active=u.is_active,
                   message=f"User {'activated' if u.is_active else 'deactivated'}.")


@app.route('/users/delete/<int:uid>', methods=['POST'])
@admin_required
def delete_user(uid):
    u = User.query.get_or_404(uid)
    if u.id == session['user_id']:
        return jsonify(success=False, message="Can't delete yourself.")
    db.session.delete(u); db.session.commit()
    return jsonify(success=True, message='User deleted.')


# ──────────────────────────────────────────────────────────────
# JSON API
# ──────────────────────────────────────────────────────────────
@app.route('/api/trees')
@login_required
def api_trees():
    return jsonify([t.to_dict() for t in Tree.query.filter_by(is_active=True).all()])


@app.route('/api/stats')
@login_required
def api_stats():
    return jsonify(
        total=Tree.query.filter_by(is_active=True).count(),
        healthy=Tree.query.filter_by(health_status='Healthy', is_active=True).count(),
        moderate=Tree.query.filter_by(health_status='Moderate', is_active=True).count(),
        critical=Tree.query.filter_by(health_status='Critical', is_active=True).count(),
        maintenance=MaintenanceRecord.query.count()
    )


# ──────────────────────────────────────────────────────────────
# DB Init + Seed
# ──────────────────────────────────────────────────────────────
def init_db():
    with app.app_context():
        if not is_sqlite_healthy() and not recover_corrupted_sqlite():
            raise RuntimeError('SQLite database is corrupted and could not be recovered.')

        try:
            db.create_all()
        except DatabaseError as err:
            if 'malformed' not in str(err).lower():
                raise
            db.session.remove()
            db.engine.dispose(close=True)
            if not recover_corrupted_sqlite():
                raise
            db.create_all()

        if not User.query.filter_by(username='admin').first():
            a = User(username='admin', email='admin@stms.edu',
                     role='admin', full_name='System Administrator')
            a.set_password('admin123')
            db.session.add(a)

        if not User.query.filter_by(username='officer1').first():
            o = User(username='officer1', email='officer1@stms.edu',
                     role='officer', full_name='Ahmad Farouk')
            o.set_password('officer123')
            db.session.add(o)

        db.session.commit()

        if Tree.query.count() == 0:
            admin = User.query.filter_by(username='admin').first()
            ip    = get_local_ip()
            samples = [
                ('Rain Tree',             'Samanea saman',          'Leguminosae', 'Main Entrance, Block A',        'Healthy',  45, 18.5, 120.0),
                ('Flame of the Forest',   'Delonix regia',          'Fabaceae',    'Library Garden',                'Healthy',  30, 12.0,  80.0),
                ('Angsana',               'Pterocarpus indicus',    'Fabaceae',    'Student Plaza',                 'Moderate', 25, 10.0,  65.0),
                ('Tembusu',               'Cyrtophyllum fragrans',  'Loganiaceae', 'Science Block Courtyard',       'Healthy',  60, 22.0, 150.0),
                ('Sea Apple',             'Syzygium grande',        'Myrtaceae',   'Sports Complex Path',           'Critical', 15,  8.0,  40.0),
                ('Yellow Flame',          'Peltophorum pterocarpum','Fabaceae',    'Administration Block',          'Healthy',  35, 14.0,  95.0),
                ('Rubber Tree',           'Hevea brasiliensis',     'Euphorbiaceae','Research Garden',              'Moderate', 20,  9.5,  55.0),
                ('Mango',                 'Mangifera indica',       'Anacardiaceae','Cafeteria Area',               'Healthy',  12,  6.0,  35.0),
            ]
            for i, (cn,sn,sp,loc,hs,age,ht,dia) in enumerate(samples, 1):
                t = Tree(tree_code=f"TRE-{i:04d}", common_name=cn,
                         scientific_name=sn, species=sp, location=loc,
                         health_status=hs, age_years=age, height_m=ht,
                         diameter_cm=dia, created_by=admin.id)
                db.session.add(t)
                db.session.flush()
                # Seed QR uses LAN IP directly
                base = f"http://{ip}:5000"
                qr_path, _ = generate_qr_code(t.id, t.tree_code, base_url=base)
                t.qr_code_path = qr_path

            db.session.commit()
            print(f"Seeded 8 trees. QR codes point to http://{ip}:5000/tree/public/<id>")


if __name__ == '__main__':
    init_db()
    # host='0.0.0.0' makes Flask reachable on the local network (needed for QR scanning)
    app.run(debug=True, host='0.0.0.0', port=5000)
