"""FastAPI web app: type a message, pick a tune, get a sung clip and a share link."""

from __future__ import annotations

import asyncio
import html
import json
import os
import secrets
import time
from pathlib import Path

import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .engine import Engine
from .songs import load_all
from .text import MAX_CHARS, tokenize

STATIC = Path(__file__).resolve().parent / "static"
DATA = Path(os.environ.get("REDITTY_DATA", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA / "ditties"
MAX_KEEP = int(os.environ.get("REDITTY_MAX_DITTIES", "1000"))
WORKERS = int(os.environ.get("REDITTY_WORKERS", "2"))

app = FastAPI(title="RE-DITTY")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_engine: Engine | None = None
_sem = asyncio.Semaphore(WORKERS)


def engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = Engine(load_all())
    return _engine


class SingRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_CHARS)
    song: str


def _cleanup() -> None:
    metas = sorted(OUT.glob("*.json"), key=lambda p: p.stat().st_mtime)
    for meta in metas[: max(0, len(metas) - MAX_KEEP)]:
        for f in OUT.glob(meta.stem + ".*"):
            f.unlink(missing_ok=True)


def _render(text: str, song_id: str) -> dict:
    eng = engine()
    result = eng.sing(text, song_id)
    OUT.mkdir(parents=True, exist_ok=True)
    did = secrets.token_urlsafe(6)
    sf.write(OUT / f"{did}.mp3", result.audio, result.sample_rate, format="MP3")
    meta = {
        "id": did,
        "text": text,
        "song": song_id,
        "song_title": eng.songs[song_id].title,
        "duration": round(result.duration, 2),
        "tokens": tokenize(text),
        "words": result.words,
        "truncated": result.truncated,
        "created": int(time.time()),
    }
    (OUT / f"{did}.json").write_text(json.dumps(meta))
    _cleanup()
    return meta


def _meta(did: str) -> dict:
    if not did.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(404)
    path = OUT / f"{did}.json"
    if not path.exists():
        raise HTTPException(404, "That ditty doesn't exist (or has expired).")
    return json.loads(path.read_text())


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC / "index.html").read_text()


@app.get("/api/songs")
def songs() -> list[dict]:
    return [s.public() for s in engine().songs.values()]


@app.post("/api/sing")
async def sing(req: SingRequest) -> dict:
    if req.song not in engine().songs:
        raise HTTPException(400, "Unknown tune.")
    async with _sem:
        try:
            meta = await asyncio.to_thread(_render, req.text, req.song)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {**meta, "audio": f"/audio/{meta['id']}.mp3", "share": f"/d/{meta['id']}"}


@app.get("/api/ditty/{did}")
def ditty(did: str) -> dict:
    meta = _meta(did)
    return {**meta, "audio": f"/audio/{did}.mp3", "share": f"/d/{did}"}


@app.get("/audio/{did}.mp3")
def audio(did: str) -> FileResponse:
    _meta(did)
    return FileResponse(OUT / f"{did}.mp3", media_type="audio/mpeg")


@app.get("/d/{did}", response_class=HTMLResponse)
def share(did: str) -> str:
    meta = _meta(did)
    page = (STATIC / "index.html").read_text()
    title = html.escape(f"A ditty for you: “{meta['text'][:60]}”")
    tags = (
        f'<meta property="og:title" content="{title}">'
        f'<meta property="og:type" content="music.song">'
        f'<meta property="og:audio" content="/audio/{did}.mp3">'
        f'<script>window.SHARED_DITTY = {json.dumps(did)};</script>'
    )
    return page.replace("<!--SHARE-->", tags)


@app.get("/healthz")
def health() -> dict:
    return {"ok": True}
