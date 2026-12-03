"""Bounded realtime protocol. Receipt ACKs are not durable transcription promises."""
import asyncio
import math
import time
from dataclasses import dataclass, field
from contextlib import suppress

from starlette.websockets import WebSocketDisconnect

from .audio import decode_frame, FrameError, Segmenter, QUEUE_SAMPLES
from .store import digest, uid
from .security import MAX_BINARY_BYTES, control_json
from .same_lease_replay import ReplayWindow, ReplayError, ReplayDeferred
from .audio_profiles import AudioProfileError, audio_profile_descriptor, validate_authenticate_audio_profile


@dataclass
class Connection:
    websocket: object
    track: dict
    generation: int
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    queued_samples: int = 0
    ending: bool = False
    disconnected: bool = False
    superseded: bool = False
    worker: object = None
    asr_worker: object = None
    mt_worker: object = None
    phrases: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=3))
    translations: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=3))
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    stop_code: str | None = None
    drain_deadline: float | None = None
    body_guard: object = None
    online_mode: bool = False
    online_handle: object = None
    online_partial: dict | None = None
    online_draft: dict | None = None
    draft_translation: object = None
    gap_replay: object = None
    replay_complete: dict | None = None
    replay_guard: object = None
    audio_profile: str | None = None

    async def send(self, value):
        if self.disconnected or self.superseded:
            return
        async with self.send_lock:
            # A sender may have waited behind another send while its membership was revoked.
            if self.disconnected or self.superseded:
                return
            if value.get("type") in {"audio.replay_request", "audio.replay_complete"}:
                if self.gap_replay is None or self.ending or self.replay_guard is not None and not self.replay_guard():
                    return
                if self.body_guard is not None and not self.body_guard():
                    return
                try:
                    self.gap_replay.check()
                except ReplayError as problem:
                    raise ProtocolError(problem.code) from None
            carries_content = any(key in value for key in ("source_text", "translated_text", "reviewed_source_text", "reviewed_translated_text"))
            if carries_content and self.body_guard is not None and not self.body_guard():
                return
            if value.get("kind") == "translation-draft":
                from .draft_translation import draft_matches
                if self.online_draft is None or value.get("revision") != self.online_draft.get("revision") or not draft_matches(self, value):
                    return
            try:
                await self.websocket.send_json(value)
            except (RuntimeError, WebSocketDisconnect, OSError):
                self.disconnected = True


class ProtocolError(Exception):
    def __init__(self, code):
        self.code = code


class StreamManager:
    def __init__(self, store, settings, provider, readiness=None):
        self.store, self.settings, self.provider = store, settings, provider
        self.readiness = readiness
        self.connections = {}
        self.tasks = set()
        self.reaper = None
        # The configured local worker has one ASR slot and one independent MT slot.
        # Queue here rather than admitting a second same-stage call that gets worker_busy.
        self.asr_slots = asyncio.Semaphore(1)
        self.mt_slots = asyncio.Semaphore(1)
        self.final_mt_waiters = 0

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def start(self):
        if self.reaper is None:
            self.reaper = self.spawn(self.reap_loop())

    async def close(self):
        for context in self.connections.values():
            if context.draft_translation is not None:
                context.draft_translation.close()
            if context.gap_replay is not None:
                context.gap_replay.clear()
            context.replay_complete = None
            context.online_draft = None
        for task in list(self.tasks):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)
        self.connections.clear()

    async def reap_loop(self):
        while True:
            await asyncio.sleep(0.25)
            self.store.reap(self.settings.lease_timeout_seconds)
            retention = getattr(self, "retention", None)
            if retention is not None:
                retention.sweep(budget=50)
            for track_id, context in list(self.connections.items()):
                track = self.store.one("SELECT state,lease_generation FROM tracks WHERE id=?", (track_id,))
                if not track or track["state"] == "ended" or track["lease_generation"] != context.generation:
                    context.superseded = True
                    if context.worker:
                        context.worker.cancel()
                    with suppress(Exception):
                        await context.websocket.close(code=4008, reason="lease_expired")
                    self.connections.pop(track_id, None)
                elif not context.ending:
                    problem = self.authorization_problem(self.store.one("SELECT * FROM tracks WHERE id=?", (track_id,)), context)
                    if problem:
                        await self.stop_admission(context, problem)
                if context.ending and context.drain_deadline is not None and time.monotonic() >= context.drain_deadline:
                    context.superseded = True
                    if context.worker:
                        context.worker.cancel()
                    self.finish_track(context)
                    with suppress(Exception):
                        await context.websocket.close(code=4408, reason="drain_timeout")

    def authorization_problem(self, track, context=None):
        if not track:
            return "stale_lease"
        now = time.time()
        session = self.store.one("SELECT id,owner_id,tenant_id,started_at FROM sessions WHERE id=?", (track["session_id"],))
        auth = self.store.one("SELECT a.user_id,a.active_tenant_id,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE a.hash=? AND a.expires>?", (track["auth_hash"], now))
        access = getattr(self, "access", None)
        authorized = access.track_allowed(auth, session) if access else bool(session and auth and auth["user_id"] == session["owner_id"] and auth["tenant_id"] == session["tenant_id"])
        if not authorized:
            return "auth_revoked"
        retention = getattr(self, "retention", None)
        if retention is not None and not retention.check_session(track["session_id"])["accessible"]:
            return "content_unavailable"
        if track["token_expires"] <= now or context is not None and context.track["token_expires"] <= now:
            return "stream_token_expired"
        if session["started_at"] is None or now >= session["started_at"] + self.settings.max_session_seconds:
            return "session_duration_exceeded"
        return None

    @staticmethod
    def remaining(track):
        remaining = math.ceil(track["token_expires"] - time.time())
        if remaining <= 0:
            raise ProtocolError("stream_token_expired")
        return remaining

    def begin_drain(self, context):
        if not context.ending:
            context.ending = True
            if context.gap_replay is not None:
                context.gap_replay.clear()
            context.replay_complete = None
            if context.draft_translation is not None:
                context.draft_translation.close()
            context.online_draft = None
            context.drain_deadline = time.monotonic() + self.settings.drain_timeout_seconds
            with self.store.transaction() as db:
                db.execute("UPDATE tracks SET state='draining' WHERE id=? AND lease_generation=? AND state!='ended'", (context.track["id"], context.generation))
                self.refresh_session(db, context.track["session_id"])
            context.queue.put_nowait(None)

    async def cancel_online(self, context):
        handle, context.online_handle = context.online_handle, None
        context.online_partial = None
        context.online_draft = None
        if context.draft_translation is not None:
            context.draft_translation.close()
        if handle is not None:
            with suppress(Exception):
                async with asyncio.timeout(2.1):
                    await handle.cancel()

    async def revoke_connection(self, context, code, *, persist=True):
        """Security revocation discards queued/in-flight results, unlike a normal end."""
        if context.superseded:
            return
        context.stop_code = code
        context.ending = True
        if context.gap_replay is not None:
            context.gap_replay.clear()
        context.replay_complete = None
        context.superseded = True
        context.online_partial = None
        context.online_draft = None
        if context.draft_translation is not None:
            context.draft_translation.close()
        if persist:
            with self.store.transaction() as db:
                db.execute("UPDATE tracks SET state='ended',lease_generation=lease_generation+1,pending_token_hash=NULL,pending_token_expires=NULL WHERE id=? AND lease_generation=?", (context.track["id"], context.generation))
                self.refresh_session(db, context.track["session_id"])
        tasks = [task for task in (context.worker, context.asr_worker, context.mt_worker) if task is not None and task is not asyncio.current_task()]
        for task in tasks:
            if not task.done():
                task.cancel()
        for queue in (context.queue, context.phrases, context.translations):
            while not queue.empty():
                try:
                    queue.get_nowait()
                    queue.task_done()
                except (asyncio.QueueEmpty, ValueError):
                    break
        context.queued_samples = 0
        context.ended.set()
        if self.connections.get(context.track["id"]) is context:
            self.connections.pop(context.track["id"], None)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.cancel_online(context)
        if context.websocket is not None and not context.disconnected:
            with suppress(Exception):
                async with asyncio.timeout(1):
                    async with context.send_lock:
                        await context.websocket.send_json({"type": "error", "code": code, "message": code, "track_id": context.track["id"], "retryable": False})
            with suppress(Exception):
                await context.websocket.close(code=4403, reason=code)
        context.disconnected = True

    async def stop_admission(self, context, code):
        if code in {"auth_revoked", "workspace_changed", "content_unavailable"}:
            await self.revoke_connection(context, code)
            return
        if context.stop_code is None:
            context.stop_code = code
            self.begin_drain(context)
            await context.send({"type": "error", "code": code, "message": code, "track_id": context.track["id"], "retryable": False})

    async def revoke_credentials(self, credential_hashes):
        """Post-commit cleanup only: the security transaction already invalidated rows."""
        credentials = set(credential_hashes)
        for context in list(self.connections.values()):
            if context.track.get("auth_hash") in credentials:
                await self.revoke_connection(context, "auth_revoked", persist=False)

    async def end_owner(self, owner_id, credential_hashes=None):
        credentials = set(credential_hashes or [r["hash"] for r in self.store.all("SELECT hash FROM auth_tokens WHERE user_id=?", (owner_id,))])
        if not credentials:
            return
        placeholders = ",".join("?" for _ in credentials)
        with self.store.transaction() as db:
            rows = db.execute("SELECT DISTINCT session_id AS id FROM tracks WHERE auth_hash IN (" + placeholders + ")", tuple(credentials)).fetchall()
            db.execute("UPDATE tracks SET state='ended',lease_generation=lease_generation+1 WHERE state='created' AND auth_hash IN (" + placeholders + ")", tuple(credentials))
            db.execute("UPDATE tracks SET state='draining' WHERE state='active' AND auth_hash IN (" + placeholders + ")", tuple(credentials))
            for row in rows:
                self.refresh_session(db, row["id"])
        for context in list(self.connections.values()):
            if context.track["auth_hash"] in credentials:
                await self.stop_admission(context, "auth_revoked")

    @staticmethod
    def refresh_session(db, session_id):
        draining = db.execute("SELECT 1 FROM tracks WHERE session_id=? AND state='draining'", (session_id,)).fetchone()
        live = db.execute("SELECT 1 FROM tracks WHERE session_id=? AND state IN ('created','active')", (session_id,)).fetchone()
        session = db.execute("SELECT completed FROM sessions WHERE id=?", (session_id,)).fetchone()
        state = "draining" if (draining or live) and session and session["completed"] else "live" if live else "draining" if draining else "idle"
        db.execute("UPDATE sessions SET state=?,version=version+1 WHERE id=?", (state, session_id))

    def reauthenticate(self, context, token, supplied_origin):
        if context.ending or not isinstance(token, str) or not 20 <= len(token) <= 200:
            raise ProtocolError("reauthentication_failed")
        with self.store.transaction() as db:
            track = db.execute("SELECT * FROM tracks WHERE id=?", (context.track["id"],)).fetchone()
            if not track or track["lease_generation"] != context.generation or track["state"] != "active":
                raise ProtocolError("stale_lease")
            problem = self.authorization_problem(track, context)
            if problem:
                raise ProtocolError(problem)
            value = digest(token)
            if (track["auth_hash"] != context.track["auth_hash"] or track["origin_value"] != (supplied_origin or "")
                    or value != track["pending_token_hash"] or value == context.track["token_hash"]
                    or not track["pending_token_expires"] or track["pending_token_expires"] <= time.time()):
                raise ProtocolError("reauthentication_failed")
            db.execute("UPDATE tracks SET token_hash=pending_token_hash,token_expires=pending_token_expires,pending_token_hash=NULL,pending_token_expires=NULL WHERE id=?", (track["id"],))
            context.track = dict(db.execute("SELECT * FROM tracks WHERE id=?", (track["id"],)).fetchone())
        return self.remaining(context.track)

    def current(self, context):
        track = self.store.one("SELECT * FROM tracks WHERE id=?", (context.track["id"],))
        if not track or track["state"] == "ended" or track["lease_generation"] != context.generation or context.superseded:
            return False
        session = self.store.one("SELECT id,owner_id,tenant_id FROM sessions WHERE id=?", (track["session_id"],))
        auth = self.store.one("SELECT a.user_id,a.active_tenant_id,u.tenant_id FROM auth_tokens a JOIN users u ON u.id=a.user_id WHERE a.hash=? AND a.expires>?", (track["auth_hash"], time.time()))
        access = getattr(self, "access", None)
        allowed = access.track_allowed(auth, session) if access else bool(session and auth and auth["user_id"] == session["owner_id"] and auth["tenant_id"] == session["tenant_id"])
        retention = getattr(self, "retention", None)
        return bool(allowed and (retention is None or retention.check_session(track["session_id"])["accessible"]))

    def partial_segments(self, session_id):
        """Latest authorized volatile source per track; never a history/export row."""
        import copy
        return [copy.deepcopy(c.online_partial) for c in self.connections.values()
                if c.track["session_id"] == session_id and c.online_partial is not None and self.current(c)][:64]

    def translation_drafts(self, session_id):
        """Current matched volatile drafts only; no durable row, cursor or billing."""
        import copy
        from .draft_translation import draft_matches
        return [copy.deepcopy(c.online_draft) for c in self.connections.values()
                if c.track["session_id"] == session_id and c.online_draft is not None
                and self.current(c) and draft_matches(c, c.online_draft)][:64]

    def finish_track(self, context):
        if context.gap_replay is not None:
            context.gap_replay.clear()
        context.replay_complete = None
        context.online_partial = None
        context.online_draft = None
        if context.draft_translation is not None:
            context.draft_translation.close()
        with self.store.transaction() as db:
            changed = db.execute("UPDATE tracks SET state='ended' WHERE id=? AND lease_generation=?", (context.track["id"], context.generation)).rowcount
            if changed:
                self.refresh_session(db, context.track["session_id"])
        if self.connections.get(context.track["id"]) is context:
            self.connections.pop(context.track["id"], None)

    async def end_connection(self, context):
        self.begin_drain(context)
        if context.worker:
            await context.worker

    async def end_session(self, session_id):
        with self.store.transaction() as db:
            db.execute("UPDATE tracks SET state='ended',lease_generation=lease_generation+1 WHERE session_id=? AND state='created'", (session_id,))
        contexts = [c for c in self.connections.values() if c.track["session_id"] == session_id]
        if contexts:
            await asyncio.gather(*(self.end_connection(c) for c in contexts))
        with self.store.transaction() as db:
            live = db.execute("SELECT 1 FROM tracks WHERE session_id=? AND state!='ended'", (session_id,)).fetchone()
            if not live:
                db.execute("UPDATE sessions SET state='idle',version=version+1 WHERE id=? AND state!='idle'", (session_id,))

    def accept_frame(self, context, data):
        if len(data) > MAX_BINARY_BYTES:
            raise FrameError("binary_too_large")
        frame = decode_frame(data)
        with self.store.transaction() as db:
            track = db.execute("SELECT * FROM tracks WHERE id=?", (context.track["id"],)).fetchone()
            if not track or track["lease_generation"] != context.generation or track["state"] != "active":
                raise ProtocolError("stale_lease")
            problem = self.authorization_problem(track, context)
            if problem:
                raise ProtocolError(problem)
            if frame.epoch != track["epoch"]:
                raise ProtocolError("epoch_mismatch")
            previous = db.execute("SELECT * FROM frames WHERE track_id=? AND epoch=? AND seq=?", (track["id"], frame.epoch, str(frame.seq))).fetchone()
            checksum = digest(data)
            if previous:
                if previous["hash"] != checksum:
                    raise ProtocolError("frame_conflict")
                if context.gap_replay is not None:
                    try:
                        context.gap_replay.check()
                    except ReplayError as problem:
                        raise ProtocolError(problem.code) from None
                db.execute("UPDATE tracks SET last_seen=? WHERE id=? AND lease_generation=?", (time.time(), track["id"], context.generation))
                return frame, True, int(track["next_seq"])-1, int(track["next_pts"])
            if context.gap_replay is not None:
                session_scope = db.execute("SELECT state,completed FROM sessions WHERE id=?", (track["session_id"],)).fetchone()
                if context.ending or session_scope["state"] == "draining" or session_scope["completed"]:
                    raise ProtocolError("session_draining")
                try:
                    context.gap_replay.offer(frame, int(track["next_seq"]), int(track["next_pts"]), (QUEUE_SAMPLES-context.queued_samples)//16)
                    context.gap_replay.validate_frame(frame, int(track["next_seq"]), int(track["next_pts"]))
                except ReplayError as problem:
                    raise ProtocolError(problem.code) from None
            if frame.seq != int(track["next_seq"]) or frame.pts != int(track["next_pts"]):
                raise ProtocolError("continuity_gap")
            if frame.seq >= 2**64-1:
                raise ProtocolError("sequence_exhausted")
            if frame.pts + frame.sample_count > self.settings.max_session_seconds * 16000:
                raise ProtocolError("session_duration_exceeded")
            if context.queued_samples + frame.sample_count > QUEUE_SAMPLES:
                raise ProtocolError("queue_full")
            session = db.execute("SELECT * FROM sessions WHERE id=?", (track["session_id"],)).fetchone()
            if session["state"] == "draining" or session["completed"]:
                raise ProtocolError("session_draining")
            db.execute("INSERT INTO frames VALUES(?,?,?,?,?,?)", (track["id"], frame.epoch, str(frame.seq), str(frame.pts), frame.sample_count, checksum))
            db.execute("UPDATE tracks SET next_seq=?,next_pts=?,last_seen=? WHERE id=? AND lease_generation=?", (str(frame.seq+1), str(frame.pts+frame.sample_count), time.time(), track["id"], context.generation))
            db.execute("UPDATE usage SET sample_count=sample_count+? WHERE session_id=?", (frame.sample_count, track["session_id"]))
            meter_key = self.store.meter_key(session["tenant_id"], session["owner_id"])
            period = time.strftime("%Y-%m-%d", time.gmtime())
            db.execute("INSERT INTO usage_ledger VALUES(?,?,?) ON CONFLICT(meter_key,period) DO UPDATE SET sample_count=sample_count+excluded.sample_count", (meter_key, period, frame.sample_count))
            db.execute("UPDATE sessions SET version=version+1 WHERE id=?", (track["session_id"],))
        context.queued_samples += frame.sample_count
        context.queue.put_nowait(frame)
        if context.gap_replay is not None:
            context.replay_complete = context.gap_replay.admitted(frame)
        return frame, False, frame.seq, frame.pts + frame.sample_count

    async def publish_phrase(self, context, phrase):
        if not self.current(context):
            return
        pcm, start, end = phrase[:3]
        terminology = phrase[3] if len(phrase) == 4 else None
        segment_id = uid("seg")
        try:
            async with self.asr_slots:
                result = await self.provider.transcribe(pcm, start, end)
            text = result["source_text"]
            if not isinstance(text, str):
                raise ValueError("invalid_asr")
        except asyncio.CancelledError:
            raise
        except Exception:
            if self.readiness:
                self.readiness.invalidate()
            await context.send({"type": "warning", "session_id": context.track["session_id"], "track_id": context.track["id"], "code": "asr_failed", "retryable": True})
            return
        if not text.strip() or not self.current(context):
            return
        profile = str(result.get("model_profile_version", "unknown"))
        with self.store.transaction() as db:
            if not self.current(context):
                return
            db.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,NULL,1,1,1,?,'pending')", (segment_id, context.track["session_id"], context.track["id"], start, end, text, profile))
            db.execute("UPDATE sessions SET version=version+1 WHERE id=?", (context.track["session_id"],))
            if terminology is not None:
                db.execute("INSERT INTO segment_term_context(segment_id,session_id,version,content_hash) VALUES(?,?,?,?)", (segment_id, context.track["session_id"], terminology["version"], terminology["content_hash"]))
            cursor = db.execute("SELECT version FROM sessions WHERE id=?", (context.track["session_id"],)).fetchone()[0]
        event = {"session_id": context.track["session_id"], "track_id": context.track["id"], "segment_id": segment_id, "revision": 1, "source_revision": 1, "start_ms": start, "end_ms": end, "source_text": text, "translated_text": None, "is_final": True, "model_profile_version": profile}
        # SQLite snapshot is committed and event sent before MT is even called.
        await context.send({**event, "type": "asr.final", "event_id": uid("evt"), "cursor": str(cursor)})
        if context.translations.full():
            self.store.execute("UPDATE segments SET translation_state='skipped_backpressure',revision=2 WHERE id=?", (segment_id,))
            self.store.execute("UPDATE sessions SET version=version+1 WHERE id=?", (context.track["session_id"],))
            await context.send({"type": "warning", "code": "translation_queue_full", "segment_id": segment_id, "source_text": text, "retryable": True})
        else:
            context.translations.put_nowait({**event, "terminology": terminology})

    async def translate_phrase(self, context, event):
        # Final requests are visible before waiting on the shared slot. A draft
        # never joins that wait queue or overtakes an already waiting final.
        self.final_mt_waiters += 1
        try:
            return await self._translate_final(context, event)
        finally:
            self.final_mt_waiters -= 1

    async def _translate_final(self, context, event):
        text, segment_id = event["source_text"], event["segment_id"]
        source_revision = event.get("source_revision", 1)
        next_revision = event.get("revision", source_revision) + 1
        try:
            async with self.mt_slots:
                if not self.current(context):
                    return
                terminology = event.get("terminology")
                if terminology is not None and terminology.get("entries"):
                    translation = await self.provider.translate(text, terminology=terminology)
                else:
                    translation = await self.provider.translate(text)
            translated = translation["translated_text"]
            if not isinstance(translated, str):
                raise ValueError("invalid_translation")
        except asyncio.CancelledError:
            raise
        except Exception:
            if self.current(context):
                with self.store.transaction() as db:
                    db.execute("UPDATE segments SET translation_state='failed',revision=? WHERE id=? AND source_revision=?", (next_revision, segment_id, source_revision))
                    db.execute("UPDATE sessions SET version=version+1 WHERE id=?", (context.track["session_id"],))
                await context.send({"type": "warning", "session_id": context.track["session_id"], "track_id": context.track["id"], "segment_id": segment_id, "code": "translation_failed", "source_text": text, "retryable": True})
            return
        with self.store.transaction() as db:
            if not self.current(context):
                return
            db.execute("UPDATE segments SET translated_text=?,translation_state='complete',revision=? WHERE id=? AND source_revision=?", (translated, next_revision, segment_id, source_revision))
            db.execute("UPDATE sessions SET version=version+1 WHERE id=?", (context.track["session_id"],))
            cursor = db.execute("SELECT version FROM sessions WHERE id=?", (context.track["session_id"],)).fetchone()[0]
        public_event = {k: v for k, v in event.items() if k != "terminology"}
        await context.send({**public_event, "type": "translation.final", "translated_text": translated, "revision": next_revision, "event_id": uid("evt"), "cursor": str(cursor)})

    async def asr_stage(self, context):
        while True:
            phrase = await context.phrases.get()
            try:
                if phrase is None:
                    return
                await self.publish_phrase(context, phrase)
            finally:
                context.phrases.task_done()

    async def mt_stage(self, context):
        while True:
            event = await context.translations.get()
            try:
                if event is None:
                    return
                await self.translate_phrase(context, event)
            finally:
                context.translations.task_done()

    async def enqueue_phrase(self, context, phrase):
        glossary = getattr(self, "glossary", None)
        if glossary is not None:
            phrase = (*phrase, glossary.effective_terms(context.track["session_id"]))
        if context.phrases.full() and not context.ending:
            # Bound admission, warn honestly, then drain accepted frames; never spawn per phrase.
            self.begin_drain(context)
            await context.send({"type": "warning", "code": "phrase_queue_full_draining", "retryable": True})
        await context.phrases.put(phrase)

    async def consume(self, context):
        if context.online_mode:
            from .online_pipeline import OnlineTrackPipeline
            return await OnlineTrackPipeline(self, context).run()
        segmenter = Segmenter(self.settings.vad_rms_threshold)
        context.asr_worker = self.spawn(self.asr_stage(context))
        context.mt_worker = self.spawn(self.mt_stage(context))
        try:
            while True:
                frame = await context.queue.get()
                try:
                    if frame is None:
                        for phrase in segmenter.flush():
                            await self.enqueue_phrase(context, phrase)
                        break
                    if not self.current(context):
                        return
                    phrases = segmenter.feed(frame)
                    context.queued_samples -= frame.sample_count
                    watermark = self.store.one("SELECT next_seq,next_pts FROM tracks WHERE id=?", (context.track["id"],))
                    await context.send({"type": "flow.credit", "track_id": context.track["id"], "epoch": context.track["epoch"], "highest_contiguous_seq": str(int(watermark["next_seq"])-1), "accepted_pts_end": watermark["next_pts"], "credit_ms": (QUEUE_SAMPLES-context.queued_samples)//16})
                    for phrase in phrases:
                        await self.enqueue_phrase(context, phrase)
                finally:
                    context.queue.task_done()
            await context.phrases.put(None)
            await context.asr_worker
            await context.translations.put(None)
            await context.mt_worker
            self.finish_track(context)
            await context.send({"type": "stream.ended", "track_id": context.track["id"]})
        except asyncio.CancelledError:
            raise
        except Exception:
            self.finish_track(context)
            await context.send({"type": "warning", "code": "processing_failed", "retryable": True})
        finally:
            context.ended.set()
            for task in (context.asr_worker, context.mt_worker):
                if task and not task.done():
                    task.cancel()
            await asyncio.gather(context.asr_worker, context.mt_worker, return_exceptions=True)

    async def serve(self, websocket):
        if websocket.query_params:
            await websocket.close(code=4400, reason="no_query_credentials")
            return
        supplied_origin = websocket.headers.get("origin")
        all_origins = self.settings.allowed_origins + self.settings.client_origins
        if supplied_origin is not None and supplied_origin not in all_origins:
            await websocket.close(code=4403, reason="origin_forbidden")
            return
        await websocket.accept()
        context, incoming, finished = None, None, None
        try:
            try:
                raw = await asyncio.wait_for(websocket.receive(), self.settings.stream_auth_timeout_seconds)
            except asyncio.TimeoutError:
                raise ProtocolError("authentication_timeout")
            if raw.get("type") == "websocket.disconnect":
                return
            try:
                auth = control_json(raw.get("text"))
            except ValueError:
                raise ProtocolError("authentication_required")
            if (set(auth) not in ({"type", "protocol", "token"}, {"type", "protocol", "token", "audio_replay"},
                                  {"type", "protocol", "token", "audio_profile"}, {"type", "protocol", "token", "audio_replay", "audio_profile"})
                    or "audio_replay" in auth and auth["audio_replay"] != "same-lease-v1"
                    or auth.get("type") != "authenticate"
                    or type(auth.get("protocol")) is not int or auth["protocol"] != 1
                    or not isinstance(auth.get("token"), str) or not 20 <= len(auth["token"]) <= 200):
                raise ProtocolError("authentication_required")
            try:
                validate_authenticate_audio_profile(auth, require_supported=False)
            except AudioProfileError as exc:
                raise ProtocolError(exc.code) from None
            token_hash = digest(auth["token"])
            track = self.store.one("SELECT t.* FROM tracks t JOIN sessions s ON s.id=t.session_id WHERE (t.token_hash=? OR t.pending_token_hash=?) AND t.state IN ('created','active') AND s.completed=0", (token_hash, token_hash))
            if not track:
                raise ProtocolError("invalid_stream_token")
            allowed = self.settings.allowed_origins if track["origin_scope"] == "web" else self.settings.client_origins
            if (supplied_origin or "") != track["origin_value"] or (supplied_origin not in allowed and not (supplied_origin is None and track["origin_scope"] == "client" and self.settings.allow_native_clients)):
                raise ProtocolError("origin_forbidden")
            problem = self.authorization_problem(track)
            if problem:
                raise ProtocolError(problem)
            try:
                requested_profile = validate_authenticate_audio_profile(auth)
            except AudioProfileError as exc:
                raise ProtocolError(exc.code) from None
            self.start()
            self.store.reap(self.settings.lease_timeout_seconds)
            # Reaping may have expired the authorized row; preserve the old gate
            # before touching an existing connection. Bad profiles never reap.
            track = self.store.one("SELECT t.* FROM tracks t JOIN sessions s ON s.id=t.session_id WHERE (t.token_hash=? OR t.pending_token_hash=?) AND t.state IN ('created','active') AND s.completed=0", (token_hash, token_hash))
            if not track:
                raise ProtocolError("invalid_stream_token")
            problem = self.authorization_problem(track)
            if problem:
                raise ProtocolError(problem)
            online_mode = self.settings.inference_asr_mode == "online"
            if online_mode and (track["next_seq"] != "0" or track["next_pts"] != "0"):
                raise ProtocolError("online_resume_unavailable")
            prior = self.connections.get(track["id"])
            if prior:
                prior.superseded = True
                if prior.worker:
                    prior.worker.cancel()
                    with suppress(asyncio.CancelledError):
                        await prior.worker
                with suppress(Exception):
                    await prior.websocket.close(code=4009, reason="lease_superseded")
            with self.store.transaction() as db:
                row = db.execute("SELECT t.* FROM tracks t JOIN sessions s ON s.id=t.session_id WHERE t.id=? AND t.state IN ('created','active') AND s.completed=0", (track["id"],)).fetchone()
                if not row or self.authorization_problem(row):
                    raise ProtocolError("invalid_stream_token")
                if token_hash == row["pending_token_hash"] and row["pending_token_expires"] > time.time():
                    db.execute("UPDATE tracks SET token_hash=pending_token_hash,token_expires=pending_token_expires,pending_token_hash=NULL,pending_token_expires=NULL WHERE id=?", (row["id"],))
                elif token_hash != row["token_hash"]:
                    raise ProtocolError("invalid_stream_token")
                db.execute("UPDATE tracks SET lease_generation=lease_generation+1,state='active',last_seen=? WHERE id=?", (time.time(), track["id"]))
                track = dict(db.execute("SELECT * FROM tracks WHERE id=?", (track["id"],)).fetchone())
            generation = track["lease_generation"]
            context = Connection(websocket, track, generation, online_mode=online_mode, audio_profile=requested_profile)
            if self.settings.audio_gap_replay and auth.get("audio_replay") == "same-lease-v1":
                context.gap_replay = ReplayWindow(track["id"], track["epoch"], generation)
            context.body_guard = lambda: self.current(context)
            context.replay_guard = lambda: not context.ending and self.current(context) and self.authorization_problem(self.store.one("SELECT * FROM tracks WHERE id=?", (context.track["id"],)), context) is None
            self.connections[track["id"]] = context
            if online_mode:
                try:
                    async with self.asr_slots:
                        if not self.current(context):
                            raise ProtocolError("auth_revoked")
                        handle = await self.provider.open_online(track["session_id"], track["id"], track["epoch"])
                    context.online_handle = handle
                    if not self.current(context):
                        await handle.cancel()
                        context.online_handle = None
                        raise ProtocolError("auth_revoked")
                except ProtocolError:
                    raise
                except Exception:
                    if self.readiness:
                        self.readiness.invalidate()
                    raise ProtocolError("online_open_failed") from None
            problem = self.authorization_problem(self.store.one("SELECT * FROM tracks WHERE id=?", (track["id"],)), context)
            if problem:
                raise ProtocolError(problem)
            context.worker = self.spawn(self.consume(context))
            replay_capability = {"audio_replay": {"protocol": "same-lease-v1", "max_frames": 100, "max_samples": 32000, "timeout_ms": 2000, "max_attempts": 3}} if context.gap_replay is not None else {}
            profile_capability = {"audio_profile": audio_profile_descriptor()} if context.audio_profile is not None else {}
            await context.send({**replay_capability, **profile_capability, "type": "stream.ready", "track_id": track["id"], "epoch": track["epoch"], "lease_generation": generation, "sample_rate": 16000, "credit_ms": 2000, "max_batch_ms": 100, "next_seq": track["next_seq"], "accepted_pts_end": track["next_pts"], "expires_in": self.remaining(track)})
            incoming = asyncio.create_task(websocket.receive())
            finished = asyncio.create_task(context.ended.wait())
            while True:
                if context.superseded:
                    break
                if not context.ending:
                    problem = self.authorization_problem(self.store.one("SELECT * FROM tracks WHERE id=?", (track["id"],)), context)
                    if problem:
                        await self.stop_admission(context, problem)
                if context.superseded:
                    break
                if context.stop_code:
                    # Terminal renewal/auth failure cannot be kept alive by ping spam.
                    remaining = max(0.001, context.drain_deadline - time.monotonic())
                    try:
                        await asyncio.wait_for(asyncio.shield(context.worker), remaining)
                    except asyncio.TimeoutError:
                        context.superseded = True
                        context.worker.cancel()
                        self.finish_track(context)
                    with suppress(Exception):
                        await websocket.close(code=4403, reason=context.stop_code)
                    break
                if context.gap_replay is not None and not context.ending:
                    try:
                        context.gap_replay.check()
                    except ReplayError as problem:
                        raise ProtocolError(problem.code) from None
                if context.ended.is_set():
                    with suppress(Exception):
                        await websocket.close(code=1000, reason="stream_ended")
                    break
                done, _ = await asyncio.wait((incoming, finished), timeout=0.1, return_when=asyncio.FIRST_COMPLETED)
                if incoming not in done:
                    continue
                message = incoming.result()
                incoming = None
                if message["type"] == "websocket.disconnect":
                    context.disconnected = True
                    break
                if context.superseded:
                    break
                # Classify revoked identity before the broader current-writer predicate.
                # Otherwise a frame racing the reaper is mislabeled as stale_lease.
                if not context.ending:
                    problem = self.authorization_problem(self.store.one("SELECT * FROM tracks WHERE id=?", (track["id"],)), context)
                    if problem:
                        await self.stop_admission(context, problem)
                        continue
                if not self.current(context):
                    if context.ending:
                        break
                    raise ProtocolError("stale_lease")
                if message.get("bytes") is not None:
                    if context.ending:
                        await self.stop_admission(context, "stream_ending")
                        continue
                    try:
                        frame, duplicate, seq, pts = self.accept_frame(context, message["bytes"])
                    except ReplayDeferred as deferred:
                        if deferred.event is not None:
                            await context.send(deferred.event)
                        incoming = asyncio.create_task(websocket.receive())
                        continue
                    except ProtocolError as exc:
                        if exc.code in ("stream_token_expired", "auth_revoked", "session_duration_exceeded", "content_unavailable"):
                            await self.stop_admission(context, exc.code)
                            continue
                        raise
                    await context.send({"type": "audio.ack", "highest_contiguous_seq": str(seq), "accepted_pts_end": str(pts), "epoch": frame.epoch, "credit_ms": (QUEUE_SAMPLES-context.queued_samples)//16, "durability": "volatile-realtime-buffer", "duplicate": duplicate})
                    complete, context.replay_complete = context.replay_complete, None
                    if complete is not None:
                        await context.send(complete)
                else:
                    try:
                        control = control_json(message.get("text"))
                    except ValueError:
                        raise ProtocolError("invalid_control")
                    if control == {"type": "ping"}:
                        self.store.execute("UPDATE tracks SET last_seen=? WHERE id=? AND lease_generation=?", (time.time(), track["id"], generation))
                        await context.send({"type": "pong"})
                    elif control.get("type") == "audio.replay_begin":
                        if context.ending:
                            raise ProtocolError("audio_replay_incomplete")
                        if context.gap_replay is None:
                            raise ProtocolError("audio_replay_unavailable")
                        try:
                            context.gap_replay.begin(control)
                        except ReplayError as problem:
                            raise ProtocolError(problem.code) from None
                    elif control == {"type": "end"}:
                        if context.gap_replay is not None and context.gap_replay.active:
                            raise ProtocolError("audio_replay_incomplete")
                        self.begin_drain(context)
                    elif control.get("type") == "reauthenticate" and set(control) == {"type", "token"}:
                        try:
                            expires = self.reauthenticate(context, control["token"], supplied_origin)
                        except ProtocolError as exc:
                            await self.stop_admission(context, exc.code)
                            continue
                        await context.send({"type": "stream.reauthenticated", "track_id": track["id"], "expires_in": expires})
                    else:
                        raise ProtocolError("unknown_control")
                incoming = asyncio.create_task(websocket.receive())
        except (ProtocolError, FrameError) as exc:
            code = exc.code if isinstance(exc, ProtocolError) else str(exc)
            if context:
                await context.send({"type": "error", "code": code, "message": code, "retryable": False})
            else:
                with suppress(Exception):
                    await websocket.send_json({"type": "error", "code": code, "message": code, "retryable": False})
            with suppress(Exception):
                await websocket.close(code=4403 if code in ("origin_forbidden", "auth_revoked") else 4408 if code in ("authentication_timeout", "lease_expired") else 4400, reason=code)
            if context and self.current(context):
                context.superseded = True
                if context.worker:
                    context.worker.cancel()
                self.finish_track(context)
        except (WebSocketDisconnect, RuntimeError):
            if context:
                context.disconnected = True
        finally:
            for task in (incoming, finished):
                if task and not task.done():
                    task.cancel()
            await asyncio.gather(*(task for task in (incoming, finished) if task), return_exceptions=True)
            if context:
                context.disconnected = True
                context.audio_profile = None
                if context.online_mode and context.worker is None:
                    await self.cancel_online(context)
                    self.finish_track(context)
                elif not context.ending and not context.superseded:
                    self.begin_drain(context)
