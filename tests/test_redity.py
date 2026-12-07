from pathlib import Path

import numpy as np
import pytest

from redity.engine import assign, plan
from redity.songs import SONGS_DIR, Note, load_all, load_builtin, load_custom, note_name_to_midi, parse_melody
from redity.text import Word, syllable_spans, tokenize
from redity.tts import voices_dir

HAS_VOICE = any(voices_dir().glob("*.onnx"))


def W(text, n):
    w = Word(text)
    w.syllable_spans = [(i, i + 1) for i in range(n)]
    return w


def test_tokenize():
    assert tokenize("Happy b-day, Sam! It's 2day") == ["Happy", "b", "day", "Sam", "It's", "2day"]
    assert len("".join(tokenize("x" * 500))) == 140


def test_syllables_from_phonemes():
    # w ˈʌ n d ɚ f ə l  -> won / der / ful
    spans = syllable_spans(list("wˈʌndɚfəl"))
    assert len(spans) == 3
    # diphthong counts once: b ˈɜː θ d eɪ -> birth / day
    assert len(syllable_spans(["b", "ˈ", "ɜ", "ː", "θ", "d", "e", "ɪ"])) == 2
    assert syllable_spans(["h", "m"]) == [(0, 2)]


def test_note_names():
    assert note_name_to_midi("C4") == 60
    assert note_name_to_midi("A4") == 69
    assert note_name_to_midi("Bb3") == 58
    assert note_name_to_midi("F#5") == 78


def test_parse_melody_phrases_and_rests():
    notes = parse_melody("C4:1 R:1 D4:0.5 | E4:2", bpm=60)
    assert [n.pitch for n in notes] == [60, 62, 64]
    assert [n.phrase for n in notes] == [0, 0, 1]
    assert notes[1].start == pytest.approx(2.0)


def test_assign_repeats_message_and_keeps_order():
    notes = [Note(i * 0.5, 0.4, 60, i // 8) for i in range(16)]
    syl, complete = assign([W("hi", 1), W("there", 1)], notes)
    assert complete >= 4
    covered = sum(len(s.notes) for s in syl)
    assert covered == 16  # every note is sung
    assert [s.word_index for s in syl[:4]] == [0, 1, 0, 1]


def test_assign_never_ends_mid_word():
    notes = [Note(i * 0.5, 0.4, 60, 0) for i in range(5)]
    syl, _ = assign([W("wonderful", 3)], notes)
    # 5 notes: one full "won-der-ful", then a dangling half word is dropped and held
    assert [s.syllable_index for s in syl] == [0, 1, 2]
    assert sum(len(s.notes) for s in syl) == 5


def test_plan_loops_for_long_messages():
    song = load_builtin(SONGS_DIR / "builtin" / "polka-dot-waltz.json")
    words = [W(f"w{i}", 1) for i in range(30)]
    p = plan(words, song)
    assert p.passes == 2 and not p.truncated
    p = plan([W(f"w{i}", 1) for i in range(200)], song)
    assert p.truncated


def test_all_songs_load():
    songs = load_all()
    assert {"sunshine-postcard", "midnight-minor", "polka-dot-waltz"} <= set(songs)
    for s in songs.values():
        assert s.notes and s.pass_length > 0


def test_custom_example_song():
    folder = SONGS_DIR / "custom" / "example-garden-party"
    song = load_custom(folder)
    assert song.kind == "custom"
    assert len(song.notes) == 38
    assert max(n.phrase for n in song.notes) == 3
    band = song.backing_track(2)
    assert band.ndim == 2 and band.shape[1] == 2
    assert len(band) / 44100 == pytest.approx(2 * song.pass_length + song.tail, abs=0.1)


@pytest.mark.skipif(not HAS_VOICE, reason="Piper voice not downloaded")
def test_sing_end_to_end_hits_the_notes():
    import pyworld as pw

    from redity.engine import Engine, octave_shift

    songs = load_all()
    song = songs["sunshine-postcard"]
    song.backing_track = lambda passes: np.zeros((10, 2), np.float32)  # vocals only
    r = Engine(songs).sing("Happy birthday, you are wonderful", "sunshine-postcard")
    assert r.words[0]["word"] == "Happy"
    x = r.audio[:, 0].astype(float)
    f0, t = pw.harvest(x, r.sample_rate, frame_period=5, f0_floor=100, f0_ceil=600)
    shift = octave_shift(song)
    errors = []
    for n in song.notes:
        m = (t >= n.start + 0.06) & (t < n.start + n.dur - 0.03)
        v = f0[m][f0[m] > 0]
        if len(v):
            errors.append(abs(np.median(12 * np.log2(v / 440) + 69) - (n.pitch + shift)))
    assert len(errors) > 30
    assert np.median(errors) < 0.25


@pytest.mark.skipif(not HAS_VOICE, reason="Piper voice not downloaded")
def test_web_app(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import redity.app as appmod

    monkeypatch.setattr(appmod, "OUT", tmp_path)
    client = TestClient(appmod.app)
    assert client.get("/api/songs").json()
    r = client.post("/api/sing", json={"text": "Pizza tonight?", "song": "midnight-minor"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["tokens"] == ["Pizza", "tonight"]
    assert client.get(d["audio"]).headers["content-type"] == "audio/mpeg"
    assert "SHARED_DITTY" in client.get(d["share"]).text
    assert client.post("/api/sing", json={"text": "hi", "song": "nope"}).status_code == 400
    assert client.post("/api/sing", json={"text": "", "song": "midnight-minor"}).status_code == 422
    assert client.get("/d/doesnotexist").status_code == 404
