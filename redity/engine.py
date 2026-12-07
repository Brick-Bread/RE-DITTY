"""The singing engine: fit words to a melody, sing each syllable, mix with the backing."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pyworld as pw
from scipy.signal import resample_poly

from .songs import SR, Note, Song
from .text import Word, tokenize
from .tts import FP, FRAME_PERIOD_MS, Speaker, WordAnalysis

MELISMA_MAX = 3  # finish a phrase by holding the last syllable over at most this many notes
VOICE_CENTER = 60.0  # melody gets shifted by octaves so its median sits near this MIDI note
GLIDE_S = 0.045
VIBRATO_HZ = 5.5
VIBRATO_SEMITONES = 0.22


@dataclass
class SungSyllable:
    word_index: int
    syllable_index: int
    notes: list[Note]
    occurrence: int
    word_start: bool


@dataclass
class Plan:
    syllables: list[SungSyllable]
    passes: int
    complete_repeats: int
    truncated: bool


@dataclass
class SingResult:
    audio: np.ndarray  # stereo float32 at SR
    sample_rate: int
    words: list[dict] = field(default_factory=list)
    passes: int = 1
    truncated: bool = False

    @property
    def duration(self) -> float:
        return len(self.audio) / self.sample_rate


# ---------------------------------------------------------------------------
# Fitting words to notes
# ---------------------------------------------------------------------------

def song_notes(song: Song, passes: int) -> list[Note]:
    out = []
    phrases = max((n.phrase for n in song.notes), default=0) + 1
    for p in range(passes):
        off = p * song.pass_length
        out += [Note(n.start + off, n.dur, n.pitch, n.phrase + p * phrases) for n in song.notes]
    return out


def assign(words: list[Word], notes: list[Note]) -> tuple[list[SungSyllable], int]:
    """Assign syllables to notes, repeating the message to fill the tune.

    Returns the syllables and the number of complete times the message was sung.
    """
    if not words or not notes:
        return [], 0
    phrases: list[list[Note]] = []
    for n in notes:
        if phrases and phrases[-1][0].phrase == n.phrase:
            phrases[-1].append(n)
        else:
            phrases.append([n])

    out: list[SungSyllable] = []
    wi = 0  # absolute word counter (wraps around the message)
    si = 0  # syllable within the current word
    W = len(words)
    for ph in phrases:
        pos = 0
        while pos < len(ph):
            word = words[wi % W]
            k = word.n_syllables
            left_in_word = k - si
            remaining = len(ph) - pos
            # If a fresh word doesn't fit at the end of a phrase, hold the previous
            # syllable instead (when that only means a few notes).
            if si == 0 and pos > 0 and left_in_word > remaining and remaining <= MELISMA_MAX:
                out[-1].notes.extend(ph[pos:])
                break
            # If the message just finished and only a few notes are left in the
            # phrase, hold the last syllable so the repeat starts on a new phrase.
            if si == 0 and wi % W == 0 and wi > 0 and pos > 0 and remaining <= MELISMA_MAX:
                out[-1].notes.extend(ph[pos:])
                break
            out.append(SungSyllable(wi % W, si, [ph[pos]], wi // W, si == 0))
            pos += 1
            si += 1
            if si >= k:
                si = 0
                wi += 1
    complete = wi // W
    # Drop a dangling half-sung word at the very end.
    if si > 0:
        while out and out[-1].occurrence == wi // W and out[-1].word_index == wi % W:
            dropped = out.pop()
            if out:
                out[-1].notes.extend(dropped.notes)
    return out, complete


def plan(words: list[Word], song: Song) -> Plan:
    for passes in range(1, song.max_passes + 1):
        syl, complete = assign(words, song_notes(song, passes))
        if complete >= 1:
            return Plan(syl, passes, complete, truncated=False)
    return Plan(syl, song.max_passes, complete, truncated=True)


def octave_shift(song: Song, center: float = VOICE_CENTER) -> int:
    med = float(np.median([n.pitch for n in song.notes]))
    return min((12 * k for k in range(-3, 4)), key=lambda s: abs(med + s - center))


# ---------------------------------------------------------------------------
# Singing one syllable
# ---------------------------------------------------------------------------

def _interp_frames(arr: np.ndarray, idx: np.ndarray, log: bool = False) -> np.ndarray:
    idx = np.clip(idx, 0, len(arr) - 1)
    lo = np.floor(idx).astype(int)
    hi = np.minimum(lo + 1, len(arr) - 1)
    w = (idx - lo)[:, None]
    if log:
        a = np.log(np.maximum(arr, 1e-16))
        return np.exp(a[lo] * (1 - w) + a[hi] * w)
    return arr[lo] * (1 - w) + arr[hi] * w


def _segment_map(start: float, length: int, out_len: int) -> np.ndarray:
    if out_len <= 0:
        return np.zeros(0)
    if length <= 0:
        return np.full(out_len, start)
    return start + np.arange(out_len) * (length / out_len)


def _body_map(v0: int, B: int, B_out: int) -> np.ndarray:
    """Stretch the voiced part, but keep its start and end close to natural speed."""
    if B_out <= B:
        return _segment_map(v0, B, B_out)
    head = int(B * 0.25)
    tail = int(B * 0.2)
    mid = B - head - tail
    mid_out = B_out - head - tail
    return np.concatenate(
        [
            _segment_map(v0, head, head),
            _segment_map(v0 + head, mid, mid_out),
            _segment_map(v0 + head + mid, tail, tail),
        ]
    )


def _pitch_curve(times: np.ndarray, notes: list[Note], prev_pitch: float | None, shift: float) -> np.ndarray:
    starts = np.array([n.start for n in notes])
    pitches = np.array([n.pitch + shift for n in notes])
    idx = np.clip(np.searchsorted(starts, times, side="right") - 1, 0, len(notes) - 1)
    curve = pitches[idx].astype(float)
    # glide into each note from the one before
    for i, n in enumerate(notes):
        frm = pitches[i - 1] if i > 0 else prev_pitch
        if frm is None:
            continue
        m = (times >= n.start) & (times < n.start + GLIDE_S) & (idx == i)
        if m.any():
            x = (times[m] - n.start) / GLIDE_S
            curve[m] = frm + (pitches[i] - frm) * (0.5 - 0.5 * np.cos(np.pi * x))
    # pre-note frames (the onset) sit on the first note, or the previous pitch
    pre = times < notes[0].start
    if prev_pitch is not None and pre.any():
        curve[pre] = prev_pitch
    # vibrato that fades in on long notes
    since = times - starts[idx]
    depth = np.clip((since - 0.25) / 0.3, 0, 1) * VIBRATO_SEMITONES
    curve += depth * np.sin(2 * np.pi * VIBRATO_HZ * since)
    return 440.0 * 2 ** ((curve - 69) / 12)


def sing_syllable(
    an: WordAnalysis, syl_index: int, notes: list[Note], prev_pitch: float | None, shift: float
) -> tuple[np.ndarray, float]:
    """Return (audio at the speaker's sample rate, start time in seconds)."""
    a, b = an.syllables[min(syl_index, len(an.syllables) - 1)]
    f0 = an.f0[a:b]
    n = len(f0)
    voiced = np.where(f0 > 0)[0]
    if voiced.size:
        v0, v1 = int(voiced[0]), int(voiced[-1]) + 1
    else:
        v0, v1 = 0, n
    O, B, C = v0, v1 - v0, n - v1

    span = notes[-1].start + notes[-1].dur - notes[0].start
    T = max(4, int(round(span / FP)))
    O_out = min(O, int(0.12 / FP))
    if B + C <= T:
        B_out, C_out = T - C, C
    else:
        s = T / (B + C)
        B_out, C_out = max(4, int(round(B * s))), int(round(C * s))

    idx = np.concatenate(
        [
            _segment_map(0, O, O_out),
            _body_map(v0, B, B_out),
            _segment_map(v1, C, C_out),
        ]
    ) + a
    if idx.size < 4:
        return np.zeros(0), notes[0].start

    sp = np.ascontiguousarray(_interp_frames(an.sp, idx, log=True))
    ap = np.ascontiguousarray(np.clip(_interp_frames(an.ap, idx), 0, 1))
    voiced_out = an.f0[np.clip(np.round(idx).astype(int), 0, len(an.f0) - 1)] > 0
    start_time = notes[0].start - O_out * FP
    times = start_time + np.arange(len(idx)) * FP
    f0_out = np.where(voiced_out, _pitch_curve(times, notes, prev_pitch, shift), 0.0)
    y = pw.synthesize(np.ascontiguousarray(f0_out), sp, ap, an.fs, FRAME_PERIOD_MS)

    fade_in = min(len(y), int(0.005 * an.fs))
    fade_out = min(len(y), int(0.02 * an.fs))
    y[:fade_in] *= np.linspace(0, 1, fade_in)
    y[len(y) - fade_out :] *= np.linspace(1, 0, fade_out)
    return y, start_time


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class Engine:
    def __init__(self, songs: dict[str, Song], speaker: Speaker | None = None):
        self.songs = songs
        self.speaker = speaker or Speaker()

    def sing(self, text: str, song_id: str) -> SingResult:
        if song_id not in self.songs:
            raise KeyError(f"Unknown song {song_id!r}")
        song = self.songs[song_id]
        tokens = tokenize(text)
        if not tokens:
            raise ValueError("Type at least one word.")
        words = [self.speaker.word(t) for t in tokens]
        p = plan(words, song)
        shift = octave_shift(song)

        fs = self.speaker.fs
        length = p.passes * song.pass_length + song.tail + 1.0
        vox = np.zeros(int(length * fs))
        timeline: list[dict] = []
        prev_pitch = None
        prev_end = -1.0
        for s in p.syllables:
            word = words[s.word_index]
            an = self.speaker.analyse(word.text)
            y, t0 = sing_syllable(an, s.syllable_index, s.notes, prev_pitch, shift)
            # legato only if this syllable starts right after the previous one
            if y.size:
                rms = np.sqrt(np.mean(y**2)) or 1.0
                y *= 0.12 / rms
                i0 = int(round(t0 * fs))
                if i0 < 0:
                    y, i0 = y[-i0:], 0
                end = min(len(vox), i0 + len(y))
                vox[i0:end] += y[: end - i0]
            end_t = s.notes[-1].start + s.notes[-1].dur
            last = s.notes[-1].pitch + shift
            gap = s.notes[0].start - prev_end
            prev_pitch = last if gap < 0.15 else None
            prev_end = end_t
            if s.word_start:
                timeline.append({"word": word.text, "start": round(s.notes[0].start, 3), "end": round(end_t, 3)})
            elif timeline:
                timeline[-1]["end"] = round(end_t, 3)

        # vocals: 22.05k -> 44.1k, then mix
        g = math.gcd(fs, SR)
        vox = resample_poly(vox, SR // g, fs // g)
        peak = np.max(np.abs(vox)) or 1.0
        vox = vox / peak * 0.8

        band = song.backing_track(p.passes).astype(np.float64)
        band *= 0.8 / (np.max(np.abs(band)) or 1.0)
        n = max(len(band), len(vox))
        # duck the backing while the voice is singing so the words stay clear
        env = np.zeros(n)
        env[: len(vox)] = np.abs(vox)
        win = int(0.08 * SR)
        env = np.convolve(env, np.ones(win) / win, mode="same")
        env = np.clip(env / (np.max(env) or 1.0) * 2.0, 0, 1)
        duck = 1.0 - 0.45 * env
        mix = np.zeros((n, 2))
        mix[: len(band)] += band * 0.55 * duck[: len(band), None]
        mix[: len(vox), 0] += vox
        mix[: len(vox), 1] += vox
        last_sound = np.where(np.max(np.abs(mix), axis=1) > 1e-3)[0]
        if last_sound.size:
            mix = mix[: last_sound[-1] + int(0.05 * SR)]
        mix = np.tanh(mix * 1.1) / np.tanh(1.1)  # gentle limiter
        peak = np.max(np.abs(mix)) or 1.0
        mix = (mix / peak * 0.95).astype(np.float32)
        return SingResult(mix, SR, timeline, p.passes, p.truncated)
