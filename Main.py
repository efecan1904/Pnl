"""Key paneli + Telegram botu.
Ortam değişkenleri: BOT_TOKEN, SECRET_KEY, BASE_URL (ör. https://xxx.onrender.com), DB_PATH
Çalıştır: pip install flask requests waitress && python keybot.py
"""
import os, re, time, json, secrets, sqlite3, threading
import requests
from flask import Flask, request, session, redirect, jsonify, abort, render_template_string
from werkzeug.security import generate_password_hash, check_password_hash

TOKEN = os.environ.get("BOT_TOKEN") or "9255928427:AAE0cuy11eSRrywGnDq1lNRn-tu9SXg-yE4"
BASE = (os.environ.get("BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")
DB = os.environ.get("DB_PATH", "keys.db")
MAX_PANELS = 3
UNITS = {"dk": 60, "s": 3600, "g": 86400, "h": 604800, "a": 2592000}
lock = threading.RLock()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=BASE.startswith("https"))

def q(sql, *args):
    with lock:
        con = sqlite3.connect(DB)
        con.row_factory = sqlite3.Row
        try:
            with con:
                return con.execute(sql, args).fetchall()
        finally:
            con.close()

for s in (
    "CREATE TABLE IF NOT EXISTS panels(slug TEXT PRIMARY KEY, owner INTEGER, pw TEXT)",
    "CREATE TABLE IF NOT EXISTS keys(key TEXT PRIMARY KEY, slug TEXT, dur INTEGER, maxdev INTEGER, expires INTEGER, blocked INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS devices(key TEXT, hwid TEXT, PRIMARY KEY(key, hwid))",
    "CREATE TABLE IF NOT EXISTS logs(slug TEXT, t INTEGER, msg TEXT)",
):
    q(s)

if "ip" not in [c["name"] for c in q("PRAGMA table_info(keys)")]:
    q("ALTER TABLE keys ADD COLUMN ip TEXT")

# ---------- ortak işlemler ----------
def log(slug, msg):
    q("INSERT INTO logs VALUES(?,?,?)", slug, int(time.time()), msg)

def parse_dur(text):
    """30dk, 2s, 1g, 1h (hafta), 1a (ay), sinirsiz"""
    text = text.lower().strip()
    if text in ("sinirsiz", "sınırsız"):
        return None
    m = re.fullmatch(r"(\d{1,5})(dk|s|g|h|a)", text)
    if not m or int(m[1]) == 0:
        raise ValueError("Süre: 30dk, 2s, 1g, 1h, 1a veya sinirsiz")
    return int(m[1]) * UNITS[m[2]]

def make_keys(slug, dur_text, maxdev=1, count=1):
    dur = parse_dur(dur_text)
    maxdev, count = max(1, min(int(maxdev), 1000)), max(1, min(int(count), 50))
    out = []
    for _ in range(count):
        k = f"{slug.upper()}-{secrets.token_hex(8).upper()}"
        q("INSERT INTO keys(key,slug,dur,maxdev) VALUES(?,?,?,?)", k, slug, dur, maxdev)
        out.append(k)
    log(slug, f"{count} key üretildi ({dur_text}, {maxdev} cihaz)")
    return out

def key_action(slug, key, action):
    if not q("SELECT 1 FROM keys WHERE key=? AND slug=?", key, slug):
        return "Key bulunamadı"
    if action == "sil":
        q("DELETE FROM keys WHERE key=?", key)
        q("DELETE FROM devices WHERE key=?", key)
    elif action == "blok":
        q("UPDATE keys SET blocked=1-blocked WHERE key=?", key)
    elif action == "sifirla":
        q("DELETE FROM devices WHERE key=?", key)
        q("UPDATE keys SET ip=NULL WHERE key=?", key)
    else:
        return "Geçersiz işlem"
    log(slug, f"{action}: {key}")
    return "Tamam"

def list_keys(slug):
    now, rows = time.time(), []
    for r in q("SELECT k.*, (SELECT COUNT(*) FROM devices d WHERE d.key=k.key) used FROM keys k WHERE slug=? ORDER BY rowid DESC", slug):
        if r["blocked"]: state = "engelli"
        elif r["expires"] and r["expires"] < now: state = "süresi doldu"
        elif r["expires"]: state = time.strftime("%d.%m.%Y %H:%M UTC", time.gmtime(r["expires"]))
        elif r["dur"] is None: state = "sınırsız"
        else: state = "kullanılmadı"
        rows.append({"key": r["key"], "ip": r["ip"], "on": not r["blocked"] and not (r["expires"] and r["expires"] < now), "state": state, "dev": f'{r["used"]}/{r["maxdev"]}'})
    return rows

# ---------- web ----------
PAGE = """<!doctype html><html lang=tr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{{slug}} VIP panel</title>
<style>
:root{color-scheme:dark;--bg:#0d0b1f;--card:#1a1638;--ink:#f1efff;--mute:#a49fcb;--line:#38306b;--a:#7b5cff;--b:#22c7e8}
*{box-sizing:border-box}body{margin:auto;max-width:560px;padding:20px 14px 90px;background:radial-gradient(circle at top,#2b1f66,var(--bg) 60%) fixed var(--bg);color:var(--ink);font:16px system-ui}
h1{text-align:center;font-size:2.2rem;letter-spacing:2px;margin:12px 0 20px;text-shadow:0 0 18px var(--a)}
h2{font-size:1.05rem;margin:0 0 12px}.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin:14px 0}
input,select,button{width:100%;font:inherit;padding:12px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--ink);margin:5px 0}
button{background:linear-gradient(90deg,var(--a),var(--b));border:0;color:#08061a;font-weight:700;cursor:pointer}
.row{display:flex;gap:8px}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.stats div{text-align:center;margin:0}
.stats b{display:block;font-size:1.7rem;color:var(--b)}small,.mute{color:var(--mute)}
.key{border-top:1px solid var(--line);padding:12px 0;overflow-wrap:anywhere}
nav{position:fixed;left:0;right:0;bottom:0;display:flex;background:var(--card);border-top:1px solid var(--line);padding:8px}
nav a,nav form{flex:1;text-align:center;margin:0}nav a{color:var(--ink);text-decoration:none;padding:12px}nav button{margin:0}
</style>
<h1>{{slug|upper}} VIP</h1>{% if msg %}<div class=card role=status>{{msg}}</div>{% endif %}
{% if not auth %}
<div class=card><h2>Sisteme giriş</h2><form method=post><input type=password name=pw placeholder="Panel şifresi" required><button>🚀 Giriş yap</button></form></div>
{% else %}
<div class=stats><div class=card><b>{{keys|length}}</b>Key</div><div class=card><b>{{keys|selectattr("on")|list|length}}</b>Aktif</div><div class=card><b>{{keys|selectattr("ip")|list|length}}</b>Kilitli IP</div></div>
<div class=card><h2>Key üret</h2><form method=post><input type=hidden name=csrf value="{{csrf}}"><input type=hidden name=action value=uret>
<select name=preset><option value=30dk>Dakikalık (30 dk)</option><option value=1s>Saatlik</option><option value=1g>Günlük</option><option value=1h>Haftalık</option><option value=1a>Aylık</option><option value=sinirsiz>Sınırsız</option><option value="">Özel süre</option></select>
<input name=dur placeholder="Özel süre: 45dk, 3g, 2a">
<div class=row><label>Cihaz<input type=number name=maxdev value=1 min=1 max=1000></label><label>Adet<input type=number name=count value=1 min=1 max=50></label></div>
<button>🔑 Key oluştur</button></form></div>
<div class=card id=keys><h2>Keyler</h2>
{% for k in keys %}<div class=key><b>{{k.key}}</b><br><small>{{k.state}}, cihaz {{k.dev}}, IP: {{k.ip or "henüz yok"}}</small>
<form method=post class=row><input type=hidden name=csrf value="{{csrf}}"><input type=hidden name=key value="{{k.key}}">
<button name=action value=blok>Engelle / aç</button><button name=action value=sifirla>Sıfırla</button><button name=action value=sil>Sil</button></form></div>
{% else %}<p class=mute>Henüz key yok. Yukarıdan oluşturabilirsin.</p>{% endfor %}</div>
<div class=card id=logs><h2>Sistem logları</h2>{% for l in logs %}<div class=key><small>{{l.msg}}</small></div>{% endfor %}</div>
<nav><a href="#keys">🔑 Keyler</a><a href="#logs">📜 Loglar</a><form method=post><input type=hidden name=csrf value="{{csrf}}"><button name=action value=cikis>🚪 Çıkış</button></form></nav>
{% endif %}</html>"""

fails = {}

@app.route("/")
def home():
    return "Panel oluşturmak için Telegram botuna /panel isim yaz."

@app.route("/<slug>", methods=["GET", "POST"])
def panel(slug):
    p = q("SELECT * FROM panels WHERE slug=?", slug)
    if not p:
        abort(404)
    auth = session.get("auth", {}).get(slug) == p[0]["pw"]
    msg = ""
    if request.method == "POST":
        f = request.form
        if not auth:
            recent = [t for t in fails.get(slug, []) if time.time() - t < 300]
            if len(recent) >= 10:
                msg = "Çok fazla deneme. 5 dakika bekle."
            elif check_password_hash(p[0]["pw"], f.get("pw", "")):
                session["auth"] = {**session.get("auth", {}), slug: p[0]["pw"]}
                session.setdefault("csrf", secrets.token_hex(16))
                return redirect(f"/{slug}")
            else:
                fails[slug] = recent + [time.time()]
                msg = "Şifre yanlış."
        elif f.get("csrf") != session.get("csrf"):
            abort(403)
        elif f.get("action") == "cikis":
            session.clear()
            return redirect(f"/{slug}")
        elif f.get("action") == "uret":
            try:
                new = make_keys(slug, f["preset"] or f["dur"], f["maxdev"], f["count"])
                msg = f"{len(new)} key üretildi."
            except ValueError as e:
                msg = str(e)
        else:
            msg = key_action(slug, f.get("key", ""), f.get("action"))
    return render_template_string(
        PAGE, slug=slug, auth=auth, msg=msg, csrf=session.get("csrf"),
        keys=list_keys(slug) if auth else [],
        logs=q("SELECT msg FROM logs WHERE slug=? ORDER BY rowid DESC LIMIT 100", slug) if auth else [])

@app.route("/<slug>/connect", methods=["GET", "POST"])
def connect(slug):
    key = request.values.get("key", "")
    hwid = request.values.get("hwid", "")[:128]
    def no(reason):
        return jsonify(status=False, reason=reason)
    if not key or not hwid:
        return no("key ve hwid gerekli")
    with lock:
        r = q("SELECT * FROM keys WHERE key=? AND slug=?", key, slug)
        if not r: return no("Geçersiz key")
        r = r[0]
        now = int(time.time())
        if r["blocked"]: return no("Key engelli")
        if r["expires"] and r["expires"] < now: return no("Süre doldu")
        ip = request.remote_addr
        if os.environ.get("RENDER") or ip == "127.0.0.1":  # Render / cloudflared
            ip = request.headers.get("CF-Connecting-IP") or ip
        if r["ip"] and r["ip"] != ip: return no("Key başka bir IP'ye kilitli")
        if not q("SELECT 1 FROM devices WHERE key=? AND hwid=?", key, hwid):
            if q("SELECT COUNT(*) c FROM devices WHERE key=?", key)[0]["c"] >= r["maxdev"]:
                return no("Cihaz sınırı dolu")
            q("INSERT INTO devices VALUES(?,?)", key, hwid)
            log(slug, f"Yeni cihaz: {key}")
        q("UPDATE keys SET ip=? WHERE key=?", ip, key)
        expires = r["expires"]
        if r["dur"] and not expires:  # süre ilk girişte başlar
            expires = now + r["dur"]
            q("UPDATE keys SET expires=? WHERE key=?", expires, key)
    return jsonify(status=True, expires=expires)

# ---------- telegram ----------
OWNER = int(os.environ.get("ADMIN_ID") or 9018995687)
for s in (
    "CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS banned(id INTEGER PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS channels(name TEXT PRIMARY KEY)",
):
    q(s)
waiting = {}  # kullanıcı -> sıradaki mesajla ne yapılacak

def has(table, uid):
    return bool(q(f"SELECT 1 FROM {table} WHERE id=?", uid))

def is_admin(uid):
    return uid == OWNER or has("admins", uid)

def tg(method, **data):
    try:
        return requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=data, timeout=40).json()
    except Exception as e:
        print("Telegram hatası:", type(e).__name__)
        return {"ok": False}

def send(chat, text, rows=None):
    data = {"chat_id": chat, "text": text[:4000]}
    if rows:
        data["reply_markup"] = {"inline_keyboard": [
            [{"text": t, ("url" if d.startswith("http") else "callback_data"): d} for t, d in row] for row in rows]}
    return tg("sendMessage", **data)

def missing_channels(uid):
    out = []
    for c in q("SELECT name FROM channels"):
        r = tg("getChatMember", chat_id=c["name"], user_id=uid)
        if not r.get("ok") or r["result"]["status"] in ("left", "kicked"):
            out.append(c["name"])
    return out

def menu(uid):
    rows = [[("➕ Panel aç", "yeni"), ("📂 Panellerim", "paneller")]]
    if is_admin(uid): rows.append([("🛡 Admin paneli", "admin")])
    send(uid, "Ana menü", rows)

def admin_menu(uid):
    rows = [[("📊 İstatistik", "a:stat"), ("📢 Duyuru", "a:duyuru")],
            [("🚫 Banla", "a:ban"), ("✅ Ban kaldır", "a:unban")],
            [("📌 Kanal ekle", "a:kekle"), ("🗑 Kanal çıkar", "a:ksil")]]
    if uid == OWNER:
        rows.append([("👤 Admin ekle", "a:aekle"), ("❌ Admin çıkar", "a:asil")])
    rows.append([("⬅️ Geri", "menu")])
    send(uid, "Admin paneli", rows)

def broadcast(admin, msg_id):
    ok = 0
    for u in q("SELECT id FROM users WHERE id NOT IN (SELECT id FROM banned)"):
        ok += bool(tg("copyMessage", chat_id=u["id"], from_chat_id=admin, message_id=msg_id).get("ok"))
        time.sleep(0.05)
    send(admin, f"Duyuru {ok} kişiye gönderildi.")

def on_input(uid, msg):
    state, text = waiting.pop(uid), msg.get("text", "").strip()
    kind = state[0]
    if kind == "yeni":
        slug = text.lower()
        if not re.fullmatch(r"[a-z0-9]{3,20}", slug): return send(uid, "İsim 3-20 karakter olmalı (a-z, 0-9).")
        if q("SELECT 1 FROM panels WHERE slug=?", slug): return send(uid, "Bu isim alınmış.")
        if q("SELECT COUNT(*) c FROM panels WHERE owner=?", uid)[0]["c"] >= MAX_PANELS: return send(uid, "Panel sınırına ulaştın.")
        pw = secrets.token_urlsafe(10)
        q("INSERT INTO panels VALUES(?,?,?)", slug, uid, generate_password_hash(pw))
        return send(uid, f"Panelin hazır: {BASE}/{slug}\nŞifre: {pw}\nBağlantı: {BASE}/{slug}/connect?key=KEY&hwid=CIHAZ", [[("📂 Panellerim", "paneller")]])
    if kind == "ozel":
        slug = state[1]
        try: return send(uid, "\n".join(make_keys(slug, *text.split()[:3])))
        except (ValueError, TypeError): return send(uid, "Örnek: 45dk 2 5 (süre, cihaz, adet)")
    if not is_admin(uid): return
    if kind == "duyuru":
        threading.Thread(target=broadcast, args=(uid, msg["message_id"]), daemon=True).start()
        return send(uid, "Duyuru gönderiliyor...")
    if kind == "kekle":
        if not re.fullmatch(r"@\w{4,32}", text): return send(uid, "@kanaladi şeklinde yaz.")
        me = tg("getMe").get("result", {}).get("id")
        r = tg("getChatMember", chat_id=text, user_id=me)
        if r.get("result", {}).get("status") != "administrator": return send(uid, "Önce botu o kanalda yönetici yap.")
        q("INSERT OR IGNORE INTO channels VALUES(?)", text)
    else:
        if not text.isdigit(): return send(uid, "Sayısal Telegram ID gönder.")
        target = int(text)
        if kind in ("aekle", "asil"):
            if uid != OWNER: return
            q("INSERT OR IGNORE INTO admins VALUES(?)" if kind == "aekle" else "DELETE FROM admins WHERE id=?", target)
        elif kind == "ban":
            if is_admin(target): return send(uid, "Admin banlanamaz. Önce adminlikten çıkar.")
            q("INSERT OR IGNORE INTO banned VALUES(?)", target)
        elif kind == "unban":
            q("DELETE FROM banned WHERE id=?", target)
    send(uid, "Tamam ✅")
    admin_menu(uid)

def on_button(uid, data):
    waiting.pop(uid, None)
    p = data.split(":")
    if data in ("menu", "kontrol"): return menu(uid)
    if data == "yeni":
        waiting[uid] = ("yeni",)
        return send(uid, "Panel ismini yaz:")
    if data == "paneller":
        rows = [[(r["slug"], f"p:{r['slug']}")] for r in q("SELECT slug FROM panels WHERE owner=?", uid)]
        return send(uid, "Panellerin" if rows else "Henüz panelin yok.", rows + [[("⬅️ Geri", "menu")]])
    if data == "admin" or p[0] == "a":
        if not is_admin(uid): return
        if data == "admin": return admin_menu(uid)
        act = p[1]
        if act == "stat":
            n = lambda t: q(f"SELECT COUNT(*) c FROM {t}")[0]["c"]
            return send(uid, "\n".join(f"{label}: {n(t)}" for label, t in (
                ("Kullanıcı", "users"), ("Panel", "panels"), ("Key", "keys"), ("Cihaz", "devices"),
                ("Admin (sen hariç)", "admins"), ("Banlı", "banned"), ("Zorunlu kanal", "channels"))),
                [[("⬅️ Geri", "admin")]])
        if act == "ksil":
            rows = [[(c["name"], f"a:kdel:{c['name']}")] for c in q("SELECT name FROM channels")]
            return send(uid, "Çıkarılacak kanal" if rows else "Kanal yok.", rows + [[("⬅️ Geri", "admin")]])
        if act == "kdel":
            q("DELETE FROM channels WHERE name=?", p[2])
            return admin_menu(uid)
        if act in ("aekle", "asil") and uid != OWNER: return
        waiting[uid] = (act,)
        ask = {"duyuru": "Duyuru mesajını gönder:", "kekle": "Kanalı @kanaladi şeklinde yaz:"}
        return send(uid, ask.get(act, "Kullanıcının Telegram ID'sini yaz:"), [[("İptal", "admin")]])
    if len(p) < 2: return
    # panel butonları: sadece sahibi
    slug = p[1]
    if not q("SELECT 1 FROM panels WHERE slug=? AND owner=?", slug, uid): return
    if p[0] == "p":
        return send(uid, f"{BASE}/{slug}", [[("🔑 Key üret", f"d:{slug}"), ("📋 Key'ler", f"l:{slug}")],
                                             [("🔒 Yeni şifre", f"s:{slug}"), ("⬅️ Geri", "paneller")]])
    if p[0] == "s":
        pw = secrets.token_urlsafe(10)
        q("UPDATE panels SET pw=? WHERE slug=?", generate_password_hash(pw), slug)
        return send(uid, f"Yeni şifre: {pw}")
    if p[0] == "d":
        opts = [("Dakikalık", "30dk"), ("Saatlik", "1s"), ("Günlük", "1g"), ("Haftalık", "1h"), ("Aylık", "1a"), ("Sınırsız", "sinirsiz")]
        rows = [[(t, f"c:{slug}:{d}") for t, d in opts[i:i+2]] for i in range(0, 6, 2)]
        return send(uid, "Süre seç", rows + [[("✏️ Özel", f"o:{slug}")]])
    if p[0] == "o":
        waiting[uid] = ("ozel", slug)
        return send(uid, "Süre, cihaz, adet yaz. Örnek: 45dk 2 5")
    if p[0] == "c":
        return send(uid, "Cihaz sınırı", [[(str(n), f"n:{slug}:{p[2]}:{n}") for n in (1, 2, 5, 10, 100)]])
    if p[0] == "n":
        return send(uid, "Kaç key?", [[(str(n), f"u:{slug}:{p[2]}:{p[3]}:{n}") for n in (1, 5, 10, 25)]])
    if p[0] == "u":
        return send(uid, "\n".join(make_keys(slug, p[2], p[3], p[4])), [[("⬅️ Panel", f"p:{slug}")]])
    if p[0] == "l":
        rows = [[(f"{k['key'][-8:]} | {k['state']} | {k['dev']}", f"k:{slug}:{k['key']}")] for k in list_keys(slug)[:20]]
        return send(uid, "Son 20 key (tamamı web panelde)" if rows else "Key yok.", rows + [[("⬅️ Geri", f"p:{slug}")]])
    if p[0] == "k":
        return send(uid, p[2], [[("Engelle/aç", f"x:{slug}:{p[2]}:blok"), ("Cihaz sıfırla", f"x:{slug}:{p[2]}:sifirla")],
                                [("Sil", f"x:{slug}:{p[2]}:sil"), ("⬅️ Geri", f"l:{slug}")]])
    if p[0] == "x":
        return send(uid, key_action(slug, p[2], p[3]), [[("⬅️ Key'ler", f"l:{slug}")]])

def handle(update):
    cb = update.get("callback_query")
    msg = cb["message"] if cb else update.get("message")
    if not msg or msg["chat"]["type"] != "private": return
    uid = msg["chat"]["id"]
    if cb: tg("answerCallbackQuery", callback_query_id=cb["id"])
    q("INSERT OR IGNORE INTO users VALUES(?)", uid)
    if has("banned", uid): return send(uid, "Banlandın.")
    if msg.get("text") == "/id" and not cb: return send(uid, f"ID'n: {uid}")
    if not is_admin(uid):
        miss = missing_channels(uid)
        if miss:
            rows = [[(c, f"https://t.me/{c[1:]}")] for c in miss]
            return send(uid, "Devam etmek için kanallara katıl:", rows + [[("✅ Katıldım", "kontrol")]])
    if cb: return on_button(uid, cb["data"])
    if msg.get("text", "").startswith("/"):
        waiting.pop(uid, None)
        return menu(uid)
    if uid in waiting: return on_input(uid, msg)
    menu(uid)

def bot():
    offset = 0
    while True:
        res = tg("getUpdates", offset=offset, timeout=30)
        if not res.get("ok"):
            time.sleep(5)
            continue
        for u in res["result"]:
            offset = u["update_id"] + 1
            try: handle(u)
            except Exception as e: print("Bot hatası:", type(e).__name__)

# banlanan kullanıcının panelleri de kapanır
@app.before_request
def block_banned():
    slug = (request.view_args or {}).get("slug")
    if slug and q("SELECT 1 FROM panels p JOIN banned b ON b.id=p.owner WHERE p.slug=?", slug):
        abort(403)

def keep_awake(url):
    while True:
        time.sleep(300)
        try: requests.get(url, timeout=30)
        except Exception: print("Uyanık tutma isteği başarısız")

if __name__ == "__main__":
    from waitress import serve
    if os.environ.get("RENDER_EXTERNAL_URL"):
        threading.Thread(target=keep_awake, args=(os.environ["RENDER_EXTERNAL_URL"],), daemon=True).start()
    if TOKEN: threading.Thread(target=bot, daemon=True).start()
    else: print("BOT_TOKEN yok, sadece web çalışıyor.")
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)),
          trusted_proxy="127.0.0.1", trusted_proxy_headers={"x-forwarded-for"})
