"""Public per-track online orchestration; no model, listener or capture initialization."""
import asyncio
import copy
import hashlib
from contextlib import suppress
from .audio import QUEUE_SAMPLES
from .store import uid

PROFILE = "canto-online-transducer-cpu4-hymt2-stream-terms-v1"


def _segment_id(context, native_id):
    raw = context.track["id"] + ":" + str(context.track["epoch"]) + ":" + native_id
    return "seg_" + hashlib.sha256(raw.encode("ascii")).hexdigest()[:48]


class OnlineTrackPipeline:
    def __init__(self, manager, context):
        self.manager, self.context = manager, context
        self.last_end = 0
        self.final_count = 0
        self.active_native = None
        self.active_revision = 0
        self.active_start = 0
        self.active_end = 0
        self.terminology = None
        self.drafts = None
        if manager.settings.online_draft_translation:
            from .draft_translation import DraftTranslation
            self.drafts = DraftTranslation(manager, context)
            context.draft_translation = self.drafts

    def _terms(self):
        glossary = getattr(self.manager, "glossary", None)
        return copy.deepcopy(glossary.effective_terms(self.context.track["session_id"])) if glossary else None

    async def publish(self, events):
        m, c = self.manager, self.context
        # The transport validates the whole ACK before these events can be observed.
        for source in events:
            if not m.current(c):
                return
            native = source["segment_id"]
            revision = source["source_revision"]
            if (source["model_profile_version"] != PROFILE or source["session_id"] != c.track["session_id"]
                    or source["track_id"] != c.track["id"] or source["epoch"] != c.track["epoch"]):
                raise ValueError("invalid_online_scope")
            if self.active_native is None:
                if source["start_ms"] < self.last_end:
                    raise ValueError("invalid_online_order")
                self.active_native, self.active_revision = native, 0
                self.active_start = source["start_ms"]
                self.active_end = source["start_ms"]
                self.terminology = self._terms()
            if (native != self.active_native or source["start_ms"] != self.active_start
                    or source["end_ms"] < self.active_end or revision <= self.active_revision):
                raise ValueError("invalid_online_revision")
            self.active_revision, self.active_end = revision, source["end_ms"]
            segment_id = _segment_id(c, native)
            if m.store.one("SELECT id FROM segments WHERE id=?", (segment_id,)):
                raise ValueError("online_segment_already_final")
            event = {**source, "segment_id": segment_id, "translated_text": None}
            event.pop("epoch", None)
            if source["is_final"] and self.final_count >= 10000:
                raise ValueError("online_history_limit")
            if not source["is_final"]:
                # Ephemeral only: never insert a segment/history/event/usage row for a partial.
                c.online_partial = copy.deepcopy(event)
                c.online_draft = None
                await c.send(event)
                if self.drafts is not None:
                    self.drafts.observe(event, self.terminology)
                continue
            if self.drafts is not None:
                self.drafts.clear()  # Invalidate before commit/send, not after an awaited final.
            c.online_draft = None
            with m.store.transaction() as db:
                if not m.current(c):
                    return
                db.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,NULL,?,?,1,?,'pending')",
                           (segment_id, c.track["session_id"], c.track["id"], source["start_ms"], source["end_ms"],
                            source["source_text"], revision, revision, PROFILE))
                db.execute("UPDATE sessions SET version=version+1 WHERE id=?", (c.track["session_id"],))
                if self.terminology is not None:
                    db.execute("INSERT INTO segment_term_context(segment_id,session_id,version,content_hash) VALUES(?,?,?,?)",
                               (segment_id, c.track["session_id"], self.terminology["version"], self.terminology["content_hash"]))
                cursor = db.execute("SELECT version FROM sessions WHERE id=?", (c.track["session_id"],)).fetchone()[0]
            c.online_partial = None
            await c.send({**event, "type": "asr.final", "event_id": uid("evt"), "cursor": str(cursor)})
            if not m.current(c):
                return
            # Only final source is translated. A full MT queue does not erase committed source.
            if c.translations.full():
                m.store.execute("UPDATE segments SET translation_state='skipped_backpressure',revision=revision+1 WHERE id=?", (segment_id,))
                m.store.execute("UPDATE sessions SET version=version+1 WHERE id=?", (c.track["session_id"],))
                await c.send({"type": "warning", "code": "translation_queue_full", "segment_id": segment_id,
                              "session_id": c.track["session_id"], "track_id": c.track["id"], "retryable": True})
            else:
                c.translations.put_nowait({**event, "terminology": self.terminology})
            self.final_count += 1
            self.last_end = source["end_ms"]
            self.active_native, self.active_revision, self.terminology = None, 0, None

    async def run(self):
        m, c = self.manager, self.context
        c.mt_worker = m.spawn(m.mt_stage(c))
        try:
            while True:
                frame = await c.queue.get()
                try:
                    if not m.current(c):
                        return
                    async with m.asr_slots:
                        if not m.current(c):
                            return
                        ack = await c.online_handle.finish() if frame is None else await c.online_handle.feed(frame)
                    if not m.current(c):
                        return
                    await self.publish(ack["events"])
                    if frame is None:
                        break
                    c.queued_samples -= frame.sample_count
                    watermark = m.store.one("SELECT next_seq,next_pts FROM tracks WHERE id=?", (c.track["id"],))
                    await c.send({"type": "flow.credit", "track_id": c.track["id"], "epoch": c.track["epoch"],
                                  "highest_contiguous_seq": str(int(watermark["next_seq"])-1),
                                  "accepted_pts_end": watermark["next_pts"],
                                  "credit_ms": (QUEUE_SAMPLES-c.queued_samples)//16})
                finally:
                    c.queue.task_done()
            await c.translations.put(None)
            await c.mt_worker
            m.finish_track(c)
            await c.send({"type": "stream.ended", "track_id": c.track["id"]})
        except asyncio.CancelledError:
            raise
        except Exception:
            if m.readiness:
                m.readiness.invalidate()
            # Stop ingress before any await. No corrupt partial, invented final or Nano fallback.
            c.ending = True
            c.online_partial = None
            m.finish_track(c)
            await c.send({"type": "error", "code": "online_processing_failed", "message": "Online ASR stopped; create a new track.", "retryable": False})
        finally:
            if self.drafts is not None:
                self.drafts.close()
            c.online_draft = None
            c.online_partial = None
            if c.mt_worker and not c.mt_worker.done():
                c.mt_worker.cancel()
            if c.mt_worker:
                await asyncio.gather(c.mt_worker, return_exceptions=True)
            await m.cancel_online(c)
            while not c.queue.empty():
                with suppress(asyncio.QueueEmpty, ValueError):
                    c.queue.get_nowait();c.queue.task_done()
            c.queued_samples = 0
            c.ended.set()
