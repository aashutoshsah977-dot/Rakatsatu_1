CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN('donor','hospital','bank','admin')),
 name TEXT NOT NULL, phone TEXT, verified INTEGER NOT NULL DEFAULT 0,
 lat REAL NOT NULL DEFAULT 12.97, lng REAL NOT NULL DEFAULT 77.59,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS donor_profiles(
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 blood_group TEXT NOT NULL, last_donation TEXT, donations_count INTEGER NOT NULL DEFAULT 0,
 opt_in INTEGER NOT NULL DEFAULT 0, available INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS org_profiles(
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 reg_no TEXT, address TEXT, city TEXT, hours TEXT);
CREATE TABLE IF NOT EXISTS inventory(
 id INTEGER PRIMARY KEY, bank_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 blood_group TEXT NOT NULL, units INTEGER NOT NULL DEFAULT 0 CHECK(units>=0),
 reserved INTEGER NOT NULL DEFAULT 0 CHECK(reserved>=0), expiry_date TEXT,
 UNIQUE(bank_id,blood_group));
CREATE TABLE IF NOT EXISTS blood_requests(
 id INTEGER PRIMARY KEY, code TEXT UNIQUE, hospital_id INTEGER NOT NULL REFERENCES users(id),
 blood_group TEXT NOT NULL, units INTEGER NOT NULL CHECK(units>0), component TEXT NOT NULL,
 urgency TEXT NOT NULL CHECK(urgency IN('Critical','Urgent','Normal')), note TEXT,
 status TEXT NOT NULL DEFAULT 'Pending', fulfilled_units INTEGER NOT NULL DEFAULT 0,
 radius_km REAL NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS notifications(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 request_id INTEGER NOT NULL REFERENCES blood_requests(id) ON DELETE CASCADE,
 distance_km REAL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id,request_id));
CREATE TABLE IF NOT EXISTS responses(
 id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES blood_requests(id) ON DELETE CASCADE,
 responder_id INTEGER NOT NULL REFERENCES users(id), status TEXT NOT NULL,
 units INTEGER NOT NULL DEFAULT 0, accepted INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(request_id,responder_id));
CREATE TABLE IF NOT EXISTS audit_logs(
 id INTEGER PRIMARY KEY, user_id INTEGER, action TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS emergency_alerts(
 id INTEGER PRIMARY KEY, blood_group TEXT NOT NULL, units INTEGER NOT NULL CHECK(units>0),
 urgency TEXT NOT NULL CHECK(urgency IN('Critical','Urgent','Normal')), note TEXT,
 lat REAL NOT NULL, lng REAL NOT NULL, contact_phone TEXT,
 requester_fingerprint TEXT NOT NULL, sms_status TEXT NOT NULL DEFAULT 'pending',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ix_req_status ON blood_requests(status,blood_group);
CREATE INDEX IF NOT EXISTS ix_notif_user ON notifications(user_id);
CREATE INDEX IF NOT EXISTS ix_emergency_alert_requester ON emergency_alerts(requester_fingerprint,created_at);
