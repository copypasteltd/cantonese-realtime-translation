"""One admitted blocking operation, no waiting queue and no early timeout release."""
from __future__ import annotations

import asyncio
import threading
import math
import time
from concurrent.futures import ThreadPoolExecutor

from .config import ASR_PROVIDER, ONLINE_PROVIDER, MODEL_PROFILE, MT_PROVIDER, Settings, model_profile
from .providers import OpenAICompatibleMT, SherpaNanoASR
from .asset_bindings import verify_configuration
from .online_provider import SherpaOnlineASR


class WorkerBusy(Exception):
    pass


class WorkerTimeout(Exception):
    pass


class BoundedThread:
    def __init__(self):
        self._lock = threading.Lock()
        self._busy = False
        self._closed = False
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="canto-inference")

    @property
    def busy(self):
        with self._lock:
            return self._busy

    async def run(self, function, *args, timeout: float):
        with self._lock:
            if self._busy or self._closed:
                raise WorkerBusy()
            self._busy = True
        try:
            future = self._executor.submit(function, *args)
        except BaseException:
            with self._lock:
                self._busy = False
            raise

        def release(_):
            with self._lock:
                self._busy = False

        future.add_done_callback(release)
        wrapped = asyncio.wrap_future(future)
        # Consume failures even if the HTTP waiter times out/disconnects.
        wrapped.add_done_callback(lambda f: None if f.cancelled() else f.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(wrapped), timeout=timeout)
        except asyncio.TimeoutError:
            # Python cannot stop native model code. Capacity stays occupied until completion.
            raise WorkerTimeout() from None

    def close(self):
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)


class Runtime:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.policy_worker = BoundedThread()
        self.asr_worker = BoundedThread()
        self.mt_worker = BoundedThread()
        self.asr = None
        self.mt = None
        self.asr_status = "disabled"
        self.mt_status = "disabled"
        self.started = False
        self.policy_report = None
        self.policy_status = "not_checked"
        self.policy_deadline = 0.0
        self.asr_profile = model_profile(settings)
        # Delay the manager import until WorkerBusy/WorkerTimeout and Runtime exist.
        from .online_sessions import OnlineSessionManager
        self.online_sessions = OnlineSessionManager(self)

    async def start(self):
        if self.started:
            return
        self.started = True
        if self.settings.config_error:
            self.asr_status = self.mt_status = "configuration_invalid"
            return
        if not self.settings.inference_key:
            self.asr_status = self.mt_status = "inference_key_missing"
            return
        configured = {self.settings.asr_provider, self.settings.mt_provider} - {"disabled"}
        if not configured:
            self.policy_status = "disabled"
            return
        if self.settings.asr_provider not in {"disabled", ASR_PROVIDER, ONLINE_PROVIDER} or self.settings.mt_provider not in {"disabled", MT_PROVIDER}:
            self.asr_status = self.mt_status = "provider_unsupported"
            self.policy_status = "not_checked"
            return
        self.policy_status = "verifying"
        try:
            from .model_policy import ModelPolicyError
            report = await self.policy_worker.run(verify_configuration, self.settings,
                                                  timeout=self.settings.policy_timeout_seconds + 2)
            expires = report.get("approval_expires_at")
            if (report.get("verified") is not True or type(expires) not in (int, float)
                    or not math.isfinite(expires) or expires <= time.time()):
                raise ModelPolicyError("model_approval_expired")
            self.policy_report = report
            self.policy_deadline = time.monotonic() + max(0.0, expires - time.time())
            self.policy_status = "verified"
        except WorkerTimeout:
            self.policy_status = "model_policy_deadline"
        except Exception as error:
            # Fixed allowlist only. Never expose paths, policy text, approver, or asset names.
            code = getattr(error, "code", None)
            allowed = {"model_policy_missing", "model_policy_invalid", "model_policy_pin_mismatch",
                       "model_approval_rejected", "model_purpose_denied", "model_approval_expired",
                       "model_asset_missing", "model_asset_mismatch", "model_asset_unsafe",
                       "model_asset_changed", "model_policy_deadline"}
            self.policy_status = code if code in allowed else "model_policy_invalid"
        if not self.policy_ready:
            self.asr_status = self.mt_status = "model_policy_blocked"
            return
        selected_asr = ONLINE_PROVIDER if self.settings.asr_provider == ONLINE_PROVIDER else ASR_PROVIDER
        asr_loader = SherpaOnlineASR.load if selected_asr == ONLINE_PROVIDER else SherpaNanoASR.load
        for attr, selected, required, loader in (
            ("asr", self.settings.asr_provider, selected_asr, asr_loader),
            ("mt", self.settings.mt_provider, MT_PROVIDER, OpenAICompatibleMT.load),
        ):
            if selected == "disabled":
                continue
            if selected != required:
                setattr(self, attr + "_status", "provider_unsupported")
                continue
            if not self.policy_ready:
                setattr(self, attr + "_status", "model_policy_blocked")
                continue
            setattr(self, attr + "_status", "loading")
            try:
                def admitted_loader(settings, selected_loader=loader):
                    if not self.policy_ready:
                        raise ModelPolicyError("model_approval_expired")
                    return selected_loader(settings)
                provider = await getattr(self, attr + "_worker").run(admitted_loader, self.settings,
                                                 timeout=self.settings.load_timeout_seconds)
            except WorkerBusy:
                setattr(self, attr + "_status", "worker_busy")
            except WorkerTimeout:
                setattr(self, attr + "_status", "load_timeout")
            except Exception:
                # Do not echo file paths, keys, upstream bodies, or library exception messages.
                setattr(self, attr + "_status", "load_failed")
            else:
                if not self.policy_ready:
                    setattr(self, attr + "_status", "model_policy_blocked")
                    continue
                setattr(self, attr, provider)
                setattr(self, attr + "_status", "ready")

    @property
    def policy_ready(self):
        report = self.policy_report
        expires = report.get("approval_expires_at", 0) if isinstance(report, dict) else 0
        ready = bool(report and report.get("verified") is True and type(expires) in (int, float)
                     and math.isfinite(expires) and time.time() < expires
                     and time.monotonic() < self.policy_deadline)
        if report and not ready:
            self.policy_status = "model_approval_expired"
        return ready

    @property
    def asr_engine_ready(self):
        return bool(self.settings.inference_key and self.asr is not None and self.policy_ready)

    @property
    def asr_ready(self):
        return self.asr_engine_ready and self.settings.asr_provider == ASR_PROVIDER

    @property
    def online_asr_ready(self):
        return self.asr_engine_ready and self.settings.asr_provider == ONLINE_PROVIDER

    @property
    def mt_ready(self):
        return bool(self.settings.inference_key and self.mt is not None and self.policy_ready)

    def health(self):
        ready = self.asr_engine_ready and self.mt_ready
        return {
            "ready": ready, "status": "ready" if ready else "not_ready",
            "profile": self.asr_profile,
            "model_policy": {"verified": self.policy_ready, "status": self.policy_status,
                             "purpose": self.settings.model_purpose if self.settings.model_purpose in {"local-evaluation", "commercial-service"} else "invalid",
                             "manifest_sha256": self.policy_report.get("manifest_sha256") if self.policy_report else None},
            "asr": {"ready": self.asr_engine_ready, "status": self.asr_status,
                    "provider": self.settings.asr_provider if self.settings.asr_provider in
                    {ASR_PROVIDER, ONLINE_PROVIDER, "disabled"} else "unsupported",
                    "model": "online-transducer-unvalidated" if self.settings.asr_provider == ONLINE_PROVIDER else "funasr-nano-int8", "device": "cpu", "num_threads": 4},
            "mt": {"ready": self.mt_ready, "status": self.mt_status,
                   "provider": self.settings.mt_provider if self.settings.mt_provider in
                   {MT_PROVIDER, "disabled"} else "unsupported", "model": "cantonese-translator"},
            "capabilities": {"streaming_asr": self.online_asr_ready, "asr": self.asr_engine_ready,
                             "translation": self.mt_ready, "phrase_asr": self.settings.asr_provider == ASR_PROVIDER,
                             "partial_captions": self.online_asr_ready,
                             "online_sessions": self.online_sessions.stats(),
                             "sample_rate": 16000, "max_audio_ms": 15000,
                             "capacity": 2, "asr_capacity": 1, "mt_capacity": 1,
                             "asr_busy": self.asr_worker.busy, "mt_busy": self.mt_worker.busy,
                             "busy": self.asr_worker.busy or self.mt_worker.busy},
        }

    def close(self):
        self.online_sessions.close()
        self.policy_worker.close()
        self.asr_worker.close()
        self.mt_worker.close()
