# RE·DITTY 🎵

Type a message, pick a tune, and hear it **sung back**, then send the link to a friend.

RE-DITTY is an open-source take on the old "text that sings" apps. It runs entirely on CPU, and making a ditty takes about a second.

- **Voice:** each word is spoken by [Piper](https://github.com/OHF-Voice/piper1-gpl) (offline neural TTS). [WORLD](https://github.com/mmorise/World) then breaks it into pitch, timbre and breathiness. The syllables are stretched to fit the notes and forced onto the melody's pitch, with small glides and vibrato. The result has that slightly robotic, autotuned sound.
- **Fitting:** the words are split into syllables using their phonemes, and each syllable gets one note. The message repeats to fill the tune, and the tune loops if the message is long. If a word doesn't fit at the end of a line, the last syllable is held instead.
- **Tunes:** three original built-in tunes with a small synthesised backing band. You can also add your own tracks (an instrumental plus a MIDI melody).
- **Web app:** a phone-friendly page with lyrics highlighted in time with the singing, share links (`/d/<id>`) and MP3 download.

## Quick start

### Docker

```bash
docker build -t re-ditty .
docker run -p 8000:8000 -v re-ditty-data:/data re-ditty
# open http://localhost:8000
```

### Local (Python 3.10+)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m redity.download_voice          # ~60 MB Piper voice into ./voices
uvicorn redity.app:app --port 8000
```

### Command line

```bash
python -m redity.cli --list
python -m redity.cli "Happy birthday Sam, you are wonderful!" -s sunshine-postcard -o happy.mp3
```

## Your own tracks

Add a folder to `songs/custom/` with `instrumental.(wav|mp3|ogg|flac)`, `melody.mid` and a small `song.json`, then restart. `songs/custom/README.md` lists every option, and `songs/custom/example-garden-party/` is a working example.

With Docker, mount your folder in:

```bash
docker run -p 8000:8000 -v $PWD/songs/custom:/app/songs/custom -v re-ditty-data:/data re-ditty
```

Only use music you have the rights to.

## Configuration

| env var | default | |
|---|---|---|
| `REDITTY_VOICE` | `en_US-lessac-medium` | any [Piper voice](https://huggingface.co/rhasspy/piper-voices) name |
| `REDITTY_VOICES` | `./voices` | where voice models live |
| `REDITTY_DATA` | `./data` | where rendered ditties are stored |
| `REDITTY_MAX_DITTIES` | `1000` | oldest ditties are deleted beyond this |
| `REDITTY_WORKERS` | `2` | renders allowed at the same time |

## API

- `GET /api/songs`: the available tunes
- `POST /api/sing` with `{"text": "...", "song": "<id>"}`: returns `{id, audio, share, words: [{word, start, end}], ...}`
- `GET /api/ditty/<id>`, `GET /audio/<id>.mp3`, `GET /d/<id>` (share page)

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

The end-to-end test renders a real ditty and checks with WORLD that the vocals
hit the melody notes.

Layout:

```
redity/
  text.py      words → phonemes → syllables
  tts.py       Piper synthesis + WORLD analysis (cached per word)
  engine.py    fit syllables to notes, sing them, mix
  songs.py     built-in JSON tunes, custom audio+MIDI tunes
  backing.py   tiny synth for the built-in backing tracks
  app.py       FastAPI app;  static/ is the front end
  cli.py       command line
songs/builtin  tune definitions (melody, chords, style)
songs/custom   bring-your-own tracks
```

### Built-in tune format

```json
{
  "title": "Sunshine Postcard",
  "bpm": 112, "beats_per_bar": 4, "intro_bars": 1, "style": "pop",
  "chords": "C G Am F C G Am G", "end_chord": "C",
  "melody": "E4:0.5 G4:0.5 G4:0.5 A4:0.5 G4:1 E4:1 ... | C4:0.5 ..."
}
```

`melody` is a list of `note:beats` (`R` is a rest, `|` starts a new line). `chords` has one chord per bar. `style` is `pop`, `minor` or `waltz`.

## License

GPL-3.0-or-later, because the project builds on Piper (`piper-tts`), which is GPL-3.0.
The default voice (`en_US-lessac-medium`) has its own license; see its model card.
