import os, json, time, hmac, secrets, string
from datetime import datetime, timedelta, timezone
from flask import Flask, request, jsonify, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix
import firebase_admin
from firebase_admin import credentials, firestore
from google.api_core.exceptions import AlreadyExists

ADMIN_KEY = os.environ["ADMIN_KEY"]      # sirf dashboard / generate
API_SECRET = os.environ["API_SECRET"]    # app/code se verify

# Firebase: service account JSON (env var), ya local file
sa = os.environ.get("FIREBASE_SERVICE_ACCOUNT")
cred = credentials.Certificate(json.loads(sa) if sa else "serviceAccountKey.json")
firebase_admin.initialize_app(cred)
db = firestore.client()
KEYS = db.collection("keys")

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

hits, fails = {}, {}
last_cleanup = 0

def now():
    return datetime.now(timezone.utc)

def ip():
    return request.headers.get("CF-Connecting-IP") or request.remote_addr

def recent(store, key, window):
    store[key] = [t for t in store.get(key, []) if t > time.time() - window]
    return store[key]

def err(msg, code=400):
    return jsonify(success=False, message=msg), code

def cleanup():
    """Expiry ke 7 din baad key delete."""
    q = KEYS.where("expires_at", "<", now() - timedelta(days=7)).limit(400)
    for doc in q.stream():
        doc.reference.delete()

@app.before_request
def guard():
    global last_cleanup
    if len(hits) > 5000: hits.clear()
    h = recent(hits, ip(), 60)
    if len(h) >= 60: return err("Too many requests", 429)
    h.append(time.time())
    if len(recent(fails, ip(), 600)) >= 10:
        return err("Blocked for 10 minutes", 429)
    # Dashboard par basic bot filter (API par nahi, warna apps block ho jayenge)
    ua = (request.user_agent.string or "").lower()
    if request.path == "/" and (not ua or any(b in ua for b in ("bot", "crawl", "spider", "curl", "wget", "python"))):
        return err("Forbidden", 403)
    if time.time() - last_cleanup > 3600:
        last_cleanup = time.time()
        try: cleanup()
        except Exception as e: app.logger.warning("cleanup failed: %s", e)

@app.after_request
def headers(r):
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    return r

def authed(given, expected):
    if hmac.compare_digest((given or "").encode(), expected.encode()):
        return True
    fails.setdefault(ip(), []).append(time.time())
    return False

def data():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else request.values.to_dict()

def public(k, d):
    exp = d["expires_at"]
    status = "expired" if exp <= now() else "used" if d["devices"] else "active"
    return dict(key=k, user=d["user"], max_devices=d["max_devices"], devices=d["devices"],
                expires_at=exp.isoformat(), status=status)

@app.get("/")
def home():
    return send_from_directory(app.root_path, "index.html")

@app.route("/ggenpro-sumit", methods=["GET", "POST"])
@app.route("/ggenpro-sumit/<secret>", methods=["GET", "POST"])
def generate(secret=None):
    if not authed(secret or request.headers.get("X-Admin-Key"), ADMIN_KEY):
        return err("Unauthorized", 401)
    d = data()
    try:
        qty = int(d.get("quantity", 1))
        devices = int(d.get("devices", 1))
        hours = float(d.get("hours", 24))
        assert 1 <= qty <= 100 and 1 <= devices <= 1000 and 0 < hours <= 87600
    except (ValueError, TypeError, AssertionError):
        return err("quantity 1-100, devices 1-1000, hours 1-87600")
    out = []
    while len(out) < qty:
        key = "SUMIT-%s-%s" % ("".join(secrets.choice(string.ascii_uppercase) for _ in range(4)),
                               "".join(secrets.choice(string.digits) for _ in range(4)))
        doc = dict(user=str(d.get("user", ""))[:40], max_devices=devices, devices=[],
                   created_at=now(), expires_at=now() + timedelta(hours=hours))
        try:
            KEYS.document(key).create(doc)
            out.append(key)
        except AlreadyExists:
            pass
    return jsonify(success=True, keys=out)

@firestore.transactional
def claim(tx, ref, device):
    snap = ref.get(transaction=tx)
    if not snap.exists: return "Invalid key", None
    d = snap.to_dict()
    if d["expires_at"] <= now(): return "Key expired", None
    if device not in d["devices"]:
        if len(d["devices"]) >= d["max_devices"]: return "Device limit reached", None
        d["devices"].append(device)
        tx.update(ref, {"devices": d["devices"]})
    return None, d

@app.route("/verifyyy-sumit", methods=["GET", "POST"])
@app.route("/verifyyy-sumit/<secret>", methods=["GET", "POST"])
def verify(secret=None):
    if not authed(secret or request.headers.get("X-Api-Secret"), API_SECRET):
        return err("Unauthorized", 401)
    d = data()
    key = str(d.get("key", "")).strip().upper()
    device = str(d.get("device", "")).strip()[:100]
    if not key or "/" in key or len(key) > 30 or not device:
        return err("key and device required")
    msg, doc = claim(db.transaction(), KEYS.document(key), device)
    if msg:
        return err(msg, 403)
    return jsonify(success=True, message="Key valid", user=doc["user"],
                   expires_at=doc["expires_at"].isoformat(),
                   seconds_left=int((doc["expires_at"] - now()).total_seconds()))

# ---------- Dashboard admin APIs ----------
def admin_ok():
    return authed(request.headers.get("X-Admin-Key"), ADMIN_KEY)

@app.get("/admin/keys")
def list_keys():
    if not admin_ok(): return err("Wrong admin key", 401)
    docs = KEYS.order_by("created_at", direction=firestore.Query.DESCENDING).limit(500).stream()
    return jsonify(success=True, api_secret=API_SECRET, keys=[public(x.id, x.to_dict()) for x in docs])

@app.route("/admin/keys/<key>", methods=["PATCH", "DELETE"])
def change_key(key):
    if not admin_ok(): return err("Wrong admin key", 401)
    ref = KEYS.document(key)
    snap = ref.get()
    if not snap.exists: return err("Key not found", 404)
    if request.method == "DELETE":
        ref.delete()
        return jsonify(success=True)
    d, up = data(), {}
    try:
        if "user" in d: up["user"] = str(d["user"])[:40]
        if "devices" in d: up["max_devices"] = max(1, min(1000, int(d["devices"])))
        if d.get("hours"):  # abhi se naya expiry
            up["expires_at"] = now() + timedelta(hours=max(0, min(87600, float(d["hours"]))))
        if d.get("reset"): up["devices"] = []
    except (ValueError, TypeError, OverflowError):
        return err("Invalid value")
    if up: ref.update(up)
    return jsonify(success=True)

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))
