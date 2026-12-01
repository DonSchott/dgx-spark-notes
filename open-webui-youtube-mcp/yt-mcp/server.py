"""YouTube transcripts as an MCP server.

One data structure: every transcript is stored as one-minute blocks
(start time, text, embedding) in one SQLite file. Two tools read it:
  get_youtube_transcript -> all blocks of one video, in order (long context)
  search_transcripts     -> the closest blocks across all videos (RAG)
"""

import asyncio
import json
import os
import re
import sqlite3
import urllib.request
from datetime import datetime, timezone

import numpy as np
import requests
from fastmcp import FastMCP
from youtube_transcript_api import YouTubeTranscriptApi

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://host.docker.internal:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "bge-m3")
DB_PATH = "/data/transcripts.db"
BLOCK_SECONDS = 60
MAX_CHARS = 400_000
YOUTUBE_TIMEOUT = 30  # seconds per request to YouTube
NO_INVENT = "Do not invent any content and do not fill gaps with general knowledge."

mcp = FastMCP("youtube-transcripts")

_SOUND_TAGS = re.compile(
    r"\[(?:musik|music|applaus|applause|gelächter|laughter|lachen|"
    r"gesang|singing|geräusch|noise|silence|stille|zwischenrufe|"
    r"unverständlich|inaudible|foreign|__)[^\]]*\]",
    re.IGNORECASE,
)


# ------------------------------------------------------------------ YouTube

def extract_video_id(url):
    """Pull the 11-character video id out of any common YouTube URL form."""
    url = (url or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    m = re.search(r"(?:v=|/v/|/embed/|/shorts/|youtu\.be/|/live/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def _clean(text):
    return re.sub(r"\s+", " ", _SOUND_TAGS.sub(" ", text)).strip()


class _TimeoutSession(requests.Session):
    """requests has no default timeout; this gives every YouTube call one."""

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", YOUTUBE_TIMEOUT)
        return super().request(*args, **kwargs)


def _pick_transcript(transcripts):
    """Original language only: a human-written track if one exists, otherwise
    the auto-generated one (ASR runs on the spoken language). Machine
    translations are never used."""
    manual = [t for t in transcripts if not t.is_generated]
    generated = [t for t in transcripts if t.is_generated]
    return (manual or generated or [None])[0]


def _fetch_blocks(video_id):
    """Returns (blocks, language_code, is_generated); blocks = [(start_seconds, text)]."""
    api = YouTubeTranscriptApi(http_client=_TimeoutSession())
    transcript = _pick_transcript(list(api.list(video_id)))
    if transcript is None:
        return [], "", False
    grouped = {}
    for snippet in transcript.fetch():
        start = int(snippet.start // BLOCK_SECONDS) * BLOCK_SECONDS
        grouped.setdefault(start, []).append(snippet.text)
    blocks = [(start, _clean(" ".join(parts))) for start, parts in sorted(grouped.items())]
    return [(s, t) for s, t in blocks if t], transcript.language_code, transcript.is_generated


# ------------------------------------------------------- archive and vectors

def _db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.execute(
        "CREATE TABLE IF NOT EXISTS blocks ("
        " video_id TEXT, start INTEGER, text TEXT,"
        " language TEXT, asr INTEGER, fetched TEXT,"
        " model TEXT, embedding BLOB,"
        " PRIMARY KEY (video_id, start))"
    )
    return con


def _embed(texts):
    """Ollama /api/embed returns L2-normalised vectors, so a dot product is cosine similarity."""
    body = json.dumps({"model": EMBED_MODEL, "input": texts}).encode()
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/embed", data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        return np.asarray(json.load(response)["embeddings"], dtype=np.float32)


def _index(con, video_id):
    """Embeds the blocks of one video that have no vector from the current model yet."""
    rows = con.execute(
        "SELECT start, text FROM blocks WHERE video_id = ? AND (model IS NULL OR model != ?)",
        (video_id, EMBED_MODEL),
    ).fetchall()
    if not rows:
        return 0
    vectors = _embed([text for _, text in rows])
    con.executemany(
        "UPDATE blocks SET model = ?, embedding = ? WHERE video_id = ? AND start = ?",
        [(EMBED_MODEL, v.tobytes(), video_id, start) for (start, _), v in zip(rows, vectors)],
    )
    con.commit()
    return len(rows)


def _ts(seconds):
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


# ------------------------------------------------------------- the two paths

def _read(url):
    video_id = extract_video_id(url)
    if not video_id:
        return f"ERROR: no YouTube video id found in '{url}'. Tell the user. {NO_INVENT}"
    con = _db()
    try:
        rows = con.execute(
            "SELECT start, text, language, asr, fetched FROM blocks"
            " WHERE video_id = ? ORDER BY start",
            (video_id,),
        ).fetchall()
        origin = "the archive (YouTube was not contacted)"
        if not rows:
            try:
                blocks, language, asr = _fetch_blocks(video_id)
            except Exception as exc:  # report every failure, never fail silently
                return (f"ERROR: could not get a transcript for {video_id}: "
                        f"{type(exc).__name__}: {exc} Tell the user. {NO_INVENT}")
            if not blocks:
                return f"ERROR: video {video_id} has no usable captions. Tell the user. {NO_INVENT}"
            fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
            rows = [(start, text, language, int(asr), fetched) for start, text in blocks]
            con.executemany(
                "INSERT OR IGNORE INTO blocks (video_id, start, text, language, asr, fetched)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [(video_id, *row) for row in rows],
            )
            con.commit()
            origin = "YouTube, now saved to the archive"
        try:
            _index(con, video_id)
            searchable = "yes"
        except Exception as exc:
            searchable = f"NO, embedding failed ({type(exc).__name__}: {exc})"
    finally:
        con.close()

    language, asr, fetched = rows[0][2], rows[0][3], rows[0][4]
    body = "\n".join(f"[{_ts(start)}] {text}" for start, text, *_ in rows)
    header = [
        f"TRANSCRIPT OF YOUTUBE VIDEO {video_id} (https://youtu.be/{video_id})",
        f"LANGUAGE: {language}",
        f"SOURCE: {'auto-generated captions (ASR)' if asr else 'human-written captions'}, from {origin}",
        f"SIZE: {len(rows)} one-minute blocks, {len(body)} characters, fetched {fetched}",
        f"SEARCHABLE IN ARCHIVE: {searchable}",
        f"CITING: refer to passages by their [mm:ss] time; https://youtu.be/{video_id}?t=SECONDS opens that moment.",
    ]
    if asr:
        header.append("NOTE: ASR output. Expect missing punctuation, wrong proper nouns and misheard "
                      "words. Interpret the meaning; do not treat odd wording as a deliberate statement.")
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS]
        header.append("WARNING: TRUNCATED. Only the beginning of the video is included. Say so in your answer.")
    return "\n".join(header) + "\n\n" + body


def _search(query, top_k):
    top_k = max(1, min(int(top_k), 20))
    con = _db()
    try:
        rows = con.execute(
            "SELECT video_id, start, text, embedding FROM blocks WHERE model = ?", (EMBED_MODEL,)
        ).fetchall()
    finally:
        con.close()
    if not rows:
        return ("ERROR: the archive has no searchable passages yet. Tell the user that a video has "
                f"to be read once (get_youtube_transcript) before it can be searched. {NO_INVENT}")
    try:
        query_vector = _embed([query])[0]
    except Exception as exc:
        return f"ERROR: could not embed the query: {type(exc).__name__}: {exc} Tell the user. {NO_INVENT}"
    matrix = np.frombuffer(b"".join(row[3] for row in rows), dtype=np.float32).reshape(len(rows), -1)
    scores = matrix @ query_vector
    lines = [
        f"ARCHIVE SEARCH FOR: {query}",
        f"ARCHIVE: {len({row[0] for row in rows})} videos, {len(rows)} searchable one-minute passages",
        "Answer only from these passages and cite each one by its link. If they do not answer "
        f"the question, say so. {NO_INVENT}",
        "",
    ]
    for rank, i in enumerate(np.argsort(-scores)[:top_k], 1):
        video_id, start, text, _ = rows[i]
        lines += [f"[{rank}] https://youtu.be/{video_id}?t={start} ({_ts(start)}), "
                  f"similarity {scores[i]:.2f}", text, ""]
    return "\n".join(lines)


# ------------------------------------------------------------------- MCP tools

@mcp.tool
async def get_youtube_transcript(url: str) -> str:
    """Return the complete transcript of one YouTube video in its original spoken
    language, as one-minute blocks marked [mm:ss]. Use this when the user gives a
    YouTube link and wants a summary, an analysis, quotes or answers about that one
    video. The video is also saved to the archive, so it can be searched later.

    url: the YouTube link, for example https://www.youtube.com/watch?v=XXXXXXXXXXX
    """
    return await asyncio.to_thread(_read, url)


@mcp.tool
async def search_transcripts(query: str, top_k: int = 5) -> str:
    """Search every video saved in the archive and return the passages closest in
    meaning to the query, each with a link to that moment in the video. Works across
    languages. Use this when the user asks what was said about a topic across videos,
    or where something is mentioned, rather than about one specific video.

    query: what to look for, in any language
    top_k: how many passages to return (default 5, maximum 20)
    """
    return await asyncio.to_thread(_search, query, top_k)


if __name__ == "__main__":
    _db().close()  # create the archive table before the first request
    mcp.run(transport="http", host="0.0.0.0", port=8000, path="/mcp")
