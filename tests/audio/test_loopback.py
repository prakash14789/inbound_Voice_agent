import math
import struct
import wave
from pathlib import Path

from core.audio import (
    AudioPipeline,
    RingBuffer,
    decode_mulaw,
    encode_mulaw,
    resample_pcm16,
)
from core.config import load_config
from scripts.record_taps import TapRecorder


def _cosine_similarity(pcm_a: bytes, pcm_b: bytes) -> float:
    samples_a = struct.unpack(f"<{len(pcm_a) // 2}h", pcm_a)
    samples_b = struct.unpack(f"<{len(pcm_b) // 2}h", pcm_b)
    dot = sum(a * b for a, b in zip(samples_a, samples_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in samples_a))
    norm_b = math.sqrt(sum(b * b for b in samples_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _write_pcm16_wav(path: Path, sample_rate: int, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)


def _read_pcm16_wav(path: Path) -> tuple[int, bytes]:
    with wave.open(str(path), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        return wf.getframerate(), wf.readframes(wf.getnframes())


def test_wav_loopback_preserves_length_sample_rate_and_similarity(tmp_path: Path) -> None:
    cfg = load_config("config/agent.dev.yaml")
    in_rate = cfg.audio.input_sample_rate
    stt_rate = cfg.audio.stt_sample_rate

    # Generate a 0.5-second multi-tone 8 kHz PCM16 test WAV.
    total_samples = in_rate // 2
    samples = [
        int(10000 * math.sin(2.0 * math.pi * 440.0 * (n / in_rate)))
        + int(4000 * math.sin(2.0 * math.pi * 880.0 * (n / in_rate)))
        for n in range(total_samples)
    ]
    input_pcm = struct.pack(f"<{len(samples)}h", *samples)
    input_wav = tmp_path / "input.wav"
    _write_pcm16_wav(input_wav, in_rate, input_pcm)

    wav_rate, raw_pcm = _read_pcm16_wav(input_wav)
    assert wav_rate == in_rate

    # Simulate 8 kHz mu-law arriving from telephony and looping back out.
    wire_in = encode_mulaw(raw_pcm)
    pipeline = AudioPipeline(cfg.audio)
    taps = TapRecorder(call_id="loopback-001", base_dir=tmp_path / "taps")

    taps.record("T1", wire_in, sample_rate=in_rate, encoding="mulaw")

    chunk_bytes = (in_rate * 20) // 1000  # 20 ms at 8 kHz mu-law (1 byte/sample)
    stt_pcm_parts: list[bytes] = []
    for offset in range(0, len(wire_in), chunk_bytes):
        chunk = wire_in[offset : offset + chunk_bytes]
        stt_chunk = pipeline.input_to_stt(chunk)
        stt_pcm_parts.append(stt_chunk)
        taps.record("T2", stt_chunk, sample_rate=stt_rate, encoding="pcm16")

    stt_pcm = b"".join(stt_pcm_parts)
    # Loopback: send STT PCM16 straight to output path
    taps.record("T4", stt_pcm, sample_rate=stt_rate, encoding="pcm16")
    wire_out = pipeline.output_from_tts(stt_pcm, src_rate=stt_rate)
    taps.record("T5", wire_out, sample_rate=in_rate, encoding="mulaw")

    saved_paths = taps.flush()
    assert set(saved_paths.keys()) == {"T1", "T2", "T4", "T5"}
    for path in saved_paths.values():
        assert path.exists()

    t1_rate, t1_pcm = _read_pcm16_wav(saved_paths["T1"])
    t2_rate, t2_pcm = _read_pcm16_wav(saved_paths["T2"])
    t4_rate, t4_pcm = _read_pcm16_wav(saved_paths["T4"])
    t5_rate, t5_pcm = _read_pcm16_wav(saved_paths["T5"])

    assert t1_rate == in_rate
    assert t2_rate == stt_rate
    assert t4_rate == stt_rate
    assert t5_rate == in_rate

    # Same duration / sample count at output as input, and T2/T4 at STT rate.
    assert len(t5_pcm) == len(raw_pcm)
    assert len(t2_pcm) == len(t4_pcm)
    assert len(t2_pcm) == (len(raw_pcm) * stt_rate) // in_rate

    # Similarity after mu-law + 1-step upsample + 1-step downsample + mu-law.
    similarity = _cosine_similarity(raw_pcm, t5_pcm)
    assert similarity >= 0.99, f"Expected high similarity, got {similarity:.4f}"
    assert _cosine_similarity(t1_pcm, t5_pcm) >= 0.99


def test_ring_buffer_holds_last_400_ms() -> None:
    cfg = load_config("config/agent.dev.yaml")
    rate = cfg.audio.stt_sample_rate
    ring = RingBuffer(sample_rate=rate, duration_ms=cfg.audio.ring_buffer_ms)

    expected_samples = int(rate * (cfg.audio.ring_buffer_ms / 1000.0))
    assert ring.capacity_bytes == expected_samples * 2

    # Push 1000 ms of tagged samples (sample value = index % 30000) in 20 ms chunks.
    total_samples = rate
    chunk_samples = rate // 50  # 20 ms
    for start in range(0, total_samples, chunk_samples):
        vals = [(start + i) % 30000 for i in range(chunk_samples)]
        ring.push(struct.pack(f"<{len(vals)}h", *vals))

    buffered = ring.read_all()
    assert len(buffered) == ring.capacity_bytes

    unpacked = struct.unpack(f"<{len(buffered) // 2}h", buffered)
    expected_tail = [(total_samples - expected_samples + i) % 30000 for i in range(expected_samples)]
    assert list(unpacked) == expected_tail


def test_mulaw_roundtrip_and_single_step_resample() -> None:
    samples = [0, 500, -500, 4000, -4000, 16000, -16000, 30000, -30000]
    pcm = struct.pack(f"<{len(samples)}h", *samples)
    ulaw = encode_mulaw(pcm)
    assert len(ulaw) == len(samples)

    decoded = decode_mulaw(ulaw)
    assert len(decoded) == len(pcm)
    assert _cosine_similarity(pcm, decoded) >= 0.999

    upsampled = resample_pcm16(pcm, src_rate=8000, dst_rate=16000)
    assert len(upsampled) == len(pcm) * 2
    assert resample_pcm16(pcm, src_rate=8000, dst_rate=8000) == pcm
