"""Explicit, safe-by-default configuration for the independent pilot API."""
from dataclasses import dataclass
import math
import os
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    db_path: str = "services/api/data/pilot.sqlite3"
    host: str = "127.0.0.1"
    port: int = 18930
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:18930",)
    client_origins: tuple[str, ...] = ()
    allowed_hosts: tuple[str, ...] = ()
    allow_native_clients: bool = False
    cookie_secure: bool = False
    cookie_name: str = "cav_session"
    local_pilot_registration: bool = True
    auth_ttl_seconds: int = 43200
    client_ttl_seconds: int = 3600
    viewer_ttl_seconds: int = 900
    inference_enabled: bool = False
    inference_url: str = "http://127.0.0.1:18931"
    inference_key: str = ""
    inference_timeout_seconds: float = 60.0
    inference_asr_mode: str = "phrase"
    online_draft_translation: bool = False
    audio_gap_replay: bool = False
    webdist: str | None = None
    stream_auth_timeout_seconds: float = 5.0
    lease_timeout_seconds: float = 15.0
    vad_rms_threshold: float = 0.012
    max_concurrent_tracks: int = 8
    max_owner_tracks: int = 2
    max_session_seconds: int = 7200
    stream_token_ttl_seconds: int = 300
    readiness_cache_seconds: float = 2.0
    request_body_timeout_seconds: float = 5.0
    drain_timeout_seconds: float = 180.0

    def __post_init__(self):
        if self.host not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("API must bind loopback only")
        if not isinstance(self.port, int) or isinstance(self.port, bool) or not 1 <= self.port <= 65535:
            raise ValueError("invalid API port")
        if not self.allowed_hosts:
            host = "[::1]" if self.host == "::1" else self.host
            object.__setattr__(self, "allowed_hosts", (f"{host}:{self.port}",))
        for authority in self.allowed_hosts:
            parsed = urlsplit("http://" + authority)
            if (not authority or authority != authority.lower() or any(c.isspace() for c in authority)
                    or "*" in authority or parsed.username or parsed.password or parsed.path
                    or parsed.query or parsed.fragment or not parsed.hostname or parsed.hostname.endswith(".")):
                raise ValueError("allowed_hosts must contain exact authorities including explicit ports")
            if parsed.port is None:
                raise ValueError("allowed_hosts must include an explicit port")
        for name, maximum in (("max_concurrent_tracks", 64), ("max_owner_tracks", 16),
                              ("max_session_seconds", 7200), ("stream_token_ttl_seconds", 300)):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
                raise ValueError(f"invalid {name}")
        for name, maximum in (("readiness_cache_seconds", 5), ("request_body_timeout_seconds", 15),
                              ("drain_timeout_seconds", 300), ("inference_timeout_seconds", 120)):
            value = getattr(self, name)
            if not math.isfinite(value) or not 0 < value <= maximum:
                raise ValueError(f"invalid {name}")
        url = urlsplit(self.inference_url)
        if url.scheme not in ("http", "https") or url.hostname not in ("127.0.0.1", "::1", "localhost") or url.username or url.password or url.query or url.fragment or url.path not in ("", "/"):
            raise ValueError("inference_url must be a loopback origin without credentials")
        if self.inference_asr_mode not in ("phrase", "online"):
            raise ValueError("invalid inference ASR mode")
        if type(self.audio_gap_replay) is not bool:
            raise ValueError("invalid audio replay flag")
        if type(self.online_draft_translation) is not bool:
            raise ValueError("invalid draft translation flag")
        if self.online_draft_translation and self.inference_asr_mode != "online":
            raise ValueError("draft translation requires explicit online mode")
        if self.inference_enabled and not self.inference_key:
            raise ValueError("CAV_INFERENCE_KEY is required when inference is enabled")
        for origin in self.allowed_origins + self.client_origins:
            parsed = urlsplit(origin)
            if origin == "null" or parsed.scheme not in ("http", "https", "chrome-extension") or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
                raise ValueError("Origins must be exact serialized origins without paths")
        if not math.isfinite(self.stream_auth_timeout_seconds) or not 0 < self.stream_auth_timeout_seconds <= 5:
            raise ValueError("stream authentication deadline must be at most 5s")
        if not math.isfinite(self.lease_timeout_seconds) or not 0 < self.lease_timeout_seconds <= 15:
            raise ValueError("lease deadline must be at most 15s")

    @classmethod
    def from_env(cls):
        truth = lambda name, default="0": os.getenv(name, default).lower() in ("1", "true", "yes")
        origins = lambda name, default="": tuple(x.strip() for x in os.getenv(name, default).split(",") if x.strip())
        return cls(
            db_path=os.getenv("CAV_API_DB", "services/api/data/pilot.sqlite3"),
            host=os.getenv("CAV_API_HOST", "127.0.0.1"),
            port=int(os.getenv("CAV_API_PORT", "18930")),
            allowed_origins=origins("CAV_WEB_ORIGINS", "http://127.0.0.1:18930"),
            client_origins=origins("CAV_CLIENT_ORIGINS"),
            allowed_hosts=origins("CAV_API_ALLOWED_HOSTS"),
            max_concurrent_tracks=int(os.getenv("CAV_MAX_CONCURRENT_TRACKS", "8")),
            max_owner_tracks=int(os.getenv("CAV_MAX_OWNER_TRACKS", "2")),
            max_session_seconds=int(os.getenv("CAV_MAX_SESSION_SECONDS", "7200")),
            readiness_cache_seconds=float(os.getenv("CAV_READINESS_CACHE_SECONDS", "2")),
            allow_native_clients=truth("CAV_ALLOW_NATIVE_CLIENTS"),
            cookie_secure=truth("CAV_COOKIE_SECURE"),
            local_pilot_registration=truth("CAV_LOCAL_PILOT_REGISTRATION", "1"),
            inference_enabled=truth("CANTO_API_INFERENCE_ENABLED", os.getenv("CAV_INFERENCE_ENABLED", "0")),
            inference_url=os.getenv("CAV_INFERENCE_URL", "http://127.0.0.1:18931"),
            inference_key=os.getenv("CAV_INFERENCE_KEY", ""),
            inference_asr_mode=os.getenv("CAV_ASR_MODE", "phrase"),
            online_draft_translation=truth("CAV_ONLINE_DRAFT_TRANSLATION"),
            audio_gap_replay=truth("CAV_AUDIO_GAP_REPLAY"),
            webdist=os.getenv("CAV_WEBDIST") or None,
        )
