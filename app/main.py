from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import secrets
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from yt_dlp import YoutubeDL

ROOT = Path(__file__).resolve().parents[1]
CACHE_ROOT = Path(os.environ.get("CLIPNEST_RELAY_CACHE", ROOT / "data" / "cache"))
THUMBNAIL_ROOT = Path(os.environ.get("CLIPNEST_RELAY_THUMBNAILS", ROOT / "data" / "thumbnails"))
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_CONCURRENT_TRANSCODES = 2
SUGGESTION_CACHE_SECONDS = 10 * 60
HISTORY_PATH = ROOT / "data" / "search-history.json"
SESSION_COOKIE = "clipnest_relay_session"
SESSION_LIFETIME_SECONDS = 30 * 24 * 60 * 60
PAIRING_ATTEMPT_LIMIT = 5
PAIRING_WINDOW_SECONDS = 10 * 60


@dataclass(frozen=True)
class AudioProfile:
    bitrate: str
    sample_rate: int
    channels: int
    label: str


PROFILES = {
    "ultra": AudioProfile("12k", 16000, 1, "超軽量 · 12kbps"),
    "lite": AudioProfile("20k", 24000, 1, "軽量 · 20kbps"),
    "standard": AudioProfile("48k", 48000, 2, "標準 · 48kbps"),
}


class PrepareRequest(BaseModel):
    profile: str = Field(default="ultra", pattern="^(ultra|lite|standard)$")


class PairRequest(BaseModel):
    pin: str = Field(min_length=6, max_length=12, pattern=r"^[0-9]+$")


class AuthGate:
    """A small single-relay pairing boundary with restart-safe signed sessions."""

    def __init__(self) -> None:
        self.pin = os.environ.get("CLIPNEST_RELAY_PAIRING_PIN") or f"{secrets.randbelow(1_000_000):06d}"
        self._session_secret = os.environ.get("CLIPNEST_RELAY_SESSION_SECRET") or secrets.token_hex(32)
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def valid_session(self, token: str | None) -> bool:
        if not token:
            return False
        try:
            encoded, signature = token.split(".", 1)
            padded = encoded + "=" * (-len(encoded) % 4)
            payload = base64.urlsafe_b64decode(padded.encode("ascii"))
            expected = hmac.new(self._session_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
            expiry_text, _nonce = payload.decode("ascii").split(":", 1)
            return hmac.compare_digest(signature, expected) and float(expiry_text) > time.time()
        except (ValueError, UnicodeError):
            return False

    def _new_session(self, now: float) -> str:
        payload = f"{now + SESSION_LIFETIME_SECONDS:.3f}:{secrets.token_urlsafe(18)}".encode("ascii")
        encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        signature = hmac.new(self._session_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
        return f"{encoded}.{signature}"

    def pair(self, pin: str, client_id: str) -> str | None:
        now = time.time()
        with self._lock:
            attempts = [attempt for attempt in self._failures.get(client_id, []) if now - attempt < PAIRING_WINDOW_SECONDS]
            if len(attempts) >= PAIRING_ATTEMPT_LIMIT:
                self._failures[client_id] = attempts
                return None
            if not hmac.compare_digest(pin, self.pin):
                attempts.append(now)
                self._failures[client_id] = attempts
                return None
            self._failures.pop(client_id, None)
            return self._new_session(now)


class Relay:
    """Serializes identical jobs while allowing a small, bounded transcode queue."""

    def __init__(self) -> None:
        self._jobs: dict[str, asyncio.Task[None]] = {}
        self._guard = asyncio.Lock()
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_TRANSCODES)

    @staticmethod
    def key(video_id: str, profile: str) -> str:
        return hashlib.sha256(f"v1:{video_id}:{profile}".encode()).hexdigest()[:24]

    async def ensure(self, video_id: str, profile: str) -> tuple[str, str]:
        key = self.key(video_id, profile)
        folder = CACHE_ROOT / key
        playlist = folder / "index.m3u8"
        if (folder / "error.json").exists():
            shutil.rmtree(folder)
        if playlist.exists():
            return key, "ready"
        async with self._guard:
            task = self._jobs.get(key)
            if task is None or task.done():
                task = asyncio.create_task(self._transcode(key, video_id, profile))
                self._jobs[key] = task
        return key, "preparing"

    async def _transcode(self, key: str, video_id: str, profile_name: str) -> None:
        profile = PROFILES[profile_name]
        folder = CACHE_ROOT / key
        folder.mkdir(parents=True, exist_ok=True)
        error_file = folder / "error.json"
        error_file.unlink(missing_ok=True)
        try:
            async with self._slots:
                source = await asyncio.to_thread(resolve_audio_url, video_id)
                command = [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-i", source, "-vn", "-map", "0:a:0?",
                    "-c:a", "libopus", "-b:a", profile.bitrate,
                    "-ar", str(profile.sample_rate), "-ac", str(profile.channels),
                    "-application", "audio", "-vbr", "on",
                    "-f", "hls", "-hls_time", "4", "-hls_playlist_type", "event",
                    "-hls_segment_type", "fmp4", "-hls_flags", "independent_segments+temp_file",
                    "-hls_segment_filename", str(folder / "segment-%05d.m4s"),
                    str(folder / "index.m3u8"),
                ]
                process = await asyncio.create_subprocess_exec(
                    *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
                )
                _, stderr = await process.communicate()
                if process.returncode:
                    raise RuntimeError(stderr.decode("utf-8", "replace")[-600:])
        except Exception as exc:
            error_file.write_text(json.dumps({"message": str(exc), "at": time.time()}), encoding="utf-8")

    def status(self, key: str) -> dict[str, str]:
        folder = CACHE_ROOT / key
        if (folder / "error.json").exists():
            payload = json.loads((folder / "error.json").read_text(encoding="utf-8"))
            return {"state": "failed", "message": payload.get("message", "変換に失敗しました")}
        if (folder / "index.m3u8").exists():
            return {"state": "ready"}
        return {"state": "preparing"}


class Suggestions:
    """Return local history immediately; enrich it through the optional Data API."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, list[str]]] = {}
        try:
            saved = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
            self._history = [item for item in saved if isinstance(item, str)][:100]
        except (OSError, json.JSONDecodeError):
            self._history = []

    def remember(self, query: str) -> None:
        clean = " ".join(query.split())[:120]
        if not clean:
            return
        with self._lock:
            self._history = [item for item in self._history if item.casefold() != clean.casefold()]
            self._history.insert(0, clean)
            self._history = self._history[:100]
            HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
            temporary = HISTORY_PATH.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._history, ensure_ascii=False), encoding="utf-8")
            temporary.replace(HISTORY_PATH)

    def local(self, term: str) -> list[str]:
        defaults = ["作業用BGM", "ニュース", "ジャズ", "lofi hip hop", "ポッドキャスト"]
        needle = term.casefold()
        with self._lock:
            values = self._history + defaults
        return list(dict.fromkeys(value for value in values if not needle or needle in value.casefold()))[:6]

    def remote(self, term: str) -> list[dict[str, str]]:
        """Use the documented API and never expose its key to the browser."""
        api_key = os.environ.get("YOUTUBE_API_KEY")
        if not api_key or len(term) < 2:
            return []
        cache_key = term.casefold()
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached and now - cached[0] < SUGGESTION_CACHE_SECONDS:
                return cached[1]
        parameters = urllib.parse.urlencode({
            "part": "snippet", "type": "video", "maxResults": "6", "q": term,
            "regionCode": "JP", "relevanceLanguage": "ja", "safeSearch": "moderate", "key": api_key,
        })
        request = urllib.request.Request(f"https://www.googleapis.com/youtube/v3/search?{parameters}")
        try:
            with urllib.request.urlopen(request, timeout=2.5) as response:
                payload = json.load(response)
            values = []
            for item in payload.get("items", []):
                if not isinstance(item, dict):
                    continue
                video_id = str(item.get("id", {}).get("videoId", ""))
                title = str(item.get("snippet", {}).get("title", "")).strip()
                if VIDEO_ID.fullmatch(video_id) and title:
                    values.append({"label": title, "thumbnail": f"/thumb/{video_id}"})
        except (OSError, ValueError, json.JSONDecodeError):
            values = []
        with self._lock:
            self._cache[cache_key] = (now, values)
        return values


def resolve_audio_url(video_id: str) -> str:
    """Resolve a public audio URL only on the relay host; never pass it to clients."""
    options: dict[str, Any] = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 15,
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    url = info.get("url") if isinstance(info, dict) else None
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise RuntimeError("音声URLを解決できませんでした。yt-dlpを更新して再試行してください。")
    return url


def normalize(entry: dict[str, Any]) -> dict[str, Any] | None:
    video_id = str(entry.get("id") or "")
    if not VIDEO_ID.fullmatch(video_id):
        return None
    duration = entry.get("duration")
    return {
        "id": video_id,
        "title": str(entry.get("title") or "タイトル不明"),
        "channel": str(entry.get("channel") or entry.get("uploader") or "チャンネル不明"),
        "thumbnail": f"/thumb/{video_id}",
        "duration": int(duration) if isinstance(duration, (int, float)) else None,
        "views": entry.get("view_count"),
    }


def search_youtube(query: str) -> list[dict[str, Any]]:
    options = {"quiet": True, "no_warnings": True, "extract_flat": "discard_in_playlist", "skip_download": True}
    with YoutubeDL(options) as ydl:
        result = ydl.extract_info(f"ytsearch12:{query}", download=False)
    entries = result.get("entries", []) if isinstance(result, dict) else []
    return [item for entry in entries if isinstance(entry, dict) and (item := normalize(entry))]


app = FastAPI(title="ClipNest Relay", docs_url=None, redoc_url=None)
relay = Relay()
suggestions = Suggestions()
auth = AuthGate()


@app.middleware("http")
async def require_paired_client(request: Request, call_next: Any) -> Any:
    path = request.url.path
    public_paths = {"/api/auth/status", "/api/pair"}
    protected = path.startswith(("/api/", "/media/", "/thumb/"))
    if protected and path not in public_paths and not auth.valid_session(request.cookies.get(SESSION_COOKIE)):
        return JSONResponse({"detail": "この端末はまだペアリングされていません"}, status_code=401, headers={"Cache-Control": "no-store"})
    return await call_next(request)


@app.get("/api/auth/status")
async def auth_status(request: Request) -> JSONResponse:
    return JSONResponse({"paired": auth.valid_session(request.cookies.get(SESSION_COOKIE))}, headers={"Cache-Control": "no-store"})


@app.post("/api/pair")
async def pair(body: PairRequest, request: Request) -> JSONResponse:
    client_id = request.client.host if request.client else "unknown"
    token = auth.pair(body.pin, client_id)
    if token is None:
        raise HTTPException(401, "PINが違うか、試行回数の上限に達しました")
    response = JSONResponse({"paired": True}, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_LIFETIME_SECONDS, httponly=True, samesite="lax", secure=False,
    )
    return response


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {"ok": shutil.which("ffmpeg") is not None, "profiles": {name: p.label for name, p in PROFILES.items()}}


@app.get("/api/search")
async def search(q: str = Query(min_length=1, max_length=120)) -> dict[str, Any]:
    try:
        clean = q.strip()
        suggestions.remember(clean)
        return {"items": await asyncio.to_thread(search_youtube, clean)}
    except Exception as exc:
        raise HTTPException(502, "検索できませんでした。yt-dlpの更新または接続を確認してください。") from exc


@app.get("/api/suggest")
async def suggest(q: str = Query(default="", max_length=120)) -> dict[str, Any]:
    clean = q.strip()
    local = suggestions.local(clean)
    remote = await asyncio.to_thread(suggestions.remote, clean)
    items: list[dict[str, str | None]] = [{"label": item, "thumbnail": None} for item in local]
    known = {item.casefold() for item in local}
    for item in remote:
        if item["label"].casefold() not in known:
            items.append(item)
            known.add(item["label"].casefold())
    return {"items": items[:8]}


def thumbnail_path(video_id: str) -> Path:
    return THUMBNAIL_ROOT / f"{video_id}.jpg"


def create_thumbnail(video_id: str) -> Path:
    """Fetch a known thumbnail on the relay and emit a bounded 96×54 JPEG."""
    target = thumbnail_path(video_id)
    if target.is_file():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp.jpg")
    source = f"https://i.ytimg.com/vi/{video_id}/default.jpg"
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", source,
        "-vf", "scale=96:54:force_original_aspect_ratio=decrease,pad=96:54:(ow-iw)/2:(oh-ih)/2",
        "-frames:v", "1", "-c:v", "mjpeg", "-q:v", "12", str(temporary),
    ]
    completed = subprocess.run(command, capture_output=True, timeout=12, check=False)
    if completed.returncode or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        raise RuntimeError("サムネイルを取得できませんでした")
    temporary.replace(target)
    return target


@app.get("/thumb/{video_id}")
async def thumbnail(video_id: str) -> FileResponse:
    if not VIDEO_ID.fullmatch(video_id):
        raise HTTPException(404, "見つかりません")
    try:
        target = await asyncio.to_thread(create_thumbnail, video_id)
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        raise HTTPException(404, "サムネイルを取得できません") from exc
    return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@app.post("/api/prepare/{video_id}")
async def prepare(video_id: str, body: PrepareRequest) -> dict[str, str]:
    if not VIDEO_ID.fullmatch(video_id):
        raise HTTPException(400, "無効な動画IDです")
    key, state = await relay.ensure(video_id, body.profile)
    return {"key": key, "state": state, "playlist": f"/media/{key}/index.m3u8", "profile": body.profile}


@app.get("/api/status/{key}")
async def status(key: str) -> dict[str, str]:
    if not re.fullmatch(r"[a-f0-9]{24}", key):
        raise HTTPException(404, "見つかりません")
    return relay.status(key)


@app.get("/media/{key}/{filename}")
async def media(key: str, filename: str) -> FileResponse:
    if not re.fullmatch(r"[a-f0-9]{24}", key) or not re.fullmatch(r"(?:index\.m3u8|init\.mp4|segment-\d{5}\.m4s)", filename):
        raise HTTPException(404, "見つかりません")
    target = CACHE_ROOT / key / filename
    if not target.is_file():
        raise HTTPException(404, "まだ準備中です")
    media_type = "application/vnd.apple.mpegurl" if filename.endswith("m3u8") else "video/mp4"
    return FileResponse(target, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})


# Keep this last: StaticFiles mounted at / would otherwise consume /api and /media.
app.mount("/", StaticFiles(directory=ROOT / "app" / "static", html=True), name="ui")
