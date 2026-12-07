from flask import Flask, render_template, send_from_directory, request, jsonify
import os
import json
import configparser
import sqlite3
import uuid
from datetime import datetime
from jinja2 import ChoiceLoader, FileSystemLoader
from werkzeug.utils import secure_filename

app = Flask(__name__)

# ============== مسیرها ==============
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_FOLDER = os.path.join(BASE_DIR, 'static')
LOCAL_TEMPLATES = os.path.join(BASE_DIR, 'templates')

ENGINE_DATA = os.path.join(BASE_DIR, 'Engine', 'data', 'events')
os.makedirs(ENGINE_DATA, exist_ok=True)
DB_PATH = os.path.join(ENGINE_DATA, 'memories.db')

UPLOAD_FOLDER = os.path.join(STATIC_FOLDER, 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXT = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

def get_project_config():
    ini_path = os.path.join(BASE_DIR, 'project.ini')
    config = configparser.ConfigParser()
    config.read(ini_path, encoding='utf-8')
    return config

# ============== Launcher ==============
LAUNCHER_DIR = os.path.dirname(os.path.dirname(os.path.dirname(BASE_DIR)))
LAUNCHER_STATIC = os.path.join(LAUNCHER_DIR, 'static')
SHARED_TEMPLATES = os.path.join(LAUNCHER_STATIC, 'projects', 'components')

app.jinja_loader = ChoiceLoader([
    FileSystemLoader(LOCAL_TEMPLATES),
    FileSystemLoader(SHARED_TEMPLATES),
])


PRINCIPLES = [
    "به کسی کمک کردم",
    "به کسی توهین نکردم",
    "حرف بدی نزدم",
    "با قلبم شکرگذاری کردم",
    "غیبت و بدگویی نکردم",
    "در سختی‌ها صبر و توکل کردم",
    "خودم را برتر از دیگران ندیدم",
    "دزدی نکردم",
    "کسی که به من بدی کرد رو بخشیدم و دیگر راجبش حرف نزدم",
    "به کسی که به من بدی کرد، خوبی کردم",
    "نفس خودم رو کنترل کردم",
    "برای خواهران و برادرانم دعا کردم",
    "امید رو حفظ کردم",
    "به مادرم کمک کردم",
    "درگیر هوس نشدم",
    "ظاهرم رو آراسته نگه داشتم",
    "به بدنم احترام گذاشتم ، خواب ، غذا ، نیاز ، آزادی"
]


@app.route('/api/principles', methods=['GET'])
def get_principles():
    return jsonify(PRINCIPLES)


# ============== دیتابیس ==============
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS memories (
        id           TEXT PRIMARY KEY,
        title        TEXT NOT NULL,
        body         TEXT DEFAULT '',
        date         TEXT DEFAULT '',
        time         TEXT DEFAULT '',
        image        TEXT DEFAULT '',
        breakfast    TEXT DEFAULT '',
        lunch        TEXT DEFAULT '',
        dinner       TEXT DEFAULT '',
        toggles      TEXT DEFAULT '[]',
        principles   TEXT DEFAULT NULL,
        created_at   TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at   TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS events (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        memory_id    TEXT NOT NULL,
        text         TEXT NOT NULL,
        FOREIGN KEY(memory_id) REFERENCES memories(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS transactions (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        memory_id    TEXT NOT NULL,
        title        TEXT NOT NULL,
        amount       INTEGER NOT NULL,
        FOREIGN KEY(memory_id) REFERENCES memories(id) ON DELETE CASCADE
    );
    """)
    conn.commit()
    conn.close()

def ensure_columns():
    """مهاجرت‌های ساده: افزودن ستون‌های غذا، toggles و principles اگر نبودن."""
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(memories)").fetchall()]
    for col in ('breakfast', 'lunch', 'dinner'):
        if col not in cols:
            conn.execute(f"ALTER TABLE memories ADD COLUMN {col} TEXT DEFAULT ''")
    if 'toggles' not in cols:
        conn.execute("ALTER TABLE memories ADD COLUMN toggles TEXT DEFAULT '[]'")
    if 'principles' not in cols:
        # پیش‌فرض NULL => خاطرات قدیمی اصولیات ندارند و نمایش داده نمی‌شوند
        conn.execute("ALTER TABLE memories ADD COLUMN principles TEXT DEFAULT NULL")
    conn.commit()
    conn.close()

init_db()
ensure_columns()

def _parse_toggles(raw):
    try:
        v = json.loads(raw) if raw else []
        return v if isinstance(v, list) else []
    except Exception:
        return []

def _parse_principles(raw):
    """
    principles می‌تواند NULL (خاطرات قدیمی) یا JSON string باشد.
    - None => خاطرات قدیمی که نباید بخش اصولیات نمایش داده شود
    - []   => خاطره جدید که بخش اصولیات نمایش داده شود با 0%
    - [..] => خاطره با اصولیات تیک‌خورده
    """
    if raw is None:
        return None
    try:
        v = json.loads(raw) if raw else []
        return v if isinstance(v, list) else []
    except Exception:
        return []

def memory_to_dict(row, conn):
    mid = row['id']
    events = [dict(r) for r in conn.execute(
        "SELECT id, text FROM events WHERE memory_id=? ORDER BY id", (mid,))]
    txs = [dict(r) for r in conn.execute(
        "SELECT id, title, amount FROM transactions WHERE memory_id=? ORDER BY id", (mid,))]
    keys = row.keys()
    return {
        'id': row['id'],
        'title': row['title'],
        'body': row['body'],
        'date': row['date'],
        'time': row['time'],
        'image': row['image'],
        'breakfast': row['breakfast'] if 'breakfast' in keys else '',
        'lunch': row['lunch'] if 'lunch' in keys else '',
        'dinner': row['dinner'] if 'dinner' in keys else '',
        'toggles': _parse_toggles(row['toggles'] if 'toggles' in keys else '[]'),
        'principles': _parse_principles(row['principles'] if 'principles' in keys else None),
        'created_at': row['created_at'],
        'events': events,
        'transactions': txs,
    }

# ============== روت‌های لانچر ==============
@app.route('/rain-on')
def rain_on():
    return send_from_directory(LAUNCHER_STATIC, 'js/rain-drop.js')

@app.route('/launcher-root-css')
def launcher_root_css():
    return send_from_directory(LAUNCHER_STATIC, 'css/root.css')

@app.route('/launcher-project-styles')
def launcher_projects_styles():
    return send_from_directory(LAUNCHER_STATIC, 'projects/styles.css')

@app.route('/launcher-Axiom-SVG')
def launcher_Axiom_SVG():
    return send_from_directory(LAUNCHER_STATIC, 'js/Axiom-SVG.js')

@app.route('/launcher-project-rain-component')
def launcher_project_rain_component():
    return send_from_directory(LAUNCHER_STATIC, 'projects/components/rain.html')

@app.route('/launcher-project-css-rooter')
def launcher_project_css_rooter():
    return send_from_directory(LAUNCHER_STATIC, 'projects/components/rooter.html')

@app.route('/color-sync')
def color_sync():
    return send_from_directory(LAUNCHER_STATIC, 'js/color-sync.js')

@app.route('/launcher-project-color-component')
def launcher_project_color_component():
    return send_from_directory(LAUNCHER_STATIC, 'projects/components/colors.html')

@app.after_request
def add_no_cache_headers(response):
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    response.headers.pop('X-Frame-Options', None)
    response.headers['Access-Control-Allow-Origin'] = '*'
    return response

# ============== API ==============
@app.route('/api/memories', methods=['GET'])
def api_list_memories():
    conn = get_db()
    rows = conn.execute("SELECT * FROM memories ORDER BY datetime(created_at) DESC").fetchall()
    result = [memory_to_dict(r, conn) for r in rows]
    conn.close()
    return jsonify(result)

@app.route('/api/memories', methods=['POST'])
def api_create_memory():
    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip() or 'بدون عنوان'
    body = data.get('body', '') or ''
    date = data.get('date', '') or ''
    time = data.get('time', '') or ''
    breakfast = (data.get('breakfast') or '').strip()
    lunch = (data.get('lunch') or '').strip()
    dinner = (data.get('dinner') or '').strip()

    toggles = data.get('toggles', [])
    if not isinstance(toggles, list):
        toggles = []
    toggles = [str(t) for t in toggles if isinstance(t, str)]

    # ⬇️ ذخیره اصولیات (خاطره جدید => لیست خالی، نه NULL)
    principles = data.get('principles', [])
    if not isinstance(principles, list):
        principles = []
    principles = [str(p) for p in principles if isinstance(p, str)]
    principles_json = json.dumps(principles)

    mid = uuid.uuid4().hex[:12]
    conn = get_db()
    conn.execute(
        "INSERT INTO memories (id, title, body, date, time, breakfast, lunch, dinner, toggles, principles) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (mid, title, body, date, time, breakfast, lunch, dinner,
         json.dumps(toggles), principles_json)
    )
    conn.commit()
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    result = memory_to_dict(row, conn)
    conn.close()
    return jsonify(result), 201

@app.route('/api/memories/<mid>', methods=['GET'])
def api_get_memory(mid):
    conn = get_db()
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'not found'}), 404
    result = memory_to_dict(row, conn)
    conn.close()
    return jsonify(result)

@app.route('/api/memories/<mid>', methods=['PUT'])
def api_update_memory(mid):
    data = request.get_json(silent=True) or {}
    conn = get_db()
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'not found'}), 404

    row_keys = row.keys()
    cur_breakfast = row['breakfast'] if 'breakfast' in row_keys else ''
    cur_lunch = row['lunch'] if 'lunch' in row_keys else ''
    cur_dinner = row['dinner'] if 'dinner' in row_keys else ''
    cur_toggles = row['toggles'] if 'toggles' in row_keys else '[]'
    cur_principles = row['principles'] if 'principles' in row_keys else None

    new_breakfast = (data.get('breakfast') if 'breakfast' in data else cur_breakfast) or ''
    new_lunch     = (data.get('lunch') if 'lunch' in data else cur_lunch) or ''
    new_dinner    = (data.get('dinner') if 'dinner' in data else cur_dinner) or ''

    if 'toggles' in data:
        t = data['toggles']
        new_toggles = json.dumps([str(x) for x in t if isinstance(x, str)]) if isinstance(t, list) else '[]'
    else:
        new_toggles = cur_toggles

    # ⬇️ اگر فرانت‌اند principles فرستاد => ذخیره کن
    #    (خاطره قدیمی با NULL، پس از اولین ویرایش => [] و از آن به بعد tracking)
    if 'principles' in data:
        p = data['principles']
        if isinstance(p, list):
            new_principles = json.dumps([str(x) for x in p if isinstance(x, str)])
        else:
            # مقدار نامعتبر => مقدار قبلی حفظ شود
            new_principles = cur_principles
    else:
        new_principles = cur_principles

    conn.execute("""
        UPDATE memories
        SET title=?, body=?, date=?, time=?, breakfast=?, lunch=?, dinner=?, toggles=?, principles=?,
            updated_at=CURRENT_TIMESTAMP
        WHERE id=?
    """, (
        data.get('title', row['title']),
        data.get('body', row['body']),
        data.get('date', row['date']),
        data.get('time', row['time']),
        new_breakfast,
        new_lunch,
        new_dinner,
        new_toggles,
        new_principles,
        mid
    ))

    if 'events' in data:
        conn.execute("DELETE FROM events WHERE memory_id=?", (mid,))
        for ev in data['events']:
            txt = (ev.get('text') if isinstance(ev, dict) else str(ev)).strip()
            if txt:
                conn.execute("INSERT INTO events (memory_id, text) VALUES (?,?)", (mid, txt))

    if 'transactions' in data:
        conn.execute("DELETE FROM transactions WHERE memory_id=?", (mid,))
        for tx in data['transactions']:
            title_tx = (tx.get('title') or '').strip()
            amount = int(tx.get('amount') or 0)
            if title_tx:
                conn.execute(
                    "INSERT INTO transactions (memory_id, title, amount) VALUES (?,?,?)",
                    (mid, title_tx, amount)
                )

    conn.commit()
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    result = memory_to_dict(row, conn)
    conn.close()
    return jsonify(result)

@app.route('/api/memories/<mid>', methods=['DELETE'])
def api_delete_memory(mid):
    conn = get_db()
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'not found'}), 404
    if row['image']:
        fname = row['image'].split('/')[-1]
        fpath = os.path.join(UPLOAD_FOLDER, fname)
        if os.path.exists(fpath):
            try:
                os.remove(fpath)
            except OSError:
                pass
    conn.execute("DELETE FROM events WHERE memory_id=?", (mid,))
    conn.execute("DELETE FROM transactions WHERE memory_id=?", (mid,))
    conn.execute("DELETE FROM memories WHERE id=?", (mid,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})

@app.route('/api/memories/<mid>/image', methods=['POST'])
def api_upload_image(mid):
    if 'image' not in request.files:
        return jsonify({'error': 'no file'}), 400
    file = request.files['image']
    if not file.filename:
        return jsonify({'error': 'empty filename'}), 400
    ext = file.filename.rsplit('.', 1)[-1].lower()
    if ext not in ALLOWED_EXT:
        return jsonify({'error': 'invalid ext'}), 400

    conn = get_db()
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'not found'}), 404

    fname = f"{mid}_{uuid.uuid4().hex[:8]}.{ext}"
    save_path = os.path.join(UPLOAD_FOLDER, fname)
    file.save(save_path)

    if row['image']:
        old = row['image'].split('/')[-1]
        old_path = os.path.join(UPLOAD_FOLDER, old)
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass

    img_url = f"/static/uploads/{fname}"
    conn.execute("UPDATE memories SET image=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (img_url, mid))
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'image': img_url})

# ============== روت‌های اصلی ==============
@app.route('/')
@app.route('/Main.html')
def index():
    return render_template('Main.html')

@app.route('/Sidebar.html')
def sidebar():
    return render_template('Sidebar.html')

@app.route('/Backbar.html')
def Backbar():
    return render_template('Backbar.html')

@app.route('/Footer.html')
def footer():
    return render_template('Footer.html')

@app.route('/static/<path:filename>')
def serve_static(filename):
    return send_from_directory(STATIC_FOLDER, filename)

if __name__ == '__main__':
    config = get_project_config()
    port = config.getint('Project', 'port', fallback=5201)
    port = int(os.environ.get('FLASK_PORT', port))
    app.run(host='127.0.0.1', port=port, debug=False)