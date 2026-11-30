import argparse
import wave
from pathlib import Path
from typing import Literal

from core.audio import AudioPipeline, decode_mulaw, encode_mulaw
from core.config import load_config

VALID_TAPS: tuple[str, ...] = ("T1", "T2", "T4", "T5")


class TapRecorder:
    """Records WAV copies at tap points T1, T2, T4, T5 under data/recordings/taps/<call_id>/."""

    def __init__(
        self,
        call_id: str,
        base_dir: str | Path = Path("data/recordings/taps"),
    ) -> None:
        self._call_id = call_id
        self._tap_dir = Path(base_dir) / call_id
        self._buffers: dict[str, bytearray] = {}
        self._sample_rates: dict[str, int] = {}

    @property
    def tap_dir(self) -> Path:
        return self._tap_dir

    def record(
        self,
        tap: str,
        data: bytes,
        *,
        sample_rate: int,
        encoding: Literal["pcm16", "mulaw"] = "pcm16",
    ) -> None:
        """Append audio for a tap point (converting mu-law to PCM16 for WAV container output)."""
        if tap not in VALID_TAPS:
            raise ValueError(f"Unsupported tap point {tap!r}; expected one of {VALID_TAPS}.")
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}.")
        if tap in self._sample_rates and self._sample_rates[tap] != sample_rate:
            raise ValueError(
                f"Sample rate mismatch for tap {tap}: {sample_rate} != {self._sample_rates[tap]}"
            )

        pcm = decode_mulaw(data) if encoding == "mulaw" else data
        if len(pcm) % 2 != 0:
            raise ValueError(f"Tap {tap} PCM16 byte length must be even.")

        self._sample_rates[tap] = sample_rate
        buf = self._buffers.setdefault(tap, bytearray())
        buf.extend(pcm)

    def flush(self) -> dict[str, Path]:
        """Write recorded taps as mono 16-bit WAV files and return paths keyed by tap."""
        self._tap_dir.mkdir(parents=True, exist_ok=True)
        written: dict[str, Path] = {}
        for tap, pcm in self._buffers.items():
            out_path = self._tap_dir / f"{tap}.wav"
            with wave.open(str(out_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self._sample_rates[tap])
                wf.writeframes(bytes(pcm))
            written[tap] = out_path
        return written


def record_wav_loopback_taps(
    input_wav: str | Path,
    *,
    call_id: str,
    config_path: str | Path = "config/agent.dev.yaml",
    base_dir: str | Path = Path("data/recordings/taps"),
) -> dict[str, Path]:
    """Run an input WAV through AudioPipeline loopback and save T1, T2, T4, T5 WAV files."""
    cfg = load_config(config_path)
    with wave.open(str(input_wav), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError("Input WAV must be mono 16-bit PCM.")
        in_rate = wf.getframerate()
        raw_pcm = wf.readframes(wf.getnframes())

    if in_rate != cfg.audio.input_sample_rate:
        raise ValueError(
            f"Input WAV rate {in_rate} does not match configured {cfg.audio.input_sample_rate}."
        )

    wire_in = encode_mulaw(raw_pcm)
    pipeline = AudioPipeline(cfg.audio)
    recorder = TapRecorder(call_id=call_id, base_dir=base_dir)

    recorder.record("T1", wire_in, sample_rate=cfg.audio.input_sample_rate, encoding="mulaw")
    stt_pcm = pipeline.input_to_stt(wire_in)
    recorder.record("T2", stt_pcm, sample_rate=cfg.audio.stt_sample_rate, encoding="pcm16")
    recorder.record("T4", stt_pcm, sample_rate=cfg.audio.stt_sample_rate, encoding="pcm16")
    wire_out = pipeline.output_from_tts(stt_pcm, src_rate=cfg.audio.stt_sample_rate)
    recorder.record("T5", wire_out, sample_rate=cfg.audio.output_sample_rate, encoding="mulaw")
    return recorder.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Save loopback tap WAVs T1, T2, T4, T5.")
    parser.add_argument("--input", required=True, help="Path to mono 16-bit 8 kHz WAV file.")
    parser.add_argument("--call-id", default="tap-loopback")
    parser.add_argument("--config", default="config/agent.dev.yaml")
    args = parser.parse_args()

    paths = record_wav_loopback_taps(args.input, call_id=args.call_id, config_path=args.config)
    for tap, path in sorted(paths.items()):
        print(f"{tap}: {path}")


if __name__ == "__main__":
    main()
