"""Exact authority checks and bounded, strict UTF-8 ASGI ingress; no listeners."""
import asyncio
import json
import time

from starlette.responses import JSONResponse
from starlette.datastructures import QueryParams

MAX_REQUEST_BYTES = 65536
MAX_CONTROL_BYTES = 2048
MAX_BINARY_BYTES = 6440
CSP = ("default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
       "script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "worker-src 'self'; connect-src 'self'; form-action 'self'")


def error_response(status, code, message=None, retryable=False):
    return JSONResponse({"error": {"code": code, "message": message or code,
                                   "retryable": retryable}}, status_code=status,
                        media_type="application/json; charset=utf-8")


def strict_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_json_key")
            result[key] = value
        return result

    def no_constant(_):
        raise ValueError("invalid_json_number")

    # Always decode UTF-8 explicitly (json.loads(bytes) also accepts UTF-16/32).
    value = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data,
                       object_pairs_hook=unique, parse_constant=no_constant)
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > 32:
            raise ValueError("json_too_deep")
        if isinstance(item, dict):
            for key, child in item.items():
                key.encode("utf-8", "strict")
                pending.append((child, depth + 1))
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
        elif isinstance(item, str):
            item.encode("utf-8", "strict")
    return value


def control_json(text):
    try:
        if not isinstance(text, str) or len(text.encode("utf-8", "strict")) > MAX_CONTROL_BYTES:
            raise ValueError("control_too_large")
        value = strict_json(text)
        if not isinstance(value, dict):
            raise ValueError("invalid_control")
        return value
    except (ValueError, UnicodeError, RecursionError) as exc:
        # Do not echo malformed content, credentials, or JSON parser diagnostics.
        raise ValueError("invalid_control") from exc


class SecurityMiddleware:
    def __init__(self, app, settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = scope.get("headers", [])
        hosts = [v for k, v in headers if k.lower() == b"host"]
        valid_host = (len(hosts) == 1 and hosts[0].decode("latin-1").lower() in self.settings.allowed_hosts)
        # Origin must also be singular; comma/duplicate ambiguity never grants access.
        origins = [v for k, v in headers if k.lower() == b"origin"]
        if scope["type"] == "websocket":
            if not valid_host or len(origins) > 1:
                return await send({"type": "websocket.close", "code": 4403, "reason": "host_or_origin_forbidden"})
            return await self.app(scope, receive, send)

        started = False
        async def secured_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                values = [(k, v) for k, v in message.get("headers", []) if k.lower() not in (
                    b"content-security-policy", b"x-content-type-options", b"referrer-policy", b"x-frame-options")]
                values.extend([(b"content-security-policy", CSP.encode()), (b"x-content-type-options", b"nosniff"),
                               (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY")])
                if scope.get("path", "").startswith("/v1/"):
                    values = [(k, v) for k, v in values if k.lower() != b"cache-control"]
                    values.append((b"cache-control", b"no-store"))
                values = [(k, b"application/json; charset=utf-8" if k.lower() == b"content-type" and v == b"application/json" else v) for k, v in values]
                message = {**message, "headers": values}
            await send(message)

        async def reject(status, code):
            await error_response(status, code)(scope, receive, secured_send)

        if not valid_host:
            return await reject(400, "host_forbidden")
        if len(origins) > 1:
            return await reject(403, "origin_forbidden")
        if any(key.lower() in ("token", "access_token", "viewer_token", "stream_token", "invite_secret") for key in QueryParams(scope.get("query_string", b""))):
            return await reject(400, "credentials_in_url")
        lengths = [v for k, v in headers if k.lower() == b"content-length"]
        transfers = [v for k, v in headers if k.lower() == b"transfer-encoding"]
        if len(lengths) > 1 or len(transfers) > 1 or lengths and transfers:
            return await reject(400, "invalid_content_length")
        length = None
        if lengths:
            raw = lengths[0]
            if not raw or len(raw) > 10 or not raw.isdigit():
                return await reject(400, "invalid_content_length")
            length = int(raw)
            if length > MAX_REQUEST_BYTES:
                return await reject(413, "body_too_large")
        if transfers and transfers[0].lower() != b"chunked":
            return await reject(400, "invalid_transfer_encoding")
        if any(k.lower() == b"content-encoding" and v.lower() != b"identity" for k, v in headers):
            return await reject(415, "unsupported_content_encoding")
        body = bytearray()
        deadline = time.monotonic() + self.settings.request_body_timeout_seconds
        try:
            while True:
                message = await asyncio.wait_for(receive(), max(0, deadline - time.monotonic()))
                if message["type"] == "http.disconnect":
                    return await reject(400, "body_interrupted")
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                    return await reject(413, "body_too_large")
                body.extend(chunk)
                if length is not None and len(body) > length:
                    return await reject(400, "content_length_mismatch")
                if not message.get("more_body", False):
                    break
        except asyncio.TimeoutError:
            return await reject(408, "body_timeout")
        if length is not None and len(body) != length:
            return await reject(400, "content_length_mismatch")
        if body and scope.get("path", "").startswith("/v1/"):
            types = [v.split(b";", 1)[0].strip().lower() for k, v in headers if k.lower() == b"content-type"]
            if len(types) != 1 or types[0] != b"application/json":
                return await reject(415, "json_required")
            try:
                strict_json(bytes(body))
            except (ValueError, UnicodeError, RecursionError):
                return await reject(400, "invalid_json")
        replayed = False
        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()
        try:
            await self.app(scope, replay, secured_send)
        except Exception:
            if started:
                raise
            await reject(500, "internal_error")
