"""Song definitions: built-in tunes (JSON) and bring-your-own tracks (audio + MIDI)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import mido
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from . import backing

SR = 44100
SONGS_DIR = Path(__file__).resolve().parent.parent / "songs"

NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d)$")
NOTE_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


@dataclass
class Note:
    start: float  # seconds, relative to the start of the melody pass
    dur: float
    pitch: float  # MIDI note number
    phrase: int = 0


@dataclass
class Song:
    id: str
    title: str
    description: str
    notes: list[Note]
    pass_length: float  # seconds of one pass of the tune (incl. intro)
    kind: str  # "builtin" or "custom"
    max_passes: int = 3
    tail: float = 1.5
    spec: dict = field(default_factory=dict)
    instrumental_path: Path | None = None
    excerpt: tuple[float, float | None] = (0.0, None)

    def public(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "kind": self.kind,
            "notes_per_pass": len(self.notes),
            "seconds_per_pass": round(self.pass_length, 1),
        }

    def backing_track(self, passes: int) -> np.ndarray:
        """Stereo float32 array at SR covering `passes` passes plus a tail."""
        if self.kind == "builtin":
            return backing.render(self.spec, passes, SR)
        return _loop_instrumental(self.instrumental_path, self.excerpt, passes, self.pass_length, self.tail)


# ---------------------------------------------------------------------------
# Built-in songs
# ---------------------------------------------------------------------------

def note_name_to_midi(name: str) -> int:
    m = NOTE_RE.match(name.strip())
    if not m:
        raise ValueError(f"Bad note name: {name!r}")
    letter, acc, octave = m.groups()
    n = NOTE_BASE[letter.upper()] + (1 if acc == "#" else -1 if acc == "b" else 0)
    return n + (int(octave) + 1) * 12


def parse_melody(melody: str, bpm: float, offset_beats: float = 0.0) -> list[Note]:
    """Parse "E4:0.5 G4:1 R:1 | C5:2" (pitch:beats, R = rest, | = phrase break)."""
    beat = 60.0 / bpm
    t = offset_beats
    phrase = 0
    notes: list[Note] = []
    for tok in melody.split():
        if tok == "|":
            phrase += 1
            continue
        name, _, beats = tok.partition(":")
        length = float(beats or 1)
        if name.upper() != "R":
            notes.append(Note(t * beat, length * beat * 0.97, note_name_to_midi(name), phrase))
        t += length
    return notes


def load_builtin(path: Path) -> Song:
    spec = json.loads(path.read_text())
    bpm = float(spec["bpm"])
    beats_per_bar = int(spec.get("beats_per_bar", 4))
    intro_beats = int(spec.get("intro_bars", 1)) * beats_per_bar
    notes = parse_melody(spec["melody"], bpm, intro_beats)
    bars = len(spec["chords"].split())
    pass_length = (intro_beats + bars * beats_per_bar) * 60.0 / bpm
    return Song(
        id=path.stem,
        title=spec["title"],
        description=spec.get("description", ""),
        notes=notes,
        pass_length=pass_length,
        kind="builtin",
        max_passes=int(spec.get("max_passes", 3)),
        tail=beats_per_bar * 60.0 / bpm,
        spec=spec,
    )


# ---------------------------------------------------------------------------
# Bring-your-own songs
# ---------------------------------------------------------------------------

def _tempo_map(mid: mido.MidiFile) -> list[tuple[int, int]]:
    """List of (tick, microseconds per beat), sorted by tick."""
    changes = [(0, 500000)]
    for track in mid.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "set_tempo":
                changes.append((tick, msg.tempo))
    changes.sort()
    return changes


def _ticks_to_seconds(tick: int, tempo_map: list[tuple[int, int]], tpb: int) -> float:
    seconds = 0.0
    prev_tick, prev_tempo = 0, tempo_map[0][1]
    for t, tempo in tempo_map[1:]:
        if t >= tick:
            break
        seconds += (t - prev_tick) * prev_tempo / 1e6 / tpb
        prev_tick, prev_tempo = t, tempo
    return seconds + (tick - prev_tick) * prev_tempo / 1e6 / tpb


def _track_notes(track: mido.MidiTrack) -> list[tuple[int, int, int]]:
    """(start_tick, end_tick, pitch) for each note in a track."""
    tick = 0
    active: dict[tuple[int, int], int] = {}
    out: list[tuple[int, int, int]] = []
    for msg in track:
        tick += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            active[(msg.channel, msg.note)] = tick
        elif msg.type in ("note_off", "note_on"):
            start = active.pop((msg.channel, msg.note), None)
            if start is not None and tick > start:
                out.append((start, tick, msg.note))
    return out


def load_midi_melody(path: Path, track: str | int | None = None, gap: float = 0.3) -> list[Note]:
    """Read the vocal melody from a MIDI file.

    `track` may be a track index or (part of) a track name. By default the track
    named like "melody"/"vocal"/"lead" is used, else the track with the most notes.
    Overlapping notes are reduced to the highest one. A silence of at least `gap`
    seconds starts a new phrase.
    """
    mid = mido.MidiFile(str(path))
    tracks = list(mid.tracks)
    chosen = None
    if isinstance(track, int):
        chosen = tracks[track]
    elif isinstance(track, str):
        chosen = next((t for t in tracks if track.lower() in (t.name or "").lower()), None)
    if chosen is None:
        chosen = next(
            (t for t in tracks if any(k in (t.name or "").lower() for k in ("melody", "vocal", "voice", "lead"))),
            None,
        )
    if chosen is None:
        chosen = max(tracks, key=lambda t: len(_track_notes(t)))
    raw = sorted(_track_notes(chosen), key=lambda n: (n[0], -n[2]))
    if not raw:
        raise ValueError(f"No notes found in {path}")

    tmap = _tempo_map(mid)
    tpb = mid.ticks_per_beat
    notes: list[Note] = []
    for s, e, p in raw:
        start = _ticks_to_seconds(s, tmap, tpb)
        end = _ticks_to_seconds(e, tmap, tpb)
        if notes and start < notes[-1].start + notes[-1].dur - 1e-4:
            if abs(start - notes[-1].start) < 1e-4:
                continue  # chord: keep the highest note (sorted first)
            notes[-1].dur = max(0.02, start - notes[-1].start)  # monophonic: cut previous
        notes.append(Note(start, end - start, float(p)))
    phrase = 0
    for i, n in enumerate(notes):
        if i and n.start - (notes[i - 1].start + notes[i - 1].dur) >= gap:
            phrase += 1
        n.phrase = phrase
    return notes


def _read_audio(path: Path) -> np.ndarray:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    data = data[:, :2]
    if sr != SR:
        g = np.gcd(sr, SR)
        data = resample_poly(data, SR // g, sr // g, axis=0).astype(np.float32)
    return data


def _loop_instrumental(path, excerpt, passes, pass_length, tail) -> np.ndarray:
    audio = _read_audio(path)
    start = int(excerpt[0] * SR)
    seg = audio[start : start + int(pass_length * SR)]
    xfade = int(0.02 * SR)
    total = int((pass_length * passes + tail) * SR)
    out = np.zeros((total, 2), dtype=np.float32)
    for p in range(passes):
        pos = int(p * pass_length * SR)
        chunk = seg.copy()
        if p:
            chunk[:xfade] *= np.linspace(0, 1, xfade)[:, None]
        end = min(total, pos + len(chunk))
        out[pos:end] += chunk[: end - pos]
    # Let the excerpt ring on into the tail if the source has more audio.
    after = audio[start + len(seg) : start + len(seg) + int(tail * SR)]
    pos = int(passes * pass_length * SR)
    n = min(len(after), total - pos)
    if n > 0:
        out[pos : pos + n] += after[:n] * np.linspace(1, 0, n)[:, None]
    return out


def load_custom(folder: Path) -> Song:
    spec = json.loads((folder / "song.json").read_text())
    audio_path = folder / spec.get("instrumental", "instrumental.wav")
    midi_path = folder / spec.get("melody", "melody.mid")
    notes = load_midi_melody(midi_path, spec.get("track"), float(spec.get("phrase_gap", 0.3)))
    info = sf.info(str(audio_path))
    start = float(spec.get("start", 0.0))
    end = spec.get("end")
    end = float(end) if end is not None else info.duration
    transpose = float(spec.get("transpose", 0))
    notes = [
        Note(n.start - start, min(n.dur, end - n.start), n.pitch + transpose, n.phrase)
        for n in notes
        if start <= n.start < end
    ]
    if not notes:
        raise ValueError(f"No melody notes between {start}s and {end}s in {midi_path}")
    return Song(
        id=folder.name,
        title=spec.get("title", folder.name),
        description=spec.get("description", "Custom track"),
        notes=notes,
        pass_length=end - start,
        kind="custom",
        max_passes=int(spec.get("max_passes", 2)),
        tail=float(spec.get("tail", 1.5)),
        spec=spec,
        instrumental_path=audio_path,
        excerpt=(start, end),
    )


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def load_all(songs_dir: Path = SONGS_DIR) -> dict[str, Song]:
    songs: dict[str, Song] = {}
    builtin = [load_builtin(p) for p in (songs_dir / "builtin").glob("*.json")]
    for song in sorted(builtin, key=lambda s: (s.spec.get("order", 99), s.id)):
        songs[song.id] = song
    custom = songs_dir / "custom"
    if custom.exists():
        for folder in sorted(p for p in custom.iterdir() if (p / "song.json").exists()):
            try:
                songs[folder.name] = load_custom(folder)
            except Exception as exc:  # a broken custom song shouldn't take the app down
                print(f"[re-ditty] skipping custom song {folder.name}: {exc}")
    return songs
