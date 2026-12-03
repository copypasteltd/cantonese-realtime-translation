"""Pure output-format negotiation; never evidence of a physical capture chain."""
import re


AUDIO_PROFILE_ID = "cav1-pcm16le-mono16k-v1"
_PROFILE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}", re.ASCII)


class AudioProfileError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def audio_profile_descriptor():
    """Return detached canonical output limits, not capture or quality attestation."""
    return {
        "id": AUDIO_PROFILE_ID,
        "schema_version": 1,
        "sample_rate": 16000,
        "channels": 1,
        "sample_format": "s16le",
        "max_frame_samples": 3200,
        "scope": "output_format_only_not_capture_attestation",
    }


def validate_authenticate_audio_profile(auth, *, require_supported=True):
    """Validate the optional ID without coercion or reflecting untrusted content.

    A shape-only pass can precede authorization. Check support only after normal
    token/origin authorization and before changing the connection or its lease.
    Absence preserves the legacy protocol; explicit null is not absence.
    """
    if "audio_profile" not in auth:
        return None
    value = auth["audio_profile"]
    if type(value) is not str or _PROFILE_ID.fullmatch(value) is None:
        raise AudioProfileError("authentication_required")
    if require_supported and value != AUDIO_PROFILE_ID:
        raise AudioProfileError("audio_profile_unsupported")
    return value
