"""Private loopback HTTP boundary. All audio comes from an authorized upstream API."""
from __future__ import annotations

import asyncio
import hmac
import json
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from .config import MAX_AUDIO_BYTES, MAX_JSON_BYTES, MAX_TEXT_CHARS, MODEL_PROFILE, Settings
from .providers import ProviderError, ProviderTimeout
from .runtime import BoundedThread, Runtime, WorkerBusy, WorkerTimeout
from .terminology import TranslationContext
from .online_routes import install_online_routes


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        self.status, self.code, self.message, self.retryable = status, code, message, retryable


def _authenticate(request: Request, settings: Settings):
    if not settings.inference_key:
        raise ApiError(503, "not_ready", "Inference authentication is not configured.")
    keys = request.headers.getlist("x-inference-key")
    if len(keys) != 1 or not hmac.compare_digest(keys[0].encode(), settings.inference_key.encode()):
        raise ApiError(401, "unauthorized", "A valid X-Inference-Key is required.")
    # This is a private service-to-service API, not a browser/CORS endpoint.
    if request.headers.get("origin"):
        raise ApiError(403, "origin_forbidden", "Browser origins are not permitted.")


async def _body(request: Request, maximum: int, timeout: float) -> bytes:
    length = request.headers.get("content-length")
    if length is not None:
        if not re.fullmatch(r"[0-9]{1,10}", length):
            raise ApiError(400, "invalid_body", "Invalid body length.")
        if int(length) > maximum:
            raise ApiError(413, "body_too_large", "Request exceeds its size limit.")

    async def consume():
        chunks = bytearray()
        async for chunk in request.stream():
            if len(chunks) + len(chunk) > maximum:
                raise ApiError(413, "body_too_large", "Request exceeds its size limit.")
            chunks.extend(chunk)
        return bytes(chunks)

    try:
        return await asyncio.wait_for(consume(), timeout=timeout)
    except asyncio.TimeoutError:
        raise ApiError(408, "body_timeout", "Request body time budget exceeded.", True) from None
    except ClientDisconnect:
        raise ApiError(400, "client_disconnected", "Request body was interrupted.") from None


def _format_pcm(request: Request):
    # application/octet-stream is the contract's fixed PCM16LE/mono/16k wire format.
    # audio/pcm is also accepted only with matching explicitly declared parameters.
    fields = [v.strip().lower() for v in request.headers.get("content-type", "").split(";")]
    if fields[0] not in {"application/octet-stream", "audio/pcm"}:
        raise ApiError(415, "unsupported_audio_format", "Use raw PCM16LE mono 16000 Hz.")
    allowed = {"rate": "16000", "sample_rate": "16000", "channels": "1",
               "format": "s16le", "encoding": "pcm_s16le"}
    seen = set()
    for item in fields[1:]:
        key, sep, value = item.partition("=")
        key, value = key.strip(), value.strip().strip('"')
        if not sep or key in seen or key not in allowed or value != allowed[key]:
            raise ApiError(415, "unsupported_audio_format", "Use raw PCM16LE mono 16000 Hz.")
        seen.add(key)


def _times(request: Request) -> tuple[int, int]:
    query = request.query_params
    if set(query) != {"start_ms", "end_ms"}:
        raise ApiError(422, "invalid_time_range", "start_ms and end_ms are required.")
    values = []
    for name in ("start_ms", "end_ms"):
        raw = query.getlist(name)
        if len(raw) != 1 or not re.fullmatch(r"[0-9]{1,15}", raw[0]):
            raise ApiError(422, "invalid_time_range", "Timestamps must be nonnegative integer milliseconds.")
        values.append(int(raw[0]))
    start, end = values
    if not 0 < end - start <= 15000:
        raise ApiError(422, "invalid_time_range", "Audio range must be positive and at most 15000 ms.")
    return start, end


async def _infer(worker: BoundedThread, function, value, budget: float, *, admitted):
    def guarded_call(payload):
        # Recheck inside the actual executor task, not only before body upload.
        if not admitted():
            raise ApiError(503, "not_ready", "Model policy admission expired.")
        return function(payload)
    try:
        if not admitted():
            raise ApiError(503, "not_ready", "Model policy admission expired.")
        return await worker.run(guarded_call, value, timeout=budget)
    except ApiError:
        raise
    except WorkerBusy:
        raise ApiError(429, "worker_busy", "Inference worker is busy; no job was queued.", True) from None
    except (WorkerTimeout, ProviderTimeout):
        raise ApiError(504, "provider_timeout", "Inference time budget exceeded.", True) from None
    except ProviderError:
        raise ApiError(502, "provider_failed", "Inference provider failed.", True) from None
    except Exception:
        raise ApiError(502, "provider_failed", "Inference provider failed.", True) from None


def create_app(settings: Settings | None = None, *, runtime: Runtime | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings.from_env()
    runtime = runtime if runtime is not None else Runtime(settings)

    @asynccontextmanager
    async def lifespan(app):
        await runtime.start()
        try:
            yield
        finally:
            runtime.close()

    app = FastAPI(title="Canto private phrase inference worker", docs_url=None,
                  redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.runtime = runtime

    @app.exception_handler(ApiError)
    async def api_error(request, error):
        return JSONResponse(status_code=error.status, content={"error": {
            "code": error.code, "message": error.message, "retryable": error.retryable}},
            headers={"Cache-Control": "no-store", **({"Retry-After": "1"} if error.status == 429 else {})})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return JSONResponse(status_code=422, content={"error": {
            "code": "invalid_request", "message": "Request validation failed.", "retryable": False}})

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return JSONResponse(status_code=error.status_code, content={"error": {
            "code": "http_error", "message": "Request not supported.", "retryable": False}})

    @app.middleware("http")
    async def no_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    async def health():
        return runtime.health()

    @app.post("/v1/transcribe")
    async def transcribe(request: Request):
        _authenticate(request, settings)
        if not runtime.asr_ready:
            raise ApiError(503, "not_ready", "ASR provider is not ready.")
        _format_pcm(request)
        start, end = _times(request)
        pcm = await _body(request, MAX_AUDIO_BYTES, settings.body_timeout_seconds)
        if not pcm or len(pcm) % 2 or pcm[:4] in {b"RIFF", b"OggS", b"fLaC"}:
            raise ApiError(422, "invalid_pcm", "Raw nonempty PCM16LE samples are required.")
        if abs(len(pcm) // 2 - (end - start) * 16) > 16:
            raise ApiError(422, "duration_mismatch", "PCM sample count must match the requested range.")
        started = time.monotonic()
        text = await _infer(runtime.asr_worker, runtime.asr.transcribe, pcm, settings.asr_timeout_seconds, admitted=lambda: runtime.asr_ready)
        if not runtime.asr_ready:
            raise ApiError(503, "not_ready", "ASR admission expired before completion.")
        if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
            raise ApiError(502, "provider_failed", "ASR provider returned an invalid result.")
        return {"source_text": text, "asr_ms": round((time.monotonic() - started) * 1000, 3),
                "model_profile_version": MODEL_PROFILE}

    @app.post("/v1/translate")
    async def translate(request: Request):
        _authenticate(request, settings)
        if not runtime.mt_ready:
            raise ApiError(503, "not_ready", "Translation provider is not ready.")
        if request.query_params:
            raise ApiError(422, "invalid_request", "Translation accepts JSON only.")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise ApiError(415, "unsupported_media_type", "Use application/json.")
        raw = await _body(request, MAX_JSON_BYTES, settings.body_timeout_seconds)
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            raise ApiError(422, "invalid_json", "A JSON object with source_text is required.") from None
        if not isinstance(data, dict) or "source_text" not in data or set(data) - {"source_text", "terminology"} or not isinstance(data["source_text"], str):
            raise ApiError(422, "invalid_request", "A JSON object with source_text is required.")
        text = data["source_text"]
        if not text.strip() or len(text) > MAX_TEXT_CHARS or any(
                ord(c) < 32 and c not in "\n\r\t" or 0xD800 <= ord(c) <= 0xDFFF for c in text):
            raise ApiError(422, "invalid_text", "source_text must contain 1 to 2000 valid characters.")
        try:
            context = TranslationContext(data.get("terminology"))
        except ValueError:
            raise ApiError(422, "invalid_terminology", "Terminology must be validated bounded data.") from None
        translate_call = (lambda value: runtime.mt.translate(value, terminology=context.to_dict())) if "terminology" in data else runtime.mt.translate
        started = time.monotonic()
        result = await _infer(runtime.mt_worker, translate_call, text, settings.mt_timeout_seconds, admitted=lambda: runtime.mt_ready)
        if not runtime.mt_ready:
            raise ApiError(503, "not_ready", "Translation admission expired before completion.")
        if not isinstance(result, str) or not result.strip() or len(result) > MAX_TEXT_CHARS * 2:
            raise ApiError(502, "provider_failed", "Translation provider returned an invalid result.")
        return {"translated_text": result,
                "translation_ms": round((time.monotonic() - started) * 1000, 3),
                "model_profile_version": runtime.asr_profile,
                "terminology_version": context.version, "terminology_hash": context.content_hash}

    install_online_routes(app, settings, runtime, authenticate=_authenticate, read_body=_body,
                          format_pcm=_format_pcm, APIError=ApiError)
    return app


app = create_app()
