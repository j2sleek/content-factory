#!/usr/bin/env python3
"""Generate the original, royalty-free theme for The Africa Startup Ledger.

The theme is intentionally simple and loop-friendly: a 100 BPM Afrobeat-inspired
instrumental with warm marimba/kalimba plucks, a soft bass, and restrained
percussion. It is long enough for a 90-second brief plus a music tail and is
released under the same licence as this repository.

Requires numpy and ffmpeg. The rendered WAV/MP3 files are committed so normal
pipeline runs do not need to synthesise music.
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import tempfile
import wave

try:
    import numpy as np
except ImportError as exc:  # pragma: no cover - documented optional dependency
    raise SystemExit(
        "make_brand_music.py requires numpy. Install it with "
        "`pip install -r requirements-audio.txt`."
    ) from exc

SAMPLE_RATE = 48_000
TEMPO = 100.0
BEAT = 60.0 / TEMPO
BAR = BEAT * 4.0
CHORD_SECONDS = BAR * 2.0  # two bars per chord, 4.8 seconds at 100 BPM
DEFAULT_DURATION = 96.0
SEED = 20_261_107

# Fmaj7 | Cmaj7 | G6 | Am7, repeated five times over 96 seconds.
CHORDS = (
    {"name": "Fmaj7", "notes": (174.61, 220.00, 261.63, 329.63), "root": 87.31, "scale": 349.23},
    {"name": "Cmaj7", "notes": (130.81, 164.81, 196.00, 246.94), "root": 65.41, "scale": 261.63},
    {"name": "G6", "notes": (98.00, 123.47, 146.83, 164.81), "root": 49.00, "scale": 196.00},
    {"name": "Am7", "notes": (110.00, 130.81, 164.81, 196.00), "root": 55.00, "scale": 220.00},
)

PENTATONIC_STEPS = (0, 2, 4, 7, 9)


def _pan_gains(pan: float) -> tuple[float, float]:
    """Equal-power pan; pan is -1 (left) to +1 (right)."""
    angle = (max(-1.0, min(1.0, pan)) + 1.0) * math.pi / 4.0
    return math.cos(angle), math.sin(angle)


def _add_tone(
    mix: np.ndarray,
    start: float,
    duration: float,
    frequency: float,
    amplitude: float,
    *,
    pan: float = 0.0,
    attack: float = 0.01,
    release: float = 0.2,
    decay: float | None = None,
    harmonics: tuple[float, ...] = (1.0,),
    detune: float = 0.0,
) -> None:
    total = mix.shape[0]
    first = max(0, int(round(start * SAMPLE_RATE)))
    if first >= total:
        return
    count = min(int(round(duration * SAMPLE_RATE)), total - first)
    if count <= 0:
        return

    t = np.arange(count, dtype=np.float64) / SAMPLE_RATE
    wave_data = np.zeros(count, dtype=np.float64)
    for harmonic, weight in enumerate(harmonics, start=1):
        phase = 2.0 * math.pi * frequency * harmonic * (1.0 + detune) * t
        wave_data += weight * np.sin(phase)

    if decay is not None:
        envelope = np.exp(-t / max(0.01, decay))
    else:
        envelope = np.ones(count, dtype=np.float64)
        attack_samples = min(count, max(1, int(attack * SAMPLE_RATE)))
        release_samples = min(count, max(1, int(release * SAMPLE_RATE)))
        envelope[:attack_samples] *= np.linspace(0.0, 1.0, attack_samples)
        envelope[-release_samples:] *= np.linspace(1.0, 0.0, release_samples)

    wave_data *= amplitude * envelope
    left_gain, right_gain = _pan_gains(pan)
    mix[first:first + count, 0] += wave_data * left_gain
    mix[first:first + count, 1] += wave_data * right_gain


def _add_noise(
    mix: np.ndarray,
    rng: np.random.Generator,
    start: float,
    duration: float,
    amplitude: float,
    *,
    pan: float = 0.0,
    decay: float = 0.08,
    highpass: int = 4,
) -> None:
    total = mix.shape[0]
    first = max(0, int(round(start * SAMPLE_RATE)))
    if first >= total:
        return
    count = min(int(round(duration * SAMPLE_RATE)), total - first)
    if count <= 0:
        return

    noise = rng.standard_normal(count)
    if highpass > 1:
        kernel = np.ones(highpass, dtype=np.float64) / highpass
        noise -= np.convolve(noise, kernel, mode="same")
    t = np.arange(count, dtype=np.float64) / SAMPLE_RATE
    noise *= amplitude * np.exp(-t / max(0.01, decay))
    left_gain, right_gain = _pan_gains(pan)
    mix[first:first + count, 0] += noise * left_gain
    mix[first:first + count, 1] += noise * right_gain


def _add_kick(mix: np.ndarray, start: float) -> None:
    total = mix.shape[0]
    first = max(0, int(round(start * SAMPLE_RATE)))
    count = min(int(0.34 * SAMPLE_RATE), total - first)
    if count <= 0:
        return
    t = np.arange(count, dtype=np.float64) / SAMPLE_RATE
    frequency = 42.0 + 72.0 * np.exp(-t / 0.055)
    phase = 2.0 * math.pi * np.cumsum(frequency) / SAMPLE_RATE
    body = np.sin(phase) * np.exp(-t / 0.18)
    click = np.sin(2.0 * math.pi * 950.0 * t) * np.exp(-t / 0.012) * 0.12
    wave_data = (body + click) * 0.20
    mix[first:first + count, 0] += wave_data
    mix[first:first + count, 1] += wave_data


def _add_clap(mix: np.ndarray, rng: np.random.Generator, start: float) -> None:
    _add_noise(mix, rng, start, 0.22, 0.055, pan=0.15, decay=0.075, highpass=6)
    _add_tone(
        mix,
        start,
        0.14,
        185.0,
        0.022,
        pan=0.0,
        decay=0.05,
        harmonics=(1.0, 0.4),
    )


def _add_pluck(
    mix: np.ndarray,
    start: float,
    frequency: float,
    amplitude: float = 0.085,
    *,
    pan: float = 0.3,
    decay: float = 0.42,
) -> None:
    _add_tone(
        mix,
        start,
        2.2,
        frequency,
        amplitude,
        pan=pan,
        decay=decay,
        harmonics=(1.0, 0.32, 0.12, 0.04),
    )
    # Short, quiet echo for depth. It is deliberately panned the other way.
    _add_tone(
        mix,
        start + 0.28,
        1.6,
        frequency,
        amplitude * 0.24,
        pan=-pan * 0.8,
        decay=decay * 0.8,
        harmonics=(1.0, 0.2),
    )


def _pentatonic(root: float) -> list[float]:
    return [root * (2.0 ** (step / 12.0)) for step in PENTATONIC_STEPS]


def _motif_notes(cycle: int, scale: list[float]) -> list[int | None]:
    """Sparse 16-step motif; cycle number creates gentle variation."""
    sparse = [0, None, 2, None, 1, 3, 2, None, 0, 2, None, 3, 1, None, 2, None]
    lifted = [0, 4, 2, None, 3, 4, 2, 3, 1, 4, 3, None, 2, 4, 1, None]
    calm = [0, None, None, 2, None, 1, None, 3, 0, None, 2, None, 1, None, None, 2]
    if cycle == 0:
        return sparse
    if cycle == 1:
        return lifted
    if cycle == 2:
        return sparse
    if cycle == 3:
        return calm
    return sparse


def synthesise(duration: float = DEFAULT_DURATION) -> np.ndarray:
    """Return a stereo float32 array at SAMPLE_RATE."""
    if duration < 8.0:
        raise ValueError("duration must be at least 8 seconds")
    total_samples = int(round(duration * SAMPLE_RATE))
    mix = np.zeros((total_samples, 2), dtype=np.float64)
    rng = np.random.default_rng(SEED)

    chord_count = int(math.ceil(duration / CHORD_SECONDS))
    for chord_index in range(chord_count):
        start = chord_index * CHORD_SECONDS
        if start >= duration:
            break
        chord = CHORDS[chord_index % len(CHORDS)]
        cycle = chord_index // len(CHORDS)
        cycle_start = cycle * CHORD_SECONDS * len(CHORDS)
        is_intro = start < 4.8
        is_outro = duration - start <= CHORD_SECONDS

        # Warm pad. A little detune and stereo spread keeps it from sounding
        # like a test tone.
        for note_index, note in enumerate(chord["notes"]):
            pan = (-0.34, -0.12, 0.12, 0.34)[note_index]
            _add_tone(
                mix,
                start,
                min(CHORD_SECONDS + 1.8, duration - start),
                note,
                0.042,
                pan=pan,
                attack=0.9,
                release=1.4,
                harmonics=(1.0, 0.16, 0.07),
                detune=(-0.0015, 0.0, 0.0015, 0.0)[note_index],
            )
        # Soft sparkle at the top of the chord.
        _add_tone(
            mix,
            start,
            min(3.2, duration - start),
            chord["notes"][-1] * 2.0,
            0.012,
            pan=0.45,
            decay=1.8,
            harmonics=(1.0, 0.25),
        )

        # Bass and groove. The intro is pad-only so the narrator can enter.
        if not is_intro:
            for bar_index in range(2):
                bar_start = start + bar_index * BAR
                _add_tone(
                    mix,
                    bar_start,
                    1.0,
                    chord["root"],
                    0.14,
                    decay=0.55,
                    harmonics=(1.0, 0.28),
                )
                if not is_outro:
                    _add_kick(mix, bar_start)
                    _add_clap(mix, rng, bar_start + BEAT)
                    _add_kick(mix, bar_start + BAR * 0.5)
                    _add_clap(mix, rng, bar_start + BEAT * 3.0)

            # Shaker on eighth notes.
            if not is_outro:
                for step in range(16):
                    step_start = start + step * CHORD_SECONDS / 16.0
                    _add_noise(
                        mix,
                        rng,
                        step_start,
                        0.08,
                        0.020 if step % 2 == 0 else 0.012,
                        pan=-0.55 if step % 2 == 0 else 0.55,
                        decay=0.035,
                        highpass=5,
                    )

        # Marimba/kalimba motif.
        if not is_outro:
            scale = _pentatonic(chord["scale"])
            pattern = _motif_notes(cycle, scale)
            step_seconds = CHORD_SECONDS / 16.0
            for step, note_index in enumerate(pattern):
                if note_index is None:
                    continue
                # Cycle 2 gets a few high octave answers.
                octave = 2.0 if cycle == 2 and step in (3, 7, 11, 15) else 1.0
                _add_pluck(
                    mix,
                    start + step * step_seconds,
                    scale[note_index] * octave,
                    amplitude=0.075 if step % 4 else 0.09,
                    pan=0.28 if step % 2 else -0.28,
                )

        # A low root on each chord change anchors the harmony.
        _add_tone(
            mix,
            start,
            min(2.0, duration - start),
            chord["root"] / 2.0,
            0.055,
            decay=0.9,
            harmonics=(1.0, 0.15),
        )

        # Gentle high bell at the start of the last cycle only.
        if cycle == 4 and chord_index % 4 == 0:
            _add_tone(
                mix,
                start,
                min(4.0, duration - start),
                chord["scale"] * 4.0,
                0.02,
                pan=0.5,
                decay=2.4,
                harmonics=(1.0, 0.2),
            )

    # Soft saturation and peak normalisation. The encoder adds final loudness
    # normalisation, so leave a little headroom here.
    mix = np.tanh(mix * 1.15) / math.tanh(1.15)
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0:
        mix *= 0.84 / peak
    return mix.astype(np.float32)


def _write_wav(path: str, mix: np.ndarray) -> None:
    pcm = np.clip(mix, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm.tobytes())


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required to render the music bed.")
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def render_theme(
    output_wav: str,
    output_mp3: str | None = None,
    duration: float = DEFAULT_DURATION,
    preview_mp3: str | None = None,
) -> str:
    """Synthesise and encode the theme. Returns the final WAV path."""
    os.makedirs(os.path.dirname(os.path.abspath(output_wav)), exist_ok=True)
    mix = synthesise(duration)
    with tempfile.TemporaryDirectory(prefix="ledger-theme-") as temp_dir:
        raw_wav = os.path.join(temp_dir, "raw.wav")
        _write_wav(raw_wav, mix)
        _run_ffmpeg(
            [
                "-i",
                raw_wav,
                "-af",
                (
                    "highpass=f=35,lowpass=f=15000,"
                    "aecho=0.8:0.58:120|240:0.18|0.10,"
                    "acompressor=threshold=0.25:ratio=2:attack=20:release=250,"
                    "loudnorm=I=-20:TP=-3:LRA=9"
                ),
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s24le",
                output_wav,
            ]
        )

    if output_mp3:
        os.makedirs(os.path.dirname(os.path.abspath(output_mp3)), exist_ok=True)
        _run_ffmpeg(
            [
                "-i",
                output_wav,
                "-c:a",
                "libmp3lame",
                "-b:a",
                "320k",
                "-metadata",
                "title=The Africa Startup Ledger — Theme",
                "-metadata",
                "artist=The Africa Startup Ledger",
                "-metadata",
                "comment=Original royalty-free instrumental theme",
                output_mp3,
            ]
        )

    if preview_mp3 and duration > 30.0:
        os.makedirs(os.path.dirname(os.path.abspath(preview_mp3)), exist_ok=True)
        _run_ffmpeg(
            [
                "-i",
                output_wav,
                "-t",
                "30",
                "-af",
                "afade=t=out:st=27:d=3",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                preview_mp3,
            ]
        )
    return output_wav


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_dir = os.path.join(root, "assets", "audio")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION)
    parser.add_argument("--output-dir", default=default_dir)
    parser.add_argument("--name", default="ledger-theme-96s")
    parser.add_argument("--no-mp3", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    args = parser.parse_args()

    wav_path = os.path.join(args.output_dir, f"{args.name}.wav")
    mp3_path = None if args.no_mp3 else os.path.join(args.output_dir, f"{args.name}.mp3")
    preview_path = (
        None
        if args.no_preview or args.no_mp3
        else os.path.join(args.output_dir, f"{args.name}-preview-30s.mp3")
    )
    rendered = render_theme(wav_path, mp3_path, args.duration, preview_path)
    print(f"Wrote {rendered}")
    if mp3_path:
        print(f"Wrote {mp3_path}")
    if preview_path:
        print(f"Wrote {preview_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
