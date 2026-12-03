"""Real phrase inference only. Test doubles are supplied by tests, never selected by env."""
import asyncio
import time

import httpx


class InferenceUnavailable(Exception):
    pass


class ReadinessCache:
    """Single-flight, finite TTL observation; failures never reuse stale ready."""
    def __init__(self, provider, ttl):
        self.provider, self.ttl = provider, ttl
        self.value = {"ready": False, "profile": "not_checked"}
        self.expires = 0.0
        self.lock = asyncio.Lock()
        self.generation = 0

    def invalidate(self):
        self.generation += 1
        self.value = {"ready": False, "profile": "unavailable"}
        self.expires = 0.0

    async def health(self):
        if time.monotonic() < self.expires:
            return dict(self.value)
        async with self.lock:
            if time.monotonic() < self.expires:
                return dict(self.value)
            generation = self.generation
            try:
                health = await asyncio.wait_for(self.provider.health(), 3.5)
                if not isinstance(health, dict):
                    raise ValueError("invalid_health")
                # Never trust arbitrary health text to carry a secret into public capabilities.
                profile = health.get("profile", "unknown")
                profile = profile if isinstance(profile, str) and len(profile) <= 128 and all(c.isascii() and (c.isalnum() or c in "-_.:") for c in profile) else "unknown"
                value = {"ready": health.get("ready") is True, "profile": profile}
                if "streaming_asr" in health:
                    value["streaming_asr"] = value["ready"] and health.get("streaming_asr") is True
            except Exception:
                value = {"ready": False, "profile": "unavailable"}
            if generation != self.generation:
                return dict(self.value)
            self.value, self.expires = value, time.monotonic() + self.ttl
            return dict(value)


class InferenceProvider:
    def __init__(self, settings):
        self.settings = settings
        self._online_transport = None

    async def health(self):
        if not self.settings.inference_enabled:
            return {"ready": False, "profile": "disabled"}
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                r = await client.get(self.settings.inference_url + "/health", headers={"X-Inference-Key": self.settings.inference_key})
                r.raise_for_status()
                body = r.json()
                caps = body.get("capabilities", {})
                if self.settings.inference_asr_mode == "online":
                    profile = "canto-online-transducer-cpu4-hymt2-stream-terms-v1"
                    ready = (body.get("ready") is True and body.get("profile") == profile
                             and caps.get("streaming_asr") is True and caps.get("partial_captions") is True
                             and caps.get("phrase_asr") is False)
                    return {"ready": ready, "profile": profile, "streaming_asr": ready}
                return {"ready": body.get("ready") is True and caps.get("streaming_asr") is not True, "profile": body.get("profile", "unknown")}
        except (httpx.HTTPError, ValueError, AttributeError, RecursionError):
            return {"ready": False, "profile": "unavailable"}

    async def open_online(self, session_id, track_id, epoch):
        if self.settings.inference_asr_mode != "online":
            raise InferenceUnavailable("online_disabled")
        from .online_transport import OnlineTransport
        if self._online_transport is None:
            self._online_transport = OnlineTransport(self.settings)
        return await self._online_transport.open(session_id, track_id, epoch)

    async def transcribe(self, pcm, start_ms, end_ms):
        if not self.settings.inference_enabled:
            raise InferenceUnavailable("inference_disabled")
        async with httpx.AsyncClient(timeout=self.settings.inference_timeout_seconds, trust_env=False) as client:
            r = await client.post(self.settings.inference_url + "/v1/transcribe", params={"start_ms": start_ms, "end_ms": end_ms}, content=pcm, headers={"Content-Type": "application/octet-stream", "X-Inference-Key": self.settings.inference_key})
            r.raise_for_status()
            value = r.json()
            if not isinstance(value.get("source_text"), str):
                raise InferenceUnavailable("invalid_asr_response")
            return value

    async def translate(self, source_text, *, terminology=None):
        if not self.settings.inference_enabled:
            raise InferenceUnavailable("inference_disabled")
        payload = {"source_text": source_text}
        if terminology is not None:
            payload["terminology"] = terminology
        async with httpx.AsyncClient(timeout=self.settings.inference_timeout_seconds, trust_env=False) as client:
            r = await client.post(self.settings.inference_url + "/v1/translate", json=payload, headers={"X-Inference-Key": self.settings.inference_key})
            r.raise_for_status()
            value = r.json()
            if not isinstance(value.get("translated_text"), str):
                raise InferenceUnavailable("invalid_translation_response")
            return value
