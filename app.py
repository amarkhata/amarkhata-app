import os, threading, sqlite3, math, time, random, string
from flask import Flask, render_template, request, jsonify
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, MenuButtonWebApp

BOT_TOKEN = "9055363036:AAHzyXReSU0LdRArCizYtx9LphFUdc-rUiQ"
ADMIN_ID = 7086003511
DEFAULT_APP_URL = "https://amarkhata-app.onrender.com"

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)

conn = sqlite3.connect('amarkhata.db', check_same_thread=False)
c = conn.cursor()

c.execute('''CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    name TEXT,
    phone TEXT UNIQUE,
    pin TEXT,
    balance REAL DEFAULT 0,
    plan TEXT DEFAULT 'Free',
    plan_expiry INTEGER DEFAULT 0,
    pin_lock INTEGER DEFAULT 0,
    sms_bal INTEGER DEFAULT 0,
    created_at TEXT
)''')

c.execute('''CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    biz_name TEXT,
    is_primary INTEGER DEFAULT 0
)''')

c.execute('''CREATE TABLE IF NOT EXISTS parties (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    biz_id INTEGER,
    name TEXT,
    phone TEXT,
    type TEXT DEFAULT 'customer',
    balance REAL DEFAULT 0,
    updated_at INTEGER
)''')

c.execute('''CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    biz_id INTEGER,
    party_id INTEGER,
    tx_type TEXT,
    amount REAL,
    note TEXT,
    created_at TEXT
)''')

c.execute('''CREATE TABLE IF NOT EXISTS cashbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    biz_id INTEGER,
    tx_type TEXT,
    amount REAL,
    note TEXT,
    created_at TEXT
)''')
c.execute('''CREATE TABLE IF NOT EXISTS recharge_packs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operator TEXT,
    category TEXT,
    title TEXT,
    validity TEXT,
    price INTEGER
)''')

c.execute('''CREATE TABLE IF NOT EXISTS recharges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    operator TEXT,
    number TEXT,
    amount INTEGER,
    pack_title TEXT DEFAULT 'Direct Recharge',
    status TEXT DEFAULT 'Processing',
    created_at TEXT,
    order_date TEXT DEFAULT ''
)''')

c.execute('''CREATE TABLE IF NOT EXISTS deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    method TEXT,
    base_amount REAL,
    fee REAL,
    total_paid REAL,
    trx_id TEXT UNIQUE,
    status TEXT DEFAULT 'Pending',
    created_at TEXT
)''')

c.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, val TEXT)')
conn.commit()

for col_sql in [
    "ALTER TABLE users ADD COLUMN pin_lock INTEGER DEFAULT 0",
    "ALTER TABLE users ADD COLUMN sms_bal INTEGER DEFAULT 0",
    "ALTER TABLE recharges ADD COLUMN pack_title TEXT DEFAULT 'Direct Recharge'",
    "ALTER TABLE recharges ADD COLUMN order_date TEXT DEFAULT ''"
]:
    try:
        c.execute(col_sql)
        conn.commit()
    except Exception:
        pass

c.execute("SELECT COUNT(*) FROM recharge_packs")
if c.fetchone()[0] == 0:
    DEFAULT_PACKS = [
        ("Airtel", "bundle", "২ জিবি + ৪০ মিনিট 2GB+40 Minutes", "৩ দিন", 79),
        ("Airtel", "bundle", "৩ জিবি + ৬০ মিনিট 3GB+60 Minutes", "৭ দিন", 109),
        ("Airtel", "bundle", "৫ জিবি + ১৫০ মিনিট 5 GB + 150 Minutes", "৭ দিন", 149),
        ("Airtel", "internet", "২ জিবি 2 GB", "২৪ ঘণ্টা", 59),
        ("Airtel", "internet", "১ জিবি 1 GB", "৭ দিন", 98),
        ("Airtel", "minute", "২৫ মিনিট 25 Minutes", "২৪ ঘণ্টা", 19),
        ("Airtel", "minute", "৪৫ মিনিট 45 Minutes", "৪৮ ঘণ্টা", 29),
        ("Airtel", "callrate", "1 Poisa/Second (1 second pulse)", "৩ দিন", 38),
        ("Robi", "bundle", "১.৫ জিবি + ১০০ মিনিট 1.5GB+100Min", "৭ দিন", 107),
        ("Robi", "bundle", "৩ জিবি + ১২০ মিনিট 3GB+120Min", "৭ দিন", 147),
        ("Robi", "bundle", "৬ জিবি + ১০০ মিনিট 6GB+100 Minutes", "৭ দিন", 179),
        ("Robi", "internet", "৩ জিবি 3GB, 72 Hours", "৭২ ঘণ্টা", 98),
        ("Robi", "internet", "৪ জিবি 4 GB", "৭ দিন", 148),
        ("Robi", "minute", "২২ মিনিট 22 Minutes", "২৪ ঘণ্টা", 19),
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

def silent_10min_checkpoint():
    while True:
        time.sleep(600)
        try:
            conn.commit()
        except Exception:
            pass

def auto_backup_loop():
    while True:
        time.sleep(86400)
        if get_setting("auto_backup", "on") == "on":
            try:
                if os.path.exists('amarkhata.db'):
                    with open('amarkhata.db', 'rb') as f:
                        bot.send_document(ADMIN_ID, f, caption="🔄 **Daily Auto AmarKhata Backup (24h)**", parse_mode="Markdown")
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
@app.route('/')
def index():
    return render_template('index.html')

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
        bot.send_message(
            ADMIN_ID,
            f"🔐 **Forgot PIN রিকোয়েস্ট!**\n• নাম: **{uname}**\n• User ID: `{real_uid}`\n• ফোন: `{phone}`\n• নতুন PIN চায়: `{new_pin}`\n\nঅ্যাপ্রুভ করতে নিচের বাটনে চাপুন অথবা লিখুন:\n`/resetpin {real_uid} {new_pin}`",
            parse_mode="Markdown",
            reply_markup=mk
        )
    except Exception:
        pass
    return jsonify({"ok": True, "msg": "আপনার PIN রিসেট রিকোয়েস্ট অ্যাডমিনের কাছে পাঠানো হয়েছে! ভেরিফাই হলেই নতুন PIN দিয়ে লগইন করতে পারবেন।"})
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
    c.execute("SELECT user_id, name, phone, balance, pin_lock, pin, COALESCE(sms_bal, 0) FROM users WHERE user_id = ?", (uid,))
    u = c.fetchone()
    if not u:
        return jsonify({"ok": False})
    plan, exp = check_plan_active(uid)
    exp_str = time.strftime("%d %b %Y", time.localtime(exp)) if exp > 0 else "Lifetime Free"

    c.execute("SELECT id, biz_name, is_primary FROM businesses WHERE user_id = ?", (uid,))
    biz_list = [{"id": r[0], "name": r[1], "is_primary": r[2]} for r in c.fetchall()]
    active_biz = request.args.get("biz_id", type=int)
    if not active_biz and biz_list:
        active_biz = biz_list[0]["id"]

    c.execute("SELECT id, name, phone, type, balance, updated_at FROM parties WHERE user_id = ? AND biz_id = ? ORDER BY updated_at DESC", (uid, active_biz))
    parties = [{"id": r[0], "name": r[1], "phone": r[2], "type": r[3], "balance": r[4], "updated_at": r[5]} for r in c.fetchall()]

    total_pabo = sum(p["balance"] for p in parties if p["balance"] > 0)
    total_debo = sum(abs(p["balance"]) for p in parties if p["balance"] < 0)

    c.execute("SELECT id, tx_type, amount, note, created_at FROM cashbox WHERE user_id = ? AND biz_id = ? ORDER BY id DESC LIMIT 30", (uid, active_biz))
    cash_logs = [{"id": r[0], "type": r[1], "amount": r[2], "note": r[3], "date": r[4]} for r in c.fetchall()]
    c.execute("SELECT COALESCE(SUM(CASE WHEN tx_type='in' THEN amount ELSE -amount END), 0) FROM cashbox WHERE user_id = ? AND biz_id = ?", (uid, active_biz))
    cash_bal = c.fetchone()[0]

    c.execute("SELECT id, operator, number, amount, pack_title, status, created_at FROM recharges WHERE user_id = ? ORDER BY id DESC LIMIT 20", (uid,))
    recharges = [{"id": r[0], "op": r[1], "num": r[2], "amt": r[3], "pack": r[4], "status": r[5], "date": r[6]} for r in c.fetchall()]

    c.execute("SELECT id, operator, category, title, validity, price FROM recharge_packs ORDER BY price ASC")
    packs = [{"id": r[0], "op": r[1], "cat": r[2], "title": r[3], "val": r[4], "price": r[5]} for r in c.fetchall()]

    return jsonify({
        "ok": True,
        "user": {"id": u[0], "name": u[1], "phone": u[2], "balance": u[3], "pin_lock": u[4], "pin": u[5], "sms_bal": u[6], "plan": plan, "expiry": exp_str},
        "businesses": biz_list,
        "active_biz": active_biz,
        "parties": parties,
        "total_pabo": total_pabo,
        "total_debo": total_debo,
        "cash_bal": cash_bal,
        "cash_logs": cash_logs,
        "recharges": recharges,
        "packs": packs,
        "sub_prices": get_sub_prices(),
        "sms_prices": get_sms_prices(),
        "apk_url": get_setting("apk_url", DEFAULT_APP_URL)
    })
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
    msg = (
        f"📩 **নতুন টালি-মেসেজ রিকোয়েস্ট!**\n"
        f"• দোকান: **{shop_name}** (`{uid}`)\n"
        f"• প্রাপক (কাস্টমার): **{party_name}**\n"
        f"• মোবাইল নম্বর (ট্যাপ করে কপি করুন): `{phone}`\n\n"
        f"📝 **মেসেজের বিবরণ (কপি করে পাঠিয়ে দিন):**\n"
        f"`{text}`"
    )
    try:
        bot.send_message(ADMIN_ID, msg, parse_mode="Markdown", reply_markup=mk)
    except Exception:
        pass
    return jsonify({"ok": True, "msg": f"✅ {phone} নম্বরে তাগাদা মেসেজ রিকোয়েস্ট পাঠানো হয়েছে! (১টি টালি-মেসেজ কাটা হয়েছে)"})

@app.route('/api/party_report/<int:pid>')
def api_party_report(pid):
    c.execute("SELECT tx_type, amount, note, created_at FROM transactions WHERE party_id = ? ORDER BY id ASC", (pid,))
    logs = [{"type": r[0], "amount": r[1], "note": r[2], "date": r[3]} for r in c.fetchall()]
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

    c.execute("SELECT tx_type, amount, note, created_at FROM transactions WHERE party_id = ? ORDER BY id ASC", (pid,))
    logs = c.fetchall()

    range_txt = f"রিপোর্ট: {start_d} থেকে {end_d} পর্যন্ত" if (start_d and end_d) else "সর্বমোট লেনদেন রিপোর্ট"

    rows_html = ""
    tot_d, tot_p, run_bal = 0, 0, 0
    for ttype, amt, note, dt in logs:
        if ttype == "dilam":
            tot_d += amt
            run_bal += amt
        else:
            tot_p += amt
            run_bal -= amt
        b_txt = f"পাবো {run_bal}" if run_bal >= 0 else f"দেবো {abs(run_bal)}"
        b_col = "#c62828" if run_bal >= 0 else "#2e7d32"
        b_bg = "#ffebee" if run_bal >= 0 else "#e8f5e9"
        rows_html += f"""
        <tr style="border-bottom:1px solid #f0f0f0;">
            <td style="padding:10px 8px;">
                <div>{dt}</div>
                <span style="display:inline-block; margin-top:4px; padding:2px 8px; border-radius:12px; font-size:11px; font-weight:bold; background:{b_bg}; color:{b_col};">{b_txt}</span>
            </td>
            <td style="padding:10px 8px;">{note or ''}</td>
            <td style="padding:10px 8px; text-align:right; background:#fdf2f4; color:#c62828; font-weight:bold;">{amt if ttype=='dilam' else ''}</td>
            <td style="padding:10px 8px; text-align:right; background:#f2fbf6; color:#2e7d32; font-weight:bold;">{amt if ttype=='pelam' else ''}</td>
        </tr>"""

    net_bal = tot_d - tot_p
    bal_d_txt = str(net_bal) if net_bal >= 0 else ""
    bal_p_txt = str(abs(net_bal)) if net_bal < 0 else ""

    html_doc = f"""<!DOCTYPE html>
    <html><head><meta charset="utf-8"><title>{pname} - AmarKhata PDF</title>
    <style>
        body {{ font-family: 'Segoe UI', sans-serif; padding: 24px; color: #222; max-width: 780px; margin: auto; }}
        table {{ width:100%; border-collapse:collapse; margin-top:16px; font-size:13px; }}
        th {{ background:#f3f4f6; padding:10px 8px; text-align:left; border-top:1px solid #ddd; border-bottom:1px solid #ddd; }}
        @media print {{ .no-print {{ display:none; }} }}
    </style></head>
    <body onload="window.print()">
        <div class="no-print" style="background:#ffebee; padding:12px; text-align:center; margin-bottom:16px; border-radius:8px;">
            <button onclick="window.print()" style="background:#c62828; color:#fff; border:none; padding:10px 22px; border-radius:6px; font-weight:bold; font-size:14px; cursor:pointer;">📥 Save as PDF / Print</button>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:18px;">
            <div>
                <div style="font-size:20px; font-weight:700; color:#b71c1c;">{shop_name}</div>
                <div style="font-size:12px; color:#333; margin-top:2px;">মোবাইল নম্বরঃ {shop_phone}</div>
            </div>
            <div style="color:#c62828; font-size:18px; font-weight:800;">📕 AmarKhata</div>
        </div>
        <div style="margin-bottom:14px;">
            <div style="font-size:16px; font-weight:700;">{pname}</div>
            <div style="font-size:12px; color:#333;">(Ph: {pphone or 'No Phone'})</div>
            <div style="font-size:11.5px; color:#555; margin-top:4px;">রিপোর্ট তৈরি: {time.strftime('%d %b, %Y %I:%M %p')}</div>
            <div style="font-size:12px; font-weight:700; color:#111; margin-top:2px;">{range_txt}</div>
        </div>
        <table>
            <tr>
                <th style="width:28%;">তারিখ</th>
                <th style="width:34%;">বিবরণ</th>
                <th style="width:19%; text-align:right;">দিলাম</th>
                <th style="width:19%; text-align:right;">পেলাম</th>
            </tr>
            {rows_html}
            <tr style="border-top:1px solid #ddd; border-bottom:1px solid #ddd; font-weight:700; font-size:14px;">
                <td style="padding:11px 8px;"></td>
                <td style="padding:11px 8px; text-align:right;">সর্বমোট</td>
                <td style="padding:11px 8px; text-align:right; background:#fdf2f4; color:#c62828;">{tot_d}</td>
                <td style="padding:11px 8px; text-align:right; background:#f2fbf6; color:#2e7d32;">{tot_p}</td>
            </tr>
            <tr style="border-bottom:1px solid #ddd; font-weight:800; font-size:14px;">
                <td style="padding:11px 8px;"></td>
                <td style="padding:11px 8px; text-align:right;">ব্যালেন্স</td>
                <td style="padding:11px 8px; text-align:right; background:#fdf2f4; color:#c62828;">{bal_d_txt}</td>
                <td style="padding:11px 8px; text-align:right; background:#f2fbf6; color:#2e7d32;">{bal_p_txt}</td>
            </tr>
        </table>
        <div style="text-align:right; font-size:11px; color:#666; margin-top:20px;">Page no. 1 of 1</div>
    </body></html>"""
    return html_doc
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
        return jsonify({"ok": False, "msg": "মাসিক প্ল্যানে সর্বোচ্চ ৩টি ব্যবসা যোগ করা যায়! ৬ মাস বা বাৎসরিক প্ল্যানে আনলিমিটেড।"})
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
    if amt <= 0:
        return jsonify({"ok": False, "msg": "সঠিক টাকার পরিমাণ লিখুন!"})
    delta = amt if tx_type == "dilam" else -amt
    now_s = time.strftime("%d %b, %I:%M %p")
    c.execute("UPDATE parties SET balance = balance + ?, updated_at = ? WHERE id = ? AND user_id = ?", (delta, int(time.time()), pid, uid))
    c.execute("INSERT INTO transactions (user_id, biz_id, party_id, tx_type, amount, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, biz_id, pid, tx_type, amt, note, now_s))
    conn.commit()
    return jsonify({"ok": True})

@app.route('/api/party_history/<int:pid>')
def api_party_history(pid):
    c.execute("SELECT id, tx_type, amount, note, created_at FROM transactions WHERE party_id = ? ORDER BY id DESC LIMIT 50", (pid,))
    logs = [{"id": r[0], "type": r[1], "amount": r[2], "note": r[3], "date": r[4]} for r in c.fetchall()]
    return jsonify({"ok": True, "logs": logs})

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
        if new_amt <= 0:
            return jsonify({"ok": False, "msg": "সঠিক টাকার পরিমাণ দিন!"})
        new_delta = new_amt if old_type == "dilam" else -new_amt
        diff = new_delta - old_delta
        c.execute("UPDATE parties SET balance = balance + ? WHERE id = ?", (diff, pid))
        c.execute("UPDATE transactions SET amount = ?, note = ? WHERE id = ?", (new_amt, new_note, tx_id))
        conn.commit()
        return jsonify({"ok": True, "msg": "লেনদেন সফলভাবে এডিট হয়েছে!"})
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
        f"💰 **নতুন Add Money রিকোয়েস্ট (০% ফ্রি চার্জ)!**\n"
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

    if len(num) != 11 or not num.isdigit() or amt < 10:
        return jsonify({"ok": False, "msg": "১১ ডিজিটের সঠিক মোবাইল নম্বর ও সর্বনিম্ন ১০ টাকা দিন!"})

    bal = get_user_bal(uid)
    if bal < amt:
        return jsonify({"ok": False, "msg": "ওয়ালেটে পর্যাপ্ত ব্যালেন্স নেই! আগে Add Money করুন।"})

    now_s = time.strftime("%d %b %I:%M %p")
    today_s = time.strftime("%Y-%m-%d")
    c.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amt, uid))
    c.execute("INSERT INTO recharges (user_id, operator, number, amount, pack_title, status, created_at, order_date) VALUES (?, ?, ?, ?, ?, 'Processing', ?, ?)", (uid, op, num, amt, pack_title, now_s, today_s))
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
    sp = get_sub_prices()
    sm = get_sms_prices()
    msg = (
        "👑 **AmarKhata অ্যাডমিন কন্ট্রোল প্যানেল**\n"
        f"• ব্যাকআপ: **{bk_stat}** (১০মি. সাইলেন্ট + ২৪ঘ. ফাইল)\n"
        f"• সাবস্ক্রিপশন: ১মাস **{sp['monthly']}৳** (+২০ SMS) | ৬মাস **{sp['halfyearly']}৳** (+১৫০ SMS) | ১বছর **{sp['yearly']}৳** (+৩০০ SMS)\n"
        f"• টালি-মেসেজ: ২৫টি **{sm['25']}৳** | ১০০টি **{sm['100']}৳** | ২০০টি **{sm['200']}৳** | ৩৫০টি **{sm['350']}৳** | ৬৫০টি **{sm['650']}৳**\n\n"
        "💳 **ওয়ালেট ও ইউজার:**\n"
        "• ব্যালেন্স চেক: `/balance AK123456`\n"
        "• ব্যালেন্স যোগ: `/addbalance AK123456 500`\n"
        "• ব্যালেন্স বিয়োগ: `/cutbalance AK123456 200`\n"
        "• ইউজার PIN রিসেট: `/resetpin AK123456 1234`\n"
        "• সব ইউজার: `/users` | সেলস: `/sales`\n\n"
        "👑 **প্যাক দাম ও অ্যাপ লিংক কন্ট্রোল:**\n"
        "• গোল্ড প্যাক দাম: `/setsub monthly 50` (`halfyearly` / `yearly`)\n"
        "• টালি-মেসেজ দাম: `/setsms 25 20` (`25`/`100`/`200`/`350`/`650`)\n"
        "• অ্যাপ ডাউনলোড লিংক: `/setapplink লিংক`\n\n"
        "📱 **রিচার্জ প্যাক কন্ট্রোল:**\n"
        "• সব প্যাক: `/packs` | ডিলিট: `/delpack ID`\n"
        "• দাম বদল: `/editpack ID নতুন_দাম`\n"
        "• নতুন প্যাক: `/addpack Robi bundle 7দিন 149 5GB+150Min`\n\n"
        "💾 ব্যাকআপ: `/backup` | `/autobackup_on` | `/autobackup_off`"
    )
    bot.reply_to(m, msg, parse_mode="Markdown", reply_markup=mk)

@bot.message_handler(commands=['setsms'])
def tg_set_sms(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, qty, price_str = m.text.strip().split()
        qty = qty.strip()
        price = int(price_str)
        if qty not in ("25", "100", "200", "350", "650"):
            bot.reply_to(m, "❌ প্যাকের পরিমাণ অবশ্যই `25`, `100`, `200`, `350` অথবা `650` হতে হবে!", parse_mode="Markdown")
            return
        set_setting(f"sms_{qty}", str(price))
        bot.reply_to(m, f"✅ **{qty} টালি-মেসেজ** প্যাকের নতুন দাম **{price} TK** সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setsms 25 20` বা `/setsms 100 70`", parse_mode="Markdown")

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
        tier = tier.lower().strip()
        price = int(price_str)
        if tier not in ("monthly", "halfyearly", "yearly"):
            bot.reply_to(m, "❌ প্যাকেজ নাম অবশ্যই `monthly`, `halfyearly` অথবা `yearly` হতে হবে!", parse_mode="Markdown")
            return
        set_setting(f"sub_{tier}", str(price))
        bot.reply_to(m, f"✅ **{tier}** সাবস্ক্রিপশনের নতুন দাম **{price} TK** সেট করা হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setsub monthly 50` অথবা `/setsub halfyearly 250`", parse_mode="Markdown")

@bot.message_handler(commands=['setapplink'])
def tg_set_applink(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, link = m.text.strip().split(None, 1)
        set_setting("apk_url", link.strip())
        bot.reply_to(m, f"✅ অ্যাপ লিংক আপডেট হয়েছে:\n{link.strip()}")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/setapplink https://t.me/AmarKhataApp/4`", parse_mode="Markdown")
@bot.message_handler(commands=['packs'])
def tg_list_packs(m):
    if m.from_user.id != ADMIN_ID:
        return
    c.execute("SELECT id, operator, category, title, validity, price FROM recharge_packs ORDER BY operator, category, price")
    rows = c.fetchall()
    if not rows:
        bot.reply_to(m, "📭 কোনো রিচার্জ প্যাক নেই!")
        return
    msg = "📱 **বর্তমান রিচার্জ প্যাক তালিকা:**\n\n"
    for pid, op, cat, title, val, price in rows:
        msg += f"• ID:`{pid}` | **{op}** [{cat}] — {title} ({val}) = **{price}৳**\n"
    if len(msg) > 4000:
        for i in range(0, len(msg), 4000):
            bot.send_message(ADMIN_ID, msg[i:i+4000], parse_mode="Markdown")
    else:
        bot.reply_to(m, msg, parse_mode="Markdown")

@bot.message_handler(commands=['addpack'])
def tg_add_pack(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, op, cat, val, price_str, title = m.text.strip().split(None, 5)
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
        bot.reply_to(m, "❌ নিয়ম:\n`/addpack অপারেটর ক্যাটাগরি মেয়াদ দাম টাইটেল`\nউদাহরণ:\n`/addpack Robi bundle 7দিন 149 5GB + 150 Minutes`", parse_mode="Markdown")

@bot.message_handler(commands=['editpack'])
def tg_edit_pack(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, pid_str, new_price_str = m.text.strip().split()
        pid, new_price = int(pid_str), int(new_price_str)
        c.execute("UPDATE recharge_packs SET price = ? WHERE id = ?", (new_price, pid))
        if c.rowcount == 0:
            bot.reply_to(m, "❌ এই ID-তে কোনো প্যাক পাওয়া যায়নি!")
            return
        conn.commit()
        bot.reply_to(m, f"✅ প্যাক ID `{pid}` এর নতুন দাম **{new_price} TK** আপডেট হয়েছে!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/editpack প্যাক_ID নতুন_দাম`", parse_mode="Markdown")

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
    c.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM recharges WHERE status = 'Success' AND order_date = ?", (today_s,))
    t_cnt, t_amt = c.fetchone()
    c.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM recharges WHERE status = 'Success'")
    a_cnt, a_amt = c.fetchone()
    bot.reply_to(m, f"📊 **সফল রিচার্জ রিপোর্ট ({today_s}):**\n\n📅 আজকের সফল রিচার্জ: **{t_cnt} টি** (**{t_amt} TK**)\n📈 সর্বমোট সফল রিচার্জ: **{a_cnt} টি** (**{a_amt} TK**)", parse_mode="Markdown")
@bot.message_handler(commands=['autobackup_on'])
def tg_bk_on(m):
    if m.from_user.id == ADMIN_ID:
        set_setting("auto_backup", "on")
        bot.reply_to(m, "🟢 **অটো ব্যাকআপ (24h) চালু হয়েছে!**")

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
        bot.reply_to(m, f"👤 নাম: **{row}** (`{uid}`)\n📞 ফোন: `{row}`\n👑 প্ল্যান: **{row}**\n💳 ব্যালেন্স: **{row} TK** | 📩 SMS: **{row} টি**", parse_mode="Markdown")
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
        bot.reply_to(m, f"✅ `{uid}` এর একাউন্টে **{amt} TK** যোগ হয়েছে।\n• বর্তমান ব্যালেন্স: **{get_user_bal(uid)} TK**", parse_mode="Markdown")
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
        bot.reply_to(m, f"➖ `{uid}` এর একাউন্ট থেকে **{amt} TK** কেটে নেওয়া হয়েছে।\n• বর্তমান ব্যালেন্স: **{get_user_bal(uid)} TK**", parse_mode="Markdown")
    except Exception:
        bot.reply_to(m, "❌ নিয়ম: `/cutbalance AK123456 200`", parse_mode="Markdown")

@bot.message_handler(commands=['users'])
def tg_users(m):
    if m.from_user.id != ADMIN_ID:
        return
    c.execute("SELECT user_id, name, phone, balance, plan FROM users ORDER BY balance DESC")
    rows = c.fetchall()
    tot_bal = sum(r for r in rows)
    msg = f"👥 **মোট ইউজার: {len(rows)} জন** | মোট ব্যালেন্স: **{tot_bal} TK**\n\n"
    for uid, name, phone, bal, plan in rows[:40]:
        msg += f"• `{uid}` ({name} - {phone}) ➔ **{bal} TK** [{plan}]\n"
    bot.reply_to(m, msg, parse_mode="Markdown")

@bot.message_handler(commands=['backup'])
def tg_backup(m):
    if m.from_user.id != ADMIN_ID:
        return
    with open('amarkhata.db', 'rb') as f:
        bot.send_document(ADMIN_ID, f, caption="💾 **AmarKhata Full Database Backup!**", parse_mode="Markdown")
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
        c.execute("UPDATE recharges SET status = 'Success' WHERE id = ?", (rec_id,))
        conn.commit()
        bot.edit_message_text(f"✅ **Recharge Success (#{rec_id})!**\n`{op}` - `{num}` ({amt} TK) কাস্টমারের অ্যাপে Success দেখানো হচ্ছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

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
    threading.Thread(target=silent_10min_checkpoint, daemon=True).start()
    threading.Thread(target=auto_backup_loop, daemon=True).start()
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
