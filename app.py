import os, threading, sqlite3, math, time, random, string, io, re, json, requests
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_file
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, MenuButtonWebApp
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9055363036:AAHzyXReSU0LdRArCizYtx9LphFUdc-rUiQ")
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "580782156567-p3qde5cpn80p1rpbe2k852ailu158m01.apps.googleusercontent.com")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "7086003511"))
DEFAULT_APP_URL = os.environ.get("APP_URL", "https://amarkhata-app.onrender.com")
DB_PATH = os.environ.get("DB_PATH", "amarkhata.db")
TURSO_URL = os.environ.get("TURSO_DATABASE_URL", "").strip()
TURSO_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "").strip()

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)
_tls = threading.local()

class TursoCursor:
    def __init__(self, http_url, token):
        self.http_url = http_url
        self.token = token
        self.sess = requests.Session()
        self.sess.headers.update({"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})

    def _encode_arg(self, val):
        if val is None:
            return {"type": "null"}
        if isinstance(val, bool):
            return {"type": "integer", "value": "1" if val else "0"}
        if isinstance(val, int):
            return {"type": "integer", "value": str(val)}
        if isinstance(val, float):
            return {"type": "float", "value": val}
        return {"type": "text", "value": str(val)}

    def _decode_val(self, cell):
        t = cell.get("type")
        if t == "null":
            return None
        if t == "integer":
            return int(cell.get("value", 0))
        if t == "float":
            return float(cell.get("value", 0.0))
        return cell.get("value", "")

    @property
    def lastrowid(self):
        return getattr(_tls, "lastrowid", 0)

    @property
    def rowcount(self):
        return getattr(_tls, "rowcount", 0)

    def execute_batch(self, sql_list):
        reqs = [{"type": "execute", "stmt": {"sql": s}} for s in sql_list] + [{"type": "close"}]
        res = self.sess.post(self.http_url, json={"requests": reqs}, timeout=12)
        res.raise_for_status()

    def execute_multi(self, queries):
        reqs = []
        for sql, params in queries:
            stmt = {"sql": sql}
            if params:
                stmt["args"] = [self._encode_arg(p) for p in params]
            reqs.append({"type": "execute", "stmt": stmt})
        reqs.append({"type": "close"})
        res = self.sess.post(self.http_url, json={"requests": reqs}, timeout=12)
        res.raise_for_status()
        out = []
        for item in res.json().get("results", [])[:-1]:
            if item.get("type") == "error":
                raise Exception(item.get("error", {}).get("message", "Turso Error"))
            raw_rows = item.get("response", {}).get("result", {}).get("rows", [])
            out.append([tuple(self._decode_val(cell) for cell in r) for r in raw_rows])
        return out

    def execute(self, sql, params=()):
        stmt = {"sql": sql}
        if params:
            stmt["args"] = [self._encode_arg(p) for p in params]
        payload = {"requests": [{"type": "execute", "stmt": stmt}, {"type": "close"}]}
        res = self.sess.post(self.http_url, json=payload, timeout=10)
        res.raise_for_status()
        data = res.json()
        first = data.get("results", [{}])[0]
        if first.get("type") == "error":
            raise Exception(first.get("error", {}).get("message", "Turso SQL Error"))
        resp = first.get("response", {}).get("result", {})
        _tls.lastrowid = int(resp.get("last_insert_rowid") or 0)
        _tls.rowcount = int(resp.get("affected_row_count") or 0)
        raw_rows = resp.get("rows", [])
        _tls.rows = [tuple(self._decode_val(cell) for cell in r) for r in raw_rows]
        _tls.idx = 0
        return self

    def executemany(self, sql, seq_params):
        reqs = [{"type": "execute", "stmt": {"sql": sql, "args": [self._encode_arg(p) for p in params]}} for params in seq_params] + [{"type": "close"}]
        res = self.sess.post(self.http_url, json={"requests": reqs}, timeout=12)
        res.raise_for_status()
        return self

    def fetchone(self):
        rows = getattr(_tls, "rows", [])
        idx = getattr(_tls, "idx", 0)
        if idx >= len(rows):
            return None
        _tls.idx = idx + 1
        return rows[idx]

    def fetchall(self):
        rows = getattr(_tls, "rows", [])
        idx = getattr(_tls, "idx", 0)
        _tls.idx = len(rows)
        return rows[idx:]

class TursoConnection:
    def __init__(self, db_url, token):
        http_url = db_url.replace("libsql://", "https://").rstrip("/") + "/v2/pipeline"
        self._cur = TursoCursor(http_url, token)

    def cursor(self):
        return self._cur

    def commit(self):
        pass

    def close(self):
        pass

USE_TURSO = bool(TURSO_URL and TURSO_TOKEN)
if USE_TURSO:
    conn = TursoConnection(TURSO_URL, TURSO_TOKEN)
else:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
c = conn.cursor()

INIT_TABLES = [
    '''CREATE TABLE IF NOT EXISTS users (user_id TEXT PRIMARY KEY, name TEXT, phone TEXT UNIQUE, pin TEXT, balance REAL DEFAULT 0, plan TEXT DEFAULT 'Free', plan_expiry INTEGER DEFAULT 0, pin_lock INTEGER DEFAULT 0, sms_bal INTEGER DEFAULT 0, created_at TEXT, email TEXT DEFAULT '')''',
    '''CREATE TABLE IF NOT EXISTS businesses (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, biz_name TEXT, is_primary INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS parties (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, biz_id INTEGER, name TEXT, phone TEXT, type TEXT DEFAULT 'customer', balance REAL DEFAULT 0, updated_at INTEGER)''',
    '''CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, biz_id INTEGER, party_id INTEGER, tx_type TEXT, amount REAL, note TEXT, created_at TEXT, raw_date TEXT DEFAULT '')''',
    '''CREATE TABLE IF NOT EXISTS cashbox (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, biz_id INTEGER, tx_type TEXT, amount REAL, note TEXT, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS recharge_packs (id INTEGER PRIMARY KEY AUTOINCREMENT, operator TEXT, category TEXT, title TEXT, validity TEXT, price INTEGER, sort_order INTEGER DEFAULT 999)''',
    '''CREATE TABLE IF NOT EXISTS recharges (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, operator TEXT, number TEXT, amount INTEGER, pack_title TEXT DEFAULT 'Direct Recharge', status TEXT DEFAULT 'Processing', created_at TEXT, order_date TEXT DEFAULT '', cashback REAL DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS deposits (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, method TEXT, base_amount REAL, fee REAL, total_paid REAL, trx_id TEXT UNIQUE, status TEXT DEFAULT 'Pending', created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS notices (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, body TEXT, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS stocks (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, biz_id INTEGER, item_name TEXT, qty REAL DEFAULT 0, buy_price REAL DEFAULT 0, sell_price REAL DEFAULT 0, updated_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, biz_id INTEGER, title TEXT, content TEXT, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, val TEXT)'''
]

if USE_TURSO:
    c.execute_batch(INIT_TABLES)
else:
    for sql in INIT_TABLES:
        c.execute(sql)
    conn.commit()

c.execute("SELECT COUNT(*) FROM recharge_packs")
if c.fetchone()[0] == 0:
    DEFAULT_PACKS = [
        ("Airtel", "bundle", "২ জিবি + ৪০ মিনিট 2GB+40 Minutes", "৩ দিন", 79),
        ("Airtel", "bundle", "৩ জিবি + ৬০ মিনিট 3GB+60 Minutes", "৭ দিন", 109),
        ("Airtel", "bundle", "৫ জিবি + ১৫০ মিনিট 5 GB + 150 Minutes", "৭ দিন", 149),
        ("Airtel", "internet", "২ জিবি 2 GB", "২৪ ঘণ্টা", 59),
        ("Airtel", "internet", "১ জিবি 1 GB", "৭ দিন", 98),
        ("Airtel", "minute", "৪৫ মিনিট 45 Minutes", "৪৮ ঘণ্টা", 29),
        ("Airtel", "callrate", "1 Poisa/Second (1 second pulse)", "৩ দিন", 38),
        ("Robi", "bundle", "১.৫ জিবি + ১০০ মিনিট 1.5GB+100Min", "৭ দিন", 107),
        ("Robi", "bundle", "৩ জিবি + ১২০ মিনিট 3GB+120Min", "৭ দিন", 147),
        ("Robi", "bundle", "৬ জিবি + ১০০ মিনিট 6GB+100 Minutes", "৭ দিন", 179),
        ("Robi", "internet", "৩ জিবি 3GB, 72 Hours", "৭২ ঘণ্টা", 98),
        ("Robi", "internet", "৪ জিবি 4 GB", "৭ দিন", 148),
        ("Robi", "minute", "৪৫ মিনিট 45 Minutes", "২৪ ঘণ্টা", 29),
        ("Robi", "callrate", "1 Poisa/Second (1 second pulse)", "৩ দিন", 38),
        ("Robi", "callrate", "৯৯.০ পয়সা/মিনিট 99 Poisha/Minute", "৩ দিন", 44),
        ("Grameenphone", "bundle", "২ জিবি + ৫০ মিনিট", "৭ দিন", 119),
        ("Grameenphone", "internet", "৩ জিবি ইন্টারনেট", "৭ দিন", 129),
        ("Banglalink", "bundle", "৩ জিবি + ৮০ মিনিট", "৭ দিন", 115),
        ("Teletalk", "internet", "২ জিবি ইন্টারনেট", "৭ দিন", 58)
    ]
    c.executemany("INSERT INTO recharge_packs (operator, category, title, validity, price) VALUES (?, ?, ?, ?, ?)", DEFAULT_PACKS)
    conn.commit()

def format_custom_date(raw_date_str):
    if not raw_date_str:
        return time.strftime("%d %b, %I:%M %p"), time.strftime("%Y-%m-%d")
    try:
        dt_obj = datetime.strptime(raw_date_str.strip(), "%Y-%m-%d")
        return dt_obj.strftime("%d %b %Y"), raw_date_str.strip()
    except Exception:
        return raw_date_str.strip(), raw_date_str.strip()

def get_setting(k, d):
    c.execute("SELECT val FROM settings WHERE key = ?", (k,))
    r = c.fetchone()
    return r[0] if r else d

def set_setting(k, v):
    c.execute("INSERT OR REPLACE INTO settings (key, val) VALUES (?, ?)", (k, v))
    conn.commit()

def get_sub_prices():
    return {
        "monthly": int(get_setting("sub_monthly", "50")),
        "halfyearly": int(get_setting("sub_halfyearly", "250")),
        "yearly": int(get_setting("sub_yearly", "450"))
    }

def get_sms_prices():
    return {
        "25": int(get_setting("sms_25", "20")),
        "100": int(get_setting("sms_100", "70")),
        "200": int(get_setting("sms_200", "120")),
        "350": int(get_setting("sms_350", "200")),
        "650": int(get_setting("sms_650", "350"))
    }

def export_ak_json_backup():
    data = {}
    for tbl in ["users", "businesses", "parties", "transactions", "cashbox", "recharge_packs", "recharges", "deposits", "notices", "stocks", "notes"]:
        c.execute(f"SELECT * FROM {tbl}")
        data[tbl] = c.fetchall()
    return json.dumps(data, ensure_ascii=False).encode("utf-8")

def auto_backup_loop():
    while True:
        time.sleep(86400)
        if get_setting("auto_backup", "on") == "on":
            try:
                buf = io.BytesIO(export_ak_json_backup())
                buf.name = f"amarkhata_backup_{time.strftime('%Y%m%d')}.json"
                bot.send_document(ADMIN_ID, buf, caption="🔄 **Daily Auto AmarKhata Cloud Backup (JSON)**", parse_mode="Markdown")
            except Exception:
                pass

def gen_uid():
    while True:
        uid = "AK" + "".join(random.choices(string.digits, k=6))
        c.execute("SELECT user_id FROM users WHERE user_id = ?", (uid,))
        if not c.fetchone():
            return uid

def get_user_bal(uid):
    c.execute("SELECT balance FROM users WHERE user_id = ?", (uid,))
    r = c.fetchone()
    return r[0] if r else 0.0

def check_plan_active(uid):
    c.execute("SELECT plan, plan_expiry FROM users WHERE user_id = ?", (uid,))
    r = c.fetchone()
    if not r:
        return "Free", 0
    plan, exp = r[0], r[1]
    if plan != "Free" and exp < int(time.time()):
        c.execute("UPDATE users SET plan = 'Free', plan_expiry = 0 WHERE user_id = ?", (uid,))
        conn.commit()
        return "Free", 0
    return plan, exp

@app.route('/ping')
def ak_ping():
    return "pong", 200

@app.route('/sw.js')
def ak_root_sw():
    sw_code = """const CACHE_NAME = 'amarkhata-root-v18';
const ASSETS = ['/', '/static/manifest.json', '/static/logo.png', '/static/bangla_qr.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(ASSETS)).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  if (e.request.url.includes('/api/')) {
    e.respondWith(fetch(e.request));
    return;
  }
  if (e.request.mode === 'navigate') {
    e.respondWith(
      fetch(e.request)
        .then((res) => {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put('/', clone)).catch(() => {});
          return res;
        })
        .catch(() => caches.match('/'))
    );
    return;
  }
  e.respondWith(
    caches.match(e.request).then((cached) => {
      return cached || fetch(e.request).then((res) => {
        if (res && res.status === 200) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(e.request, clone)).catch(() => {});
        }
        return res;
      }).catch(() => cached);
    })
  );
});"""
    resp = app.response_class(sw_code, mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp

@app.route('/privacy')
def ak_privacy_policy():
    return """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Privacy Policy - AmarKhata</title>
<style>body{font-family:sans-serif;max-width:720px;margin:30px auto;padding:0 16px;line-height:1.6;color:#1e293b}h1{color:#b91c1c}</style></head>
<body>
<h1>Privacy Policy - AmarKhata</h1>
<p><strong>Effective Date:</strong> December 2026</p>
<p>AmarKhata is a digital ledger and business management app. We collect your business name, phone number, or email solely to maintain and back up your customer due records, cashbook entries, and stock inventory securely.</p>
<p><strong>Data Security:</strong> Your financial ledger data is never sold or shared with third parties. You can edit or delete customer entries anytime inside the app. Contact: <strong>amarnote27@gmail.com</strong>.</p>
</body></html>"""

@app.route('/.well-known/assetlinks.json')
def ak_asset_links():
    fps = [
        "9E:50:1D:04:C2:32:F1:76:26:CE:D6:50:53:E8:21:B3:F2:9F:65:1D:2C:0F:18:DA:3C:E7:18:40:E0:69:1F:7A",
        "81:A9:36:31:6D:00:4A:9A:4F:C8:D0:BE:62:95:76:C0:47:7D:F8:9A:D3:D8:71:82:94:98:51:6F:09:6E:B0:3F"
    ]
    env_fp = os.environ.get("SHA256_FINGERPRINT", "").strip()
    if env_fp and env_fp not in fps:
        fps.insert(0, env_fp)
    return jsonify([{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {
            "namespace": "android_app",
            "package_name": "com.onrender.amarkhata_app.twa",
            "sha256_cert_fingerprints": fps
        }
    }])

@app.before_request
def check_maint_mode():
    if request.path.startswith('/api/') and get_setting("maint_mode", "off") == "on":
        return jsonify({"ok": False, "maint": True, "msg": "🛠️ অ্যাপ আপডেট চলছে (Maintenance Mode)! অনুগ্রহ করে ২ মিনিট পর চেষ্টা করুন।"})

@app.route('/')
def index():
    return render_template('index.html', google_client_id=GOOGLE_CLIENT_ID)

@app.route('/api/auth', methods=['POST'])
def api_auth():
    data = request.json
    mode = data.get("mode")
    phone = data.get("phone", "").strip()
    pin = data.get("pin", "").strip()
    name = data.get("name", "আমার ব্যবসা").strip()

    if len(phone) < 11 or len(pin) < 4:
        return jsonify({"ok": False, "msg": "সঠিক মোবাইল নম্বর ও কমপক্ষে ৪ সংখ্যার PIN দিন!"})

    c.execute("SELECT user_id, pin FROM users WHERE phone = ?", (phone,))
    existing = c.fetchone()

    if mode == "register":
        if existing:
            return jsonify({"ok": False, "msg": "এই নম্বরে আগেই অ্যাকাউন্ট খোলা আছে! লগইন করুন।"})
        uid = gen_uid()
        now_s = time.strftime("%Y-%m-%d %H:%M")
        c.execute("INSERT INTO users (user_id, name, phone, pin, balance, plan, plan_expiry, pin_lock, sms_bal, created_at) VALUES (?, ?, ?, ?, 0, 'Free', 0, 0, 0, ?)", (uid, name, phone, pin, now_s))
        c.execute("INSERT INTO businesses (user_id, biz_name, is_primary) VALUES (?, ?, 1)", (uid, name))
        conn.commit()
        try:
            bot.send_message(ADMIN_ID, f"🆕 **নতুন AmarKhata ইউজার!**\n• নাম: **{name}**\n• ফোন: `{phone}`\n• User ID: `{uid}`", parse_mode="Markdown")
        except Exception:
            pass
        return jsonify({"ok": True, "user_id": uid})
    else:
        if not existing:
            return jsonify({"ok": False, "msg": "এই নম্বরে কোনো অ্যাকাউন্ট নেই! নতুন অ্যাকাউন্ট খুলুন।"})
        if existing[1] != pin:
            return jsonify({"ok": False, "msg": "ভুল PIN দিয়েছেন!"})
        return jsonify({"ok": True, "user_id": existing[0]})

@app.route('/api/google_auth', methods=['POST'])
def api_google_auth():
    d = request.json
    email = d.get("email", "").strip().lower()
    name = d.get("name", "").strip() or email.split("@")[0]
    uid = d.get("user_id", "").strip()

    if "@" not in email:
        return jsonify({"ok": False, "msg": "সঠিক Gmail দিন!"})

    if uid:
        c.execute("UPDATE users SET email = ? WHERE user_id = ?", (email, uid))
        conn.commit()
        return jsonify({"ok": True, "user_id": uid, "msg": f"✅ {email} অ্যাকাউন্টটি আপনার খাতার সাথে যুক্ত হয়েছে!"})

    c.execute("SELECT user_id FROM users WHERE email = ?", (email,))
    row = c.fetchone()
    if row:
        return jsonify({"ok": True, "user_id": row[0]})

    new_uid = gen_uid()
    now_s = time.strftime("%Y-%m-%d %H:%M")
    c.execute("INSERT INTO users (user_id, name, phone, pin, balance, plan, plan_expiry, pin_lock, sms_bal, created_at, email) VALUES (?, ?, ?, '1234', 0, 'Free', 0, 0, 0, ?, ?)", (new_uid, name, email, now_s, email))
    c.execute("INSERT INTO businesses (user_id, biz_name, is_primary) VALUES (?, ?, 1)", (new_uid, name))
    conn.commit()
    try:
        bot.send_message(ADMIN_ID, f"🆕 **নতুন Google AmarKhata ইউজার!**\n• নাম: **{name}**\n• Gmail: `{email}`\n• ID: `{new_uid}`", parse_mode="Markdown")
    except Exception:
        pass
    return jsonify({"ok": True, "user_id": new_uid})
@app.route('/api/forgot_pin', methods=['POST'])
def api_forgot_pin():
    d = request.json
    phone = d.get("phone", "").strip()
    uid = d.get("user_id", "").strip().upper()
    new_pin = d.get("new_pin", "").strip()

    if len(phone) < 11 or len(new_pin) < 4:
        return jsonify({"ok": False, "msg": "সঠিক মোবাইল নম্বর ও কমপক্ষে ৪ সংখ্যার নতুন PIN দিন!"})

    c.execute("SELECT user_id, name FROM users WHERE phone = ?", (phone,))
    row = c.fetchone()
    if not row:
        return jsonify({"ok": False, "msg": "এই মোবাইল নম্বরে কোনো অ্যাকাউন্ট পাওয়া যায়নি!"})
    if uid and row[0] != uid:
        return jsonify({"ok": False, "msg": "মোবাইল নম্বর ও User ID মিলছে না!"})

    real_uid, uname = row[0], row[1]
    mk = InlineKeyboardMarkup()
    mk.add(InlineKeyboardButton(f"✅ Approve PIN ({new_pin})", callback_data=f"pin_ok_{real_uid}_{new_pin}"))
    try:
        bot.send_message(ADMIN_ID, f"🔐 **Forgot PIN রিকোয়েস্ট!**\n• নাম: **{uname}** (`{real_uid}`)\n• ফোন: `{phone}`\n• নতুন PIN: `{new_pin}`", parse_mode="Markdown", reply_markup=mk)
    except Exception:
        pass
    return jsonify({"ok": True, "msg": "আপনার PIN রিসেট রিকোয়েস্ট অ্যাডমিনের কাছে পাঠানো হয়েছে!"})

@app.route('/api/security', methods=['POST'])
def api_security():
    d = request.json
    uid = d.get("user_id")
    action = d.get("action")
    if action == "toggle_lock":
        lock_val = 1 if d.get("pin_lock") else 0
        c.execute("UPDATE users SET pin_lock = ? WHERE user_id = ?", (lock_val, uid))
        conn.commit()
        return jsonify({"ok": True})
    elif action == "change_pin":
        old_p = d.get("old_pin", "").strip()
        new_p = d.get("new_pin", "").strip()
        if len(new_p) < 4:
            return jsonify({"ok": False, "msg": "নতুন PIN কমপক্ষে ৪ সংখ্যার হতে হবে!"})
        c.execute("SELECT pin FROM users WHERE user_id = ?", (uid,))
        r = c.fetchone()
        if not r or r[0] != old_p:
            return jsonify({"ok": False, "msg": "বর্তমান PIN ভুল দিয়েছেন!"})
        c.execute("UPDATE users SET pin = ? WHERE user_id = ?", (new_p, uid))
        conn.commit()
        return jsonify({"ok": True, "msg": "PIN সফলভাবে পরিবর্তন হয়েছে!"})
    return jsonify({"ok": False, "msg": "Invalid request"})
@app.route('/api/dashboard/<uid>')
def api_dashboard(uid):
    if USE_TURSO:
        res_u = c.execute_multi([
            ("SELECT user_id, name, phone, balance, pin_lock, pin, COALESCE(sms_bal, 0), plan, plan_expiry FROM users WHERE user_id = ?", (uid,)),
            ("SELECT id, biz_name, is_primary FROM businesses WHERE user_id = ?", (uid,))
        ])
        if not res_u[0]:
            return jsonify({"ok": False})
        u = res_u[0][0]
        biz_rows = res_u[1]
    else:
        c.execute("SELECT user_id, name, phone, balance, pin_lock, pin, COALESCE(sms_bal, 0), plan, plan_expiry FROM users WHERE user_id = ?", (uid,))
        u = c.fetchone()
        if not u:
            return jsonify({"ok": False})
        c.execute("SELECT id, biz_name, is_primary FROM businesses WHERE user_id = ?", (uid,))
        biz_rows = c.fetchall()

    plan, exp = u[7], u[8]
    if plan != "Free" and exp < int(time.time()):
        c.execute("UPDATE users SET plan = 'Free', plan_expiry = 0 WHERE user_id = ?", (uid,))
        conn.commit()
        plan, exp = "Free", 0
    exp_str = time.strftime("%d %b %Y", time.localtime(exp)) if exp > 0 else "Lifetime Free"

    biz_list = [{"id": r[0], "name": r[1], "is_primary": r[2]} for r in biz_rows]
    if not biz_list:
        c.execute("INSERT INTO businesses (user_id, biz_name, is_primary) VALUES (?, ?, 1)", (uid, u[1] or "My Business"))
        conn.commit()
        c.execute("SELECT id, biz_name, is_primary FROM businesses WHERE user_id = ?", (uid,))
        biz_list = [{"id": r[0], "name": r[1], "is_primary": r[2]} for r in c.fetchall()]
    active_biz = request.args.get("biz_id", type=int)
    if not active_biz and biz_list:
        active_biz = biz_list[0]["id"]

    q_list = [
        ("SELECT id, name, phone, type, balance, updated_at FROM parties WHERE user_id = ? AND biz_id = ? ORDER BY updated_at DESC", (uid, active_biz)),
        ("SELECT id, tx_type, amount, note, created_at FROM cashbox WHERE user_id = ? AND biz_id = ? ORDER BY id DESC LIMIT 30", (uid, active_biz)),
        ("SELECT COALESCE(SUM(CASE WHEN tx_type='in' THEN amount ELSE -amount END), 0) FROM cashbox WHERE user_id = ? AND biz_id = ?", (uid, active_biz)),
        ("SELECT id, operator, number, amount, pack_title, status, created_at, COALESCE(cashback, 0) FROM recharges WHERE user_id = ? ORDER BY id DESC LIMIT 20", (uid,)),
        ("SELECT id, operator, category, title, validity, price FROM recharge_packs ORDER BY COALESCE(sort_order, 999) ASC, price ASC", ()),
        ("SELECT id, title, body, created_at FROM notices ORDER BY id DESC LIMIT 20", ()),
        ("SELECT id, item_name, qty, buy_price, sell_price, updated_at FROM stocks WHERE user_id = ? AND biz_id = ? ORDER BY id DESC", (uid, active_biz)),
        ("SELECT id, title, content, created_at FROM notes WHERE user_id = ? AND biz_id = ? ORDER BY id DESC", (uid, active_biz)),
        ("SELECT key, val FROM settings", ())
    ]

    if USE_TURSO:
        r_all = c.execute_multi(q_list)
    else:
        r_all = []
        for sql, prm in q_list:
            c.execute(sql, prm)
            r_all.append(c.fetchall())

    parties = [{"id": r[0], "name": r[1], "phone": r[2], "type": r[3], "balance": r[4], "updated_at": r[5]} for r in r_all[0]]
    total_pabo = sum(p["balance"] for p in parties if p["balance"] > 0)
    total_debo = sum(abs(p["balance"]) for p in parties if p["balance"] < 0)
    cash_logs = [{"id": r[0], "type": r[1], "amount": r[2], "note": r[3], "date": r[4]} for r in r_all[1]]
    cash_bal = r_all[2][0][0] if r_all[2] else 0
    recharges = [{"id": r[0], "op": r[1], "num": r[2], "amt": r[3], "pack": r[4], "status": r[5], "date": r[6], "cb": r[7]} for r in r_all[3]]
    packs = [{"id": r[0], "op": r[1], "cat": r[2], "title": r[3], "val": r[4], "price": r[5]} for r in r_all[4]]
    notices = [{"id": r[0], "title": r[1], "body": r[2], "date": r[3]} for r in r_all[5]]
    stocks = [{"id": r[0], "name": r[1], "qty": r[2], "buy": r[3], "sell": r[4], "date": r[5]} for r in r_all[6]]
    notes = [{"id": r[0], "title": r[1], "content": r[2], "date": r[3]} for r in r_all[7]]
    cfg = {r[0]: r[1] for r in r_all[8]}

    return jsonify({
        "ok": True,
        "user": {"id": u[0], "name": u[1], "phone": u[2], "balance": round(u[3], 2), "pin_lock": u[4], "pin": u[5], "sms_bal": u[6], "plan": plan, "expiry": exp_str},
        "businesses": biz_list,
        "active_biz": active_biz,
        "parties": parties,
        "total_pabo": total_pabo,
        "total_debo": total_debo,
        "cash_bal": cash_bal,
        "cash_logs": cash_logs,
        "recharges": recharges,
        "packs": packs,
        "notices": notices,
        "stocks": stocks,
        "notes": notes,
        "cb_active": cfg.get("cb_active", "on") == "on",
        "cb_rate": float(cfg.get("cb_rate", "1.0")),
        "sub_prices": {"monthly": int(cfg.get("sub_monthly", "50")), "halfyearly": int(cfg.get("sub_halfyearly", "250")), "yearly": int(cfg.get("sub_yearly", "450"))},
        "sms_prices": {"25": int(cfg.get("sms_25", "20")), "100": int(cfg.get("sms_100", "70")), "200": int(cfg.get("sms_200", "120")), "350": int(cfg.get("sms_350", "200")), "650": int(cfg.get("sms_650", "350"))},
        "apk_url": cfg.get("apk_url", DEFAULT_APP_URL)
    })
@app.route('/api/edit_party', methods=['POST'])
def api_edit_party():
    d = request.json
    uid = d.get("user_id")
    pid = d.get("party_id")
    action = d.get("action")
    if action == "delete":
        c.execute("DELETE FROM transactions WHERE party_id = ? AND user_id = ?", (pid, uid))
        c.execute("DELETE FROM parties WHERE id = ? AND user_id = ?", (pid, uid))
        conn.commit()
        return jsonify({"ok": True, "msg": "কাস্টমার/সাপ্লায়ার ডিলিট করা হয়েছে!"})
    elif action == "edit":
        name = d.get("name", "").strip()
        phone = d.get("phone", "").strip()
        ptype = d.get("type", "customer")
        if not name:
            return jsonify({"ok": False, "msg": "নাম লিখুন!"})
        c.execute("UPDATE parties SET name = ?, phone = ?, type = ? WHERE id = ? AND user_id = ?", (name, phone, ptype, pid, uid))
        conn.commit()
        return jsonify({"ok": True, "msg": "প্রোফাইল সফলভাবে আপডেট হয়েছে!"})
    return jsonify({"ok": False, "msg": "Invalid action"})

@app.route('/api/buy_sms', methods=['POST'])
def api_buy_sms():
    d = request.json
    uid = d.get("user_id")
    qty = str(d.get("qty", ""))
    prices = get_sms_prices()
    if qty not in prices:
        return jsonify({"ok": False, "msg": "ভুল মেসেজ প্যাক!"})
    price = prices[qty]
    if get_user_bal(uid) < price:
        return jsonify({"ok": False, "msg": f"ওয়ালেটে পর্যাপ্ত ব্যালেন্স নেই! {price}৳ প্রয়োজন।"})
    c.execute("UPDATE users SET balance = balance - ?, sms_bal = COALESCE(sms_bal, 0) + ? WHERE user_id = ?", (price, int(qty), uid))
    conn.commit()
    try:
        bot.send_message(ADMIN_ID, f"📩 **টালি-মেসেজ বিক্রি!**\n• User ID: `{uid}`\n• প্যাক: **{qty} SMS** ({price} TK)", parse_mode="Markdown")
    except Exception:
        pass
    return jsonify({"ok": True, "msg": f"অভিনন্দন! আপনার অ্যাকাউন্টে {qty}টি টালি-মেসেজ যোগ হয়েছে।"})

@app.route('/api/send_tally_sms', methods=['POST'])
def api_send_tally_sms():
    d = request.json
    uid = d.get("user_id")
    party_name = d.get("party_name", "কাস্টমার").strip()
    phone = d.get("phone", "").strip()
    text = d.get("text", "").strip()

    if len(phone) < 11:
        return jsonify({"ok": False, "msg": "কাস্টমারের ১১ ডিজিটের মোবাইল নম্বর সেভ করা নেই!"})

    c.execute("SELECT name, phone, COALESCE(sms_bal, 0) FROM users WHERE user_id = ?", (uid,))
    r = c.fetchone()
    if not r or r[2] < 1:
        return jsonify({"ok": False, "msg": "আপনার টালি-মেসেজ ব্যালেন্স শেষ! আগে টালি-মেসেজ প্যাক কিনুন।"})

    shop_name, shop_phone, _ = r
    c.execute("UPDATE users SET sms_bal = sms_bal - 1 WHERE user_id = ?", (uid,))
    conn.commit()

    mk = InlineKeyboardMarkup()
    mk.add(
        InlineKeyboardButton("✅ SMS Sent (Done)", callback_data=f"sms_ok_{uid}"),
        InlineKeyboardButton("❌ Cancel & Refund 1 SMS", callback_data=f"sms_no_{uid}")
    )
    msg = f"📩 **নতুন টালি-মেসেজ রিকোয়েস্ট!**\n• দোকান: **{shop_name}** (`{uid}`)\n• প্রাপক: **{party_name}** (`{phone}`)\n\n📝 **মেসেজ:**\n`{text}`"
    try:
        bot.send_message(ADMIN_ID, msg, parse_mode="Markdown", reply_markup=mk)
    except Exception:
        pass
    return jsonify({"ok": True, "msg": f"✅ {phone} নম্বরে তাগাদা মেসেজ রিকোয়েস্ট পাঠানো হয়েছে!"})

@app.route('/api/party_report/<int:pid>')
def api_party_report(pid):
    c.execute("SELECT tx_type, amount, note, created_at, COALESCE(raw_date, '') FROM transactions WHERE party_id = ? ORDER BY id ASC", (pid,))
    logs = [{"type": r[0], "amount": r[1], "note": r[2], "date": r[3], "raw_date": r[4]} for r in c.fetchall()]
    return jsonify({"ok": True, "logs": logs})
@app.route('/api/download_pdf/<int:pid>')
def api_download_pdf(pid):
    start_d = request.args.get("start", "").strip()
    end_d = request.args.get("end", "").strip()

    c.execute("SELECT user_id, name, phone, balance FROM parties WHERE id = ?", (pid,))
    p = c.fetchone()
    if not p:
        return "Not Found", 404
    uid, pname, pphone, bal = p[0], p[1], p[2], p[3]

    c.execute("SELECT name, phone FROM users WHERE user_id = ?", (uid,))
    u = c.fetchone()
    shop_name = u[0] if u else "AmarKhata"
    shop_phone = u[1] if u else ""

    if start_d and end_d:
        c.execute("SELECT tx_type, amount, note, created_at FROM transactions WHERE party_id = ? AND raw_date >= ? AND raw_date <= ? ORDER BY id ASC", (pid, start_d, end_d))
    else:
        c.execute("SELECT tx_type, amount, note, created_at FROM transactions WHERE party_id = ? ORDER BY id ASC", (pid,))
    logs = c.fetchall()

    import html as _html
    tot_d, tot_p, run_bal = 0, 0, 0
    rows_html = ""
    for ttype, amt, note, dt in logs:
        if ttype == "dilam":
            tot_d += amt
            run_bal += amt
            d_txt, p_txt = f"{amt} ৳", "-"
        else:
            tot_p += amt
            run_bal -= amt
            d_txt, p_txt = "-", f"{amt} ৳"
        b_txt = f"পাবো {run_bal} ৳" if run_bal >= 0 else f"দেবো {abs(run_bal)} ৳"
        rows_html += f"""<tr>
          <td><strong>{_html.escape(str(dt))}</strong><br><small style="color:#64748b;">{_html.escape(str(note or '-'))} ({b_txt})</small></td>
          <td style="text-align:right; color:#b91c1c; font-weight:700;">{d_txt}</td>
          <td style="text-align:right; color:#15803d; font-weight:700;">{p_txt}</td>
        </tr>"""

    net_bal = tot_d - tot_p
    net_txt = f"মোট পাবো: {net_bal} ৳" if net_bal >= 0 else f"মোট দেবো: {abs(net_bal)} ৳"
    range_txt = f"সময়কাল: {start_d} থেকে {end_d}" if (start_d and end_d) else "সকল লেনদেনের স্টেটমেন্ট"

    return f"""<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8">
<title>{_html.escape(pname)} - AmarKhata Statement</title>
<style>
  body {{ font-family: 'Noto Sans Bengali', 'SolaimanLipi', Arial, sans-serif; max-width: 760px; margin: 20px auto; padding: 18px; color: #0f172a; }}
  .hdr {{ display:flex; justify-content:space-between; border-bottom:2px solid #b91c1c; padding-bottom:10px; margin-bottom:14px; }}
  table {{ width:100%; border-collapse:collapse; margin-top:12px; font-size:13.5px; }}
  th {{ background:#f1f5f9; padding:8px; text-align:left; border-bottom:1.5px solid #cbd5e1; }}
  td {{ padding:8px; border-bottom:1px solid #e2e8f0; }}
  .print-btn {{ background:#b91c1c; color:#fff; border:none; padding:10px 18px; border-radius:8px; font-weight:700; cursor:pointer; margin-bottom:14px; }}
  @media print {{ .print-btn {{ display:none; }} body {{ margin:0; padding:10px; }} }}
</style>
</head>
<body onload="setTimeout(function(){{ window.print(); }}, 350);">
  <button class="print-btn" onclick="window.print()">🖨️ Save as PDF / Print</button>
  <div class="hdr">
    <div><h2 style="margin:0; color:#b91c1c;">{_html.escape(shop_name)}</h2><div style="font-size:12.5px;">📞 {_html.escape(shop_phone)}</div></div>
    <div style="text-align:right;"><strong style="color:#b91c1c;">📕 AmarKhata</strong><div style="font-size:11.5px; color:#64748b;">{time.strftime('%d %b %Y, %I:%M %p')}</div></div>
  </div>
  <div style="background:#f8fafc; padding:10px; border-radius:8px; border:1px solid #e2e8f0;">
    <strong>কাস্টমার:</strong> {_html.escape(pname)} ({_html.escape(pphone or 'নম্বর নেই')})<br>
    <span style="font-size:12px; color:#475569;">{range_txt}</span>
  </div>
  <table>
    <thead><tr><th>তারিখ ও বিবরণ</th><th style="text-align:right;">দিলাম (বাকি)</th><th style="text-align:right;">পেলাম (জমা)</th></tr></thead>
    <tbody>{rows_html}</tbody>
    <tfoot>
      <tr style="background:#f8fafc; font-weight:800;">
        <td>মোট হিসাব ({net_txt})</td>
        <td style="text-align:right; color:#b91c1c;">{tot_d} ৳</td>
        <td style="text-align:right; color:#15803d;">{tot_p} ৳</td>
      </tr>
    </tfoot>
  </table>
</body>
</html>"""
@app.route('/api/add_business', methods=['POST'])
def api_add_business():
    d = request.json
    uid, bname = d.get("user_id"), d.get("biz_name", "").strip()
    if not bname:
        return jsonify({"ok": False, "msg": "ব্যবসার নাম লিখুন!"})
    plan, _ = check_plan_active(uid)
    c.execute("SELECT COUNT(*) FROM businesses WHERE user_id = ?", (uid,))
    cnt = c.fetchone()[0]
    if plan == "Free" and cnt >= 1:
        return jsonify({"ok": False, "msg": "ফ্রি প্ল্যানে ১টির বেশি ব্যবসা যোগ করা যায় না! Gold সাবস্ক্রিপশন নিন।"})
    if plan == "Monthly Gold" and cnt >= 3:
        return jsonify({"ok": False, "msg": "মাসিক প্ল্যানে সর্বোচ্চ ৩টি ব্যবসা যোগ করা যায়!"})
    c.execute("INSERT INTO businesses (user_id, biz_name, is_primary) VALUES (?, ?, 0)", (uid, bname))
    conn.commit()
    return jsonify({"ok": True})

@app.route('/api/add_party', methods=['POST'])
def api_add_party():
    d = request.json
    uid, biz_id = d.get("user_id"), d.get("biz_id")
    name, phone, ptype = d.get("name", "").strip(), d.get("phone", "").strip(), d.get("type", "customer")
    if not name:
        return jsonify({"ok": False, "msg": "নাম লিখুন!"})
    plan, _ = check_plan_active(uid)
    c.execute("SELECT COUNT(*) FROM parties WHERE user_id = ?", (uid,))
    if plan == "Free" and c.fetchone()[0] >= 20:
        return jsonify({"ok": False, "msg": "ফ্রি প্ল্যানে সর্বোচ্চ ২০ জন কাস্টমার/সাপ্লায়ার যোগ করা যায়! Gold সাবস্ক্রিপশন নিন।"})
    c.execute("INSERT INTO parties (user_id, biz_id, name, phone, type, balance, updated_at) VALUES (?, ?, ?, ?, ?, 0, ?)", (uid, biz_id, name, phone, ptype, int(time.time())))
    conn.commit()
    return jsonify({"ok": True})

@app.route('/api/party_tx', methods=['POST'])
def api_party_tx():
    d = request.json
    uid, biz_id, pid = d.get("user_id"), d.get("biz_id"), d.get("party_id")
    tx_type, amt, note = d.get("tx_type"), float(d.get("amount", 0)), d.get("note", "")
    custom_date = d.get("custom_date", "").strip()
    if amt <= 0:
        return jsonify({"ok": False, "msg": "সঠিক টাকার পরিমাণ লিখুন!"})
    delta = amt if tx_type == "dilam" else -amt
    now_s, raw_s = format_custom_date(custom_date)
    c.execute("UPDATE parties SET balance = balance + ?, updated_at = ? WHERE id = ? AND user_id = ?", (delta, int(time.time()), pid, uid))
    c.execute("INSERT INTO transactions (user_id, biz_id, party_id, tx_type, amount, note, created_at, raw_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (uid, biz_id, pid, tx_type, amt, note, now_s, raw_s))
    conn.commit()
    return jsonify({"ok": True})

@app.route('/api/party_history/<int:pid>')
def api_party_history(pid):
    c.execute("SELECT id, tx_type, amount, note, created_at, COALESCE(raw_date, '') FROM transactions WHERE party_id = ? ORDER BY id DESC LIMIT 50", (pid,))
    logs = [{"id": r[0], "type": r[1], "amount": r[2], "note": r[3], "date": r[4], "raw_date": r[5]} for r in c.fetchall()]
    tot_dilam = sum(x["amount"] for x in logs if x["type"] == "dilam")
    tot_pelam = sum(x["amount"] for x in logs if x["type"] == "pelam")
    return jsonify({"ok": True, "logs": logs, "tot_dilam": tot_dilam, "tot_pelam": tot_pelam})

@app.route('/api/edit_tx', methods=['POST'])
def api_edit_tx():
    d = request.json
    uid = d.get("user_id")
    tx_id = d.get("tx_id")
    action = d.get("action")

    c.execute("SELECT party_id, tx_type, amount FROM transactions WHERE id = ? AND user_id = ?", (tx_id, uid))
    row = c.fetchone()
    if not row:
        return jsonify({"ok": False, "msg": "লেনদেন খুঁজে পাওয়া যায়নি!"})
    pid, old_type, old_amt = row[0], row[1], row[2]
    old_delta = old_amt if old_type == "dilam" else -old_amt

    if action == "delete":
        c.execute("UPDATE parties SET balance = balance - ? WHERE id = ?", (old_delta, pid))
        c.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
        conn.commit()
        return jsonify({"ok": True, "msg": "লেনদেনটি ডিলিট ও ব্যালেন্স সমন্বয় করা হয়েছে!"})
    elif action == "edit":
        new_amt = float(d.get("amount", 0))
        new_note = d.get("note", "").strip()
        new_date = d.get("date", "").strip()
        if new_amt <= 0:
            return jsonify({"ok": False, "msg": "সঠিক টাকার পরিমাণ দিন!"})
        new_delta = new_amt if old_type == "dilam" else -new_amt
        diff = new_delta - old_delta
        c.execute("UPDATE parties SET balance = balance + ? WHERE id = ?", (diff, pid))
        if new_date:
            fmt_d, raw_d = format_custom_date(new_date)
            c.execute("UPDATE transactions SET amount = ?, note = ?, created_at = ?, raw_date = ? WHERE id = ?", (new_amt, new_note, fmt_d, raw_d, tx_id))
        else:
            c.execute("UPDATE transactions SET amount = ?, note = ? WHERE id = ?", (new_amt, new_note, tx_id))
        conn.commit()
        return jsonify({"ok": True, "msg": "লেনদেন ও তারিখ সফলভাবে এডিট হয়েছে!"})
    return jsonify({"ok": False, "msg": "Invalid action"})
@app.route('/api/cash_tx', methods=['POST'])
def api_cash_tx():
    d = request.json
    uid, biz_id = d.get("user_id"), d.get("biz_id")
    tx_type, amt, note = d.get("tx_type"), float(d.get("amount", 0)), d.get("note", "")
    if amt <= 0:
        return jsonify({"ok": False, "msg": "সঠিক পরিমাণ লিখুন!"})
    now_s = time.strftime("%d %b, %I:%M %p")
    c.execute("INSERT INTO cashbox (user_id, biz_id, tx_type, amount, note, created_at) VALUES (?, ?, ?, ?, ?, ?)", (uid, biz_id, tx_type, amt, note, now_s))
    conn.commit()
    return jsonify({"ok": True})

@app.route('/api/stock_tx', methods=['POST'])
def api_stock_tx():
    d = request.json
    uid, biz_id = d.get("user_id"), d.get("biz_id")
    action = d.get("action")
    now_s = time.strftime("%d %b, %I:%M %p")
    if action == "add":
        name = d.get("name", "").strip()
        qty = float(d.get("qty", 0))
        buy = float(d.get("buy", 0))
        sell = float(d.get("sell", 0))
        if not name:
            return jsonify({"ok": False, "msg": "পণ্যের নাম লিখুন!"})
        c.execute("INSERT INTO stocks (user_id, biz_id, item_name, qty, buy_price, sell_price, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, biz_id, name, qty, buy, sell, now_s))
        conn.commit()
        return jsonify({"ok": True, "msg": "নতুন পণ্য স্টকে যোগ হয়েছে!"})
    elif action == "adjust":
        sid = d.get("stock_id")
        delta = float(d.get("delta", 0))
        c.execute("UPDATE stocks SET qty = MAX(0, qty + ?), updated_at = ? WHERE id = ? AND user_id = ?", (delta, now_s, sid, uid))
        conn.commit()
        return jsonify({"ok": True})
    elif action == "delete":
        sid = d.get("stock_id")
        c.execute("DELETE FROM stocks WHERE id = ? AND user_id = ?", (sid, uid))
        conn.commit()
        return jsonify({"ok": True, "msg": "পণ্যটি স্টক থেকে ডিলিট হয়েছে!"})
    return jsonify({"ok": False, "msg": "Invalid request"})

@app.route('/api/note_tx', methods=['POST'])
def api_note_tx():
    d = request.json
    uid, biz_id = d.get("user_id"), d.get("biz_id")
    action = d.get("action")
    if action == "add":
        title = d.get("title", "").strip() or "দৈনন্দিন নোট"
        content = d.get("content", "").strip()
        if not content:
            return jsonify({"ok": False, "msg": "নোটের বিবরণ লিখুন!"})
        now_s = time.strftime("%d %b, %I:%M %p")
        c.execute("INSERT INTO notes (user_id, biz_id, title, content, created_at) VALUES (?, ?, ?, ?, ?)", (uid, biz_id, title, content, now_s))
        conn.commit()
        return jsonify({"ok": True, "msg": "নোট সেভ হয়েছে!"})
    elif action == "delete":
        nid = d.get("note_id")
        c.execute("DELETE FROM notes WHERE id = ? AND user_id = ?", (nid, uid))
        conn.commit()
        return jsonify({"ok": True, "msg": "নোট ডিলিট হয়েছে!"})
    return jsonify({"ok": False, "msg": "Invalid request"})
@app.route('/api/deposit', methods=['POST'])
def api_deposit():
    d = request.json
    uid = d.get("user_id")
    method = d.get("method")
    base_amt = float(d.get("amount", 0))
    trx_id = d.get("trx_id", "").strip().upper()

    if base_amt < 20 or len(trx_id) < 5:
        return jsonify({"ok": False, "msg": "সর্বনিম্ন ২০ টাকা এবং সঠিক TrxID দিন!"})

    c.execute("SELECT id FROM deposits WHERE trx_id = ?", (trx_id,))
    if c.fetchone():
        return jsonify({"ok": False, "msg": "এই TrxID ইতিপূর্বে ব্যবহার করা হয়েছে!"})

    fee = 0.0
    total_paid = round(base_amt, 2)
    now_s = time.strftime("%d %b %I:%M %p")

    c.execute("INSERT INTO deposits (user_id, method, base_amount, fee, total_paid, trx_id, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?)", (uid, method, base_amt, fee, total_paid, trx_id, now_s))
    dep_id = c.lastrowid
    conn.commit()

    mk = InlineKeyboardMarkup()
    mk.add(
        InlineKeyboardButton("✅ Approve", callback_data=f"dep_app_{dep_id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"dep_rej_{dep_id}")
    )
    msg = (
        f"💰 **নতুন Add Money রিকোয়েস্ট (০% চার্জ)!**\n"
        f"• User ID: `{uid}`\n"
        f"• মাধ্যম: **{method}**\n"
        f"• মূল ব্যালেন্স: **{base_amt} TK** (চার্জ: ০ TK)\n"
        f"• TrxID: `{trx_id}`\n\n"
        f"ম্যানুয়ালি দিতে: `/addbalance {uid} {base_amt}`"
    )
    try:
        bot.send_message(ADMIN_ID, msg, parse_mode="Markdown", reply_markup=mk)
    except Exception:
        pass
    return jsonify({"ok": True, "msg": f"রিকোয়েস্ট পাঠানো হয়েছে! অ্যাডমিন ভেরিফাই করলে {base_amt}৳ যোগ হবে।"})

@app.route('/api/recharge', methods=['POST'])
def api_recharge():
    d = request.json
    uid = d.get("user_id")
    op = d.get("operator")
    num = d.get("number", "").strip()
    amt = int(d.get("amount", 0))
    pack_title = d.get("pack_title", "Direct Amount Recharge")

    if len(num) != 11 or not num.isdigit() or amt < 20:
        return jsonify({"ok": False, "msg": "১১ ডিজিটের সঠিক মোবাইল নম্বর ও সর্বনিম্ন ২০ টাকা দিন!"})

    bal = get_user_bal(uid)
    if bal < amt:
        return jsonify({"ok": False, "msg": "ওয়ালেটে পর্যাপ্ত ব্যালেন্স নেই! আগে Add Money করুন।"})

    now_s = time.strftime("%d %b %I:%M %p")
    today_s = time.strftime("%Y-%m-%d")
    c.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amt, uid))
    c.execute("INSERT INTO recharges (user_id, operator, number, amount, pack_title, status, created_at, order_date, cashback) VALUES (?, ?, ?, ?, ?, 'Processing', ?, ?, 0)", (uid, op, num, amt, pack_title, now_s, today_s))
    rec_id = c.lastrowid
    conn.commit()

    mk = InlineKeyboardMarkup()
    mk.add(
        InlineKeyboardButton("✅ Success (Done)", callback_data=f"rec_ok_{rec_id}"),
        InlineKeyboardButton("❌ Cancel & Refund", callback_data=f"rec_no_{rec_id}")
    )
    msg = (
        f"📱 **নতুন মোবাইল রিচার্জ অর্ডার (#{rec_id})**\n"
        f"• User ID: `{uid}`\n"
        f"• অপারেটর: **{op}**\n"
        f"• নম্বর: `{num}`\n"
        f"• প্যাকেজ: **{pack_title}**\n"
        f"• অ্যামাউন্ট: **{amt} TK**\n\n"
        f"রিচার্জ সম্পন্ন করে নিচের **Success** বাটনে চাপুন:"
    )
    try:
        bot.send_message(ADMIN_ID, msg, parse_mode="Markdown", reply_markup=mk)
    except Exception:
        pass
    return jsonify({"ok": True, "msg": "রিচার্জ অর্ডার সাবমিট হয়েছে! স্ট্যাটাস: Processing..."})

@app.route('/api/buy_sub', methods=['POST'])
def api_buy_sub():
    d = request.json
    uid = d.get("user_id")
    tier = d.get("tier")
    prices = get_sub_prices()
    plans = {
        "monthly": ("Monthly Gold", prices["monthly"], 30 * 86400, 20),
        "halfyearly": ("6 Months Gold", prices["halfyearly"], 180 * 86400, 150),
        "yearly": ("Yearly Gold", prices["yearly"], 365 * 86400, 300)
    }
    if tier not in plans:
        return jsonify({"ok": False, "msg": "ভুল প্যাকেজ!"})

    pname, price, duration, free_sms = plans[tier]
    bal = get_user_bal(uid)
    if bal < price:
        return jsonify({"ok": False, "msg": f"পর্যাপ্ত ব্যালেন্স নেই! এই প্যাকেজের জন্য {price}৳ প্রয়োজন।"})

    _, cur_exp = check_plan_active(uid)
    base_time = cur_exp if cur_exp > int(time.time()) else int(time.time())
    new_exp = base_time + duration

    c.execute("UPDATE users SET balance = balance - ?, plan = ?, plan_expiry = ?, sms_bal = COALESCE(sms_bal, 0) + ? WHERE user_id = ?", (price, pname, new_exp, free_sms, uid))
    conn.commit()
    try:
        bot.send_message(ADMIN_ID, f"👑 **সাবস্ক্রিপশন বিক্রি হয়েছে!**\n• User ID: `{uid}`\n• প্যাকেজ: **{pname}** ({price} TK) + **{free_sms} Free SMS**", parse_mode="Markdown")
    except Exception:
        pass
    return jsonify({"ok": True, "msg": f"অভিনন্দন! আপনার {pname} চালু হয়েছে এবং সাথে {free_sms}টি টালি-মেসেজ ফ্রি পেয়েছেন।"})
@bot.message_handler(commands=['start', 'admin'])
def tg_admin_panel(m):
    app_url = get_setting("app_url", DEFAULT_APP_URL)
    apk_url = get_setting("apk_url", DEFAULT_APP_URL)

    mk = InlineKeyboardMarkup()
    mk.add(InlineKeyboardButton("🌐 Open AmarKhata Web", web_app=WebAppInfo(url=app_url)))
    mk.add(InlineKeyboardButton("📕 Download AmarKhata App", url=apk_url))

    if m.from_user.id != ADMIN_ID:
        bot.reply_to(m, "🌟 **স্বাগতম AmarKhata অ্যাপে!**\nনিচের বাটনে ক্লিক করে অ্যাপটি ওপেন করুন:", parse_mode="Markdown", reply_markup=mk)
        return

    bk_stat = "🟢 ON" if get_setting("auto_backup", "on") == "on" else "🔴 OFF"
    cb_stat = "🟢 ON" if get_setting("cb_active", "on") == "on" else "🔴 OFF"
    cb_rate = float(get_setting("cb_rate", "1.0"))
    per_1000 = round(cb_rate * 10, 2)
    sp = get_sub_prices()
    sm = get_sms_prices()
    msg = (
        "👑 **AmarKhata অ্যাডমিন কন্ট্রোল প্যানেল**\n"
        f"• ব্যাকআপ: **{bk_stat}** (২৪ঘ. ফাইল) | ক্যাশব্যাক: **{cb_stat}** ({cb_rate}% / হাজারে {per_1000}৳)\n"
        f"• সাবস্ক্রিপশন: ১মাস **{sp['monthly']}৳** | ৬মাস **{sp['halfyearly']}৳** | ১বছর **{sp['yearly']}৳**\n"
        f"• টালি-মেসেজ: ২৫টি **{sm['25']}৳** | ১০০টি **{sm['100']}৳** | ২০০টি **{sm['200']}৳** | ৩৫০টি **{sm['350']}৳** | ৬৫০টি **{sm['650']}৳**\n\n"
        "🎁 **ক্যাশব্যাক ও অফার ইনবক্স কন্ট্রোল:**\n"
        "• ক্যাশব্যাক চালু/বন্ধ: `/cb_on` | `/cb_off`\n"
        "• ক্যাশব্যাক হার বদল: `/setcb 1.0` (`1.0` = হাজারে ১০৳)\n"
        "• সব ইউজারকে অফার মেসেজ: `/broadcast শিরোনাম | বিস্তারিত`\n"
        "• সব নোটিশ: `/notices` | ডিলিট: `/delnotice ID`\n\n"
        "💳 **ওয়ালেট ও ইউজার:**\n"
        "• ব্যালেন্স চেক: `/balance AK123456`\n"
        "• ব্যালেন্স যোগ: `/addbalance AK123456 500`\n"
        "• ব্যালেন্স বিয়োগ: `/cutbalance AK123456 200`\n"
        "• ইউজার PIN রিসেট: `/resetpin AK123456 1234`\n"
        "• সব ইউজার: `/users` | সেলস: `/sales`\n\n"
        "📱 **প্যাক ও দাম কন্ট্রোল:**\n"
        "• গোল্ড প্যাক: `/setsub monthly 50` | SMS: `/setsms 25 20`\n"
        "• সব প্যাক: `/packs` | সিরিয়াল: `/movepack ID পজিশন`\n"
        "• এডিট: `/editpack ID নতুন_দাম` | ডিলিট: `/delpack ID`\n"
        "• নতুন প্যাক: `/addpack Robi bundle ৭ দিন 149 5GB+150Min`\n"
        "• অ্যাপ লিংক: `/setapplink লিংক` | ব্যাকআপ: `/backup`"
    )
    bot.reply_to(m, msg, parse_mode="Markdown", reply_markup=mk)

@bot.message_handler(commands=['cb_on'])
def tg_cb_on(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("cb_active", "on")
        bot.reply_to(m, "🟢 **রিচার্জ ক্যাশব্যাক সিস্টেম চালু হয়েছে!**")

@bot.message_handler(commands=['cb_off'])
def tg_cb_off(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("cb_active", "off")
        bot.reply_to(m, "🔴 **রিচার্জ ক্যাশব্যাক সিস্টেম বন্ধ করা হয়েছে!**")

@bot.message_handler(commands=['setcb'])
def tg_set_cb(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, rate_str = m.text.strip().split()
        rate = float(rate_str)
        set_setting("cb_rate", str(rate))
        per_1000 = round(rate * 10, 2)
        bot.reply_to(m, f"✅ রিচার্জ ক্যাশব্যাক হার **{rate}%** (হাজারে **{per_1000} টাকা**) সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setcb 1.0` (যেমন: `1.0` দিলে হাজারে ১০ টাকা, `0.5` দিলে হাজারে ৫ টাকা)", parse_mode="Markdown")

@bot.message_handler(commands=['broadcast'])
def tg_broadcast(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, rest = m.text.strip().split(None, 1)
        if "|" in rest:
            title, body = rest.split("|", 1)
        else:
            title, body = "📢 নতুন অফার ও আপডেট", rest
        now_s = time.strftime("%d %b, %I:%M %p")
        c.execute("INSERT INTO notices (title, body, created_at) VALUES (?, ?, ?)", (title.strip(), body.strip(), now_s))
        conn.commit()
        bot.reply_to(m, f"✅ **সব কাস্টমারের ইনবক্সে অফার মেসেজ পাঠানো হয়েছে!**\n• শিরোনাম: **{title.strip()}**\n• বিবরণ: {body.strip()}", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/broadcast শিরোনাম | মেসেজের বিবরণ`", parse_mode="Markdown")

@bot.message_handler(commands=['notices'])
def tg_list_notices(m):
    if m.from_user.id != ADMIN_ID:
        return
    c.execute("SELECT id, title, body, created_at FROM notices ORDER BY id DESC LIMIT 15")
    rows = c.fetchall()
    if not rows:
        bot.reply_to(m, "📭 ইনবক্সে কোনো নোটিশ নেই!")
        return
    msg = "📩 **বর্তমান নোটিশ/অফার তালিকা:**\n\n"
    for nid, title, body, dt in rows:
        msg += f"• ID:`{nid}` | **{title}** ({dt})\n  {body}\n\n"
    bot.reply_to(m, msg, parse_mode="Markdown")

@bot.message_handler(commands=['delnotice'])
def tg_del_notice(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, nid_str = m.text.strip().split()
        c.execute("DELETE FROM notices WHERE id = ?", (int(nid_str),))
        conn.commit()
        bot.reply_to(m, f"🗑️ নোটিশ ID `{nid_str}` ডিলিট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/delnotice নোটিশ_ID`", parse_mode="Markdown")
@bot.message_handler(commands=['setsms'])
def tg_set_sms(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, qty, price_str = m.text.strip().split()
        qty, price = qty.strip(), int(price_str)
        if qty not in ("25", "100", "200", "350", "650"):
            bot.reply_to(m, "❌ প্যাকের পরিমাণ অবশ্যই `25`, `100`, `200`, `350` অথবা `650` হতে হবে!", parse_mode="Markdown")
            return
        set_setting(f"sms_{qty}", str(price))
        bot.reply_to(m, f"✅ **{qty} টালি-মেসেজ** প্যাকের নতুন দাম **{price} TK** সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setsms 25 20`", parse_mode="Markdown")

@bot.message_handler(commands=['resetpin'])
def tg_reset_pin(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, new_pin = m.text.strip().split()
        uid = uid.upper().strip()
        c.execute("UPDATE users SET pin = ? WHERE user_id = ?", (new_pin.strip(), uid))
        if c.rowcount == 0:
            bot.reply_to(m, "❌ ভুল User ID!")
            return
        conn.commit()
        bot.reply_to(m, f"✅ `{uid}` এর নতুন PIN **`{new_pin.strip()}`** সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/resetpin AK123456 1234`", parse_mode="Markdown")

@bot.message_handler(commands=['setsub'])
def tg_set_sub(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, tier, price_str = m.text.strip().split()
        tier, price = tier.lower().strip(), int(price_str)
        if tier not in ("monthly", "halfyearly", "yearly"):
            bot.reply_to(m, "❌ প্যাকেজ নাম অবশ্যই `monthly`, `halfyearly` অথবা `yearly` হতে হবে!", parse_mode="Markdown")
            return
        set_setting(f"sub_{tier}", str(price))
        bot.reply_to(m, f"✅ **{tier}** সাবস্ক্রিপশনের নতুন দাম **{price} TK** সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setsub monthly 50`", parse_mode="Markdown")

@bot.message_handler(commands=['setapplink'])
def tg_set_applink(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, link = m.text.strip().split(None, 1)
        set_setting("apk_url", link.strip())
        bot.reply_to(m, f"✅ অ্যাপ লিংক আপডেট হয়েছে:\n{link.strip()}")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setapplink https://t.me`", parse_mode="Markdown")

@bot.message_handler(commands=['packs'])
def tg_list_packs(m):
    if m.from_user.id != ADMIN_ID:
        return
    c.execute("SELECT id, operator, category, title, validity, price, COALESCE(sort_order, 999) FROM recharge_packs ORDER BY operator, category, COALESCE(sort_order, 999) ASC, price ASC")
    rows = c.fetchall()
    if not rows:
        bot.reply_to(m, "📭 কোনো রিচার্জ প্যাক নেই!")
        return
    msg = "📱 **বর্তমান রিচার্জ প্যাক তালিকা (সিরিয়াল সহ):**\n\n"
    for pid, op, cat, title, val, price, pos in rows:
        pos_txt = f"#{pos}" if pos != 999 else "Auto"
        msg += f"• ID:`{pid}` [পজিশন:{pos_txt}] | **{op}** [{cat}] — {title} ({val}) = **{price}৳**\n"
    if len(msg) > 4000:
        for i in range(0, len(msg), 4000):
            bot.send_message(ADMIN_ID, msg[i:i+4000], parse_mode="Markdown")
    else:
        bot.reply_to(m, msg, parse_mode="Markdown")

@bot.message_handler(commands=['movepack'])
def tg_move_pack(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, pid_str, pos_str = m.text.strip().split()
        pid, pos = int(pid_str), int(pos_str)
        c.execute("UPDATE recharge_packs SET sort_order = ? WHERE id = ?", (pos, pid))
        if c.rowcount == 0:
            bot.reply_to(m, "❌ এই ID-তে কোনো প্যাক পাওয়া যায়নি!")
            return
        conn.commit()
        bot.reply_to(m, f"✅ প্যাক ID `{pid}` কে **{pos} নম্বর পজিশনে** সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/movepack প্যাক_ID পজিশন_নম্বর`", parse_mode="Markdown")

@bot.message_handler(commands=['addpack'])
def tg_add_pack(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        match = re.match(r'^/addpack\s+(\S+)\s+(\S+)\s+(.+?)\s+(\d+)\s+(.+)$', m.text.strip())
        if not match:
            raise ValueError("Invalid format")
        op, cat, val, price_str, title = match.groups()
        op_map = {"robi": "Robi", "airtel": "Airtel", "gp": "Grameenphone", "grameenphone": "Grameenphone", "bl": "Banglalink", "banglalink": "Banglalink", "teletalk": "Teletalk"}
        op_clean = op_map.get(op.lower(), op)
        cat_clean = cat.lower()
        if cat_clean not in ("bundle", "internet", "minute", "callrate"):
            bot.reply_to(m, "❌ ক্যাটাগরি অবশ্যই `bundle`, `internet`, `minute` অথবা `callrate` হতে হবে!", parse_mode="Markdown")
            return
        price = int(price_str)
        c.execute("INSERT INTO recharge_packs (operator, category, title, validity, price) VALUES (?, ?, ?, ?, ?)", (op_clean, cat_clean, title.strip(), val.strip(), price))
        conn.commit()
        bot.reply_to(m, f"✅ নতুন রিচার্জ প্যাক যুক্ত হয়েছে!\n• ID: `{c.lastrowid}`\n• **{op_clean}** [{cat_clean}]\n• {title.strip()} ({val.strip()}) — **{price} TK**", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/addpack Robi bundle ৭ দিন 149 5GB+150Min`", parse_mode="Markdown")

@bot.message_handler(commands=['editpack'])
def tg_edit_pack(m):
    if m.from_user.id != ADMIN_ID:
        return
    txt = m.text.strip()
    try:
        m_simple = re.match(r'^/editpack\s+(\d+)\s+(\d+)৳?$', txt)
        if m_simple:
            pid, new_price = int(m_simple.group(1)), int(m_simple.group(2))
            c.execute("UPDATE recharge_packs SET price = ? WHERE id = ?", (new_price, pid))
            if c.rowcount == 0:
                bot.reply_to(m, "❌ এই ID-তে কোনো প্যাক পাওয়া যায়নি!")
                return
            conn.commit()
            bot.reply_to(m, f"✅ প্যাক ID `{pid}` এর নতুন দাম **{new_price} TK** আপডেট হয়েছে!", parse_mode="Markdown")
            return

        m_full = re.match(r'^/editpack\s+(\d+)\s+(\S+)\s+(\S+)\s+(.+?)\s+(\d+\s*(?:দিন|ঘণ্টা|মাস|Days|Hours))\s+(\d+)৳?$', txt, re.IGNORECASE)
        if m_full:
            pid, op, cat, title, val, price_str = m_full.groups()
            pid, new_price = int(pid), int(price_str)
            op_map = {"robi": "Robi", "airtel": "Airtel", "gp": "Grameenphone", "grameenphone": "Grameenphone", "bl": "Banglalink", "banglalink": "Banglalink", "teletalk": "Teletalk"}
            op_clean = op_map.get(op.lower(), op)
            cat_clean = cat.lower()
            c.execute("UPDATE recharge_packs SET operator = ?, category = ?, title = ?, validity = ?, price = ? WHERE id = ?", (op_clean, cat_clean, title.strip(), val.strip(), new_price, pid))
            if c.rowcount == 0:
                bot.reply_to(m, "❌ এই ID-তে কোনো প্যাক পাওয়া যায়নি!")
                return
            conn.commit()
            bot.reply_to(m, f"✅ প্যাক ID `{pid}` সম্পূর্ণ আপডেট হয়েছে!\n• **{op_clean}** [{cat_clean}]\n• {title.strip()} ({val.strip()}) — **{new_price} TK**", parse_mode="Markdown")
            return

        raise ValueError("Invalid format")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/editpack 11 170` অথবা `/editpack 11 Robi Internet ১০ জিবি 10 GB ১০ দিন 170৳`", parse_mode="Markdown")

@bot.message_handler(commands=['delpack'])
def tg_del_pack(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, pid_str = m.text.strip().split()
        pid = int(pid_str)
        c.execute("DELETE FROM recharge_packs WHERE id = ?", (pid,))
        if c.rowcount == 0:
            bot.reply_to(m, "❌ এই ID-তে কোনো প্যাক পাওয়া যায়নি!")
            return
        conn.commit()
        bot.reply_to(m, f"🗑️ প্যাক ID `{pid}` ডিলিট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/delpack প্যাক_ID`", parse_mode="Markdown")
@bot.message_handler(commands=['sales'])
def tg_sales(m):
    if m.from_user.id != ADMIN_ID:
        return
    today_s = time.strftime("%Y-%m-%d")
    c.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0), COALESCE(SUM(cashback), 0) FROM recharges WHERE status = 'Success' AND order_date = ?", (today_s,))
    t_cnt, t_amt, t_cb = c.fetchone()
    c.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0), COALESCE(SUM(cashback), 0) FROM recharges WHERE status = 'Success'")
    a_cnt, a_amt, a_cb = c.fetchone()
    bot.reply_to(m, f"📊 **সফল রিচার্জ রিপোর্ট ({today_s}):**\n\n📅 আজকের রিচার্জ: **{t_cnt} টি** (**{t_amt} TK** | ক্যাশব্যাক: {round(t_cb,2)} TK)\n📈 সর্বমোট রিচার্জ: **{a_cnt} টি** (**{a_amt} TK** | ক্যাশব্যাক: {round(a_cb,2)} TK)", parse_mode="Markdown")

@bot.message_handler(commands=['autobackup_on'])
def tg_bk_on(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("auto_backup", "on")
        bot.reply_to(m, "🟢 **অটো ব্যাকআপ চালু হয়েছে!**")

@bot.message_handler(commands=['autobackup_off'])
def tg_bk_off(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("auto_backup", "off")
        bot.reply_to(m, "🔴 **অটো ব্যাকআপ বন্ধ করা হয়েছে!**")

@bot.message_handler(commands=['balance'])
def tg_check_bal(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, uid = m.text.strip().split()
        uid = uid.upper().strip()
        c.execute("SELECT name, phone, balance, plan, COALESCE(sms_bal, 0) FROM users WHERE user_id = ?", (uid,))
        row = c.fetchone()
        if not row:
            bot.reply_to(m, "❌ এই User ID খুঁজে পাওয়া যায়নি!")
            return
        bot.reply_to(m, f"👤 নাম: **{row[0]}** (`{uid}`)\n📞 ফোন: `{row[1]}`\n👑 প্ল্যান: **{row[3]}**\n💳 ব্যালেন্স: **{round(row[2], 2)} TK** | 📩 SMS: **{row[4]} টি**", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/balance AK123456`", parse_mode="Markdown")

@bot.message_handler(commands=['addbalance'])
def tg_add_bal(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, amt_str = m.text.strip().split()
        uid, amt = uid.upper().strip(), float(amt_str)
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, uid))
        if c.rowcount == 0:
            bot.reply_to(m, "❌ ভুল User ID!")
            return
        conn.commit()
        bot.reply_to(m, f"✅ `{uid}` এর একাউন্টে **{amt} TK** যোগ হয়েছে।\n• বর্তমান ব্যালেন্স: **{round(get_user_bal(uid), 2)} TK**", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/addbalance AK123456 500`", parse_mode="Markdown")

@bot.message_handler(commands=['cutbalance'])
def tg_cut_bal(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, amt_str = m.text.strip().split()
        uid, amt = uid.upper().strip(), abs(float(amt_str))
        c.execute("UPDATE users SET balance = MAX(0, balance - ?) WHERE user_id = ?", (amt, uid))
        if c.rowcount == 0:
            bot.reply_to(m, "❌ ভুল User ID!")
            return
        conn.commit()
        bot.reply_to(m, f"➖ `{uid}` এর একাউন্ট থেকে **{amt} TK** কেটে নেওয়া হয়েছে।\n• বর্তমান ব্যালেন্স: **{round(get_user_bal(uid), 2)} TK**", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/cutbalance AK123456 200`", parse_mode="Markdown")

@bot.message_handler(commands=['users'])
def tg_users(m):
    if m.from_user.id != ADMIN_ID:
        return
    c.execute("SELECT user_id, name, phone, balance, plan FROM users ORDER BY balance DESC")
    rows = c.fetchall()
    tot_bal = sum(r[3] for r in rows)
    msg = f"👥 **মোট ইউজার: {len(rows)} জন** | মোট ব্যালেন্স: **{round(tot_bal, 2)} TK**\n\n"
    for uid, name, phone, bal, plan in rows[:40]:
        msg += f"• `{uid}` ({name} - {phone}) ➔ **{round(bal, 2)} TK** [{plan}]\n"
    bot.reply_to(m, msg, parse_mode="Markdown")

@bot.message_handler(commands=['maint_on'])
def tg_maint_on(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("maint_mode", "on")
        bot.reply_to(m, "🛠️ **AmarKhata Maintenance Mode চালু হয়েছে!**", parse_mode="Markdown")

@bot.message_handler(commands=['maint_off'])
def tg_maint_off(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("maint_mode", "off")
        bot.reply_to(m, "🟢 **AmarKhata Maintenance Mode বন্ধ হয়েছে!**", parse_mode="Markdown")

@bot.message_handler(commands=['backup'])
def tg_backup(m):
    if m.from_user.id != ADMIN_ID:
        return
    buf = io.BytesIO(export_ak_json_backup())
    buf.name = f"amarkhata_backup_{time.strftime('%Y%m%d_%H%M')}.json"
    bot.send_document(ADMIN_ID, buf, caption="💾 **AmarKhata Full Cloud Backup (JSON)!**", parse_mode="Markdown")

@bot.message_handler(content_types=['document'])
def tg_restore_db(m):
    global conn, c
    if m.from_user.id != ADMIN_ID:
        return
    doc = m.document
    if not doc or not doc.file_name.endswith('.db'):
        return
    try:
        file_info = bot.get_file(doc.file_id)
        downloaded = bot.download_file(file_info.file_path)
        conn.close()
        with open(DB_PATH, 'wb') as f:
            f.write(downloaded)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        c = conn.cursor()
        bot.reply_to(m, "✅ **সফলভাবে ডাটাবেজ রিস্টোর হয়েছে!**", parse_mode="Markdown")
    except Exception as e:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        c = conn.cursor()
        bot.reply_to(m, f"❌ রিস্টোর করতে সমস্যা হয়েছে: {e}")

@bot.callback_query_handler(func=lambda call: True)
def tg_cb(call):
    if call.from_user.id != ADMIN_ID:
        return
    bot.answer_callback_query(call.id)
    data = call.data
    parts = data.split("_")

    if data.startswith("sms_ok_"):
        uid = parts[-1]
        bot.edit_message_text(f"✅ **SMS Sent!** `{uid}` এর টালি-মেসেজ পাঠানো সম্পন্ন হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("sms_no_"):
        uid = parts[-1]
        c.execute("UPDATE users SET sms_bal = COALESCE(sms_bal, 0) + 1 WHERE user_id = ?", (uid,))
        conn.commit()
        bot.edit_message_text(f"❌ **Cancelled!** `{uid}` কে ১টি টালি-মেসেজ ফেরত দেওয়া হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("pin_ok_"):
        uid, new_pin = parts[-2], parts[-1]
        c.execute("UPDATE users SET pin = ? WHERE user_id = ?", (new_pin, uid))
        conn.commit()
        bot.edit_message_text(f"✅ **PIN Updated!** `{uid}` এর নতুন PIN `{new_pin}` সেট করা হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("dep_app_"):
        dep_id = int(parts[-1])
        c.execute("SELECT user_id, base_amount, status FROM deposits WHERE id = ?", (dep_id,))
        row = c.fetchone()
        if not row or row[-1] != "Pending":
            bot.edit_message_text("⚠️ এই রিকোয়েস্টটি আগেই প্রসেস করা হয়েছে।", ADMIN_ID, call.message.message_id)
            return
        uid, amt, _ = row
        c.execute("UPDATE deposits SET status = 'Approved' WHERE id = ?", (dep_id,))
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, uid))
        conn.commit()
        bot.edit_message_text(f"✅ **Approved!** `{uid}` এর ওয়ালেটে **{amt} TK** যোগ করা হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("dep_rej_"):
        dep_id = int(parts[-1])
        c.execute("UPDATE deposits SET status = 'Rejected' WHERE id = ? AND status = 'Pending'", (dep_id,))
        conn.commit()
        bot.edit_message_text("❌ ডিপোজিট রিকোয়েস্ট বাতিল করা হয়েছে।", ADMIN_ID, call.message.message_id)

    elif data.startswith("rec_ok_"):
        rec_id = int(parts[-1])
        c.execute("SELECT user_id, operator, number, amount, status FROM recharges WHERE id = ?", (rec_id,))
        row = c.fetchone()
        if not row or row[-1] != "Processing":
            bot.edit_message_text("⚠️ এই রিচার্জ অর্ডারটি আগেই আপডেট করা হয়েছে।", ADMIN_ID, call.message.message_id)
            return
        uid, op, num, amt, _ = row
        cb_amt = 0.0
        if get_setting("cb_active", "on") == "on":
            cb_rate = float(get_setting("cb_rate", "1.0"))
            cb_amt = round((amt * cb_rate) / 100.0, 2)
        c.execute("UPDATE recharges SET status = 'Success', cashback = ? WHERE id = ?", (cb_amt, rec_id))
        if cb_amt > 0:
            c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (cb_amt, uid))
        conn.commit()
        cb_txt = f"\n🎁 বোনাস ক্যাশব্যাক যোগ: **+{cb_amt} TK**" if cb_amt > 0 else ""
        bot.edit_message_text(f"✅ **Recharge Success (#{rec_id})!**\n`{op}` - `{num}` ({amt} TK) সম্পন্ন হয়েছে।{cb_txt}", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("rec_no_"):
        rec_id = int(parts[-1])
        c.execute("SELECT user_id, amount, status FROM recharges WHERE id = ?", (rec_id,))
        row = c.fetchone()
        if not row or row[-1] != "Processing":
            bot.edit_message_text("⚠️ এই রিচার্জ অর্ডারটি আগেই আপডেট করা হয়েছে।", ADMIN_ID, call.message.message_id)
            return
        uid, amt, _ = row
        c.execute("UPDATE recharges SET status = 'Cancelled' WHERE id = ?", (rec_id,))
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, uid))
        conn.commit()
        bot.edit_message_text(f"❌ **Cancelled & Refunded!** `{uid}` কে **{amt} TK** ফেরত দেওয়া হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

def run_bot():
    while True:
        try:
            bot.remove_webhook()
            time.sleep(2)
            bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    type="web_app",
                    text="Open App",
                    web_app=WebAppInfo(url=DEFAULT_APP_URL)
                )
            )
            bot.infinity_polling(timeout=20, long_polling_timeout=10, skip_pending=True)
        except Exception as e:
            print("Bot error, restarting in 5s:", e)
            time.sleep(5)

if __name__ == "__main__":
    threading.Thread(target=run_bot, daemon=True).start()
    threading.Thread(target=auto_backup_loop, daemon=True).start()
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
