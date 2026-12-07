"""Speech side: synthesise words with Piper and analyse them with WORLD."""

from __future__ import annotations

import os
import threading
import warnings
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyworld as pw

from .text import Word, syllable_spans, timed_phonemes

FRAME_PERIOD_MS = 5.0
FP = FRAME_PERIOD_MS / 1000.0

DEFAULT_VOICE = "en_US-lessac-medium"


def voices_dir() -> Path:
    return Path(os.environ.get("REDITTY_VOICES", Path(__file__).resolve().parent.parent / "voices"))


@dataclass
class WordAnalysis:
    word: Word
    f0: np.ndarray  # (frames,)
    sp: np.ndarray  # (frames, bins)
    ap: np.ndarray  # (frames, bins)
    # Frame boundaries of each syllable: list of (start_frame, end_frame).
    syllables: list[tuple[int, int]]
    fs: int


class Speaker:
    """Wraps a Piper voice and caches WORLD analyses of words."""

    def __init__(self, voice: str | None = None, cache_size: int = 2000):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from piper_tts import PiperVoice

        voice = voice or os.environ.get("REDITTY_VOICE", DEFAULT_VOICE)
        model = voices_dir() / f"{voice}.onnx"
        if not model.exists():
            raise FileNotFoundError(
                f"Piper voice not found at {model}. Run: python -m redity.download_voice"
            )
        self.voice = PiperVoice.load(str(model))
        self.fs = int(self.voice.config.sample_rate)
        self._cache: OrderedDict[str, WordAnalysis] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()

    # -- public -----------------------------------------------------------
    def word(self, text: str) -> Word:
        phonemes = [p for sent in self.voice.phonemize(text) for p in sent]
        return Word(text=text, phonemes=phonemes, syllable_spans=syllable_spans(phonemes))

    def analyse(self, text: str) -> WordAnalysis:
        key = text.lower()
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        result = self._analyse(text)
        with self._lock:
            self._cache[key] = result
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return result

    # -- internals --------------------------------------------------------
    def _speak(self, text: str) -> np.ndarray:
        chunks = list(self.voice.synthesize(text))
        audio = np.concatenate([c.audio_float_array for c in chunks]) if chunks else np.zeros(1)
        return trim_silence(audio.astype(np.float64), self.fs)

    def _analyse(self, text: str) -> WordAnalysis:
        word = self.word(text)
        x = self._speak(text)
        fs = self.fs
        f0, t = pw.dio(x, fs, frame_period=FRAME_PERIOD_MS, f0_floor=70, f0_ceil=600)
        f0 = pw.stonemask(x, f0, t, fs)
        sp = pw.cheaptrick(x, f0, t, fs)
        ap = pw.d4c(x, f0, t, fs)
        frames = len(f0)
        syl = syllable_frames(word, x, fs, frames)
        return WordAnalysis(word=word, f0=f0, sp=sp, ap=ap, syllables=syl, fs=fs)


def trim_silence(x: np.ndarray, fs: int, thresh_db: float = -38.0, pad_s: float = 0.015) -> np.ndarray:
    if x.size == 0:
        return x
    peak = np.max(np.abs(x)) or 1.0
    win = max(1, int(fs * 0.005))
    env = np.sqrt(np.convolve(x**2, np.ones(win) / win, mode="same"))
    above = np.where(env > peak * 10 ** (thresh_db / 20))[0]
    if above.size == 0:
        return x
    pad = int(pad_s * fs)
    return x[max(0, above[0] - pad) : min(len(x), above[-1] + pad)]


def frame_energy(x: np.ndarray, fs: int, frames: int) -> np.ndarray:
    hop = int(fs * FP)
    e = np.zeros(frames)
    for i in range(frames):
        seg = x[i * hop : i * hop + 2 * hop]
        e[i] = np.sqrt(np.mean(seg**2)) if seg.size else 0.0
    return e


def syllable_frames(word: Word, x: np.ndarray, fs: int, frames: int) -> list[tuple[int, int]]:
    """Estimate where each syllable sits in the audio.

    Phonemes are assumed to be roughly equal in length to get a first guess,
    then each boundary is moved to the quietest frame nearby.
    """
    spans = word.syllable_spans or [(0, 1)]
    n_ph = max(1, len(timed_phonemes(word.phonemes)))
    if len(spans) == 1:
        return [(0, frames)]
    energy = frame_energy(x, fs, frames)
    window = max(2, int(0.04 / FP))
    bounds = [0]
    for s, _e in spans[1:]:
        guess = int(round(s / n_ph * frames))
        lo = max(bounds[-1] + 2, guess - window)
        hi = min(frames - 2, guess + window)
        if hi <= lo:
            b = min(max(guess, bounds[-1] + 1), frames - 1)
        else:
            b = lo + int(np.argmin(energy[lo:hi]))
        bounds.append(b)
    bounds.append(frames)
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
