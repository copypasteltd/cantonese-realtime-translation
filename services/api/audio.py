"""CAV1 framing and bounded energy phrase segmentation, never host audio capture."""
from dataclasses import dataclass
import struct
import math

HEADER = struct.Struct("!4sBBHIQQIII")
SAMPLE_RATE = 16000
MAX_FRAME_SAMPLES = 3200
QUEUE_SAMPLES = 32000


class FrameError(ValueError):
    pass


@dataclass(frozen=True)
class Frame:
    epoch: int
    seq: int
    pts: int
    sample_count: int
    pcm: bytes


def decode_frame(data):
    if len(data) < HEADER.size:
        raise FrameError("short_header")
    magic, version, flags, header_size, epoch, seq, pts, count, size, reserved = HEADER.unpack_from(data)
    if (magic, version, flags, header_size, reserved) != (b"CAV1", 1, 0, 40, 0):
        raise FrameError("invalid_header")
    if not 1 <= count <= MAX_FRAME_SAMPLES or size != count * 2 or len(data) != 40 + size:
        raise FrameError("invalid_payload")
    if pts + count > 2**64 - 1:
        raise FrameError("pts_overflow")
    return Frame(epoch, seq, pts, count, data[40:])


class Segmenter:
    """10ms energy windows: >=200ms voiced, 700ms trailing silence, <=12s PCM."""
    def __init__(self, threshold=0.012):
        self.threshold = threshold
        self.pending = bytearray()
        self.pending_pts = 0
        self.phrase = bytearray()
        self.start = 0
        self.speech = 0
        self.silence = 0

    def _finish(self):
        result = None
        if self.phrase and self.speech >= 3200:
            result = (bytes(self.phrase), self.start * 1000 // 16000, (self.start + len(self.phrase)//2) * 1000 // 16000)
        self.phrase.clear()
        self.speech = self.silence = 0
        return result

    def feed(self, frame):
        if not self.pending:
            self.pending_pts = frame.pts
        self.pending.extend(frame.pcm)
        results = []
        while len(self.pending) >= 320:
            block = bytes(self.pending[:320])
            del self.pending[:320]
            values = struct.unpack("<160h", block)
            voiced = math.sqrt(sum(v*v for v in values) / 160) / 32768.0 >= self.threshold
            if voiced and not self.phrase:
                self.start = self.pending_pts
            if self.phrase or voiced:
                self.phrase.extend(block)
                self.speech += 160 if voiced else 0
                self.silence = 0 if voiced else self.silence + 160
                if self.silence >= 11200 or len(self.phrase) >= 384000:
                    result = self._finish()
                    if result:
                        results.append(result)
            self.pending_pts += 160
        return results

    def flush(self):
        if self.pending and self.phrase:
            self.phrase.extend(self.pending)
        self.pending.clear()
        result = self._finish()
        return [result] if result else []
