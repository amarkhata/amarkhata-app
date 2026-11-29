import os, threading, sqlite3, math, time, random, string
from flask import Flask, render_template, request, jsonify
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# ================= আপনার টেলিগ্রাম বট তথ্য =================
BOT_TOKEN = "9055363036:AAFyjBS8mXGBUjwtme8Scs95VodDZYqIdjw"
ADMIN_ID = 7086003511
# ========================================================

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

c.execute('''CREATE TABLE IF NOT EXISTS recharges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    operator TEXT,
    number TEXT,
    amount INTEGER,
    status TEXT DEFAULT 'Processing',
    created_at TEXT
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

conn.commit()

def gen_uid():
    while True:
        uid = "AK" + "".join(random.choices(string.digits, k=6))
        c.execute("SELECT user_id FROM users WHERE user_id = ?", (uid,))
        if not c.fetchone():
            return uid

def get_user_bal(uid):
    c.execute("SELECT balance FROM users WHERE user_id = ?", (uid,))
    row = c.fetchone()
    return row[0] if row else 0.0

def check_plan_active(uid):
    c.execute("SELECT plan, plan_expiry FROM users WHERE user_id = ?", (uid,))
    row = c.fetchone()
    if not row:
        return "Free", 0
    plan, exp = row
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

    c.execute("SELECT user_id, name, phone, balance, plan, plan_expiry FROM users WHERE phone = ?", (phone,))
    existing = c.fetchone()

    if mode == "register":
        if existing:
            return jsonify({"ok": False, "msg": "এই নম্বরে আগেই অ্যাকাউন্ট খোলা আছে! লগইন করুন।"})
        uid = gen_uid()
        now_s = time.strftime("%Y-%m-%d %H:%M")
        c.execute("INSERT INTO users (user_id, name, phone, pin, balance, plan, plan_expiry, created_at) VALUES (?, ?, ?, ?, 0, 'Free', 0, ?)", (uid, name, phone, pin, now_s))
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
        c.execute("SELECT pin FROM users WHERE phone = ?", (phone,))
        if c.fetchone()[0] != pin:
            return jsonify({"ok": False, "msg": "ভুল PIN দিয়েছেন!"})
        return jsonify({"ok": True, "user_id": existing[0]})

@app.route('/api/dashboard/<uid>')
def api_dashboard(uid):
    c.execute("SELECT user_id, name, phone, balance FROM users WHERE user_id = ?", (uid,))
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

    c.execute("SELECT id, operator, number, amount, status, created_at FROM recharges WHERE user_id = ? ORDER BY id DESC LIMIT 15", (uid,))
    recharges = [{"id": r[0], "op": r[1], "num": r[2], "amt": r[3], "status": r[4], "date": r[5]} for r in c.fetchall()]

    return jsonify({
        "ok": True,
        "user": {"id": u[0], "name": u[1], "phone": u[2], "balance": u[3], "plan": plan, "expiry": exp_str},
        "businesses": biz_list,
        "active_biz": active_biz,
        "parties": parties,
        "total_pabo": total_pabo,
        "total_debo": total_debo,
        "cash_bal": cash_bal,
        "cash_logs": cash_logs,
        "recharges": recharges
    })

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
        return jsonify({"ok": False, "msg": "মাসিক প্ল্যানে সর্বোচ্চ ৩টি ব্যবসা যোগ করা যায়! বাৎসরিক প্ল্যানে আনলিমিটেড।"})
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
    c.execute("SELECT tx_type, amount, note, created_at FROM transactions WHERE party_id = ? ORDER BY id DESC LIMIT 30", (pid,))
    logs = [{"type": r[0], "amount": r[1], "note": r[2], "date": r[3]} for r in c.fetchall()]
    return jsonify({"ok": True, "logs": logs})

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

    rates = {"bKash Merchant": 0.015, "Nagad Personal": 0.013, "Rocket Personal": 0.015, "Bangla QR": 0.005}
    rate = rates.get(method, 0.015)
    fee = round(base_amt * rate, 2)
    total_paid = round(base_amt + fee, 2)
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
        f"💰 **নতুন Add Money রিকোয়েস্ট (AmarKhata)!**\n"
        f"• User ID: `{uid}`\n"
        f"• মাধ্যম: **{method}**\n"
        f"• মূল ব্যালেন্স: **{base_amt} TK**\n"
        f"• চার্জ: **{fee} TK** | মোট পাঠানো: **{total_paid} TK**\n"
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

    if len(num) != 11 or not num.isdigit() or amt < 10:
        return jsonify({"ok": False, "msg": "১১ ডিজিটের সঠিক মোবাইল নম্বর ও সর্বনিম্ন ১০ টাকা দিন!"})

    bal = get_user_bal(uid)
    if bal < amt:
        return jsonify({"ok": False, "msg": "ওয়ালেটে পর্যাপ্ত ব্যালেন্স নেই! আগে Add Money করুন।"})

    now_s = time.strftime("%d %b %I:%M %p")
    c.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amt, uid))
    c.execute("INSERT INTO recharges (user_id, operator, number, amount, status, created_at) VALUES (?, ?, ?, ?, 'Processing', ?)", (uid, op, num, amt, now_s))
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
    plans = {
        "monthly": ("Monthly Gold", 50, 30 * 86400),
        "yearly": ("Yearly Gold", 450, 365 * 86400)
    }
    if tier not in plans:
        return jsonify({"ok": False, "msg": "ভুল প্যাকেজ!"})

    pname, price, duration = plans[tier]
    bal = get_user_bal(uid)
    if bal < price:
        return jsonify({"ok": False, "msg": f"পর্যাপ্ত ব্যালেন্স নেই! এই প্যাকেজের জন্য {price}৳ প্রয়োজন।"})

    _, cur_exp = check_plan_active(uid)
    base_time = cur_exp if cur_exp > int(time.time()) else int(time.time())
    new_exp = base_time + duration

    c.execute("UPDATE users SET balance = balance - ?, plan = ?, plan_expiry = ? WHERE user_id = ?", (price, pname, new_exp, uid))
    conn.commit()
    try:
        bot.send_message(ADMIN_ID, f"👑 **সাবস্ক্রিপশন বিক্রি হয়েছে!**\n• User ID: `{uid}`\n• প্যাকেজ: **{pname}** ({price} TK)", parse_mode="Markdown")
    except Exception:
        pass
    return jsonify({"ok": True, "msg": f"অভিনন্দন! আপনার {pname} সাবস্ক্রিপশন চালু হয়েছে।"})
@bot.message_handler(commands=['start', 'admin'])
def tg_admin_panel(m):
    if m.from_user.id != ADMIN_ID:
        bot.reply_to(m, "স্বাগতম! আপনার AmarKhata ওয়ালেট ব্যালেন্স চেক বা রিচার্জ করতে আমাদের অ্যাপ ব্যবহার করুন।")
        return
    msg = (
        "👑 **AmarKhata অ্যাডমিন ওয়ালেট কন্ট্রোল প্যানেল:**\n\n"
        "📌 **সব কমান্ডসমূহ:**\n"
        "1️⃣ ইউজার ব্যালেন্স চেক: `/balance USER_ID` (যেমন: `/balance AK123456`)\n"
        "2️⃣ ব্যালেন্স যোগ: `/addbalance USER_ID AMOUNT`\n"
        "3️⃣ ব্যালেন্স বিয়োগ: `/cutbalance USER_ID AMOUNT`\n"
        "4️⃣ সব ইউজার ও ব্যালেন্স: `/users`\n"
        "5️⃣ ডাটাবেস ব্যাকআপ: `/backup`"
    )
    bot.reply_to(m, msg, parse_mode="Markdown")

@bot.message_handler(commands=['balance'])
def tg_check_bal(m):
    if m.from_user.id != ADMIN_ID:
        return
    try:
        _, uid = m.text.strip().split()
        uid = uid.upper().strip()
        c.execute("SELECT name, phone, balance, plan FROM users WHERE user_id = ?", (uid,))
        row = c.fetchone()
        if not row:
            bot.reply_to(m, "❌ এই User ID খুঁজে পাওয়া যায়নি!")
            return
        bot.reply_to(m, f"👤 নাম: **{row[0]}** (`{uid}`)\n📞 ফোন: `{row[1]}`\n👑 প্ল্যান: **{row[3]}**\n💳 ব্যালেন্স: **{row[2]} TK**", parse_mode="Markdown")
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
    tot_bal = sum(r[3] for r in rows)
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

    if data.startswith("dep_app_"):
        dep_id = int(data.split("_")[2])
        c.execute("SELECT user_id, base_amount, status FROM deposits WHERE id = ?", (dep_id,))
        row = c.fetchone()
        if not row or row[2] != "Pending":
            bot.edit_message_text("⚠️ এই রিকোয়েস্টটি আগেই প্রসেস করা হয়েছে।", ADMIN_ID, call.message.message_id)
            return
        uid, amt, _ = row
        c.execute("UPDATE deposits SET status = 'Approved' WHERE id = ?", (dep_id,))
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, uid))
        conn.commit()
        bot.edit_message_text(f"✅ **Approved!** `{uid}` এর ওয়ালেটে **{amt} TK** যোগ করা হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("dep_rej_"):
        dep_id = int(data.split("_")[2])
        c.execute("UPDATE deposits SET status = 'Rejected' WHERE id = ? AND status = 'Pending'", (dep_id,))
        conn.commit()
        bot.edit_message_text("❌ ডিপোজিট রিকোয়েস্ট বাতিল করা হয়েছে।", ADMIN_ID, call.message.message_id)

    elif data.startswith("rec_ok_"):
        rec_id = int(data.split("_")[2])
        c.execute("SELECT user_id, operator, number, amount, status FROM recharges WHERE id = ?", (rec_id,))
        row = c.fetchone()
        if not row or row[4] != "Processing":
            bot.edit_message_text("⚠️ এই রিচার্জ অর্ডারটি আগেই আপডেট করা হয়েছে।", ADMIN_ID, call.message.message_id)
            return
        uid, op, num, amt, _ = row
        c.execute("UPDATE recharges SET status = 'Success' WHERE id = ?", (rec_id,))
        conn.commit()
        bot.edit_message_text(f"✅ **Recharge Success (#{rec_id})!**\n`{op}` - `{num}` ({amt} TK) কাস্টমারের অ্যাপে Success দেখানো হচ্ছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

    elif data.startswith("rec_no_"):
        rec_id = int(data.split("_")[2])
        c.execute("SELECT user_id, amount, status FROM recharges WHERE id = ?", (rec_id,))
        row = c.fetchone()
        if not row or row[2] != "Processing":
            bot.edit_message_text("⚠️ এই রিচার্জ অর্ডারটি আগেই আপডেট করা হয়েছে।", ADMIN_ID, call.message.message_id)
            return
        uid, amt, _ = row
        c.execute("UPDATE recharges SET status = 'Cancelled' WHERE id = ?", (rec_id,))
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, uid))
        conn.commit()
        bot.edit_message_text(f"❌ **Cancelled & Refunded!** `{uid}` কে **{amt} TK** ফেরত দেওয়া হয়েছে।", ADMIN_ID, call.message.message_id, parse_mode="Markdown")

def run_bot():
    bot.infinity_polling(skip_pending=True)

if __name__ == "__main__":
    threading.Thread(target=run_bot, daemon=True).start()
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
