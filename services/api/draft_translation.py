"""Optional volatile draft MT. No persistence, acquisition, model initialization or service."""
import asyncio
import copy
import time
import unicodedata
from .draft_candidates import DraftCandidateGate

PROFILE = "canto-online-transducer-cpu4-hymt2-stream-terms-v1"
POLL_SECONDS = 0.25
PUBLISH_BUDGET_SECONDS = 2.0


def _text(value):
    if type(value) is not str or not value.strip() or len(value) > 2000:
        return False
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        return False
    return not any(unicodedata.category(c) in {"Cs", "Cf"} or
                   (unicodedata.category(c) == "Cc" and not c.isspace()) for c in value)


def draft_matches(context, value):
    source = context.online_partial
    return (type(value) is dict and type(source) is dict and not context.ending
            and all(value.get(key) == source.get(key) for key in
                    ("session_id", "track_id", "segment_id", "source_revision", "start_ms", "end_ms"))
            and type(value.get("source_text")) is str
            and source.get("source_text", "").startswith(value["source_text"]))


class DraftTranslation:
    """One candidate gate/poller and at most one request per track; global slot is shared.

    A publish deadline never pretends native/HTTP work stopped. A late call retains
    the shared MT slot until the provider coroutine actually settles. Final waiters
    are admitted before any next draft, but an already running draft is not preemptible.
    """
    def __init__(self, manager, context, *, clock=None):
        self.manager, self.context = manager, context
        self.clock = clock or time.monotonic
        self.gate = DraftCandidateGate()
        self.serial = 0
        self.revision = 0
        self.poller = None
        self.job = None
        self.closed = False
        self.terminology = None
        self.context.online_draft = None

    def _now_ms(self):
        return int(self.clock() * 1000)

    def _allowed(self):
        return not self.closed and not self.context.ending and self.manager.current(self.context)

    def observe(self, source, terminology=None):
        # Called only after the whole source response and public scope/revision checks.
        if not self._allowed():
            self.clear()
            return
        self.serial += 1
        self.context.online_draft = None
        self.terminology = copy.deepcopy(terminology)
        if not self.gate.update(source, self._now_ms()):
            # Reject without refunding this segment's spent candidate budget.
            # Keep gate history only for a future valid higher revision; no stale
            # poller may use it while the current optional observation is invalid.
            self.terminology = None
            if self.poller is not None and not self.poller.done():
                self.poller.cancel()
            self.poller = None
            return
        if not self.gate.exhausted and (self.poller is None or self.poller.done()):
            self.poller = self.manager.spawn(self._poll())

    def clear(self):
        self.serial += 1
        self.gate.invalidate()
        self.context.online_draft = None
        self.terminology = None
        if self.poller is not None and self.poller is not asyncio.current_task() and not self.poller.done():
            self.poller.cancel()
        self.poller = None
        # Do not cancel an in-flight provider and release its native capacity early.

    def close(self):
        self.closed = True
        self.clear()

    async def _poll(self):
        this = asyncio.current_task()
        try:
            while self._allowed() and not self.gate.exhausted:
                await self.poll_once()
                await asyncio.sleep(POLL_SECONDS)
        finally:
            if self.poller is this:
                self.poller = None

    async def poll_once(self):
        if not self._allowed():
            return False
        # Consume candidate attempts even when busy: finite work, no deferred queue.
        candidate = self.gate.poll(self._now_ms())
        if candidate is None:
            return False
        m, c = self.manager, self.context
        if ((self.job is not None and not self.job.done()) or m.mt_slots.locked()
                or getattr(m, "final_mt_waiters", 0) > 0
                or any(not connection.translations.empty() for connection in m.connections.values())):
            return False
        self.job = m.spawn(self._translate(candidate, self.serial, copy.deepcopy(self.terminology)))
        return True

    async def _translate(self, candidate, serial, terminology):
        m, c = self.manager, self.context
        # A task may be scheduled after a final was enqueued; recheck BEFORE waiting.
        if (not self._allowed() or serial != self.serial or not self.gate.is_current(candidate)
                or m.mt_slots.locked() or getattr(m, "final_mt_waiters", 0) > 0
                or any(not connection.translations.empty() for connection in m.connections.values())):
            return
        async with m.mt_slots:
            if not self._allowed() or serial != self.serial or not draft_matches(c, candidate):
                return
            started = self.clock()
            try:
                if terminology and terminology.get("entries"):
                    value = await m.provider.translate(candidate["source_text"], terminology=terminology)
                else:
                    value = await m.provider.translate(candidate["source_text"])
                translated = value.get("translated_text") if type(value) is dict else None
                if not _text(translated):
                    return
            except asyncio.CancelledError:
                raise
            except Exception:
                # Optional draft failure never changes source/final status, readiness or history.
                return
            if (self.clock() - started > PUBLISH_BUDGET_SECONDS or not self._allowed()
                    or serial != self.serial or not self.gate.is_current(candidate)
                    or not draft_matches(c, candidate)
                    or m.store.one("SELECT id FROM segments WHERE id=?", (candidate["segment_id"],))):
                return
        # Network backpressure must not retain the already completed translation slot.
        if (not self._allowed() or serial != self.serial or not self.gate.is_current(candidate)
                or not draft_matches(c, candidate)):
            return
        self.revision += 1
        draft = {**candidate, "revision": self.revision, "translated_text": translated,
                 "is_final": False, "kind": "translation-draft", "model_profile_version": PROFILE}
        c.online_draft = copy.deepcopy(draft)
        # The send lock independently rechecks authorization/revision after any network wait.
        # Native clients have not negotiated this additive WS event. They may
        # ignore the optional snapshot field without receiving an unknown control.
        if c.track.get("origin_scope") == "web" or c.track.get("origin_value"):
            await c.send({**draft, "type": "translation.partial"})
