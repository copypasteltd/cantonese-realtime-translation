"""Private service-to-service online ASR control. Installs routes but never starts a listener."""
import json
import re
from fastapi import APIRouter, Request
from .online_sessions import OnlineSessionError

MAX_FRAME_BYTES = 6440
MAX_CONTROL_BYTES = 2048


def _control(raw, fields, APIError):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError()
            result[key] = value
        return result
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise APIError(422, "invalid_stream_control", "Invalid bounded stream control.") from None
    if type(value) is not dict or set(value) != set(fields):
        raise APIError(422, "invalid_stream_control", "Invalid bounded stream control.")
    return value


def install_online_routes(app, settings, runtime, *, authenticate, read_body, format_pcm, APIError):
    """Uses the caller's private-key authentication and bounded upload reader."""
    router = APIRouter()

    def auth(request, *, lease=False):
        authenticate(request, settings)
        if request.query_params:
            raise APIError(422, "invalid_stream_control", "Online ASR does not accept query fields.")
        if lease:
            tokens = request.headers.getlist("x-stream-lease")
            if len(tokens) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{43}", tokens[0]):
                raise APIError(404, "stream_not_found", "Stream lease is unavailable.")
            return tokens[0]
        if request.headers.getlist("x-stream-lease"):
            raise APIError(422, "invalid_stream_control", "Unexpected stream lease.")
        return None

    def ready():
        if not runtime.online_asr_ready:
            raise APIError(503, "not_ready", "Online ASR provider is not ready.")

    async def run(operation):
        try:
            return await operation
        except OnlineSessionError as error:
            raise APIError(error.status, error.code, "Online ASR operation was rejected.",
                           error.status in {429, 504}) from None

    async def control(request, fields):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise APIError(415, "unsupported_media_type", "Use JSON stream control.")
        raw = await read_body(request, MAX_CONTROL_BYTES, settings.body_timeout_seconds)
        return _control(raw, fields, APIError)

    @router.post("/v1/asr-streams", status_code=201)
    async def open_stream(request: Request):
        auth(request)
        ready()
        fields = await control(request, {"session_id", "track_id", "epoch"})
        ready()  # Approval may have expired during an otherwise valid upload.
        return await run(runtime.online_sessions.open(fields["session_id"], fields["track_id"], fields["epoch"]))

    @router.post("/v1/asr-streams/{stream_id}/audio")
    async def feed(stream_id: str, request: Request):
        lease = auth(request, lease=True)
        ready()
        format_pcm(request)
        frame = await read_body(request, MAX_FRAME_BYTES, settings.body_timeout_seconds)
        ready()
        return await run(runtime.online_sessions.accept(stream_id, lease, frame))

    @router.post("/v1/asr-streams/{stream_id}/finish")
    async def finish(stream_id: str, request: Request):
        lease = auth(request, lease=True)
        ready()
        await control(request, set())
        ready()
        return await run(runtime.online_sessions.finish(stream_id, lease))

    @router.delete("/v1/asr-streams/{stream_id}")
    async def cancel(stream_id: str, request: Request):
        lease = auth(request, lease=True)
        # Cancellation must remain possible after model approval expires.
        await read_body(request, 0, settings.body_timeout_seconds)
        return await run(runtime.online_sessions.cancel(stream_id, lease))

    app.include_router(router)
