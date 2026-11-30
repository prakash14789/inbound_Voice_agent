import sys
from array import array

from core.config import AudioConfig

_MULAW_BIAS = 0x84
_MULAW_CLIP = 32635


def _mulaw_byte_to_pcm16(u_val: int) -> int:
    u_val = (~u_val) & 0xFF
    sign = u_val & 0x80
    exponent = (u_val >> 4) & 0x07
    mantissa = u_val & 0x0F
    sample = ((mantissa << 3) + _MULAW_BIAS) << exponent
    sample -= _MULAW_BIAS
    return -sample if sign else sample


_MULAW_DECODE_TABLE: tuple[int, ...] = tuple(_mulaw_byte_to_pcm16(i) for i in range(256))


def _pcm16_sample_to_mulaw(sample: int) -> int:
    if sample < 0:
        sign = 0x80
        magnitude = -sample
    else:
        sign = 0x00
        magnitude = sample
    magnitude = min(magnitude, _MULAW_CLIP)
    magnitude += _MULAW_BIAS
    exponent = max(0, min(7, magnitude.bit_length() - 8))
    mantissa = (magnitude >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def _unpack_pcm16(pcm: bytes) -> array:
    if len(pcm) % 2 != 0:
        raise ValueError("PCM16 byte length must be even.")
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _pack_pcm16(samples: array) -> bytes:
    if sys.byteorder != "little":
        swapped = array("h", samples)
        swapped.byteswap()
        return swapped.tobytes()
    return samples.tobytes()


def decode_mulaw(mulaw: bytes) -> bytes:
    """Decode 8-bit ITU-T G.711 mu-law bytes into little-endian PCM16 bytes."""
    if not mulaw:
        return b""
    samples = array("h", (_MULAW_DECODE_TABLE[b] for b in mulaw))
    return _pack_pcm16(samples)


def encode_mulaw(pcm: bytes) -> bytes:
    """Encode little-endian PCM16 bytes into 8-bit ITU-T G.711 mu-law bytes."""
    if not pcm:
        return b""
    samples = _unpack_pcm16(pcm)
    return bytes(_pcm16_sample_to_mulaw(s) for s in samples)


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Resample little-endian PCM16 audio from src_rate to dst_rate in one step."""
    if src_rate <= 0 or dst_rate <= 0:
        raise ValueError(f"Sample rates must be positive: src={src_rate}, dst={dst_rate}")
    if len(pcm) % 2 != 0:
        raise ValueError("PCM16 byte length must be even.")
    if not pcm or src_rate == dst_rate:
        return pcm

    samples = _unpack_pcm16(pcm)
    n_in = len(samples)
    n_out = max(1, round(n_in * dst_rate / src_rate))
    ratio = src_rate / dst_rate
    out = array("h")

    for i in range(n_out):
        pos = i * ratio
        idx = int(pos)
        if idx >= n_in - 1:
            val = samples[n_in - 1]
        else:
            frac = pos - idx
            val = round(samples[idx] * (1.0 - frac) + samples[idx + 1] * frac)
        if val > 32767:
            val = 32767
        elif val < -32768:
            val = -32768
        out.append(val)

    return _pack_pcm16(out)


class RingBuffer:
    """Fixed-duration PCM16 ring buffer keeping the most recent audio window."""

    def __init__(self, sample_rate: int, duration_ms: int) -> None:
        if sample_rate <= 0 or duration_ms < 0:
            raise ValueError("sample_rate must be positive and duration_ms non-negative.")
        self._sample_rate = sample_rate
        self._duration_ms = duration_ms
        self._capacity_bytes = int(sample_rate * (duration_ms / 1000.0)) * 2
        self._buf = bytearray()

    @property
    def capacity_bytes(self) -> int:
        return self._capacity_bytes

    def push(self, pcm: bytes) -> None:
        """Append PCM16 audio and drop oldest samples beyond the window capacity."""
        if len(pcm) % 2 != 0:
            raise ValueError("PCM16 byte length must be even.")
        if self._capacity_bytes == 0:
            self._buf.clear()
            return
        self._buf.extend(pcm)
        excess = len(self._buf) - self._capacity_bytes
        if excess > 0:
            del self._buf[:excess]

    def read_all(self) -> bytes:
        """Return buffered PCM16 bytes from oldest to newest without clearing."""
        return bytes(self._buf)

    def drain(self) -> bytes:
        """Return buffered PCM16 bytes and clear the buffer."""
        data = bytes(self._buf)
        self._buf.clear()
        return data

    def clear(self) -> None:
        """Clear all buffered audio."""
        self._buf.clear()


class AudioPipeline:
    """Single audio conversion path: PCM16 inside; encode to mu-law once at output."""

    def __init__(self, config: AudioConfig) -> None:
        self._config = config
        self.ring_buffer = RingBuffer(
            sample_rate=config.stt_sample_rate,
            duration_ms=config.ring_buffer_ms,
        )

    def input_to_stt(self, mulaw: bytes) -> bytes:
        """Decode telephony mu-law, resample in one step to STT rate, and update ring buffer."""
        pcm_in = decode_mulaw(mulaw)
        stt_pcm = resample_pcm16(
            pcm_in,
            src_rate=self._config.input_sample_rate,
            dst_rate=self._config.stt_sample_rate,
        )
        self.ring_buffer.push(stt_pcm)
        return stt_pcm

    def output_from_tts(self, pcm: bytes, *, src_rate: int) -> bytes:
        """Resample PCM16 once if needed and encode to mu-law once for telephony output."""
        pcm_out = resample_pcm16(
            pcm,
            src_rate=src_rate,
            dst_rate=self._config.output_sample_rate,
        )
        return encode_mulaw(pcm_out)
