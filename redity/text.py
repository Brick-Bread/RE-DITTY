"""Text handling: split a message into words and count syllables from phonemes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# IPA symbols that espeak-ng (used by Piper) emits as vowel nuclei.
IPA_VOWELS = set("aeiouyæɐɑɒɔəɘɚɛɜɝɞɤɨɪʉʊʌʏøœɶ")
# Modifiers that may appear inside a vowel cluster without breaking it.
IPA_VOWEL_MODIFIERS = set("ːˑ̃")
# Stress / boundary marks that carry no duration.
IPA_SILENT = set("ˈˌ'-_ ")

WORD_RE = re.compile(r"[\w'’]+", re.UNICODE)

MAX_CHARS = 140


@dataclass
class Word:
    text: str
    phonemes: list[str] = field(default_factory=list)
    # For each syllable: (start, end) index into the duration-bearing phoneme list.
    syllable_spans: list[tuple[int, int]] = field(default_factory=list)

    @property
    def n_syllables(self) -> int:
        return max(1, len(self.syllable_spans))


def tokenize(text: str) -> list[str]:
    text = text.strip()[:MAX_CHARS]
    return [w.replace("’", "'") for w in WORD_RE.findall(text)]


def timed_phonemes(phonemes: list[str]) -> list[str]:
    """Drop stress marks and spaces; keep phonemes that take time."""
    return [p for p in phonemes if p not in IPA_SILENT]


def syllable_spans(phonemes: list[str]) -> list[tuple[int, int]]:
    """Split a phoneme list into syllables.

    Each vowel cluster is one syllable nucleus. Consonants between two nuclei are
    split using onset maximisation: the last consonant goes to the next syllable,
    the rest stay as the coda of the previous one.
    """
    ph = timed_phonemes(phonemes)
    if not ph:
        return []
    nuclei: list[tuple[int, int]] = []
    i = 0
    while i < len(ph):
        if ph[i] in IPA_VOWELS:
            j = i + 1
            while j < len(ph) and (ph[j] in IPA_VOWELS or ph[j] in IPA_VOWEL_MODIFIERS):
                j += 1
            nuclei.append((i, j))
            i = j
        else:
            i += 1
    if not nuclei:
        return [(0, len(ph))]
    spans: list[tuple[int, int]] = []
    start = 0
    for k, (ns, ne) in enumerate(nuclei):
        if k + 1 < len(nuclei):
            next_ns = nuclei[k + 1][0]
            cluster = next_ns - ne
            boundary = ne + max(0, cluster - 1)
        else:
            boundary = len(ph)
        spans.append((start, boundary))
        start = boundary
    return spans
