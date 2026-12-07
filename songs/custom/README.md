# Bring your own tracks

Each folder in here is one tune. RE-DITTY picks it up when it starts.

```
songs/custom/my-tune/
├── song.json           # settings (only "title" is really needed)
├── instrumental.mp3    # the backing track: wav, mp3, ogg or flac
└── melody.mid          # the vocal melody, lined up with the instrumental
```

## melody.mid

- Put the tune the voice should sing in a MIDI file, lined up with the instrumental. Time 0 in the MIDI is time 0 in the audio, and the file's tempo map is respected.
- One syllable goes on each note, so write plenty of short notes. Eighth notes work well.
- Leave a gap of at least 0.3 seconds between lines (`phrase_gap`). When a message repeats, the repeat starts on a new line.
- The voice uses the track named "Melody", "Vocal", "Voice" or "Lead". If there isn't one, it uses the track with the most notes. You can also choose it with `track`.
- Where notes overlap, the highest note is sung.
- Any octave works. The singer moves the melody up or down by whole octaves to suit the voice.

## song.json

| key | default | meaning |
|---|---|---|
| `title` | folder name | shown in the tune picker |
| `description` | "Custom track" | short line under the title |
| `instrumental` | `instrumental.wav` | audio file name |
| `melody` | `melody.mid` | MIDI file name |
| `track` | auto | MIDI track index or (part of) its name |
| `start` / `end` | whole file | the section to use, in seconds; it's looped if the message is long |
| `max_passes` | 2 | how many times the section may loop |
| `tail` | 1.5 | seconds of audio after `end` to let ring out |
| `transpose` | 0 | semitones added to the melody (rarely needed) |
| `phrase_gap` | 0.3 | silence in seconds that starts a new line |

`example-garden-party/` is a working example, made by
`scripts/make_example_custom_song.py`.

Only use audio you have the rights to. Commercial songs are copyrighted, and that
includes karaoke or instrumental versions.
