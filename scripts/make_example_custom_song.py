"""Build songs/custom/example-garden-party: an original instrumental + MIDI melody.

This is the same shape a bring-your-own track takes, so it doubles as a template
and as a test fixture for the custom-song loader.

    python scripts/make_example_custom_song.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import mido
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from redity import backing  # noqa: E402
from redity.songs import SR, note_name_to_midi  # noqa: E402

BPM = 92
SPEC = {
    "bpm": BPM,
    "beats_per_bar": 4,
    "intro_bars": 1,
    "style": "pop",
    "chords": "G Em C D G Em C D",
    "end_chord": "G",
}
# (pitch, beats); None = rest. Starts after the one-bar intro.
MELODY = [
    ("B4", .5), ("B4", .5), ("D5", .5), ("B4", .5), ("A4", 1), ("G4", 1),
    ("E4", .5), ("G4", .5), ("B4", 1), ("A4", 1), (None, 1),
    ("C5", .5), ("B4", .5), ("A4", .5), ("G4", .5), ("E4", 1), ("G4", 1),
    ("F#4", .5), ("G4", .5), ("A4", 1.5), (None, 1),
    ("B4", .5), ("D5", .5), ("D5", .5), ("B4", .5), ("A4", 1), ("G4", 1),
    ("E4", .5), ("G4", .5), ("B4", 1), ("D5", 1), (None, 1),
    ("C5", .5), ("B4", .5), ("A4", .5), ("B4", .5), ("A4", 1), ("F#4", 1),
    ("A4", .5), ("F#4", .5), ("G4", 2), (None, 1),
]


def main() -> None:
    out = ROOT / "songs" / "custom" / "example-garden-party"
    out.mkdir(parents=True, exist_ok=True)

    audio = backing.render(SPEC, passes=1, sr=SR)
    sf.write(out / "instrumental.ogg", audio, SR, format="OGG", subtype="VORBIS")

    tpb = 480
    mid = mido.MidiFile(ticks_per_beat=tpb)
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(BPM)))
    mid.tracks.append(meta)
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name="Melody"))
    mid.tracks.append(track)
    wait = 4 * tpb  # one-bar intro
    for pitch, beats in MELODY:
        ticks = int(beats * tpb)
        if pitch is None:
            wait += ticks
            continue
        n = note_name_to_midi(pitch)
        track.append(mido.Message("note_on", note=n, velocity=90, time=wait))
        track.append(mido.Message("note_off", note=n, velocity=0, time=ticks))
        wait = 0
    mid.save(out / "melody.mid")

    bars = 1 + len(SPEC["chords"].split())
    (out / "song.json").write_text(
        json.dumps(
            {
                "title": "Garden Party",
                "description": "Example bring-your-own track: a laid-back strum in G.",
                "instrumental": "instrumental.ogg",
                "melody": "melody.mid",
                "start": 0.0,
                "end": round(bars * 4 * 60 / BPM, 4),
                "max_passes": 3,
            },
            indent=2,
        )
        + "\n"
    )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
