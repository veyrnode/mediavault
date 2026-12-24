"""Local state and the yt-dlp adapter used by MediaVault."""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import Event
from typing import Callable
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

import yt_dlp
from PIL import Image, ImageOps
from yt_dlp.postprocessor.common import PostProcessor


VERSION = "1.1.0"
GITHUB = "https://github.com/veyrnode"
SOCIAL = "https://x.com/veyrnode"
FFMPEG_DOWNLOAD = "https://ffmpeg.org/download.html#build-windows"
DENO_DOWNLOAD = "https://docs.deno.com/runtime/getting_started/installation/"
ROOT = Path(__file__).resolve().parent
PLATFORMS = {
    "YouTube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "X": ("x.com", "twitter.com"),
    "Instagram": ("instagram.com",),
    "TikTok": ("tiktok.com",),
}
EXTRACTORS = {
    "YouTube": ["youtube", "youtube:.*"],
    "X": ["twitter", "twitter:.*"],
    "Instagram": ["Instagram", "instagram", "InstagramIOS", "instagram:story"],
    "TikTok": ["TikTok", "tiktok", "vm.tiktok"],
}
THUMB_HOSTS = (
    "ytimg.com", "twimg.com", "cdninstagram.com", "fbcdn.net", "tiktokcdn.com",
    "tiktokcdn-us.com", "tiktokcdn-eu.com", "tiktokv.com", "ibyteimg.com",
)


def host_matches(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def parse_link(value: str) -> tuple[str, str] | None:
    value = value.strip()
    if not value or len(value) > 4096 or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
        return None
    try:
        parts = urlsplit(value if "://" in value else "https://" + value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
            return None
        if parts.port is not None or not parts.path.strip("/"):
            return None
    except ValueError:
        return None
    for platform, domains in PLATFORMS.items():
        if host_matches(parts.hostname, domains):
            return platform, urlunsplit(("https", parts.hostname, parts.path, parts.query, ""))
    return None


def downloads_folder() -> Path:
    if os.name == "nt":
        from uuid import UUID

        guid = (ctypes.c_byte * 16).from_buffer_copy(
            UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le
        )
        result = ctypes.c_wchar_p()
        try:
            if ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(result)
            ) == 0 and result.value:
                return Path(result.value)
        finally:
            if result:
                ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(result, ctypes.c_void_p))
    return Path.home() / "Downloads"


def resource(path: str) -> Path:
    return Path(getattr(sys, "_MEIPASS", ROOT)) / path


def find_binary(name: str, custom: str = "") -> Path | None:
    return next((path for directory in tool_directories(custom)
                 if (path := executable_in(directory, name))), None)


def tool_directories(custom: str):
    if custom and Path(custom).is_absolute():
        yield Path(custom)
    for entry in os.get_exec_path():
        directory = Path(entry)
        if directory.is_absolute():
            yield directory


def executable_in(directory: Path, name: str) -> Path | None:
    filename = name + (".exe" if os.name == "nt" else "")
    path = directory / filename
    return path if path.is_file() and os.access(path, os.X_OK) else None


def find_ffmpeg(custom: str = "") -> Path | None:
    """Return a directory containing a matched FFmpeg / FFprobe installation."""
    for directory in tool_directories(custom):
        if executable_in(directory, "ffmpeg") and executable_in(directory, "ffprobe"):
            return directory.resolve()
    return None


def media_tools(custom: str = "") -> dict[str, Path | None]:
    ffmpeg_dir = find_ffmpeg(custom)
    return {
        "ffmpeg": executable_in(ffmpeg_dir, "ffmpeg") if ffmpeg_dir else None,
        "ffprobe": executable_in(ffmpeg_dir, "ffprobe") if ffmpeg_dir else None,
        "deno": find_binary("deno", custom),
    }


def private_folder(path: Path) -> str:
    """Keep directory labels useful without displaying account names or parents."""
    if path == Path.home() or path.name.casefold() == Path.home().name.casefold():
        return "~"
    if path.parent.name.casefold() == "users":
        return "…"
    if path == downloads_folder():
        return path.name
    return "… / " + path.name if path.name else path.anchor


class LocalStore:
    """Settings and completed-file index. Session URLs and cookies stay in memory."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory if directory is not None else (
            Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share") / "MediaVault"
        )
        self.path = self.directory / "state.json"
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        state = state if isinstance(state, dict) else {}
        raw = state.get("settings")
        raw = raw if isinstance(raw, dict) else {}
        self.settings = {
            "language": raw.get("language") if raw.get("language") in ("en", "es") else "en",
            "mode": raw.get("mode") if raw.get("mode") in ("MP4", "MP3") else "MP4",
            "quality": raw.get("quality") if raw.get("quality") in (1080, 2160, 720, 0) else 1080,
            "folder": raw.get("folder") if isinstance(raw.get("folder"), str) and raw["folder"] else str(downloads_folder()),
            "tools": raw.get("tools") if isinstance(raw.get("tools"), str) else "",
            "notifications": raw.get("notifications") is True,
        }
        entries = state.get("library")
        self.library = [
            item for item in entries
            if isinstance(item, dict) and all(isinstance(item.get(key), str) for key in ("title", "path", "platform", "mode"))
        ] if isinstance(entries, list) else []

    def save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory,
                                         delete=False, suffix=".tmp") as stream:
            temporary = Path(stream.name)
            try:
                json.dump({"settings": self.settings, "library": self.library}, stream, ensure_ascii=False)
                stream.close()
                temporary.replace(self.path)
            finally:
                if not stream.closed:
                    stream.close()
                temporary.unlink(missing_ok=True)

    def record(self, title: str, path: Path, platform: str, mode: str) -> None:
        self.library[:] = [item for item in self.library if item["path"] != str(path)]
        self.library.insert(0, dict(title=title, path=str(path), platform=platform, mode=mode))
        self.save()


class QuietLogger:
    def debug(self, message):
        pass

    warning = error = debug


class MediaError(Exception):
    pass


class Cancelled(Exception):
    pass


def error_key(exc: Exception) -> str:
    if isinstance(exc, MediaError):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "The destination is not writable."
    if isinstance(exc, OSError):
        return "A file operation failed. Check the destination and free space."
    message = str(exc).casefold()
    for needles, key in (
        (("cookies", "login", "sign in", "private", "log in"), "This post requires an accessible browser session."),
        (("ffmpeg", "ffprobe", "conversion"), "FFmpeg could not process this file."),
        (("requested format", "no video formats"), "The selected format is no longer available. Analyze the link again."),
        (("unsupported", "invalid url"), "This link is not supported."),
        (("403", "429", "unexpected response"), "The platform blocked the request. Try again later."),
        (("timeout", "timed out", "connection", "getaddrinfo", "resolve host"), "The network request failed. Check your connection."),
        (("unavailable", "removed", "404"), "This post is unavailable."),
    ):
        if any(needle in message for needle in needles):
            return key
    return "The media could not be processed. Check the link and try again."


@dataclass(frozen=True)
class Format:
    mode: str
    label: str
    selector: str
    height: int = 0


@dataclass(frozen=True)
class Preview:
    title: str
    platform: str
    creator: str
    duration: float | None
    formats: tuple[Format, ...]
    thumbnail: str | None


def available_formats(info: dict) -> tuple[Format, ...]:
    video: dict[tuple[int, int], dict] = {}
    unknown = None
    audio = False
    for fmt in info.get("formats") or ():
        if fmt.get("has_drm") or not fmt.get("url") or not fmt.get("format_id"):
            continue
        audio |= fmt.get("acodec") not in (None, "none")
        if fmt.get("vcodec") in (None, "none"):
            continue
        if fmt.get("height"):
            video[(fmt.get("width") or 0, fmt["height"])] = fmt
        else:
            unknown = fmt
    choices = []
    for (width, height), fmt in sorted(video.items(), key=lambda item: (min(x for x in item[0] if x), item[0]), reverse=True):
        size = f"{width} × {height}" if width else f"{height}p"
        choices.append(Format("MP4", f"MP4 · {size}", selector_for(fmt, audio), min(width or height, height)))
    if unknown and not choices:
        choices.append(Format("MP4", "MP4", selector_for(unknown, audio)))
    if audio:
        choices.append(Format("MP3", "MP3 · 320 kbps", "bestaudio/best[acodec!=none]"))
    return tuple(choices)


def selector_for(fmt: dict, audio: bool) -> str:
    fmt_id = str(fmt["format_id"]).replace("\\", "\\\\").replace('"', '\\"')
    exact = f'best*[format_id="{fmt_id}"]'
    if fmt.get("acodec") == "none" and audio:
        return f"{exact}+bestaudio/{exact}"
    return exact


def default_format(formats: tuple[Format, ...], mode: str, height: int) -> Format:
    matching = [option for option in formats if option.mode == mode]
    return next(
        (option for option in matching if height == 0 or option.height <= height),
        matching[-1] if matching else formats[0],
    )


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_thumbnail(url: str | None) -> Image.Image | None:
    if not url:
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username is not None or parts.port is not None:
            return None
        if not host_matches(parts.hostname or "", THUMB_HOSTS):
            return None
        with build_opener(NoRedirect()).open(Request(url), timeout=4) as response:
            data = response.read(4_000_001)
        if len(data) > 4_000_000:
            return None
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
            if img.width * img.height > 8_000_000:
                return None
            return ImageOps.fit(img.convert("RGB"), (336, 188))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def engine_options(platform: str, tools: str) -> dict:
    options = {
        "allowed_extractors": EXTRACTORS[platform], "logger": QuietLogger(),
        "quiet": True, "noplaylist": True, "socket_timeout": 12,
        "retries": 2, "extractor_retries": 1, "fragment_retries": 2,
        "cachedir": False, "plugin_dirs": [], "remote_components": [],
    }
    ffmpeg = find_ffmpeg(tools)
    deno = find_binary("deno", tools)
    if ffmpeg:
        options["ffmpeg_location"] = str(ffmpeg)
    if deno:
        options["js_runtimes"] = {"deno": {"path": str(deno)}}
    return options


class PlatformDownloader(yt_dlp.YoutubeDL):
    """Use only the selected platform's browser cookies."""

    def __init__(self, platform, browser, tools, **extra):
        options = engine_options(platform, tools)
        options.update(extra)
        super().__init__(options)
        if browser in {"chrome", "edge", "firefox", "brave"}:
            from yt_dlp.cookies import YDLLogger, extract_cookies_from_browser

            try:
                cookies = extract_cookies_from_browser(browser, None, YDLLogger(self))
            except Exception:
                self.close()
                raise MediaError("This post requires an accessible browser session.") from None
            for cookie in cookies:
                if host_matches(cookie.domain.lstrip(".").lower(), PLATFORMS[platform]):
                    self.cookiejar.set_cookie(cookie)

def single_item(ydl, url: str) -> dict:
    info = ydl.extract_info(url, download=False)
    if not info or "entries" in info or info.get("is_live"):
        raise MediaError("Use a link to a single recorded video.")
    if info.get("has_drm"):
        raise MediaError("This media is protected and cannot be downloaded.")
    return info


def analyze(url: str, platform: str, browser: str, tools: str) -> Preview:
    with PlatformDownloader(platform, browser, tools) as ydl:
        info = single_item(ydl, url)
    formats = available_formats(info)
    if not formats:
        raise MediaError("The selected format is no longer available. Analyze the link again.")
    return Preview(
        str(info.get("title") or "Untitled"), platform,
        str(info.get("uploader") or info.get("channel") or ""),
        info.get("duration"), formats, info.get("thumbnail"),
    )


@dataclass
class Job:
    id: str
    url: str
    preview: Preview
    format: Format
    folder: Path
    browser: str
    tools: str
    cancel: Event
    state: str = "Pending"
    progress: float | None = None
    speed: float = 0
    error: str = ""
    output: Path | None = None


class FinalPath(PostProcessor):
    def __init__(self):
        super().__init__()
        self.path: Path | None = None

    def run(self, info):
        self.path = Path(info["filepath"])
        return [], info


def publish_file(source: Path, folder: Path) -> Path:
    """Publish without replacing another job's or user's file."""
    for attempt in range(20):
        suffix = "" if attempt == 0 else f" [{uuid4().hex[:8]}]"
        target = folder / (source.stem + suffix + source.suffix)
        try:
            if os.name == "nt":
                source.rename(target)
            else:
                target.hardlink_to(source)
            return target
        except FileExistsError:
            continue
    raise MediaError("A file operation failed. Check the destination and free space.")


def download(job: Job, update: Callable[[str, float | None, float], None]) -> Path:
    def check_cancel():
        if job.cancel.is_set():
            raise Cancelled

    last_update = 0.0
    stream_progress = {}

    def progress(data):
        nonlocal last_update
        check_cancel()
        if data.get("status") not in {"downloading", "finished"}:
            return
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        parts = (data.get("info_dict") or {}).get("requested_formats") or ()
        current = data.get("filename") or ""
        if total:
            stream_progress[current] = min(1.0, (data.get("downloaded_bytes") or 0) / total)
        now = time.monotonic()
        if now - last_update >= 0.12:
            fraction = sum(stream_progress.values()) / max(len(parts), len(stream_progress), 1)
            update("Downloading", min(fraction, 0.99) if total else None, data.get("speed") or 0)
            last_update = now

    def processing(data):
        check_cancel()
        if data.get("status") == "started":
            update("Processing", None, 0)

    check_cancel()
    if not find_ffmpeg(job.tools):
        raise MediaError("Install FFmpeg and FFprobe together, then check Settings.")
    job.folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mediavault-", dir=job.folder) as temporary:
        staging = Path(temporary)
        options = dict(
            format=job.format.selector, outtmpl={
                "default": str(staging).replace("%", "%%") + "/%(title).140B [%(id)s].%(ext)s"
            },
            progress_hooks=[progress], postprocessor_hooks=[processing],
            windowsfilenames=os.name == "nt", overwrites=False,
            concurrent_fragment_downloads=4, skip_unavailable_fragments=False,
        )
        if job.format.mode == "MP3":
            options["postprocessors"] = [
                dict(key="FFmpegExtractAudio", preferredcodec="mp3", preferredquality="320")
            ]
        else:
            options["merge_output_format"] = "mp4"
            options["postprocessors"] = [dict(key="FFmpegVideoRemuxer", preferedformat="mp4")]
        final = FinalPath()
        try:
            with PlatformDownloader(job.preview.platform, job.browser, job.tools, **options) as ydl:
                info = single_item(ydl, job.url)
                check_cancel()
                ydl.add_post_processor(final, when="after_move")
                ydl.process_video_result(info, download=True)
        except Exception:
            check_cancel()
            raise
        check_cancel()
        output = final.path
        if (
            output is None or output.resolve().parent != staging.resolve()
            or output.suffix.lower() != "." + job.format.mode.lower() or not output.is_file()
        ):
            raise MediaError("FFmpeg could not process this file.")
        return publish_file(output, job.folder)
