"""Download the Piper voice model into ./voices (or $REDITTY_VOICES)."""

from __future__ import annotations

import os
import subprocess
import sys

from .tts import DEFAULT_VOICE, voices_dir


def main() -> None:
    voice = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("REDITTY_VOICE", DEFAULT_VOICE)
    target = voices_dir()
    target.mkdir(parents=True, exist_ok=True)
    if (target / f"{voice}.onnx").exists():
        print(f"{voice} already present in {target}")
        return
    subprocess.check_call(
        [sys.executable, "-m", "piper.download_voices", "--download-dir", str(target), voice]
    )


if __name__ == "__main__":
    main()
