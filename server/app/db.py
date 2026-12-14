"""SQLite store: API keys (hashed) and usage metering.
PRIVACY: usage rows contain metadata only (never audio or transcript text)."""
import sqlite3, threading, time, hashlib, secrets
from . import config

_lock = threading.Lock()
_db = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_keys (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  prefix TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  rate_limit_per_min INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  key_id INTEGER NOT NULL,
  audio_sec REAL,
  bytes INTEGER,
  latency_ms INTEGER,
  status INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage(ts);
"""


def _get():
    global _db
    if _db is None:
        _db = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _db.row_factory = sqlite3.Row
        _db.executescript(SCHEMA)
        _db.commit()
    return _db


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def create_key(name: str, rate_per_min: int = None):
    plaintext = "sk_stt_" + secrets.token_urlsafe(32)
    rate = rate_per_min or config.DEFAULT_RATE_PER_MIN
    with _lock:
        db = _get()
        cur = db.execute(
            "INSERT INTO api_keys(name,prefix,key_hash,rate_limit_per_min,created_at) VALUES (?,?,?,?,?)",
            (name, plaintext[:12], hash_key(plaintext), rate, int(time.time())),
        )
        db.commit()
        return cur.lastrowid, plaintext  # plaintext is shown ONCE, never stored


def find_active_key(key_hash: str):
    with _lock:
        row = _get().execute(
            "SELECT * FROM api_keys WHERE key_hash=? AND revoked=0", (key_hash,)
        ).fetchone()
        return dict(row) if row else None


def list_keys():
    with _lock:
        return [dict(r) for r in _get().execute("SELECT * FROM api_keys ORDER BY id")]


def revoke_key(key_id: int) -> bool:
    with _lock:
        db = _get()
        cur = db.execute("UPDATE api_keys SET revoked=1 WHERE id=?", (key_id,))
        db.commit()
        return cur.rowcount > 0


def log_usage(key_id, audio_sec, nbytes, latency_ms, status):
    with _lock:
        db = _get()
        db.execute(
            "INSERT INTO usage(ts,key_id,audio_sec,bytes,latency_ms,status) VALUES (?,?,?,?,?,?)",
            (int(time.time()), key_id, audio_sec, nbytes, latency_ms, status),
        )
        db.commit()


def usage_summary(days: int = 7):
    since = int(time.time()) - days * 86400
    q = """SELECT k.name AS name, COUNT(*) AS requests,
                  ROUND(COALESCE(SUM(u.audio_sec),0),1) AS audio_sec,
                  ROUND(COALESCE(AVG(u.latency_ms),0)) AS avg_latency_ms,
                  SUM(CASE WHEN u.status>=400 THEN 1 ELSE 0 END) AS errors
           FROM usage u JOIN api_keys k ON k.id=u.key_id
           WHERE u.ts>=? GROUP BY k.name ORDER BY requests DESC"""
    with _lock:
        return [dict(r) for r in _get().execute(q, (since,))]
