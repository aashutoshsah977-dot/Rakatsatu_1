"""RAKTSETU - blood donation network (Flask + SQLite). Run: python app.py"""
import hashlib, hmac, json, os, math, re, secrets, sqlite3
from datetime import date, timedelta
from functools import wraps
from flask import Flask, g, render_template, request, redirect, url_for, session, flash, abort
from markupsafe import Markup
from urllib.error import URLError
from urllib.request import Request, urlopen
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
DB = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "raktsetu.db"))
GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
RADIUS = {"Critical": 25, "Urgent": 15, "Normal": 10}
HERE = os.path.dirname(__file__)

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB); g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db
@app.teardown_appcontext
def _close(_): d = g.pop("db", None); d and d.close()
def q(s, a=()): return db().execute(s, a).fetchall()
def q1(s, a=()): return db().execute(s, a).fetchone()
def ex(s, a=()):
    c = db().execute(s, a); db().commit(); return c.lastrowid
def log(action): ex("INSERT INTO audit_logs(user_id,action) VALUES(?,?)", (session.get("uid"), action))
def num(x, d): 
    try: return float(x)
    except (TypeError, ValueError): return d
def dist(a, b):
    r = math.pi / 180; dx = (b["lng"] - a["lng"]) * r * math.cos(a["lat"] * r); dy = (b["lat"] - a["lat"]) * r
    return math.hypot(dx, dy) * 6371

def valid_coords(lat, lng):
    return math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180

def phone_for_msg91(phone):
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) == 10:
        return "91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return digits
    return None

def nearby_donors(blood_group, location, radius_km):
    cutoff = (date.today() - timedelta(days=90)).isoformat()
    candidates = q("""SELECT u.* FROM users u JOIN donor_profiles p ON p.user_id=u.id
      WHERE p.blood_group=? AND p.opt_in=1 AND p.available=1
      AND (p.last_donation IS NULL OR p.last_donation<=?)""", (blood_group, cutoff))
    matches = []
    for donor in candidates:
        distance = dist(location, donor)
        if distance <= radius_km:
            matches.append((donor, distance))
    return matches

def send_msg91_alert(donors, blood_group, units, urgency, radius_km, location, next_step):
    phones = []
    for donor, _ in donors:
        phone = phone_for_msg91(donor["phone"])
        if phone and phone not in phones:
            phones.append(phone)
        if len(phones) >= 100:
            break
    if not phones:
        return "no_recipients", 0

    auth_key = os.environ.get("MSG91_AUTH_KEY")
    template_id = os.environ.get("MSG91_TEMPLATE_ID")
    if not auth_key or not template_id:
        return "not_configured", len(phones)

    map_url = f"https://maps.google.com/?q={location['lat']:.5f},{location['lng']:.5f}"
    variables = {
        "VAR1": blood_group,
        "VAR2": str(units),
        "VAR3": urgency,
        "VAR4": str(int(radius_km)),
        "VAR5": map_url,
        "VAR6": next_step,
    }
    payload = {
        "template_id": template_id,
        "short_url": "0",
        "recipients": [{"mobiles": phone, **variables} for phone in phones],
    }
    req = Request(
        "https://control.msg91.com/api/v5/flow/",
        data=json.dumps(payload).encode("utf-8"),
        headers={"authkey": auth_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not isinstance(result, dict) or str(result.get("type", "")).lower() != "success":
            raise RuntimeError("MSG91 rejected the alert request.")
    except (URLError, TimeoutError, ValueError, RuntimeError):
        app.logger.exception("MSG91 could not accept an emergency notification")
        return "failed", len(phones)
    return "submitted", len(phones)

@app.context_processor
def inject():
    session.setdefault("csrf", secrets.token_hex(16))
    return dict(csrf=Markup(f'<input type="hidden" name="csrf" value="{session["csrf"]}">'), GROUPS=GROUPS, role=session.get("role"))
@app.before_request
def csrf_check():
    if request.method == "POST" and request.form.get("csrf") != session.get("csrf"): abort(400)

def me(): return q1("SELECT * FROM users WHERE id=?", (session["uid"],))
def need(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if "uid" not in session: return redirect(url_for("login"))
            if roles and session["role"] not in roles: abort(403)
            return f(*a, **k)
        return w
    return deco

# ---------- public ----------
@app.route("/")
def index():
    grp = request.args.get("group", "")
    here = {"lat": 13.0007, "lng": 77.696}
    banks = q("""SELECT u.*,o.address,o.hours,GROUP_CONCAT(i.blood_group||':'||(i.units-i.reserved),' ') stock
      FROM users u JOIN org_profiles o ON o.user_id=u.id JOIN inventory i ON i.bank_id=u.id
      WHERE u.role='bank' AND u.verified=1 AND i.units-i.reserved>0 AND (?='' OR i.blood_group=?) GROUP BY u.id""", (grp, grp))
    banks = sorted(({**dict(b), "d": dist(here, b)} for b in banks), key=lambda x: x["d"])
    reqs = q("""SELECT r.*,u.name hospital FROM blood_requests r JOIN users u ON u.id=r.hospital_id
      WHERE r.status IN('Pending','Responses received','Partially fulfilled') ORDER BY r.id DESC LIMIT 6""")
    facilities = [dict(f) for f in q("""SELECT u.id,u.role,u.name,u.lat,u.lng,o.address,o.city
      FROM users u JOIN org_profiles o ON o.user_id=u.id
      WHERE u.role IN('hospital','bank') AND u.verified=1 ORDER BY u.role,u.name""")]
    return render_template("index.html", banks=banks, reqs=reqs, grp=grp, facilities=facilities)

@app.route("/alert/new", methods=["POST"])
def emergency_alert():
    f = request.form
    group = f.get("blood_group")
    urgency = f.get("urgency")
    try:
        units = int(f.get("units", ""))
        lat, lng = float(f.get("lat", "")), float(f.get("lng", ""))
    except (TypeError, ValueError):
        abort(400)
    if group not in GROUPS or urgency not in RADIUS or not 1 <= units <= 50 or not valid_coords(lat, lng):
        abort(400)

    contact = ""
    if f.get("contact_phone", "").strip():
        if f.get("share_contact") != "yes":
            abort(400)
        contact = phone_for_msg91(f.get("contact_phone"))
        if not contact:
            flash("Enter a valid 10-digit Indian mobile number to share as a callback.")
            return redirect(url_for("index", _anchor="emergency"))

    ip = request.remote_addr or "unknown"
    fingerprint = hmac.new(app.secret_key.encode("utf-8"), ip.encode("utf-8"), hashlib.sha256).hexdigest()
    conn = db()
    conn.execute("BEGIN IMMEDIATE")
    if conn.execute("""SELECT 1 FROM emergency_alerts WHERE requester_fingerprint=?
                       AND created_at >= datetime('now','-15 minutes')""", (fingerprint,)).fetchone():
        conn.rollback()
        flash("Please wait 15 minutes before raising another emergency alert.")
        return redirect(url_for("index", _anchor="emergency"))

    cursor = conn.execute("""INSERT INTO emergency_alerts
      (blood_group,units,urgency,note,lat,lng,contact_phone,requester_fingerprint)
      VALUES(?,?,?,?,?,?,?,?)""",
      (group, units, urgency, f.get("note", "").strip()[:200], lat, lng, contact, fingerprint))
    alert_id = cursor.lastrowid
    conn.commit()

    location = {"lat": lat, "lng": lng}
    donors = nearby_donors(group, location, RADIUS[urgency])
    next_step = f"Callback +{contact}" if contact else "Contact your local blood bank"
    sms_status, sms_count = send_msg91_alert(
        donors, group, units, urgency, RADIUS[urgency], location, next_step)
    ex("UPDATE emergency_alerts SET sms_status=? WHERE id=?", (sms_status, alert_id))
    if sms_status == "submitted":
        flash(f"Emergency alert published; MSG91 accepted SMS for {sms_count} nearby opted-in donor(s).")
    elif sms_status == "not_configured":
        flash("Emergency alert saved, but SMS is not configured on this server.")
    elif sms_status == "failed":
        flash("Emergency alert saved, but MSG91 could not accept the SMS request. Check server logs.")
    else:
        flash("Emergency alert saved, but no nearby opted-in donors with valid phone numbers were found.")
    return redirect(url_for("index", _anchor="emergency"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        role = f.get("role")
        name = f.get("name", "").strip()
        email = f.get("email", "").strip().lower()
        password = f.get("password", "")
        if role not in ("donor", "hospital", "bank") or not name:
            flash("Choose an account type and enter a name.")
            return redirect(url_for("register"))
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Enter a valid email address.")
            return redirect(url_for("register"))
        if len(password) < 8:
            flash("Password must be at least 8 characters.")
            return redirect(url_for("register"))
        if role == "donor" and f.get("blood_group") not in GROUPS:
            flash("Choose a valid blood group.")
            return redirect(url_for("register"))

        try:
            lat = float(f.get("lat") or 12.97)
            lng = float(f.get("lng") or 77.59)
        except (TypeError, ValueError):
            flash("Enter valid latitude and longitude.")
            return redirect(url_for("register"))
        if not valid_coords(lat, lng):
            flash("Latitude must be between -90 and 90, and longitude between -180 and 180.")
            return redirect(url_for("register"))

        conn = db()
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            conn.rollback()
            flash("Email already registered. Sign in or use a different email.")
            return redirect(url_for("register"))
        try:
            cursor = conn.execute(
                "INSERT INTO users(email,password_hash,role,name,phone,lat,lng) VALUES(?,?,?,?,?,?,?)",
                (email, generate_password_hash(password), role, name, f.get("phone"), lat, lng))
            uid = cursor.lastrowid
            if role == "donor":
                conn.execute("INSERT INTO donor_profiles(user_id,blood_group) VALUES(?,?)",
                             (uid, f["blood_group"]))
            else:
                conn.execute("INSERT INTO org_profiles(user_id,reg_no,address,city,hours) VALUES(?,?,?,?,?)",
                             (uid, f.get("reg_no"), f.get("address"), f.get("city"), f.get("hours")))
                if role == "bank":
                    conn.executemany("INSERT INTO inventory(bank_id,blood_group) VALUES(?,?)",
                                     [(uid, group) for group in GROUPS])
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            flash("This account could not be created. Check the details or use another email.")
            return redirect(url_for("register"))
        flash("Account created. Hospitals and blood banks need admin verification before going live."); return redirect(url_for("login"))
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        u = q1("SELECT * FROM users WHERE email=?", (email,))
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            session.clear(); session.update(uid=u["id"], role=u["role"], csrf=secrets.token_hex(16)); log("login")
            return redirect(url_for("dashboard"))
        flash("Email or password is incorrect. Check your details and try again.")
        return render_template("login.html", email=email)
    return render_template("login.html", email="")

@app.route("/logout", methods=["POST"])
def logout(): session.clear(); return redirect(url_for("index"))

# ---------- dashboards ----------
def inbox(uid):
    return q("""SELECT n.distance_km,r.id rid,r.code,r.blood_group,r.units,r.fulfilled_units,r.urgency,r.component,r.note,h.name hospital,
      (SELECT status FROM responses WHERE request_id=r.id AND responder_id=?) mine
      FROM notifications n JOIN blood_requests r ON r.id=n.request_id JOIN users h ON h.id=r.hospital_id
      WHERE n.user_id=? AND r.status NOT IN('Fulfilled','Cancelled') ORDER BY n.id DESC""", (uid, uid))

@app.route("/dashboard")
@need()
def dashboard():
    u = me(); r = u["role"]
    if r == "donor":
        p = q1("SELECT * FROM donor_profiles WHERE user_id=?", (u["id"],))
        nxt = (date.fromisoformat(p["last_donation"]) + timedelta(days=90)).isoformat() if p["last_donation"] else None
        return render_template("donor.html", u=u, p=p, nxt=nxt, notes=inbox(u["id"]))
    if r == "hospital":
        reqs = q("SELECT r.*,(SELECT COUNT(*) FROM responses WHERE request_id=r.id) n FROM blood_requests r WHERE hospital_id=? ORDER BY id DESC", (u["id"],))
        return render_template("hospital.html", u=u, reqs=reqs)
    if r == "bank":
        return render_template("bank.html", u=u, inv=q("SELECT * FROM inventory WHERE bank_id=? ORDER BY blood_group", (u["id"],)), notes=inbox(u["id"]))
    stats = {k: q1(s)[0] for k, s in dict(users="SELECT COUNT(*) FROM users", hospitals="SELECT COUNT(*) FROM users WHERE role='hospital'",
             banks="SELECT COUNT(*) FROM users WHERE role='bank'", active="SELECT COUNT(*) FROM blood_requests WHERE status NOT IN('Fulfilled','Cancelled')",
             done="SELECT COUNT(*) FROM blood_requests WHERE status='Fulfilled'").items()}
    return render_template("admin.html", stats=stats, orgs=q("SELECT * FROM users WHERE role IN('hospital','bank','donor') ORDER BY verified,role"),
                           logs=q("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 8"))

@app.route("/donor/settings", methods=["POST"])
@need("donor")
def donor_settings():
    ex("UPDATE donor_profiles SET opt_in=?,available=? WHERE user_id=?", (int("opt_in" in request.form), int("available" in request.form), session["uid"]))
    log("donor settings"); flash("Preferences saved."); return redirect(url_for("dashboard"))

# ---------- requests & matching ----------
def match(req, hosp):
    n = 0; rad = req["radius_km"]
    for b in q("""SELECT u.* FROM users u JOIN inventory i ON i.bank_id=u.id WHERE u.role='bank' AND u.verified=1
                  AND i.blood_group=? AND i.units-i.reserved>0""", (req["blood_group"],)):
        d = dist(hosp, b)
        if d <= rad: ex("INSERT OR IGNORE INTO notifications(user_id,request_id,distance_km) VALUES(?,?,?)", (b["id"], req["id"], d)); n += 1
    donors = nearby_donors(req["blood_group"], hosp, rad)
    for dn, d in donors:
        ex("INSERT OR IGNORE INTO notifications(user_id,request_id,distance_km) VALUES(?,?,?)", (dn["id"], req["id"], d)); n += 1
    return n, donors

@app.route("/request/new", methods=["POST"])
@need("hospital")
def new_request():
    u = me(); f = request.form
    if not u["verified"]: flash("Only verified hospitals can publish requests."); return redirect(url_for("dashboard"))
    units = int(num(f.get("units"), 0))
    if f.get("blood_group") not in GROUPS or units < 1 or f.get("urgency") not in RADIUS: abort(400)
    rid = ex("INSERT INTO blood_requests(code,hospital_id,blood_group,units,component,urgency,note,radius_km) VALUES('tmp',?,?,?,?,?,?,?)",
             (u["id"], f["blood_group"], units, f.get("component", "Whole blood"), f["urgency"], f.get("note", "")[:300], RADIUS[f["urgency"]]))
    ex("UPDATE blood_requests SET code=? WHERE id=?", (f"REQ-{rid:05d}", rid))
    req = q1("SELECT * FROM blood_requests WHERE id=?", (rid,))
    n, donors = match(req, u)
    sms_status, sms_count = send_msg91_alert(
        donors, req["blood_group"], req["units"], req["urgency"], req["radius_km"],
        {"lat": u["lat"], "lng": u["lng"]},
        f"Sign in to RAKTSETU: {url_for('login', _external=True)}")
    log(f"request {rid} matched {n}; sms {sms_status} for {sms_count}")
    if sms_status == "submitted":
        flash(f"Request published. {n} nearby users notified in-app; MSG91 accepted SMS for {sms_count} donor(s).")
    elif sms_status == "not_configured":
        flash(f"Request published. {n} nearby users notified in-app; SMS is not configured.")
    elif sms_status == "failed":
        flash(f"Request published. {n} nearby users notified in-app; MSG91 could not accept SMS. Check server logs.")
    else:
        flash(f"Request published. {n} nearby users notified in-app; no nearby opted-in donors with valid phone numbers were found.")
    return redirect(url_for("request_detail", rid=rid))

@app.route("/request/<int:rid>")
@need("hospital")
def request_detail(rid):
    r = q1("SELECT * FROM blood_requests WHERE id=? AND hospital_id=?", (rid, session["uid"]))
    if not r: abort(404)
    resp = q("""SELECT s.*,u.name,u.role,u.phone,p.blood_group,n.distance_km FROM responses s JOIN users u ON u.id=s.responder_id
      LEFT JOIN donor_profiles p ON p.user_id=u.id LEFT JOIN notifications n ON n.user_id=u.id AND n.request_id=s.request_id WHERE s.request_id=?""", (rid,))
    return render_template("request.html", r=r, resp=resp, notified=q1("SELECT COUNT(*) FROM notifications WHERE request_id=?", (rid,))[0])

@app.route("/request/<int:rid>/respond", methods=["POST"])
@need("donor", "bank")
def respond(rid):
    u = me(); r = q1("SELECT * FROM blood_requests WHERE id=?", (rid,)); st = request.form.get("status")
    if not r or r["status"] in ("Fulfilled", "Cancelled") or not q1("SELECT 1 FROM notifications WHERE user_id=? AND request_id=?", (u["id"], rid)): abort(404)
    if q1("SELECT 1 FROM responses WHERE request_id=? AND responder_id=?", (rid, u["id"])): flash("Already responded."); return redirect(url_for("dashboard"))
    if st not in (("Available", "Contact me", "Not available") if u["role"] == "donor" else ("Stock confirmed", "Rejected")): abort(400)
    units = 1 if st in ("Available", "Contact me") else 0
    if st == "Stock confirmed":
        i = q1("SELECT * FROM inventory WHERE bank_id=? AND blood_group=?", (u["id"], r["blood_group"]))
        units = min(i["units"] - i["reserved"], r["units"] - r["fulfilled_units"])
        if units <= 0: flash("No unreserved stock available."); return redirect(url_for("dashboard"))
        ex("UPDATE inventory SET reserved=reserved+? WHERE id=?", (units, i["id"]))
    ex("INSERT INTO responses(request_id,responder_id,status,units) VALUES(?,?,?,?)", (rid, u["id"], st, units))
    if units and r["status"] == "Pending": ex("UPDATE blood_requests SET status='Responses received' WHERE id=?", (rid,))
    log(f"respond {rid} {st}"); flash("Response sent to the hospital."); return redirect(url_for("dashboard"))

@app.route("/request/<int:rid>/accept/<int:sid>", methods=["POST"])
@need("hospital")
def accept(rid, sid):
    r = q1("SELECT * FROM blood_requests WHERE id=? AND hospital_id=?", (rid, session["uid"]))
    s = q1("SELECT * FROM responses WHERE id=? AND request_id=? AND accepted=0 AND units>0", (sid, rid))
    if not r or not s or r["status"] in ("Fulfilled", "Cancelled"): abort(404)
    ex("UPDATE responses SET accepted=1 WHERE id=?", (sid,))
    if q1("SELECT role FROM users WHERE id=?", (s["responder_id"],))["role"] == "bank":   # dispatch: consume stock + reservation
        ex("UPDATE inventory SET units=MAX(units-?,0),reserved=MAX(reserved-?,0) WHERE bank_id=? AND blood_group=?", (s["units"], s["units"], s["responder_id"], r["blood_group"]))
    got = r["fulfilled_units"] + s["units"]
    ex("UPDATE blood_requests SET fulfilled_units=?,status=? WHERE id=?", (got, "Fulfilled" if got >= r["units"] else "Partially fulfilled", rid))
    log(f"accept {sid}"); flash("Accepted. Contact details are now visible."); return redirect(url_for("request_detail", rid=rid))

@app.route("/request/<int:rid>/cancel", methods=["POST"])
@need("hospital")
def cancel(rid):
    ex("UPDATE blood_requests SET status='Cancelled' WHERE id=? AND hospital_id=? AND status NOT IN('Fulfilled')", (rid, session["uid"]))
    ex("""UPDATE inventory SET reserved=MAX(reserved-IFNULL((SELECT SUM(units) FROM responses s WHERE s.request_id=? AND s.responder_id=inventory.bank_id AND s.accepted=0 AND s.status='Stock confirmed'),0),0)
          WHERE blood_group=(SELECT blood_group FROM blood_requests WHERE id=?)""", (rid, rid))
    flash("Request cancelled; reserved stock released."); return redirect(url_for("dashboard"))

# ---------- bank inventory & admin ----------
@app.route("/inventory", methods=["POST"])
@need("bank")
def inventory():
    f = request.form; units = int(num(f.get("units"), -1))
    if f.get("blood_group") not in GROUPS or units < 0: abort(400)
    ex("UPDATE inventory SET units=?,expiry_date=? WHERE bank_id=? AND blood_group=?", (max(units, 0), f.get("expiry") or None, session["uid"], f["blood_group"]))
    log("inventory update"); flash("Inventory updated."); return redirect(url_for("dashboard"))

@app.route("/admin/verify/<int:uid>", methods=["POST"])
@need("admin")
def verify(uid):
    ex("UPDATE users SET verified=1-verified WHERE id=? AND role!='admin'", (uid,)); log(f"verify toggle {uid}"); return redirect(url_for("dashboard"))

# ---------- setup ----------
def init_db(seed=True):
    c = sqlite3.connect(DB); c.executescript(open(os.path.join(HERE, "schema.sql")).read())
    if seed and not c.execute("SELECT 1 FROM users").fetchone():
        pw = generate_password_hash("demo1234")
        def u(e, r, n, v, lat, lng, ph="+91 90000 0000"): return c.execute("INSERT INTO users(email,password_hash,role,name,phone,verified,lat,lng) VALUES(?,?,?,?,?,?,?,?)", (e, pw, r, n, ph, v, lat, lng)).lastrowid
        u("admin@demo.in", "admin", "Platform Admin", 1, 12.97, 77.59)
        h = u("hospital@demo.in", "hospital", "KR Puram General Hospital", 1, 13.0007, 77.696)
        h2 = u("hospital2@demo.in", "hospital", "New Care Clinic (unverified)", 0, 12.95, 77.6)
        for x in (h, h2): c.execute("INSERT INTO org_profiles VALUES(?,?,?,?,?)", (x, "KA-HOS-1", "KR Puram, Bengaluru", "Bengaluru", "24x7"))
        for e, n, la, ln, stock in [("bank@demo.in", "Rotary Blood Bank", 12.99, 77.72, [6, 1, 5, 0, 2, 0, 8, 1]), ("bank2@demo.in", "Lions Blood Centre", 12.97, 77.64, [3, 0, 2, 1, 0, 0, 4, 0])]:
            b = u(e, "bank", n, 1, la, ln); c.execute("INSERT INTO org_profiles VALUES(?,?,?,?,?)", (b, "KA-BB-7", "Bengaluru", "Bengaluru", "8am-8pm"))
            for gr, s in zip(GROUPS, stock): c.execute("INSERT INTO inventory(bank_id,blood_group,units,expiry_date) VALUES(?,?,?,?)", (b, gr, s, "2027-02-01"))
        for e, n, gr, la, ln, opt in [("donor@demo.in", "Asha Rao", "B+", 12.995, 77.70, 1), ("donor2@demo.in", "Ravi K", "B+", 12.98, 77.75, 1), ("donor3@demo.in", "Meena S", "O-", 13.02, 77.66, 1)]:
            d = u(e, "donor", n, 1, la, ln); c.execute("INSERT INTO donor_profiles(user_id,blood_group,last_donation,donations_count,opt_in) VALUES(?,?,?,?,?)", (d, gr, "2026-05-01", 3, opt))
    c.commit(); c.close()

if __name__ == "__main__":
    init_db(); app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
