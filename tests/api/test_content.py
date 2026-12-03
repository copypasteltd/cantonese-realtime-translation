"""Independent content ASGI/SQLite fixtures. No sockets, lifespan, SDK or models."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import inspect
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest

import httpx

from services.api import Settings, create_app
from services.api.app import APIError
from services.api.content import install_content, MAX_EXPORT_SEGMENTS, MAX_TIMESTAMP_MS
from services.api.store import digest

ORIGIN = "http://127.0.0.1:18930"


class ContentMockProvider:
    async def health(self):
        return {"ready": False, "profile": "content-fixture-only"}

    async def transcribe(self, *args, **kwargs):
        raise AssertionError("Content tests must not invoke inference")

    async def translate(self, *args, **kwargs):
        raise AssertionError("Content tests must not invoke translation")


def install_manually(app):
    # Obtain the existing production auth closures without changing app.py or
    # importing any other test fixture. This models the lead's install hook.
    route = next(r for r in app.routes if r.path == "/v1/sessions/{session_id}/export")
    owner = inspect.getclosurevars(route.endpoint).nonlocals["owner"]
    identity = inspect.getclosurevars(owner).nonlocals["identity"]
    return install_content(app, app.state.store, identity, owner, APIError)


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "content.sqlite3")
        self.app = create_app(Settings(db_path=self.path), provider=ContentMockProvider())
        self.store = self.app.state.store
        self.hook = install_manually(self.app)
        self.seed_owner("u1", "t1", "fixture-owner", "csrf-owner")
        self.seed_owner("u2", "t2", "fixture-other", "csrf-other")
        with self.store.transaction() as db:
            for sid, uid, tenant in (("s1", "u1", "t1"), ("s2", "u2", "t2"), ("empty", "u1", "t1")):
                db.execute("INSERT INTO sessions(id,owner_id,tenant_id,title,scenario,language_pair,created) VALUES(?,?,?,?,?,?,?)",
                           (sid, uid, tenant, "中文測試会话", "meeting", "yue-zh-CN", time.time()))
            db.execute("""INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,
                       last_seen,token_hash,token_expires,origin_scope) VALUES('trk1','s1','mic',
                       'fixture-only','ended',1,0,'fixture-stream',0,'web')""")
            db.execute("""INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,
                       last_seen,token_hash,token_expires,origin_scope) VALUES('trk2','s2','mic',
                       'fixture-only','ended',1,0,'fixture-stream-other',0,'web')""")
        self.add_segment("seg1", "粵語原稿，繁體𠮷 👩🏽‍💻 é", "机器翻译")
        self.add_segment("foreign", "private fixture", "private fixture", sid="s2", track="trk2")
        self.root = "/v1/sessions/s1"
        self.edits = self.root + "/segments/seg1/edits"
        self.history = self.root + "/segments/seg1/history"
        self.export = self.root + "/transcript/export"

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def seed_owner(self, uid, tenant, token, csrf):
        with self.store.transaction() as db:
            db.execute("INSERT INTO tenants VALUES(?,?)", (tenant, "Fixture tenant"))
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)", (uid, tenant, uid + "@example.test", "Fixture", "not-a-login-hash"))
            db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires) VALUES(?,?,?,?,?)", (digest(token), uid, "cookie", csrf, time.time() + 600))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memberships'").fetchone():
                db.execute("INSERT INTO memberships(tenant_id,user_id,role,status,created) VALUES(?,?,'member','active',?)", (tenant, uid, time.time()))

    def add_segment(self, seg, source, translation=None, *, sid="s1", track="trk1", start=1001, end=2999):
        self.store.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (seg, sid, track, start, end, source, translation, 1, 1, 1, "fixture-model-v1", "ready"))

    def request(self, method, path, *, token="fixture-owner", csrf="csrf-owner", headers=None, **kwargs):
        async def run():
            # ASGITransport does not run lifespan, bind a socket, or start manager.
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN,
                                        cookies={"cav_session": token} if token else {}) as client:
                return await client.request(method, path, headers={"Origin": ORIGIN, "X-CSRF-Token": csrf, **(headers or {})}, **kwargs)
        return asyncio.run(run())

    def save(self, expected=0, **fields):
        return self.request("POST", self.edits, json={"expected_edit_version": expected, **fields})

    def test_install_is_additive_idempotent_and_has_no_route_collision(self):
        before = self.store.all("SELECT * FROM segments ORDER BY id")
        routes = len(self.app.routes)
        self.assertIs(install_manually(self.app), self.hook)
        self.assertEqual(len(self.app.routes), routes)
        self.assertEqual(before, self.store.all("SELECT * FROM segments ORDER BY id"))
        self.assertEqual(self.request("GET", self.root + "/export").status_code, 200)
        self.assertEqual(self.request("GET", self.export).status_code, 200)
        self.assertIsNone(self.app.state.streams.reaper)

    def test_history_trigger_snapshots_machine_and_edits_do_not_change_machine(self):
        original = self.store.one("SELECT * FROM segments WHERE id='seg1'")
        original_history = self.request("GET", self.history).json()["history"]
        saved = self.save(source_text="人工粵語", reason="校對")
        self.assertEqual(saved.status_code, 201)
        edit = saved.json()["human_edit"]
        self.assertEqual((edit["machine_revision"], edit["source_revision"], edit["author_id"]), (1, 1, "u1"))
        self.assertTrue(edit["created_at"])
        self.assertEqual(original, self.store.one("SELECT * FROM segments WHERE id='seg1'"))
        self.assertEqual(original_history, self.request("GET", self.history).json()["history"])
        self.store.execute("""UPDATE segments SET source_text=?,translated_text=?,revision=2,
                           source_revision=2,model_profile_version='fixture-v2',is_final=0,
                           translation_state='pending' WHERE id='seg1'""", ("机器新稿", "新机器翻译"))
        result = self.request("GET", self.history).json()
        self.assertEqual([h["revision"] for h in result["history"]], [1, 2])
        self.assertEqual(result["history"][0], original_history[0])
        self.assertEqual(result["history"][1]["source_text"], "机器新稿")
        self.assertFalse(result["history"][1]["is_final"])
        self.assertEqual(result["history"][1]["translation_state"], "pending")
        self.assertTrue(result["history"][1]["captured_at"])
        self.assertEqual(result["human_edits"], [edit])
        decorated = self.hook("s1")["seg1"]
        self.assertEqual(decorated["effective_source_text"], "人工粵語")
        self.assertEqual(decorated["effective_translated_text"], "新机器翻译")
        self.assertEqual(decorated["edit_version"], 1)
        self.assertNotIn("source_text", decorated)
        self.assertEqual(self.request("GET", self.edits).json()["human_edits"], [edit])
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.execute("UPDATE transcript_history SET revision=99 WHERE segment_id='seg1'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.execute("UPDATE human_edits SET source_text='bad' WHERE segment_id='seg1'")

    def test_optimistic_versions_partial_updates_and_transaction_rollback(self):
        self.assertEqual(self.save(source_text="人工原稿").status_code, 201)
        self.assertEqual(self.save(source_text="stale fixture").status_code, 409)
        self.assertEqual(self.save(5, translated_text="future fixture").status_code, 409)
        result = self.save(1, translated_text="人工译文")
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json()["human_edit"]["source_text"], "人工原稿")
        self.assertEqual(result.json()["edit_version"], 2)
        self.assertEqual(len(self.request("GET", self.edits).json()["human_edits"]), 2)
        self.assertFalse(self.store.db.in_transaction)
        missing = self.request("POST", self.root + "/segments/foreign/edits", json={"expected_edit_version": 0, "source_text": "no"})
        self.assertEqual(missing.status_code, 404)

    def test_cross_owner_viewer_and_csrf_blocked_on_every_route(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO invites VALUES(?,?,?,?,0)", ("inv", "s1", digest("fixture-secret"), time.time() + 600))
            db.execute("INSERT INTO viewer_grants VALUES(?,?,?)", (digest("fixture-viewer"), "inv", time.time() + 600))
        for url in (self.history, self.edits, self.root + "/search?q=中文", self.export):
            with self.subTest(url=url):
                self.assertEqual(self.request("GET", url, token="fixture-other").status_code, 404)
                self.assertEqual(self.request("GET", url, token=None, headers={"Authorization": "Bearer fixture-viewer"}).status_code, 401)
                self.assertEqual(self.request("GET", url, token=None).status_code, 401)
        data = {"expected_edit_version": 0, "source_text": "fixture"}
        self.assertEqual(self.request("POST", self.edits, token="fixture-other", csrf="csrf-other", json=data).status_code, 404)
        self.assertEqual(self.request("POST", self.edits, token=None, headers={"Authorization": "Bearer fixture-viewer"}, json=data).status_code, 401)
        self.assertEqual(self.request("POST", self.edits, csrf="wrong", json=data).status_code, 403)
        self.assertEqual(self.request("POST", self.edits, headers={"Origin": "http://evil.test"}, json=data).status_code, 403)
        # Even a different owner in the same tenant is not authorized.
        self.store.execute("UPDATE users SET tenant_id='t1' WHERE id='u2'")
        if self.store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memberships'"):
            self.store.execute("INSERT INTO memberships(tenant_id,user_id,role,status,created) VALUES('t1','u2','member','active',?)", (time.time(),))
        self.assertEqual(self.request("GET", self.history, token="fixture-other").status_code, 404)

    def test_strict_schema_blank_false_and_invalid_unicode(self):
        for body in ({"expected_edit_version": False, "source_text": "x"},
                     {"expected_edit_version": "0", "source_text": "x"},
                     {"expected_edit_version": -1, "source_text": "x"},
                     {"expected_edit_version": 0},
                     {"expected_edit_version": 0, "source_text": False},
                     {"expected_edit_version": 0, "source_text": None},
                     {"expected_edit_version": 0, "source_text": " \t\n"},
                     {"expected_edit_version": 0, "source_text": "\u200b\u2060"},
                     {"expected_edit_version": 0, "source_text": "x" * 20001},
                     {"expected_edit_version": 0, "source_text": "x", "extra": True},
                     {"expected_edit_version": 0, "source_text": "x", "reason": "r" * 1001}):
            self.assertEqual(self.request("POST", self.edits, json=body).status_code, 422)
        for raw in (b'{"expected_edit_version":0,"source_text":"\\ud800"}',
                    b'{"expected_edit_version":0,"source_text":"\xff"}',
                    b'{"expected_edit_version":0,"source_text":"a","source_text":"b"}'):
            self.assertEqual(self.request("POST", self.edits, content=raw, headers={"Content-Type": "application/json"}).status_code, 400)
        self.assertEqual(self.save(source_text="繁體𠮷、简体，é 👩🏽‍💻").status_code, 201)

    def test_search_is_literal_and_machine_plus_latest_human(self):
        literal = "50%_!\\中文"
        self.add_segment("literal", literal, "机器查询")
        self.add_segment("wildcard-decoy", "50anything中文", "unrelated")
        self.assertEqual(self.save(source_text="人工搜索一", translated_text="人工翻译搜索").status_code, 201)
        for query, expected in ((literal, {"literal"}), ("%", {"literal"}), ("_", {"literal"}),
                                ("\\", {"literal"}), ("!", {"literal"}), ("人工翻译搜索", {"seg1"}),
                                ("机器翻译", {"seg1"}), ("' OR 1=1 --", set())):
            result = self.request("GET", self.root + "/search", params={"q": query})
            self.assertEqual(result.status_code, 200)
            self.assertEqual({r["id"] for r in result.json()["segments"]}, expected)
        for params in ({"q": ""}, {"q": " "}, {"q": "x", "limit": 101}, {"q": "x", "offset": -1}):
            self.assertEqual(self.request("GET", self.root + "/search", params=params).status_code, 422)
        self.assertEqual(self.save(1, source_text="人工搜索二").status_code, 201)
        self.assertEqual(self.request("GET", self.root + "/search", params={"q": "人工搜索一"}).json()["segments"], [])
        for index in range(103):
            self.add_segment("page" + str(index), "分页fixture", start=index * 10, end=index * 10 + 1)
        page = self.request("GET", self.root + "/search", params={"q": "分页", "limit": 100, "offset": 100}).json()
        self.assertEqual(len(page["segments"]), 3)

    def test_exports_machine_reviewed_hash_metadata_and_segment_times(self):
        self.assertEqual(self.save(translated_text="人工译文𠮷").status_code, 201)
        machine = self.request("GET", self.export, params={"format": "json"})
        reviewed = self.request("GET", self.export, params={"format": "json", "edition": "reviewed"})
        self.assertEqual(machine.status_code, 200)
        m, r = machine.json(), reviewed.json()
        self.assertEqual(m["segments"][0]["translated_text"], "机器翻译")
        self.assertEqual(r["segments"][0]["translated_text"], "人工译文𠮷")
        self.assertEqual(r["segments"][0]["machine"]["translated_text"], "机器翻译")
        self.assertEqual(r["segments"][0]["human_edit"]["author_id"], "u1")
        self.assertEqual(machine.headers["X-Result-Version"], m.pop("result_version"))
        computed = hashlib.sha256(json.dumps(m, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(computed, machine.headers["X-Result-Version"])
        self.assertNotEqual(machine.headers["X-Result-Version"], reviewed.headers["X-Result-Version"])
        for fmt, content_type in (("txt", "text/plain"), ("srt", "application/x-subrip"), ("vtt", "text/vtt")):
            result = self.request("GET", self.export, params={"format": fmt, "edition": "reviewed"})
            self.assertEqual(result.status_code, 200)
            self.assertIn(content_type, result.headers["Content-Type"])
            self.assertEqual(result.headers["X-Result-Version"], reviewed.headers["X-Result-Version"])
            self.assertIn("人工译文𠮷", result.text)
            self.assertIn("[human]", result.text)
            if fmt != "txt":
                self.assertEqual(result.text.count(" --> "), 1)
                self.assertIn("00:00:01" + ("," if fmt == "srt" else ".") + "001 --> 00:00:02", result.text)
        original_version = reviewed.headers["X-Result-Version"]
        self.store.execute("UPDATE segments SET revision=2 WHERE id='seg1'")
        newer = self.request("GET", self.export, params={"format": "json", "edition": "reviewed"})
        self.assertNotEqual(original_version, newer.headers["X-Result-Version"])
        self.assertEqual(self.request("GET", self.export, params={"format": "html"}).status_code, 422)
        self.assertEqual(self.request("GET", self.export, params={"edition": "other"}).status_code, 422)

    def test_writable_xss_is_data_and_subtitle_markup_arrow_newline_cannot_escape(self):
        payload = '<script>alert("fixture")</script>&lt;b&gt;\n\n00:00:00.000 --> 99:00:00.000\rNOTE forged'
        self.assertEqual(self.save(source_text=payload, translated_text="<v Speaker>人工\u2028字幕").status_code, 201)
        self.assertEqual(self.request("GET", self.edits).json()["human_edits"][0]["source_text"], payload)
        for fmt in ("srt", "vtt"):
            result = self.request("GET", self.export, params={"format": fmt, "edition": "reviewed"})
            self.assertEqual(result.status_code, 200)
            self.assertNotIn("<script>", result.text)
            self.assertNotIn("<v Speaker>", result.text)
            self.assertIn("&lt;script&gt;", result.text)
            self.assertIn("&amp;lt;b&amp;gt;", result.text)
            self.assertEqual(result.text.count(" --> "), 1)
            self.assertNotIn("\nNOTE forged", result.text)
            self.assertEqual(result.headers["X-Content-Type-Options"], "nosniff")
            self.assertIn("attachment;", result.headers["Content-Disposition"])

    def test_empty_invalid_and_upper_bound_timestamps(self):
        for fmt, expected in (("srt", ""), ("vtt", "WEBVTT\n\n")):
            result = self.request("GET", "/v1/sessions/empty/transcript/export", params={"format": fmt})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.text, expected)
        for start, end in ((-1, 100), (100, 100), (100, 50), (1, MAX_TIMESTAMP_MS + 1), (0.5, 10)):
            self.store.execute("UPDATE segments SET start_ms=?,end_ms=? WHERE id='seg1'", (start, end))
            for fmt in ("srt", "vtt"):
                self.assertEqual(self.request("GET", self.export, params={"format": fmt}).status_code, 422)
        self.store.execute("UPDATE segments SET start_ms=?,end_ms=? WHERE id='seg1'", (MAX_TIMESTAMP_MS - 1, MAX_TIMESTAMP_MS))
        self.assertIn("99:59:59,998 --> 99:59:59,999", self.request("GET", self.export, params={"format": "srt"}).text)
        self.store.execute("UPDATE segments SET source_text='',translated_text=NULL WHERE id='seg1'")
        self.assertEqual(self.request("GET", self.export, params={"format": "vtt"}).text, "WEBVTT\n\n")

    def test_export_rejects_more_than_ten_thousand_segments(self):
        with self.store.transaction() as db:
            db.executemany("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (("bulk" + str(i), "s1", "trk1", i, i + 1, "fixture", None, 1, 1, 1, "fixture", "pending")
                            for i in range(MAX_EXPORT_SEGMENTS)))
        for fmt in ("txt", "json", "srt", "vtt"):
            self.assertEqual(self.request("GET", self.export, params={"format": fmt}).status_code, 413)

    def test_actual_sqlite_concurrent_cas_with_independent_connection(self):
        other_app = create_app(Settings(db_path=self.path), provider=ContentMockProvider())
        install_manually(other_app)
        barrier = threading.Barrier(2)
        def save_to(app, text):
            async def run():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
                                            cookies={"cav_session": "fixture-owner"}) as client:
                    barrier.wait(timeout=5)
                    return (await client.post(self.edits, headers={"Origin": ORIGIN, "X-CSRF-Token": "csrf-owner"},
                                              json={"expected_edit_version": 0, "source_text": text})).status_code
            return asyncio.run(run())
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(save_to, app, text) for app, text in ((self.app, "版本甲"), (other_app, "版本乙"))]
                self.assertEqual(sorted(f.result(timeout=10) for f in futures), [201, 409])
            self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM human_edits WHERE segment_id='seg1'")["n"], 1)
        finally:
            other_app.state.store.db.close()

    def test_export_snapshot_is_consistent_across_external_machine_writer(self):
        connection = sqlite3.connect(self.path, isolation_level=None)
        changed = False
        def trace(sql):
            nonlocal changed
            if not changed and sql.startswith("SELECT * FROM segments WHERE session_id="):
                changed = True
                connection.execute("UPDATE segments SET source_text='new fixture',revision=2 WHERE id='seg1'")
        self.store.db.set_trace_callback(trace)
        try:
            result = self.request("GET", self.export, params={"format": "json"})
        finally:
            self.store.db.set_trace_callback(None)
            connection.close()
        self.assertTrue(changed)
        self.assertEqual(result.status_code, 200)
        item = result.json()["segments"][0]
        self.assertEqual(item["machine"]["revision"], 1)
        self.assertNotEqual(item["source_text"], "new fixture")
        next_result = self.request("GET", self.export, params={"format": "json"})
        self.assertEqual(next_result.json()["segments"][0]["machine"]["revision"], 2)
        self.assertNotEqual(result.headers["X-Result-Version"], next_result.headers["X-Result-Version"])

    def test_delete_cascades_private_content(self):
        self.assertEqual(self.save(source_text="fixture human").status_code, 201)
        self.store.execute("DELETE FROM sessions WHERE id='s1'")
        self.assertEqual(self.store.all("SELECT * FROM human_edits WHERE session_id='s1'"), [])
        self.assertEqual(self.store.all("SELECT * FROM transcript_history WHERE session_id='s1'"), [])
        self.assertEqual(self.request("GET", self.history).status_code, 404)


if __name__ == "__main__":
    unittest.main()
