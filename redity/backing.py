"""A tiny synthesiser that renders backing tracks for the built-in tunes."""

from __future__ import annotations

import re

import numpy as np

CHORD_RE = re.compile(r"^([A-G])([#b]?)(.*)$")
NOTE_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
QUALITIES = {
    "": (0, 4, 7),
    "m": (0, 3, 7),
    "dim": (0, 3, 6),
    "aug": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
}


def parse_chord(name: str) -> tuple[int, tuple[int, ...]]:
    m = CHORD_RE.match(name)
    if not m or m.group(3) not in QUALITIES:
        raise ValueError(f"Unknown chord {name!r}")
    root = NOTE_BASE[m.group(1)] + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)
    return root % 12, QUALITIES[m.group(3)]


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def voicing(root: int, intervals: tuple[int, ...], low: int = 55) -> list[int]:
    """Close voicing with every note at or above `low` (G3 by default)."""
    notes = []
    for iv in intervals:
        n = root + iv
        while n < low:
            n += 12
        while n >= low + 12:
            n -= 12
        notes.append(n)
    return sorted(notes)


# -- instruments -----------------------------------------------------------

def _env(n: int, sr: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / sr
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def _lowpass(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    alpha = 1 - np.exp(-2 * np.pi * cutoff / sr)
    from scipy.signal import lfilter

    return lfilter([alpha], [1, alpha - 1], x)


def bass(midi: float, dur: float, sr: int) -> np.ndarray:
    n = int(dur * sr)
    t = np.arange(n) / sr
    f = hz(midi)
    saw = 2 * ((t * f) % 1.0) - 1
    x = 0.6 * np.sin(2 * np.pi * f * t) + 0.25 * _lowpass(saw, sr, 400)
    env = _env(n, sr, 0.005, max(dur, 0.2) * 0.9)
    env[-min(n, int(0.01 * sr)) :] *= np.linspace(1, 0, min(n, int(0.01 * sr)))
    return x * env


def pluck(midi: float, dur: float, sr: int, bright: float = 2500) -> np.ndarray:
    n = int(dur * sr)
    t = np.arange(n) / sr
    f = hz(midi)
    x = (2 * ((t * f) % 1.0) - 1) + (2 * ((t * f * 1.004) % 1.0) - 1)
    x = _lowpass(x, sr, bright) * 0.25
    env = _env(n, sr, 0.004, 0.35)
    env[-min(n, int(0.02 * sr)) :] *= np.linspace(1, 0, min(n, int(0.02 * sr)))
    return x * env


def pad(midi: float, dur: float, sr: int) -> np.ndarray:
    n = int(dur * sr)
    t = np.arange(n) / sr
    f = hz(midi)
    x = sum(np.sin(2 * np.pi * f * k * t) / k**1.5 for k in (1, 2, 3, 4))
    env = np.minimum(1, t / 0.08) * np.minimum(1, (dur - t) / 0.15).clip(0)
    return x * env * 0.12


def kick(sr: int) -> np.ndarray:
    n = int(0.3 * sr)
    t = np.arange(n) / sr
    freq = 45 + 90 * np.exp(-t * 30)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    return np.sin(phase) * np.exp(-t * 9) * 0.9


def snare(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.2 * sr)
    t = np.arange(n) / sr
    noise = _lowpass(rng.standard_normal(n), sr, 6000) - _lowpass(rng.standard_normal(n), sr, 800) * 0.3
    tone = np.sin(2 * np.pi * 190 * t)
    return (0.35 * noise * np.exp(-t * 18) + 0.3 * tone * np.exp(-t * 30))


def hat(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.06 * sr)
    t = np.arange(n) / sr
    x = rng.standard_normal(n)
    x = x - _lowpass(x, sr, 7000)
    return x * np.exp(-t * 60) * 0.15


# -- arrangement -----------------------------------------------------------

def _add(buf: np.ndarray, start: float, sig: np.ndarray, sr: int, gain: float = 1.0, pan: float = 0.0):
    i = int(start * sr)
    if i >= len(buf):
        return
    sig = sig[: len(buf) - i]
    left = gain * np.sqrt(0.5 * (1 - pan))
    right = gain * np.sqrt(0.5 * (1 + pan))
    buf[i : i + len(sig), 0] += sig * left
    buf[i : i + len(sig), 1] += sig * right


def _bar(buf, t0, chord, beat, bpb, style, sr, rng, drums=True):
    root, ivs = chord
    bass_note = 36 + root
    if bass_note < 38:
        bass_note += 12
    chord_notes = voicing(root, ivs)

    if style == "waltz":
        _add(buf, t0, bass(bass_note, beat * 0.95, sr), sr, 0.9)
        for b in (1, 2):
            for k, n in enumerate(chord_notes):
                _add(buf, t0 + b * beat, pluck(n, beat * 0.8, sr, 3000), sr, 0.55, -0.3 + 0.3 * k)
        for n in chord_notes:
            _add(buf, t0, pad(n + 12, beat * bpb, sr), sr, 0.5, 0.2)
        if drums:
            _add(buf, t0, kick(sr), sr, 0.7)
            for b in (1, 2):
                _add(buf, t0 + b * beat, hat(sr, rng), sr, 1.0, 0.3)
        return

    # 4/4 styles
    eighth = beat / 2
    if style == "minor":
        for k in range(bpb * 2):
            note = bass_note if k % 4 != 3 else bass_note + 12
            _add(buf, t0 + k * eighth, bass(note, eighth * 0.9, sr), sr, 0.8)
        for n in chord_notes:
            _add(buf, t0, pad(n, beat * bpb, sr), sr, 0.9, 0.0)
        for k in (1, 3, 4, 6):
            for i, n in enumerate(chord_notes):
                _add(buf, t0 + k * eighth, pluck(n + 12, eighth, sr, 1800), sr, 0.35, -0.4 + 0.4 * i)
        if drums:
            for b in range(bpb):
                _add(buf, t0 + b * beat, kick(sr), sr, 0.8)
                _add(buf, t0 + b * beat + eighth, hat(sr, rng), sr, 1.2, 0.3)
            for b in (1, 3):
                _add(buf, t0 + b * beat, snare(sr, rng), sr, 0.8, -0.1)
        return

    # "pop" (default)
    for k, (off, length) in enumerate(((0, 1.5), (1.5, 0.5), (2, 1.5), (3.5, 0.5))):
        note = bass_note + (7 if k == 3 else 0)
        _add(buf, t0 + off * beat, bass(note, length * beat * 0.95, sr), sr, 0.85)
    for k in range(bpb * 2):
        if k % 2 == 1 or k == 0:
            for i, n in enumerate(chord_notes):
                _add(buf, t0 + k * eighth, pluck(n, eighth * 1.2, sr), sr, 0.5, -0.4 + 0.4 * i)
    if drums:
        for b in (0, 2):
            _add(buf, t0 + b * beat, kick(sr), sr, 0.85)
        _add(buf, t0 + 2.5 * beat, kick(sr), sr, 0.5)
        for b in (1, 3):
            _add(buf, t0 + b * beat, snare(sr, rng), sr, 0.8, -0.1)
        for k in range(bpb * 2):
            _add(buf, t0 + k * eighth, hat(sr, rng), sr, 1.0 if k % 2 else 0.6, 0.3)


def render(spec: dict, passes: int, sr: int) -> np.ndarray:
    """Render `passes` passes (intro + progression each) plus a closing bar."""
    bpm = float(spec["bpm"])
    bpb = int(spec.get("beats_per_bar", 4))
    beat = 60.0 / bpm
    bar_len = beat * bpb
    intro_bars = int(spec.get("intro_bars", 1))
    chords = [parse_chord(c) for c in spec["chords"].split()]
    intro = parse_chord(spec.get("intro_chord", spec["chords"].split()[0]))
    ending = parse_chord(spec.get("end_chord", spec["chords"].split()[0]))
    style = spec.get("style", "pop")
    rng = np.random.default_rng(7)

    pass_bars = intro_bars + len(chords)
    total_bars = pass_bars * passes + 1
    buf = np.zeros((int((total_bars * bar_len + 1.0) * sr), 2))
    t = 0.0
    for p in range(passes):
        for b in range(intro_bars):
            _bar(buf, t, intro, beat, bpb, style, sr, rng, drums=(p > 0 or b == intro_bars - 1))
            t += bar_len
        for chord in chords:
            _bar(buf, t, chord, beat, bpb, style, sr, rng)
            t += bar_len
    # closing hit
    root, ivs = ending
    _add(buf, t, bass(36 + root if root >= 2 else 48 + root, bar_len, sr), sr, 0.9)
    for n in voicing(root, ivs):
        _add(buf, t, pad(n, bar_len, sr), sr, 1.2)
        _add(buf, t, pluck(n + 12, bar_len, sr), sr, 0.4)
    _add(buf, t, kick(sr), sr, 0.8)
    buf = buf[: int((t + bar_len) * sr)]
    peak = np.max(np.abs(buf)) or 1.0
    return (buf / peak * 0.6).astype(np.float32)
