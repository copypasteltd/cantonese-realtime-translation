"""Small sqlite3 persistence layer; all receipts and usage commit atomically."""
import hashlib
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path


def opaque():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def uid(prefix):
    return prefix + "_" + secrets.token_hex(12)


class Store:
    def __init__(self, path):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS tenants(id TEXT PRIMARY KEY,name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,tenant_id TEXT NOT NULL REFERENCES tenants(id),email TEXT UNIQUE NOT NULL,display_name TEXT NOT NULL,password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS auth_tokens(hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),kind TEXT NOT NULL,csrf TEXT,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),tenant_id TEXT NOT NULL REFERENCES tenants(id),title TEXT NOT NULL,scenario TEXT NOT NULL,language_pair TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1,state TEXT NOT NULL DEFAULT 'idle',completed INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY,session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,source_type TEXT NOT NULL,client_instance TEXT NOT NULL,state TEXT NOT NULL,epoch INTEGER NOT NULL,lease_generation INTEGER NOT NULL DEFAULT 0,last_seen REAL NOT NULL,next_seq TEXT NOT NULL DEFAULT '0',next_pts TEXT NOT NULL DEFAULT '0',token_hash TEXT NOT NULL,token_expires REAL NOT NULL,origin_scope TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS frames(track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,epoch INTEGER NOT NULL,seq TEXT NOT NULL,pts TEXT NOT NULL,sample_count INTEGER NOT NULL,hash TEXT NOT NULL,PRIMARY KEY(track_id,epoch,seq));
        CREATE TABLE IF NOT EXISTS usage(session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,sample_count INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS segments(id TEXT PRIMARY KEY,session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,source_text TEXT NOT NULL,translated_text TEXT,revision INTEGER NOT NULL,source_revision INTEGER NOT NULL,is_final INTEGER NOT NULL,model_profile_version TEXT NOT NULL,translation_state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS invites(id TEXT PRIMARY KEY,session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,secret_hash TEXT UNIQUE NOT NULL,expires REAL NOT NULL,revoked INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS viewer_grants(hash TEXT PRIMARY KEY,invite_id TEXT NOT NULL REFERENCES invites(id) ON DELETE CASCADE,expires REAL NOT NULL);
        """)
        # Additive migrations preserve existing pilot DBs. Legacy unbound tracks are
        # stopped below, not silently assigned a new identity.
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(tracks)")}
        for name, definition in (("auth_hash", "TEXT"), ("origin_value", "TEXT"),
                                 ("pending_token_hash", "TEXT"), ("pending_token_expires", "REAL")):
            if name not in columns:
                self.db.execute(f"ALTER TABLE tracks ADD COLUMN {name} {definition}")
        if "started_at" not in {row[1] for row in self.db.execute("PRAGMA table_info(sessions)")}:
            self.db.execute("ALTER TABLE sessions ADD COLUMN started_at REAL")
        # Deliberately independent of session/track cascade. Contains no title, PCM,
        # transcript or session ID: only a private owner/tenant aggregate and date.
        self.db.execute("CREATE TABLE IF NOT EXISTS usage_ledger(meter_key TEXT NOT NULL,period TEXT NOT NULL,sample_count INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(meter_key,period))")
        # Backfill surviving legacy usage exactly once; deleted pre-migration
        # sessions cannot be reconstructed and are not invented.
        self.db.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY)")
        if not self.db.execute("SELECT 1 FROM schema_migrations WHERE version=1").fetchone():
            with self.transaction() as db:
                for row in db.execute("SELECT s.owner_id,s.tenant_id,s.created,u.sample_count FROM usage u JOIN sessions s ON s.id=u.session_id").fetchall():
                    key = self.meter_key(row["tenant_id"], row["owner_id"])
                    period = time.strftime("%Y-%m-%d", time.gmtime(row["created"]))
                    db.execute("INSERT INTO usage_ledger VALUES(?,?,?) ON CONFLICT(meter_key,period) DO UPDATE SET sample_count=sample_count+excluded.sample_count", (key, period, row["sample_count"]))
                db.execute("INSERT INTO schema_migrations VALUES(1)")
        # Realtime buffers never survive process restart. Reclaim and invalidate old writers.
        with self.transaction() as db:
            db.execute("UPDATE tracks SET state='ended',lease_generation=lease_generation+1 WHERE state!='ended'")
            db.execute("UPDATE sessions SET state='idle',version=version+1 WHERE state!='idle'")

    @contextmanager
    def transaction(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def one(self, sql, args=()):
        with self.lock:
            row = self.db.execute(sql, args).fetchone()
            return dict(row) if row else None

    def all(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, args).fetchall()]

    def execute(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args)

    @staticmethod
    def meter_key(tenant_id, owner_id):
        return digest("pilot-meter-v1:" + tenant_id + ":" + owner_id)

    def reap(self, timeout):
        now = time.time()
        with self.transaction() as db:
            rows = db.execute("SELECT DISTINCT session_id FROM tracks WHERE state IN ('created','active') AND last_seen<?", (now-timeout,)).fetchall()
            db.execute("UPDATE tracks SET state='ended',lease_generation=lease_generation+1 WHERE state IN ('created','active') AND last_seen<?", (now-timeout,))
            for row in rows:
                live = db.execute("SELECT 1 FROM tracks WHERE session_id=? AND state!='ended'", (row[0],)).fetchone()
                db.execute("UPDATE sessions SET state=?,version=version+1 WHERE id=?", ("live" if live else "idle", row[0]))
