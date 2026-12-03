"""Manual ASGI TestClient + in-memory SQLite only; no actual HTTP or providers.

Fixture writes are synthetic persisted captions, never microphone/model evidence.
The tests explicitly forbid bind/listen/connect during in-process requests.
"""
import asyncio
import json
import selectors
import socket
import sqlite3
import threading
import time
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from services.api.events import MAX_CURSOR, MAX_EVENTS, install_events


class MemorySelector(selectors.BaseSelector):
    """No file descriptors: a thread Event replaces asyncio's socketpair wakeup."""
    def __init__(self, wake):
        self.wake = wake

    def register(self, *args, **kwargs):
        raise AssertionError("fixture event loop forbids file descriptor I/O")

    def unregister(self, *args, **kwargs):
        raise AssertionError("fixture event loop forbids file descriptor I/O")

    def select(self, timeout=None):
        self.wake.wait(timeout)
        self.wake.clear()
        return []

    def get_map(self):
        return {}


class NoSocketLoop(asyncio.SelectorEventLoop):
    def __init__(self):
        self.wake = threading.Event()
        super().__init__(selector=MemorySelector(self.wake))

    def _make_self_pipe(self):
        pass

    def _write_to_self(self):
        self.wake.set()

    def _close_self_pipe(self):
        pass


class FixtureError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class MemoryStore:
    """Minimal current Store protocol; never opens or reads a real database."""
    def __init__(self):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.clock_offset = 0
        self.db.create_function("julianday", 1, lambda value: (time.time()+self.clock_offset)/86400.0+2440587.5)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE sessions(id TEXT PRIMARY KEY,owner_id TEXT,tenant_id TEXT,title TEXT,
            version INTEGER DEFAULT 1,state TEXT DEFAULT 'idle',completed INTEGER DEFAULT 0);
        CREATE TABLE tracks(id TEXT PRIMARY KEY,session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE);
        CREATE TABLE segments(id TEXT PRIMARY KEY,session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
            track_id TEXT REFERENCES tracks(id) ON DELETE CASCADE,start_ms INTEGER,end_ms INTEGER,
            source_text TEXT,translated_text TEXT,revision INTEGER,source_revision INTEGER,is_final INTEGER,
            model_profile_version TEXT,translation_state TEXT);
        CREATE TABLE credentials(token TEXT PRIMARY KEY,user_id TEXT,tenant_id TEXT,expires REAL);
        CREATE TABLE invites(id TEXT PRIMARY KEY,session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
            expires REAL,revoked INTEGER DEFAULT 0);
        CREATE TABLE viewer_grants(token TEXT PRIMARY KEY,invite_id TEXT REFERENCES invites(id) ON DELETE CASCADE,
            expires REAL);
        """)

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

    def execute(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args)

    def one(self, sql, args=()):
        with self.lock:
            row = self.db.execute(sql, args).fetchone()
            return dict(row) if row else None

    def all(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, args).fetchall()]


class EventTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.db.close)
        self.app = FastAPI()
        self.owner_calls = 0
        self.identity_calls = 0
        self.snapshot_calls = 0
        self.snapshot_action = None
        self.expired_content = set()
        self.sid, self.other = "session-a", "session-b"
        self.create_session(self.sid, "owner-a", "tenant-a")
        self.create_session(self.other, "owner-b", "tenant-b")
        self.store.execute("INSERT INTO credentials VALUES(?,?,?,?)", ("token-a", "owner-a", "tenant-a", time.time()+3600))
        self.store.execute("INSERT INTO credentials VALUES(?,?,?,?)", ("token-b", "owner-b", "tenant-b", time.time()+3600))
        self.store.execute("INSERT INTO credentials VALUES(?,?,?,?)", ("wrong-tenant", "owner-a", "tenant-b", time.time()+3600))
        self.store.execute("INSERT INTO invites VALUES(?,?,?,0)", ("invite", self.sid, time.time()+3600))
        self.store.execute("INSERT INTO viewer_grants VALUES(?,?,?)", ("viewer", "invite", time.time()+3600))

        @self.app.exception_handler(FixtureError)
        async def failure(request, exc):
            return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

        install_events(self.app, self.store, self.identity, self.owner, FixtureError, self.snapshot)

        @self.app.get("/v1/sessions/{session_id}")
        async def get_session(session_id: str, request: Request):
            self.read_authorization(request, session_id)
            value = await self.snapshot(session_id)
            self.read_authorization(request, session_id)
            return value

        @self.app.delete("/v1/sessions/{session_id}")
        async def delete_session(session_id: str, request: Request):
            self.owner(request, session_id, True)
            self.store.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            return {"ok": True}

        self.client = TestClient(self.app, backend_options={"loop_factory": NoSocketLoop})
        # TestClient drives ASGI in memory. Even accidental outbound/listening
        # attempts during these requests must fail, rather than using a service.
        for operation in ("bind", "listen", "connect", "connect_ex"):
            guard = patch.object(socket.socket, operation, side_effect=AssertionError("no socket operations allowed"))
            guard.start()
            self.addCleanup(guard.stop)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_session(self, sid, owner, tenant):
        self.store.execute("INSERT INTO sessions(id,owner_id,tenant_id,title) VALUES(?,?,?,?)", (sid, owner, tenant, "fixture " + sid))
        self.store.execute("INSERT INTO tracks VALUES(?,?)", ("track-" + sid, sid))

    def identity(self, request, mutation=False, viewer=False):
        self.identity_calls += 1
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        row = self.store.one("SELECT * FROM credentials WHERE token=? AND expires>?", (token, time.time()))
        if row:
            return row
        if viewer and not mutation:
            grant = self.store.one(
                "SELECT i.session_id FROM viewer_grants g JOIN invites i ON i.id=g.invite_id "
                "WHERE g.token=? AND g.expires>? AND i.expires>? AND i.revoked=0",
                (token, time.time(), time.time()),
            )
            if grant:
                return {"viewer_session": grant["session_id"]}
        raise FixtureError(401, "invalid_auth")

    def owner(self, request, sid, mutation=False):
        self.owner_calls += 1
        user = self.identity(request, mutation=mutation)
        row = self.store.one("SELECT * FROM sessions WHERE id=? AND owner_id=? AND tenant_id=?",
                             (sid, user["user_id"], user["tenant_id"]))
        if not row:
            raise FixtureError(404, "session_not_found")
        self.content_gate(sid)
        return user, row

    def read_authorization(self, request, sid):
        user = self.identity(request, viewer=True)
        row = self.store.one("SELECT * FROM sessions WHERE id=?", (sid,))
        if not row or not (user.get("viewer_session") == sid or
                           user.get("user_id") == row["owner_id"] and user.get("tenant_id") == row["tenant_id"]):
            raise FixtureError(404, "session_not_found")
        self.content_gate(sid)

    def content_gate(self, sid):
        if not self.store.one("SELECT id FROM sessions WHERE id=?", (sid,)):
            raise FixtureError(404, "session_not_found")
        if sid in self.expired_content:
            raise FixtureError(410, "content_expired")

    async def snapshot(self, sid):
        self.snapshot_calls += 1
        self.content_gate(sid)
        row = self.store.one("SELECT * FROM sessions WHERE id=?", (sid,))
        row["completed"] = bool(row["completed"])
        row["segments"] = self.store.all("SELECT * FROM segments WHERE session_id=? ORDER BY start_ms,id", (sid,))
        for segment in row["segments"]:
            segment["is_final"] = bool(segment["is_final"])
            segment["segment_id"] = segment["id"]
        action, self.snapshot_action = self.snapshot_action, None
        if action:
            action()
        await asyncio.sleep(0)  # deliberate permission/deletion race boundary
        return row

    def get(self, sid=None, token="token-a", **params):
        return self.client.get("/v1/sessions/" + (sid or self.sid) + "/events",
                               headers={"Authorization": "Bearer " + token}, params=params)

    def poll(self, **params):
        response = self.get(**params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def state(self, value="live", sid=None):
        sid = sid or self.sid
        self.store.execute("UPDATE sessions SET state=?,version=version+1 WHERE id=?", (value, sid))
        return str(self.store.one("SELECT latest_cursor FROM session_event_heads WHERE session_id=?", (sid,))["latest_cursor"])

    def segment(self, seg="segment-a", sid=None, source="fixture source", translated=None, revision=1,
                source_revision=1, final=1, translation_state="pending"):
        sid = sid or self.sid
        self.store.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (seg, sid, "track-"+sid, 10, 20, source, translated, revision, source_revision,
                            final, "test-fixture-only", translation_state))
        return str(self.store.one("SELECT latest_cursor FROM session_event_heads WHERE session_id=?", (sid,))["latest_cursor"])

    def count(self, sid=None):
        return self.store.one("SELECT COUNT(*) AS n FROM session_events WHERE session_id=?", (sid or self.sid,))["n"]

    def test_schema_foreign_keys_immutable_payload_and_reinstall(self):
        tables = self.store.all("PRAGMA table_info(session_events)")
        self.assertEqual([row["name"] for row in tables],
                         ["event_cursor", "session_id", "track_id", "segment_id", "type", "payload", "created"])
        self.assertEqual(tables[0]["type"], "INTEGER")
        self.assertEqual(tables[0]["pk"], 1)
        foreign = self.store.all("PRAGMA foreign_key_list(session_events)")
        self.assertTrue(all(row["on_delete"] == "CASCADE" for row in foreign))
        self.state()
        for sql in ("UPDATE session_events SET payload='{}'", "UPDATE session_events SET created=0",
                    "UPDATE session_events SET session_id='session-b'", "UPDATE session_events SET event_cursor=10"):
            with self.subTest(sql=sql), self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                self.store.execute(sql)
        install_events(FastAPI(), self.store, self.identity, self.owner, FixtureError, self.snapshot)
        self.segment()
        self.assertEqual(self.count(), 2)

    def test_missing_after_and_zero_use_same_current_snapshot_path(self):
        self.segment()
        expected = self.client.get("/v1/sessions/"+self.sid, headers={"Authorization": "Bearer token-a"}).json()
        first = self.poll()
        self.assertEqual(first, self.poll(after="0"))
        self.assertEqual(first["snapshot"], expected)
        self.assertEqual(first["events"], [])
        self.assertFalse(first["resync_required"])
        self.assertEqual(first["cursor"], "1")
        self.assertEqual(self.get().headers["cache-control"], "no-store")

    def test_empty_session_initial_cursor_does_not_expose_other_session_activity(self):
        self.state(sid=self.other)
        first = self.poll()
        self.assertEqual(first["cursor"], "0")
        self.assertEqual(first["snapshot"]["segments"], [])
        self.assertFalse(first["resync_required"])

    def test_owner_tenant_scope_and_limited_viewer_readonly(self):
        base = self.state()
        self.segment()
        for sid, token in ((self.sid, "token-b"), (self.other, "token-a"), (self.sid, "wrong-tenant"),
                           (self.other, "viewer"), ("nonexistent", "token-a")):
            with self.subTest(sid=sid, token=token):
                self.assertEqual(self.get(sid=sid, token=token).status_code, 404)
        self.assertEqual(self.get(token="invalid").status_code, 401)
        before = self.owner_calls
        viewer = self.poll(token="viewer", after=base)
        self.assertEqual(viewer["events"][0]["source_text"], "fixture source")
        self.assertEqual(self.owner_calls, before, "limited viewer must not be passed to owner")
        response = self.client.delete("/v1/sessions/"+self.sid, headers={"Authorization": "Bearer viewer"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.count(), 2)

    def test_invite_revoke_and_grant_invite_owner_expiry_checked_every_read(self):
        self.state()
        self.segment()
        for sql, token in (("UPDATE viewer_grants SET expires=0", "viewer"),
                           ("UPDATE invites SET expires=0", "viewer"),
                           ("UPDATE invites SET revoked=1", "viewer"),
                           ("UPDATE credentials SET expires=0 WHERE token='token-a'", "token-a")):
            with self.subTest(sql=sql):
                self.store.execute("UPDATE viewer_grants SET expires=?", (time.time()+3600,))
                self.store.execute("UPDATE invites SET expires=?,revoked=0", (time.time()+3600,))
                self.store.execute(sql)
                for after in ("0", "1"):
                    self.assertEqual(self.get(token=token, after=after).status_code, 401)

    def test_revoke_during_snapshot_rechecks_identity_after_await(self):
        self.state()
        self.snapshot_action = lambda: self.store.execute("UPDATE invites SET revoked=1 WHERE id='invite'")
        before = self.identity_calls
        response = self.get(token="viewer", after="0")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("snapshot", response.json())
        self.assertGreaterEqual(self.identity_calls-before, 2)

    def test_owner_expires_during_snapshot_and_content_expires_fail_closed(self):
        self.state()
        self.snapshot_action = lambda: self.store.execute("UPDATE credentials SET expires=0 WHERE token='token-a'")
        self.assertEqual(self.get().status_code, 401)
        self.store.execute("UPDATE credentials SET expires=? WHERE token='token-a'", (time.time()+3600,))
        self.expired_content.add(self.sid)
        self.assertEqual(self.get(after="1").status_code, 410)

    def test_delete_session_cascades_all_event_bodies_and_returns_404(self):
        self.state()
        self.segment(source="private fixture body")
        self.store.execute("DELETE FROM sessions WHERE id=?", (self.sid,))
        self.assertEqual(self.count(), 0)
        self.assertIsNone(self.store.one("SELECT * FROM session_event_heads WHERE session_id=?", (self.sid,)))
        for after in ("0", "1", str(MAX_CURSOR)):
            self.assertEqual(self.get(after=after).status_code, 404)
        self.assertNotIn("private fixture body", json.dumps(self.store.all("SELECT * FROM session_events")))

    def test_delete_while_snapshot_awaits_never_returns_captured_old_body(self):
        self.segment(source="deleted fixture body")
        self.snapshot_action = lambda: self.store.execute("DELETE FROM sessions WHERE id=?", (self.sid,))
        response = self.get()
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("deleted fixture body", response.text)
        self.assertEqual(self.count(), 0)

    def test_event_order_replay_and_revision_payloads_are_immutable(self):
        base = self.state()
        self.segment(source="revision one")
        self.store.execute("UPDATE segments SET translated_text=?,translation_state='complete',revision=2 WHERE id=?",
                           ("translation two", "segment-a"))
        first = self.poll(after=base)
        events = first["events"]
        self.assertEqual([event["type"] for event in events], ["asr.final", "translation.final"])
        self.assertEqual([event["revision"] for event in events], [1, 2])
        self.assertIsNone(events[0]["translated_text"])
        self.assertEqual(events[1]["translated_text"], "translation two")
        self.assertTrue(all(event["is_final"] is True for event in events))
        self.assertEqual(first, self.poll(after=base))
        self.store.execute("UPDATE segments SET source_text=?,source_revision=2,revision=3 WHERE id=?",
                           ("new source", "segment-a"))
        replay = self.poll(after=base)["events"]
        self.assertEqual(replay[:2], events)
        self.assertEqual(replay[2]["source_text"], "new source")
        self.assertEqual(replay[2]["source_revision"], 2)
        self.assertEqual([int(event["cursor"]) for event in replay], sorted(int(event["cursor"]) for event in replay))
        self.assertEqual(len({event["event_id"] for event in replay}), 3)
        self.assertNotIn("snapshot", first)

    def test_sql_json_escapes_payload_text_without_dynamic_sql(self):
        base = self.state()
        source = "粤语 ' \" \n \t \u0000 </script> } ; DROP TABLE sessions; -- 🙂"
        translated = "译文 \" \n ' \u0000 \\"
        self.segment(source=source)
        self.store.execute("UPDATE segments SET translated_text=?,translation_state='complete',revision=2 WHERE id=?",
                           (translated, "segment-a"))
        events = self.poll(after=base)["events"]
        self.assertEqual(events[0]["source_text"], source)
        self.assertEqual(events[1]["translated_text"], translated)
        self.assertIsNotNone(self.store.one("SELECT id FROM sessions WHERE id=?", (self.sid,)))

    def test_insert_mt_and_warning_known_branches(self):
        base = self.state()
        self.segment(seg="complete", translated="already translated", revision=7, translation_state="complete")
        self.segment(seg="failed", revision=8, translation_state="failed")
        self.segment(seg="backpressure", revision=9, translation_state="skipped_backpressure")
        self.segment(seg="unknown", translation_state="unrecognized-do-not-guess")
        self.segment(seg="partial", final=0)
        events = self.poll(after=base)["events"]
        self.assertEqual([event["type"] for event in events],
                         ["asr.final", "translation.final", "asr.final", "warning", "asr.final", "warning"])
        self.assertEqual([event["code"] for event in events if event["type"] == "warning"],
                         ["translation_failed", "translation_queue_full"])
        self.assertTrue(all(event["retryable"] is True for event in events if event["type"] == "warning"))
        self.assertEqual(events[1]["revision"], 7)
        self.assertEqual(events[1]["translated_text"], "already translated")

    def test_warning_update_has_current_full_snapshot_and_noop_does_not_emit(self):
        base = self.state()
        self.segment()
        self.store.execute("UPDATE segments SET translation_state='failed',revision=2 WHERE id='segment-a'")
        self.store.execute("UPDATE segments SET source_text=source_text,revision=revision WHERE id='segment-a'")
        events = self.poll(after=base)["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual(events[1]["type"], "warning")
        self.assertEqual(events[1]["source_text"], "fixture source")
        self.assertEqual(events[1]["revision"], 2)
        self.assertEqual(events[1]["model_profile_version"], "test-fixture-only")

    def test_session_state_metadata_only_no_per_frame_version_flood(self):
        self.state()
        self.store.execute("UPDATE sessions SET version=version+50 WHERE id=?", (self.sid,))
        self.store.execute("UPDATE sessions SET state=state,completed=completed WHERE id=?", (self.sid,))
        self.store.execute("UPDATE sessions SET completed=1,version=version+1 WHERE id=?", (self.sid,))
        rows = self.store.all("SELECT type,payload FROM session_events WHERE session_id=? ORDER BY event_cursor", (self.sid,))
        self.assertEqual(len(rows), 2)
        value = json.loads(rows[1]["payload"])
        self.assertEqual(set(value), {"session_id", "state", "version", "completed"})
        self.assertIs(value["completed"], True)
        self.assertNotIn("title", value)

    def test_pagination_limit_defaults_maximum_and_exact_continuation_cursor(self):
        base = self.state()
        with self.store.transaction():
            for index in range(121):
                self.segment(seg="page-"+str(index))
        first = self.poll(after=base)
        self.assertEqual(len(first["events"]), 100)
        second = self.poll(after=first["cursor"], limit="10")
        self.assertEqual(len(second["events"]), 10)
        self.assertEqual(second["cursor"], second["events"][-1]["cursor"])
        third = self.poll(after=second["cursor"], limit="100")
        self.assertEqual(len(third["events"]), 11)
        empty = self.poll(after=third["cursor"])
        self.assertEqual(empty, {"events": [], "cursor": third["cursor"], "resync_required": False})

    def test_strict_decimal_signed64_cursor_and_query_fields(self):
        self.state()
        for value in ("", "-1", "+1", "01", "00", "1.0", "1e2", " 1", "1 ", "１", "1\n",
                      str(MAX_CURSOR+1), "9"*1000, "1 OR 1=1"):
            with self.subTest(after=value):
                self.assertEqual(self.get(after=value).status_code, 400)
        for value in ("0", "101", "-1", "1.5", "01", "true", "9"*1000):
            with self.subTest(limit=value):
                self.assertEqual(self.get(limit=value).status_code, 400)
        for params in (("after=0&after=1"), ("limit=1&limit=2"), ("unknown=ignored"), ("token=secret")):
            response = self.client.get("/v1/sessions/"+self.sid+"/events?"+params, headers={"Authorization": "Bearer token-a"})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.get(after=str(MAX_CURSOR)).status_code, 200)

    def test_retention_cap_per_session_and_old_cursor_resync(self):
        base = self.state()
        other_base = self.state(sid=self.other)
        with self.store.transaction():
            for index in range(1010):
                self.segment(seg="cap-"+str(index))
        self.assertEqual(self.count(), MAX_EVENTS)
        self.assertEqual(self.count(self.other), 1)
        response = self.poll(after=base)
        self.assertTrue(response["resync_required"])
        self.assertEqual(response["events"], [])
        self.assertEqual(len(response["snapshot"]["segments"]), 1010)
        self.assertNotEqual(response["cursor"], base)
        self.assertFalse(self.poll(sid=self.other, token="token-b", after=other_base)["resync_required"])

    def test_expiry_trim_on_request_keeps_cursor_watermark_and_replay_safety(self):
        base = self.state()
        self.segment()
        latest = self.store.one("SELECT latest_cursor FROM session_event_heads WHERE session_id=?", (self.sid,))["latest_cursor"]
        # Override only SQLite's clock in this in-memory fixture; no sleep or
        # mutating immutable created fields is necessary.
        self.store.clock_offset = 120
        response = self.poll(after=base)
        self.assertTrue(response["resync_required"])
        self.assertEqual(self.count(), 0)
        self.assertEqual(response["cursor"], str(latest))
        self.assertEqual(len(response["snapshot"]["segments"]), 1)
        self.assertEqual(self.poll()["cursor"], str(latest))
        self.assertFalse(self.poll(after=str(latest))["resync_required"])
        self.state("idle")
        self.assertGreater(int(self.poll(after=str(latest))["cursor"]), latest)

    def test_expiry_trim_runs_on_writer_trigger_without_polling(self):
        self.state()
        self.segment()
        self.store.clock_offset = 120
        cursor = self.state("idle")
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.store.one("SELECT event_cursor FROM session_events WHERE session_id=?", (self.sid,))["event_cursor"], int(cursor))

    def test_foreign_global_cursor_and_unknown_cursor_are_indistinguishable_resync(self):
        self.state()
        foreign = self.state(sid=self.other)
        self.segment(source="own fixture")
        foreign_response = self.poll(after=foreign)
        unknown_response = self.poll(after=str(MAX_CURSOR))
        self.assertEqual(foreign_response, unknown_response)
        self.assertTrue(foreign_response["resync_required"])
        self.assertEqual(foreign_response["snapshot"]["id"], self.sid)
        self.assertNotIn(self.other, json.dumps(foreign_response))
        self.assertNotIn("tenant-b", json.dumps(foreign_response))

    def test_segment_and_track_deletion_cannot_retain_old_text(self):
        base = self.state()
        self.segment(source="deleted segment")
        self.store.execute("DELETE FROM segments WHERE id='segment-a'")
        self.assertEqual(self.count(), 1)
        self.assertNotIn("deleted segment", json.dumps(self.store.all("SELECT * FROM session_events")))
        self.assertTrue(self.poll(after=base)["resync_required"])
        self.segment(seg="another", source="deleted track")
        self.store.execute("DELETE FROM tracks WHERE session_id=?", (self.sid,))
        self.assertEqual(self.count(), 1)
        self.assertNotIn("deleted track", json.dumps(self.store.all("SELECT * FROM session_events")))

    def test_trigger_events_and_highwater_roll_back_with_writer_transaction(self):
        base = self.state()
        with self.assertRaisesRegex(RuntimeError, "rollback fixture"):
            with self.store.transaction():
                self.segment()
                raise RuntimeError("rollback fixture")
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.poll(after=base), {"events": [], "cursor": base, "resync_required": False})
        self.assertIsNone(self.store.one("SELECT id FROM segments WHERE id='segment-a'"))

    def test_snapshot_race_does_not_advance_past_unobserved_revision(self):
        base = self.state()
        self.segment()
        captured = self.store.one("SELECT latest_cursor FROM session_event_heads WHERE session_id=?", (self.sid,))["latest_cursor"]
        self.snapshot_action = lambda: self.store.execute(
            "UPDATE segments SET translated_text='racing MT',translation_state='complete',revision=2 WHERE id='segment-a'")
        response = self.poll(after="0")
        self.assertEqual(response["cursor"], str(captured))
        self.assertIsNone(response["snapshot"]["segments"][0]["translated_text"])
        next_poll = self.poll(after=response["cursor"])
        self.assertEqual(next_poll["events"][0]["translated_text"], "racing MT")
        self.assertGreater(int(next_poll["cursor"]), int(base))

    def test_registered_member_uses_unified_read_authorization_not_owner(self):
        self.store.execute("INSERT INTO credentials VALUES(?,?,?,?)", ("member", "member-id", "tenant-a", time.time()+3600))
        checks = []
        def member_read(request, sid):
            user = self.identity(request, viewer=True)
            checks.append((user.get("user_id"), sid))
            if user.get("user_id") != "member-id" or sid != self.sid:
                raise FixtureError(404, "session_not_found")
        self.app.state.authorize_session_read = member_read
        self.app.state.assert_content_available = self.content_gate
        base = self.state()
        self.segment()
        previous_calls = self.owner_calls
        self.assertEqual(len(self.poll(token="member", after=base)["events"]), 1)
        self.assertEqual(self.owner_calls, previous_calls)
        self.assertGreaterEqual(len(checks), 2)
        self.assertEqual(self.snapshot_calls, 0, "sync content gate avoids full snapshot for ordinary polling")
        self.expired_content.add(self.sid)
        self.assertEqual(self.get(token="member", after=base).status_code, 410)

    def test_snapshot_projection_hook_applies_to_initial_and_resync(self):
        seen = []
        def project(user, value):
            seen.append(user)
            return {"id": value["id"], "segments": value["segments"]}
        self.app.state.project_session_snapshot = project
        self.state()
        for after in ("0", str(MAX_CURSOR)):
            value = self.poll(token="viewer", after=after)
            self.assertEqual(set(value["snapshot"]), {"id", "segments"})
        self.assertTrue(all(user.get("viewer_session") == self.sid for user in seen))

    def test_content_gate_rechecked_after_snapshot_await(self):
        self.app.state.assert_content_available = self.content_gate
        self.snapshot_action = lambda: self.expired_content.add(self.sid)
        self.assertEqual(self.get().status_code, 410)

    def test_cursor_strings_preserve_values_above_javascript_safe_integer(self):
        value = 9007199254740992
        self.store.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('session_events',?)", (value,))
        base = self.state()
        self.segment()
        response = self.poll(after=base)
        self.assertEqual(base, str(value+1))
        self.assertEqual(response["cursor"], str(value+2))
        self.assertEqual(response["events"][0]["cursor"], str(value+2))

    def test_schema_refuses_disabled_foreign_key_cascades(self):
        store = MemoryStore()
        self.addCleanup(store.db.close)
        store.execute("PRAGMA foreign_keys=OFF")
        with self.assertRaisesRegex(RuntimeError, "foreign_keys"):
            install_events(FastAPI(), store, self.identity, self.owner, FixtureError, self.snapshot)


if __name__ == "__main__":
    unittest.main()
