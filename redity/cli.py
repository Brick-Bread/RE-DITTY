"""Command line: python -m redity.cli "Happy birthday!" --song sunshine-postcard -o out.mp3"""

from __future__ import annotations

import argparse
import json
import warnings

import soundfile as sf


def main() -> None:
    warnings.filterwarnings("ignore")
    from .engine import Engine
    from .songs import load_all

    songs = load_all()
    ap = argparse.ArgumentParser(description="Sing a message to a tune.")
    ap.add_argument("text", nargs="?", help="the message to sing")
    ap.add_argument("--song", "-s", default=next(iter(songs), None), help="tune id (see --list)")
    ap.add_argument("--out", "-o", default="ditty.wav", help="output file (.wav, .mp3, .ogg, .flac)")
    ap.add_argument("--list", action="store_true", help="list available tunes")
    ap.add_argument("--words", action="store_true", help="print word timings as JSON")
    args = ap.parse_args()

    if args.list or not args.text:
        for s in songs.values():
            print(f"{s.id:24} {s.kind:8} {s.title} ({len(s.notes)} notes, {s.pass_length:.1f}s)")
        if not args.text:
            return
    result = Engine(songs).sing(args.text, args.song)
    sf.write(args.out, result.audio, result.sample_rate)
    print(f"wrote {args.out} ({result.duration:.1f}s, {result.passes} pass(es))")
    if result.truncated:
        print("note: the message was too long for this tune and got cut off")
    if args.words:
        print(json.dumps(result.words, indent=2))


if __name__ == "__main__":
    main()
