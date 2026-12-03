"""Pure stdlib unittest + temporary Store/SQLite; no network, SDK or runtime."""
import base64
import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from services.api.idempotency import (CreationReceipts, derive_stream_token,
                                      EXPIRED_CLEANUP_LIMIT,
                                      MAX_LIVE_RECEIPTS_PER_SCOPE,
                                      RECEIPT_TTL_SECONDS)
from services.api.store import Store


class ReceiptError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


class CreationReceiptsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "receipts.sqlite3")
        self.store = Store(self.path)
        self.receipts = CreationReceipts(self.store, ReceiptError)
        self.user = {"tenant_id": "tenant-private", "user_id": "owner-private"}
        self.key = "OnlyRetryKey_1234567890"
        self.operation = "sessions.create"
        self.now = 1700000000.25
        with self.store.transaction() as db:
            db.execute("INSERT INTO tenants VALUES(?,?)", (self.user["tenant_id"], "Fixture"))
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)",
                       (self.user["user_id"], self.user["tenant_id"], "fixture@example.test", "Fixture", "no-login"))

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def assert_error(self, status, code, function, *args, **kwargs):
        with self.assertRaises(ReceiptError) as raised:
            function(*args, **kwargs)
        self.assertEqual((raised.exception.status, raised.exception.code), (status, code))

    def session(self, db, sid="session-private"):
        db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created) VALUES(?,?,?,?,?,?,?)",
                   (sid, self.user["user_id"], self.user["tenant_id"], "Fixture", "meeting", "yue-zh-CN", self.now))
        return sid

    def track(self, db, sid, tid="track-private"):
        db.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (tid, sid, "mic", "fixture", "created", 1, self.now, "only-digest", self.now + 60, "web"))
        return tid

    def record(self, db, key=None, payload=None, **kwargs):
        return self.receipts.record(db, self.user, self.operation, self.key if key is None else key,
                                    {} if payload is None else payload, now=self.now, **kwargs)

    def test_additive_schema_initialization_preserves_existing_data_and_receipts(self):
        with self.store.transaction() as db:
            sid = self.session(db)
            first = self.record(db, session_id=sid)
        before = self.store.one("SELECT * FROM sessions")
        CreationReceipts(self.store, ReceiptError)
        self.assertEqual(self.store.one("SELECT * FROM sessions"), before)
        self.assertEqual(self.store.one("SELECT * FROM creation_receipts"), first)
        columns = self.store.all("PRAGMA table_info(creation_receipts)")
        self.assertEqual([row["name"] for row in columns],
                         ["scope_hash", "operation", "key_hash", "request_hash",
                          "session_id", "track_id", "auth_hash", "created", "expires"])
        self.assertEqual([(row["name"], row["pk"]) for row in columns if row["pk"]],
                         [("scope_hash", 1), ("operation", 2), ("key_hash", 3)])
        foreign = self.store.all("PRAGMA foreign_key_list(creation_receipts)")
        self.assertEqual({(row["from"], row["table"], row["on_delete"]) for row in foreign},
                         {("session_id", "sessions", "SET NULL"), ("track_id", "tracks", "SET NULL")})

    def test_optional_and_strict_ascii_header_boundaries(self):
        for headers in (None, {}, [], {"Other": "value"}):
            self.assertIsNone(self.receipts.parse_key(headers))
        for key in ("a" * 16, "Z_9-" * 32):
            self.assertEqual(self.receipts.parse_key({"Idempotency-Key": key}), key)
            self.assertEqual(self.receipts.parse_key([(b"IDEMPOTENCY-KEY", key.encode())]), key)
        invalid = ["", "a" * 15, "a" * 129, " " + self.key, self.key + " ",
                   self.key + "\r\n", self.key + "," + self.key, "'" + self.key + "'",
                   "粤" * 16, "é" * 16, "a" * 15 + "K", "a" * 15 + "!",
                   "a" * 15 + "\x00", None, 123, [self.key], b"\xff" * 16]
        for key in invalid:
            with self.subTest(key=repr(key)):
                self.assert_error(400, "invalid_idempotency_key", self.receipts.parse_key,
                                  {"Idempotency-Key": key})

    def test_duplicate_headers_rejected_even_when_values_match(self):
        pairs = [("Idempotency-Key", self.key), ("idempotency-key", self.key)]
        self.assert_error(400, "invalid_idempotency_key", self.receipts.parse_key, pairs)
        self.assert_error(400, "invalid_idempotency_key", self.receipts.parse_key, dict(pairs))
        message = Message()
        for name, value in pairs:
            message[name] = value
        self.assert_error(400, "invalid_idempotency_key", self.receipts.parse_key, message)

        class MultiHeaders:
            def getlist(self, name):
                return [value for key, value in pairs if key.lower() == name]

        self.assert_error(400, "invalid_idempotency_key", self.receipts.parse_key, MultiHeaders())

    def test_no_key_is_a_noop_and_cannot_be_used_for_token_derivation(self):
        self.assertIsNone(self.receipts.lookup(None, None, None, None, object()))
        self.assertIsNone(self.receipts.record(None, None, None, None, object()))
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts")["n"], 0)
        self.assert_error(400, "invalid_idempotency_key", self.receipts.key_hash, None)
        with self.assertRaises(ValueError):
            derive_stream_token("login-secret", None, "track", 1)

    def test_callers_transaction_required_no_commit_or_nested_begin(self):
        for function in (self.receipts.lookup, self.receipts.record):
            with self.assertRaises(RuntimeError):
                function(self.store.db, self.user, self.operation, self.key, {})
        traced = []
        self.store.db.set_trace_callback(traced.append)
        try:
            with self.store.transaction() as db:
                traced.clear()
                self.assertIsNone(self.receipts.lookup(db, self.user, self.operation, self.key, {}))
                self.record(db)
                self.assertTrue(db.in_transaction)
                self.assertFalse(any(sql.upper().startswith(("BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT")) for sql in traced))
                other = sqlite3.connect(self.path, isolation_level=None)
                try:
                    other.execute("PRAGMA busy_timeout=0")
                    with self.assertRaises(sqlite3.OperationalError):
                        other.execute("BEGIN IMMEDIATE")
                    with self.assertRaises(RuntimeError):
                        self.receipts.lookup(other, self.user, self.operation, self.key, {})
                finally:
                    other.close()
        finally:
            self.store.db.set_trace_callback(None)
        self.assertFalse(self.store.db.in_transaction)

    def test_initialization_refuses_active_transaction_or_disabled_foreign_keys(self):
        with self.store.transaction():
            with self.assertRaises(RuntimeError):
                CreationReceipts(self.store, ReceiptError)
        self.store.db.execute("PRAGMA foreign_keys=OFF")
        try:
            with self.assertRaises(RuntimeError):
                CreationReceipts(self.store, ReceiptError)
        finally:
            self.store.db.execute("PRAGMA foreign_keys=ON")

    def test_unicode_payload_is_canonical_across_recursive_dict_order(self):
        payload = {"title": "粵語🧋字幕", "nested": {"乙": [1, True, None], "甲": "é"}}
        reordered = {"nested": {"甲": "é", "乙": [1, True, None]}, "title": "粵語🧋字幕"}
        expected = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                             separators=(",", ":")).encode()).hexdigest()
        with self.store.transaction() as db:
            first = self.record(db, payload=payload)
            replay = self.receipts.lookup(db, self.user, self.operation, self.key, reordered, now=self.now + 10)
            self.assertEqual(first["request_hash"], expected)
            self.assertEqual(first, replay)
            replay["request_hash"] = "caller mutated"
            self.assertEqual(self.receipts.lookup(db, self.user, self.operation, self.key, payload, now=self.now), first)

    def test_same_key_different_payload_conflicts_in_lookup_and_record(self):
        with self.store.transaction() as db:
            self.record(db, payload={"title": "first"})
            for function in (self.receipts.lookup, self.receipts.record):
                self.assert_error(409, "idempotency_conflict", function, db, self.user,
                                  self.operation, self.key, {"title": "second"}, now=self.now)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts")["n"], 1)

    def test_scope_operation_isolation_and_unambiguous_composite_hash(self):
        identities = [self.user, {**self.user, "tenant_id": "another-tenant"},
                      {**self.user, "user_id": "another-user"},
                      {"tenant_id": "a:b", "user_id": "c"},
                      {"tenant_id": "a", "user_id": "b:c"}]
        with self.store.transaction() as db:
            rows = [self.receipts.record(db, user, self.operation, self.key, {"body": index}, now=self.now)
                    for index, user in enumerate(identities)]
            self.assertEqual(len({row["scope_hash"] for row in rows}), len(identities))
            other_route = self.receipts.record(db, self.user, "tracks.create:" + hashlib.sha256(b"session").hexdigest(),
                                              self.key, {"other": True}, now=self.now)
            self.assertEqual(other_route["scope_hash"], rows[0]["scope_hash"])
            self.assertNotEqual(other_route["operation"], rows[0]["operation"])
            self.assertIsNone(self.receipts.lookup(db, self.user, "unknown.operation", self.key, {}, now=self.now))

    def test_scope_key_operation_and_json_types_are_validated(self):
        with self.store.transaction() as db:
            for user in (None, [], {}, {"tenant_id": 7, "user_id": "u"},
                         {"tenant_id": "t", "user_id": True}, {"tenant_id": "", "user_id": "u"}):
                self.assert_error(400, "invalid_idempotency_scope", self.receipts.lookup, db, user,
                                  self.operation, self.key, {}, now=self.now)
            for operation in (None, True, [], "", "route\x00"):
                self.assert_error(400, "invalid_idempotency_operation", self.receipts.lookup, db, self.user,
                                  operation, self.key, {}, now=self.now)
            for key in (True, 17, {}, "short"):
                self.assert_error(400, "invalid_idempotency_key", self.receipts.lookup, db, self.user,
                                  self.operation, key, {}, now=self.now)
            for payload in ({1: "ambiguous"}, {"x": float("nan")}, {"x": float("inf")}, {"x": object()}, {"x": (1, 2)}):
                self.assert_error(400, "invalid_idempotency_payload", self.receipts.lookup, db, self.user,
                                  self.operation, self.key, payload, now=self.now)
            cyclic = []
            cyclic.append(cyclic)
            self.assert_error(400, "invalid_idempotency_payload", self.receipts.lookup, db, self.user,
                              self.operation, self.key, cyclic, now=self.now)
            for timestamp in (True, "now", float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    self.receipts.lookup(db, self.user, self.operation, self.key, {}, now=timestamp)

    def test_expiry_is_exactly_24_hours_and_replays_do_not_extend_ttl(self):
        with self.store.transaction() as db:
            first = self.record(db)
            self.assertEqual(first["expires"], self.now + 86400)
            self.assertEqual(RECEIPT_TTL_SECONDS, 86400)
            self.assertEqual(self.receipts.lookup(db, self.user, self.operation, self.key, {}, now=first["expires"] - 0.5), first)
            self.assertEqual(self.receipts.record(db, self.user, self.operation, self.key, {}, now=first["expires"] - 0.25), first)
            self.assertIsNone(self.receipts.lookup(db, self.user, self.operation, self.key, {"different": True}, now=first["expires"]))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM creation_receipts").fetchone()[0], 0)
            fresh = self.receipts.record(db, self.user, self.operation, self.key, {"different": True}, now=first["expires"])
            self.assertEqual(fresh["created"], first["expires"])
            self.assertEqual(fresh["expires"], first["expires"] + 86400)

    def test_omitted_now_uses_clock_and_direct_record_reclaims_expired_key(self):
        with patch("services.api.idempotency.time.time", return_value=self.now):
            with self.store.transaction() as db:
                first = self.receipts.record(db, self.user, self.operation, self.key, {})
        with self.store.transaction() as db:
            fresh = self.receipts.record(db, self.user, self.operation, self.key, {"new": True}, now=first["expires"])
            self.assertEqual(fresh["created"], first["expires"])
            self.assertNotEqual(first["request_hash"], fresh["request_hash"])

    def test_scope_limit_is_1000_across_operations_and_failed_creation_rolls_back(self):
        self.assertEqual(MAX_LIVE_RECEIPTS_PER_SCOPE, 1000)
        with self.store.transaction() as db:
            for index in range(1000):
                self.record(db, key=f"request_{index:016d}")
        with self.assertRaises(ReceiptError) as raised:
            with self.store.transaction() as db:
                sid = self.session(db, "rollback-session")
                tid = self.track(db, sid, "rollback-track")
                self.receipts.record(db, self.user, "tracks.create:hashed-session", self.key, {},
                                     session_id=sid, track_id=tid, now=self.now)
        self.assertEqual((raised.exception.status, raised.exception.code), (429, "idempotency_limit"))
        self.assertIsNone(self.store.one("SELECT id FROM sessions WHERE id='rollback-session'"))
        self.assertIsNone(self.store.one("SELECT id FROM tracks WHERE id='rollback-track'"))
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts")["n"], 1000)
        with self.store.transaction() as db:
            self.assertIsNotNone(self.receipts.record(db, self.user, self.operation, "request_0000000000000000", {}, now=self.now + 1))
            other = {**self.user, "user_id": "independent-user"}
            self.assertIsNotNone(self.receipts.record(db, other, self.operation, self.key, {}, now=self.now))

    def test_expired_cleanup_bounded_to_100_and_never_evicts_live_receipts(self):
        with self.store.transaction() as db:
            rows = [self.record(db, key=f"expired_{index:016d}") for index in range(150)]
            live = self.receipts.record(db, {**self.user, "user_id": "peer"}, self.operation, self.key, {}, now=self.now + 86400)
            replacement = self.receipts.record(db, self.user, self.operation, "expired_0000000000000149",
                                               {"new": True}, now=self.now + 86400)
            self.assertEqual(EXPIRED_CLEANUP_LIMIT, 100)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM creation_receipts WHERE expires<=?", (self.now + 86400,)).fetchone()[0], 0)
            # The peer insert cleaned 100, then replacement cleaned the remaining 50.
            self.assertEqual(db.execute("SELECT COUNT(*) FROM creation_receipts").fetchone()[0], 2)
            self.assertEqual(self.receipts.lookup(db, {**self.user, "user_id": "peer"}, self.operation,
                                                  self.key, {}, now=self.now + 86401), live)
            self.assertEqual(replacement["created"], self.now + 86400)
            self.assertEqual(len(rows), 150)

    def test_each_record_cleans_at_most_100_including_its_expired_key(self):
        with self.store.transaction() as db:
            for index in range(150):
                self.record(db, key=f"expired_{index:016d}")
            self.receipts.record(db, self.user, self.operation, "expired_0000000000000149",
                                 {}, now=self.now + 86400)
            remaining = db.execute("SELECT COUNT(*) FROM creation_receipts WHERE expires<=?", (self.now + 86400,)).fetchone()[0]
            self.assertEqual(remaining, 50)

    def test_delete_track_or_session_leaves_set_null_tombstones_until_ttl(self):
        with self.store.transaction() as db:
            sid = self.session(db)
            tid = self.track(db, sid)
            operation = "tracks.create:" + hashlib.sha256(sid.encode()).hexdigest()
            original = self.receipts.record(db, self.user, operation, self.key, {}, session_id=sid, track_id=tid, now=self.now)
            db.execute("DELETE FROM tracks WHERE id=?", (tid,))
            replay = self.receipts.lookup(db, self.user, operation, self.key, {}, now=self.now + 1)
            self.assertIsNone(replay["track_id"])
            self.assertEqual(replay["session_id"], sid)
            db.execute("DELETE FROM sessions WHERE id=?", (sid,))
            replay = self.receipts.lookup(db, self.user, operation, self.key, {}, now=self.now + 2)
            self.assertIsNone(replay["session_id"])
            self.assertIsNone(replay["track_id"])
            self.assertEqual(replay["expires"], original["expires"])
            self.assert_error(409, "idempotency_conflict", self.receipts.lookup, db, self.user, operation,
                              self.key, {"different": True}, now=self.now + 3)
            self.assertEqual(self.receipts.record(db, self.user, operation, self.key, {}, now=self.now + 4), replay)
            self.assertIsNone(self.receipts.lookup(db, self.user, operation, self.key, {}, now=original["expires"]))

    def test_cascade_session_delete_preserves_both_nullable_foreign_keys(self):
        with self.store.transaction() as db:
            sid = self.session(db)
            tid = self.track(db, sid)
            self.record(db, session_id=sid, track_id=tid)
            db.execute("DELETE FROM sessions WHERE id=?", (sid,))
            replay = self.receipts.lookup(db, self.user, self.operation, self.key, {}, now=self.now)
            self.assertIsNone(replay["session_id"])
            self.assertIsNone(replay["track_id"])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_invalid_fk_or_outer_failure_keeps_no_half_created_resource(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction() as db:
                self.session(db)
                self.record(db, session_id="missing-session")
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM sessions")["n"], 0)
        with self.assertRaises(RuntimeError):
            with self.store.transaction() as db:
                sid = self.session(db)
                self.record(db, session_id=sid)
                raise RuntimeError("later create step failed")
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM sessions")["n"], 0)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts")["n"], 0)

    def test_auth_hash_stored_but_plaintext_key_body_title_or_token_are_never_stored(self):
        secret = "PRIVATE-LOGIN-CREDENTIAL-NOT-PERSISTED"
        title = "PRIVATE REQUEST TITLE 粵語"
        payload = {"title": title, "token": secret, "body": "PRIVATE REQUEST BODY"}
        auth_hash = hashlib.sha256(secret.encode()).hexdigest()
        operation = "tracks.create:" + hashlib.sha256(b"RAW-SESSION-ROUTE").hexdigest()
        with self.store.transaction() as db:
            first = self.receipts.record(db, self.user, operation, self.key, payload, auth_hash=auth_hash, now=self.now)
            self.assertEqual(first["auth_hash"], auth_hash)
            self.assertEqual(first["key_hash"], hashlib.sha256(self.key.encode()).hexdigest())
            self.assertEqual(self.receipts.key_hash(self.key), first["key_hash"])
            plain_auth = "not-a-hash-credential"
            self.assert_error(400, "invalid_idempotency_auth_hash", self.receipts.record, db, self.user,
                              operation, "another_key_123456789", {}, auth_hash=plain_auth, now=self.now)
        serialized = json.dumps(first, ensure_ascii=False)
        for private in (self.key, title, secret, "PRIVATE REQUEST BODY", "RAW-SESSION-ROUTE",
                        self.user["user_id"], self.user["tenant_id"]):
            self.assertNotIn(private, serialized)
        self.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        database_bytes = Path(self.path).read_bytes()
        for private in (self.key, title, secret, "PRIVATE REQUEST BODY", "RAW-SESSION-ROUTE"):
            self.assertNotIn(private.encode(), database_bytes)

    def test_hmac_sha256_base64url_determinism_domain_and_field_separation(self):
        credential = "current-login-credential"
        key_hash = self.receipts.key_hash(self.key)
        expected_message = b"caption-creation-receipt:track-create:stream-token:v1\x00" + json.dumps(
            [key_hash, "track-private", 1], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        expected = base64.urlsafe_b64encode(hmac.new(credential.encode(), expected_message, hashlib.sha256).digest()).rstrip(b"=").decode()
        token = derive_stream_token(credential, key_hash, "track-private", 1)
        self.assertEqual(token, expected)
        self.assertEqual(token, derive_stream_token(credential.encode(), key_hash, "track-private", 1))
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        variants = [derive_stream_token("new-credential", key_hash, "track-private", 1),
                    derive_stream_token(credential, "f" * 64, "track-private", 1),
                    derive_stream_token(credential, key_hash, "another-track", 1),
                    derive_stream_token(credential, key_hash, "track-private", 2)]
        self.assertEqual(len(set([token, *variants])), 5)
        self.assertNotIn(credential, token)
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM creation_receipts")["n"], 0)

    def test_hmac_requires_credential_valid_hash_track_and_integer_epoch(self):
        valid = ["credential", self.receipts.key_hash(self.key), "track", 1]
        for position, invalids in enumerate(((None, "", b"", True),
                                             (None, self.key, b"a" * 64, "a" * 63),
                                             (None, "", True),
                                             (None, True, -1, 1.0, "1", 2**63))):
            for invalid in invalids:
                args = valid.copy()
                args[position] = invalid
                with self.subTest(position=position, invalid=invalid):
                    with self.assertRaises(ValueError):
                        derive_stream_token(*args)


if __name__ == "__main__":
    unittest.main()
