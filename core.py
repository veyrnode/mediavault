"""Local state and the yt-dlp adapter used by MediaVault."""

from __future__ import annotations

import copy
import ctypes
import json
import math
import os
import re
import sys
import subprocess
import tempfile
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import Event, Lock
from typing import Callable
from urllib.error import HTTPError as URLHTTPError
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

import yt_dlp
from PIL import Image, ImageOps
from yt_dlp.extractor.instagram import InstagramIE
from yt_dlp.extractor.twitter import TwitterIE
from yt_dlp.networking.exceptions import HTTPError
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import DownloadError, ExtractorError


VERSION = "1.2.0"
GITHUB = "https://github.com/veyrnode/mediavault"
SOCIAL = "https://x.com/veyrnode"
SUPPORT_URL = "https://ko-fi.com/veyrnode"
FFMPEG_DOWNLOAD = "https://ffmpeg.org/download.html#build-windows"
DENO_DOWNLOAD = "https://docs.deno.com/runtime/getting_started/installation/"
ROOT = Path(__file__).resolve().parent
PLATFORMS = {
    "YouTube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "X": ("x.com", "twitter.com"),
    "Instagram": ("instagram.com",),
    "TikTok": ("tiktok.com", "tiktokv.com"),
}
QUALITIES = (1080, 2160, 720, 0)
EXPORT_LABELS = {"MP4": "MP4", "MP3": "MP3", "PRORES": "ProRes 422 LT + PCM", "PROXY": "H.264 proxy"}
PROXY_EDGE = 720
PROXY_AUDIO_KBPS = 160
PROXY_VBV_KBPS = 2500
EXPORTING = "Exporting"
FETCHING_SOURCE = "Downloading source"


@dataclass(frozen=True)
class ExportProfile:
    name: str
    mode: str
    quality: int
    folder: str


@dataclass(frozen=True)
class ClipRange:
    start: float
    end: float

    def valid(self, duration):
        return (isinstance(duration, (int, float)) and math.isfinite(duration)
                and 0 <= self.start < self.end <= duration + .001 and self.end - self.start >= .05 - 1e-8)


def parse_timecode(text: str) -> float:
    parts = text.strip().replace(",", ".").split(":")
    if len(parts) > 3 or not re.fullmatch(r"\d+(?:\.\d{1,3})?", parts[-1]):
        raise ValueError("Invalid timecode")
    if any(not re.fullmatch(r"\d{1,8}", part) for part in parts[:-1]) or len(parts[-1]) > 12:
        raise ValueError("Invalid timecode")
    if len(parts) > 1 and (float(parts[-1]) >= 60 or (len(parts) == 3 and int(parts[1]) >= 60)):
        raise ValueError("Invalid timecode")
    return sum(float(part) * 60 ** i for i, part in enumerate(reversed(parts)))


def timecode(seconds: float) -> str:
    minutes, millis = divmod(round(seconds * 1000), 60_000)
    whole, fraction = divmod(millis, 1000)
    hours, minutes = divmod(minutes, 60)
    prefix = f"{hours}:{minutes:02}" if hours else f"{minutes:02}"
    return f"{prefix}:{whole:02}.{fraction:03}"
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
    if value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    if not value or len(value) > 4096 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        return None
    try:
        parts = urlsplit(value if "://" in value else "https://" + value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
            return None
        if parts.port not in (None, 443 if parts.scheme == "https" else 80):
            return None
    except ValueError:
        return None
    host = parts.hostname.rstrip(".")
    path = parts.path.rstrip("/")
    query = parts.query
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                "youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"}:
        video_id = None
        if host == "youtu.be":
            video_id = path.removeprefix("/")
        elif host.endswith("youtube-nocookie.com"):
            if path.startswith("/embed/"):
                video_id = path.removeprefix("/embed/")
        elif path == "/watch":
            ids = parse_qs(query, keep_blank_values=True).get("v", ())
            if len(ids) == 1 and re.fullmatch(r"[\w-]{11}", ids[0], re.ASCII):
                return "YouTube", urlunsplit(("https", "www.youtube.com", path, query, ""))
        elif match := re.fullmatch(r"/(?:shorts|live|embed|v)/([\w-]{11})", path, re.ASCII):
            video_id = match[1]
        if video_id and re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
            extra = "&" + query if query and "v" not in parse_qs(query, keep_blank_values=True) else ""
            return "YouTube", f"https://www.youtube.com/watch?v={video_id}{extra}"
    elif host in {"x.com", "www.x.com", "m.x.com", "mobile.x.com", "twitter.com",
                  "www.twitter.com", "m.twitter.com", "mobile.twitter.com", "t.co"}:
        if host == "t.co":
            if re.fullmatch(r"/[a-zA-Z0-9]+", path):
                return "X", urlunsplit(("https", host, path, query, ""))
            return None
        if match := re.fullmatch(r"/(?:(?:i/web|[\w]+)/status|statuses)/([0-9]+)(/(?:video|photo)/[0-9]+)?",
                                 path, re.ASCII):
            return "X", urlunsplit(("https", "x.com", f"/i/web/status/{match[1]}{match[2] or ''}", query, ""))
    elif host in {"instagram.com", "www.instagram.com", "m.instagram.com"}:
        if (re.fullmatch(r"/(?:[\w.]+/)?(?:p|tv|reels?)/[\w-]+(?:/embed(?:/captioned)?)?", path, re.ASCII)
                and not path.startswith("/share/")):
            path = re.sub(r"/embed(?:/captioned)?$", "", path)
        elif not re.fullmatch(r"/(?:share/(?:(?:p|reels?)/)?[\w-]+|stories/[\w.]+/[0-9]+)", path, re.ASCII):
            return None
        return "Instagram", urlunsplit(("https", "www.instagram.com", path + "/", query, ""))
    elif host in {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
                  "tiktokv.com", "www.tiktokv.com"}:
        if host in {"vm.tiktok.com", "vt.tiktok.com"}:
            if re.fullmatch(r"/[\w-]+", path, re.ASCII):
                return "TikTok", urlunsplit(("https", host, path + "/", query, ""))
        elif re.fullmatch(r"/t/[\w-]+", path, re.ASCII):
            return "TikTok", urlunsplit(("https", "www.tiktok.com", path + "/", query, ""))
        elif match := re.fullmatch(r"/(?:embed(?:/v2)?|(?:share|@[\w.-]*)/video|video)/([0-9]+)", path, re.ASCII):
            if not path.startswith("/@"):
                path = f"/embed/{match[1]}"
            return "TikTok", urlunsplit(("https", "www.tiktok.com", path, query, ""))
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
        companion = raw.get("companion")
        self.settings = {
            "language": raw.get("language") if raw.get("language") in ("en", "es") else "en",
            "theme": "light" if raw.get("theme") == "light" else "dark",
            "motion": raw.get("motion") is not False,
            "mode": raw.get("mode") if raw.get("mode") in ("MP4", "MP3") else "MP4",
            "quality": raw.get("quality") if type(raw.get("quality")) is int and raw["quality"] in QUALITIES else 1080,
            "folder": raw.get("folder") if isinstance(raw.get("folder"), str) and raw["folder"] else str(downloads_folder()),
            "tools": raw.get("tools") if isinstance(raw.get("tools"), str) else "",
            "notifications": raw.get("notifications") is True,
            "companion": companion if companion in ("animated", "still", "hidden") else "animated",
        }
        entries = state.get("library")
        self.library = [
            item for item in entries
            if isinstance(item, dict) and all(isinstance(item.get(key), str) for key in ("title", "path", "platform", "mode"))
        ] if isinstance(entries, list) else []
        self.profiles: dict[str, ExportProfile] = {}
        profiles = state.get("profiles")
        if isinstance(profiles, list):
            for entry in profiles:
                if not isinstance(entry, dict):
                    continue
                name, mode, quality, folder = (entry.get(key) for key in ("name", "mode", "quality", "folder"))
                if (isinstance(name, str) and 1 <= len(name.strip()) <= 36
                        and isinstance(mode, str) and mode in EXPORT_LABELS and type(quality) is int and quality in QUALITIES
                        and isinstance(folder, str) and folder and "\x00" not in folder and Path(folder).is_absolute()):
                    self.profiles[name.strip().casefold()] = ExportProfile(name.strip(), mode, quality, folder)
        active = raw.get("active_profile")
        self.settings["active_profile"] = active if isinstance(active, str) and active in self.profiles else ""

    def save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory,
                                         delete=False, suffix=".tmp") as stream:
            temporary = Path(stream.name)
            try:
                json.dump({"settings": self.settings, "library": self.library,
                           "profiles": [vars(profile) for profile in self.profiles.values()]},
                          stream, ensure_ascii=False)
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


X_GUEST_DENIED = "X rejected guest access. Select a signed-in browser in Advanced options and analyze again."
X_SESSION_MISSING = "No active X session was found in the selected browser. Sign in to X and analyze again."
BROWSER_SESSION_LOCKED = "The browser session is locked. Close the browser completely and analyze again."
BROWSER_SESSION_PROTECTED = "The browser protects its session. Try guest access or sign in with Firefox."
INSTAGRAM_SHARE_UNRESOLVED = "Instagram could not resolve this share link. Open it in Instagram and copy the post or reel URL."
SHARE_UNRESOLVED = "The short link could not be resolved. Open it and copy the full video link."
NO_VIDEO = "No downloadable video was found in this post."
LIVE_VIDEO = "Live streams are not supported. Use the recording once it is available."
PROTECTED_VIDEO = "This media is protected and cannot be downloaded."


def error_key(exc: Exception) -> str:
    if isinstance(exc, MediaError):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "The destination is not writable."
    if isinstance(exc, OSError):
        return "A file operation failed. Check the destination and free space."
    message = str(exc).casefold()
    for needles, key in (
        (("drm",), PROTECTED_VIDEO),
        (("upcoming", "premieres in", "live event will begin"), LIVE_VIDEO),
        (("no video in this post", "not a video", "no video could be found", "image post"), NO_VIDEO),
        (("cookies", "login", "sign in", "private", "log in"), "This post requires an accessible browser session."),
        (("ffmpeg", "ffprobe", "conversion"), "FFmpeg could not process this file."),
        (("requested format", "no video formats"), "The selected format is no longer available. Analyze the link again."),
        (("unsupported", "invalid url", "no suitable extractor"), "This link is not supported."),
        (("403", "429", "unexpected response", "ip address is blocked", "rate limit"),
         "The platform blocked the request. Try again later."),
        (("timeout", "timed out", "connection", "getaddrinfo", "resolve host"), "The network request failed. Check your connection."),
        (("unavailable", "removed", "404"), "This post is unavailable."),
    ):
        if any(needle in message for needle in needles):
            return key
    return "The media could not be processed. Check the link and try again."


@dataclass(frozen=True)
class StreamDetails:
    container: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0
    video: str = ""
    audio: str = ""
    channels: int = 0
    sample_rate: int = 0
    bitrate: float = 0

    @classmethod
    def from_formats(cls, video=None, audio=None):
        picture, sound = video or {}, audio or video or {}
        bitrate = (picture.get("tbr") or 0) + ((audio.get("tbr") or 0) if audio else 0)
        if not video:
            bitrate = sound.get("abr") or (sound.get("tbr") if sound.get("vcodec") == "none" else 0) or 0
        return cls(
            picture.get("ext") or sound.get("ext") or "", picture.get("width") or 0,
            picture.get("height") or 0, picture.get("fps") or 0, picture.get("vcodec") or ("" if video else "none"),
            sound.get("acodec") or "", sound.get("audio_channels") or 0, sound.get("asr") or 0, bitrate,
        )


@dataclass(frozen=True)
class Format:
    mode: str
    label: str
    selector: str
    height: int = 0
    source: StreamDetails = StreamDetails()
    additional_proxy: bool = False

    @property
    def extension(self):
        return {"PRORES": "mov", "PROXY": "mp4"}.get(self.mode, self.mode.lower())


@dataclass(frozen=True)
class Preview:
    title: str
    platform: str
    creator: str
    duration: float | None
    formats: tuple[Format, ...]
    thumbnail: str | None
    media_id: str | None = None
    source_url: str | None = None
    origin: str = ""


def available_formats(info: dict) -> tuple[Format, ...]:
    video: dict[tuple[int, int], dict] = {}
    unknown = None
    separate_audio = None
    muxed_audio = None
    for fmt in info.get("formats") or ():
        if (fmt.get("has_drm") or not fmt.get("url") or not fmt.get("format_id")
                or fmt.get("vcodec") == "images" or fmt.get("protocol") == "mhtml"):
            continue
        if fmt.get("vcodec") == "none" and audio_priority(fmt):
            separate_audio = fmt
        elif audio_priority(fmt) == 2 or (audio_priority(fmt) == 1 and fmt.get("height")):
            muxed_audio = fmt
        unlabeled_x_video = info.get("extractor_key") == "Twitter" and fmt.get("ext") == "mp4"
        if fmt.get("vcodec") == "none" or not (fmt.get("vcodec") or fmt.get("height") or unlabeled_x_video):
            continue
        if fmt.get("height"):
            key = fmt.get("width") or 0, fmt["height"]
            if key not in video or audio_priority(fmt) >= audio_priority(video[key]):
                video[key] = fmt
        else:
            if unknown is None or audio_priority(fmt) >= audio_priority(unknown):
                unknown = fmt
    choices = []
    def describe(fmt, label, resolution=0):
        other_audio = separate_audio if not audio_priority(fmt) else None
        return Format("MP4", label, selector_for(fmt, other_audio is not None), resolution,
                      StreamDetails.from_formats(fmt, other_audio))

    for (width, height), fmt in sorted(video.items(), key=lambda item: (min(x for x in item[0] if x), item[0]), reverse=True):
        size = f"{width} × {height}" if width else f"{height}p"
        choices.append(describe(fmt, f"MP4 · {size}", min(width or height, height)))
    if unknown and not choices:
        choices.append(describe(unknown, "MP4"))
    if audio := separate_audio or muxed_audio:
        choices.append(Format("MP3", "MP3 · 320 kbps", "bestaudio/best[acodec!=none]",
                              source=StreamDetails.from_formats(audio=audio)))
    return tuple(choices)


def audio_priority(fmt: dict) -> int:
    codec = fmt.get("acodec")
    return 0 if codec == "none" else 2 if codec else 1


def exact_format(fmt: dict) -> str:
    fmt_id = str(fmt["format_id"]).replace("\\", "\\\\").replace('"', '\\"')
    return f'best*[format_id="{fmt_id}"]'


def selector_for(fmt: dict, separate_audio: bool) -> str:
    exact = exact_format(fmt)
    if not audio_priority(fmt) and separate_audio:
        return f"{exact}+bestaudio/{exact}"
    return exact


def default_format(formats: tuple[Format, ...], mode: str, height: int) -> Format:
    if mode in ("PRORES", "PROXY"):
        return next((option for option in export_formats(formats, height) if option.mode == mode), formats[0])
    matching = [option for option in formats if option.mode == mode]
    return next(
        (option for option in matching if height == 0 or option.height <= height),
        matching[-1] if matching else formats[0],
    )


def export_formats(formats: tuple[Format, ...], height=0, source: Format | None = None) -> tuple[Format, ...]:
    """Use the chosen source quality for both editing outputs."""
    if not any(option.mode == "MP4" for option in formats):
        return formats
    if source is None or source.mode == "MP3":
        source = default_format(formats, "MP4", height)
    return (*formats, *(Format(mode, EXPORT_LABELS[mode], source.selector, source.height, source.source)
                        for mode in ("PRORES", "PROXY")))


def export_resolution(option: Format) -> tuple[int, int]:
    width, height = option.source.width, option.source.height
    if not width or not height:
        return 0, 0
    if option.mode == "PROXY":
        factor = min(1, PROXY_EDGE / max(width, height))
        return max(2, int(width * factor) // 2 * 2), max(2, int(height * factor) // 2 * 2)
    return width + width % 2, height + height % 2


def editing_bitrates(option: Format) -> tuple[float, float]:
    """Nominal ProRes rate or proxy video VBV limit, plus its audio rate when known."""
    stream = option.source
    if option.mode == "PROXY":
        return PROXY_VBV_KBPS, PROXY_AUDIO_KBPS if stream.audio != "none" else 0
    width, height = export_resolution(option)
    picture = 102_000 * width * height / (1920 * 1080) * stream.fps / 29.97
    return picture, 48 * 24 * stream.channels if stream.audio != "none" else 0


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def share_link(url, platform):
    parts = urlsplit(url)
    if platform == "Instagram":
        return parts.path.startswith("/share/")
    if platform == "X":
        return parts.hostname == "t.co"
    return platform == "TikTok" and (
        parts.hostname in ("vm.tiktok.com", "vt.tiktok.com") or parts.path.startswith("/t/"))


def resolve_share(url, cookies, platform):
    if not share_link(url, platform):
        return url
    unresolved = INSTAGRAM_SHARE_UNRESOLVED if platform == "Instagram" else SHARE_UNRESOLVED
    initial = parse_link(url)
    if not initial or initial[0] != platform:
        raise MediaError(unresolved)
    url = initial[1]

    # Keep redirect validation ahead of each HTTP request, including requests carrying a browser session.
    opener = build_opener(NoRedirect(), HTTPCookieProcessor(cookies))
    visited = set()
    for _ in range(5):
        if url in visited:
            break
        visited.add(url)
        location = None
        for method in ("HEAD", "GET"):
            try:
                request = Request(url, method=method)
                if platform == "TikTok":
                    request.add_header("User-Agent", "facebookexternalhit/1.1")
                with opener.open(request, timeout=5):
                    pass
            except URLHTTPError as exc:
                with exc:
                    if exc.code in (301, 302, 303, 307, 308):
                        location = exc.headers.get("Location")
                        break
                    if exc.code == 429:
                        raise MediaError("The platform blocked the request. Try again later.") from None
                    if exc.code in (404, 410) and method == "GET":
                        raise MediaError("This post is unavailable.") from None
            except (OSError, ValueError):
                raise MediaError("The network request failed. Check your connection.") from None
        if not location:
            break
        try:
            target = urljoin(url, location.strip())
            parts = urlsplit(target)
        except ValueError:
            break
        if (platform == "Instagram" and parts.hostname in ("instagram.com", "www.instagram.com", "m.instagram.com")
                and parts.path.startswith("/accounts/login")):
            raise MediaError("This post requires an accessible browser session.")
        parsed = parse_link(target)
        if not parsed or parsed[0] != platform:
            break
        url = parsed[1]
        if not share_link(url, platform):
            return url
    raise MediaError(unresolved)


def resolve_instagram_share(url, cookies):
    return resolve_share(url, cookies, "Instagram")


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


class XPostExtractor(TwitterIE):
    """Keep the source of each video when yt-dlp flattens a quote into a playlist."""

    @classmethod
    def ie_key(cls):
        return TwitterIE.ie_key()

    def _extract_status(self, twid):
        try:
            status = super()._extract_status(twid)
        except ExtractorError as exc:
            cause = exc.cause
            if self.is_logged_in or not isinstance(cause, HTTPError) or cause.status not in (401, 403):
                raise
            # A public post may still be available through yt-dlp's official embed endpoint.
            if self._selected_api == "syndication" or urlsplit(cause.response.url).hostname == "cdn.syndication.twimg.com":
                raise MediaError(X_GUEST_DENIED) from None
            try:
                status = self._call_syndication_api(twid)
            except ExtractorError:
                # Guest activation can recover independently of the embed service.
                try:
                    status = super()._extract_status(twid)
                except ExtractorError as retry:
                    if not isinstance(retry.cause, HTTPError) or retry.cause.status not in (401, 403):
                        raise
                    raise MediaError(X_GUEST_DENIED) from None
        self.post_status = status
        return status

    def _real_extract(self, url):
        result = super()._real_extract(url)
        status = self.post_status
        quote = status.get("quoted_status") or status.get("quoted_tweet") or {}
        quoted_media = (quote.get("extended_entities") or {}).get("media") or quote.get("mediaDetails") or ()
        quoted_ids = {str(item.get("id_str") or item.get("id")) for item in quoted_media
                      if item.get("type") != "photo"}
        for item in result.get("entries", (result,)):
            if item.get("_type", "video") != "video":
                continue
            if str(item.get("id")) in quoted_ids:
                item["mv_origin"] = "Video in the quoted post"
                if title := quote.get("full_text") or quote.get("text"):
                    item["title"] = title
                item["uploader"] = (quote.get("user") or {}).get("name") or ""
            else:
                item["mv_origin"] = "Video in this post"
        if not self._match_valid_url(url).group("index"):
            quote_id = quote.get("id_str") or status.get("quoted_status_id_str")
            links = []
            if quote_id and not quoted_ids:
                links.append((f"https://x.com/i/web/status/{quote_id}", "Video in the quoted post"))
            links.extend((link.get("expanded_url"), "Video in a linked post")
                         for link in (status.get("entities") or {}).get("urls", ()))
            result["mv_links"] = links
        return result


class PlatformDownloader(yt_dlp.YoutubeDL):
    """Use only the selected platform's browser cookies."""

    def __init__(self, platform, browser, tools, **extra):
        options = engine_options(platform, tools)
        options.update(extra)
        super().__init__(options)
        if platform == "X":
            self.add_info_extractor(XPostExtractor())
        if browser in {"chrome", "edge", "firefox", "brave"}:
            from yt_dlp.cookies import YDLLogger, extract_cookies_from_browser

            try:
                cookies = extract_cookies_from_browser(browser, None, YDLLogger(self))
            except Exception as exc:
                self.close()
                message = str(exc).casefold()
                if isinstance(exc, PermissionError) or "could not copy chrome cookie database" in message:
                    raise MediaError(BROWSER_SESSION_LOCKED) from None
                if platform == "X" and "decrypt" in message:
                    raise MediaError(BROWSER_SESSION_PROTECTED) from None
                raise MediaError("This post requires an accessible browser session.") from None
            for cookie in cookies:
                if host_matches(cookie.domain.lstrip(".").lower(), PLATFORMS[platform]):
                    self.cookiejar.set_cookie(cookie)
            if platform == "X":
                names = {cookie.name for cookie in self.cookiejar.get_cookies_for_url("https://api.x.com/")}
                if not {"auth_token", "ct0"} <= names:
                    self.close()
                    raise MediaError(X_SESSION_MISSING)


def x_post_id(url):
    parsed = parse_link(url) if isinstance(url, str) else None
    if parsed and parsed[0] == "X" and TwitterIE.suitable(parsed[1]):
        return TwitterIE.get_temp_id(parsed[1])
    return None


def x_entries(result):
    if not result:
        return ()
    inherited = {key: result[key] for key in ("extractor", "extractor_key", "webpage_url", "original_url")
                 if key in result}
    return tuple({**inherited, **item} for item in result.get("entries", (result,))
                 if item and item.get("_type", "video") == "video")


def instagram_entries(result):
    if not result:
        return ()
    if "entries" not in result:
        return (result,)
    return tuple(entry for entry in x_entries(result) if entry.get("formats") and entry.get("id"))


def recorded_video(info):
    if not info or "entries" in info:
        raise MediaError("Use a link to a single recorded video.")
    if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
        raise MediaError(LIVE_VIDEO)
    if info.get("has_drm"):
        raise MediaError(PROTECTED_VIDEO)
    return info


def single_item(ydl, url: str, media_id: str | None = None) -> dict:
    if media_id is None:
        info = ydl.extract_info(url, download=False)
    else:
        result = ydl.extract_info(url, download=False, process=False)
        entries = instagram_entries(result) if InstagramIE.suitable(url) else x_entries(result)
        entry = next((item for item in entries if str(item.get("id")) == media_id), None)
        if entry is None:
            raise MediaError("The selected video is no longer available. Analyze the link again.")
        info = ydl.process_ie_result(recorded_video(entry), download=False)
    return recorded_video(info)


def make_preview(info, platform, media_id=None, source_url=None, origin=""):
    formats = available_formats(info)
    if not formats:
        raise MediaError("The selected format is no longer available. Analyze the link again.")
    return Preview(
        str(info.get("title") or "Untitled"), platform,
        str(info.get("uploader") or info.get("channel") or ""),
        info.get("duration"), formats, info.get("thumbnail"),
        media_id, source_url, origin,
    )


def analyze_choices(url: str, platform: str, browser: str, tools: str) -> tuple[Preview, ...]:
    with PlatformDownloader(platform, browser, tools) as ydl:
        source_url = resolve_share(url, ydl.cookiejar, platform)

        def preview(info, media_id=None, source=None, origin=""):
            if not valid_duration(info.get("duration")):
                info["duration"] = probe_video_duration(ydl, info, platform, tools)
            return make_preview(info, platform, media_id, source, origin)

        if platform == "Instagram" and InstagramIE.suitable(source_url):
            # Raw carousel positions include photos. Keep the stable video ID so
            # preview and export can reselect exactly the same item on refresh.
            raw = ydl.extract_info(source_url, download=False, process=False)
            entries = instagram_entries(raw)
            if not entries:
                raise MediaError(NO_VIDEO)
            carousel = "entries" in raw
            if carousel:
                indices = parse_qs(urlsplit(source_url).query).get("img_index", ())
                if len(indices) == 1 and re.fullmatch(r"[1-9][0-9]{0,2}", indices[0]):
                    index = int(indices[0]) - 1
                    if index < len(raw["entries"]):
                        selected = raw["entries"][index]
                        if selected:
                            entries = sorted(entries, key=lambda entry: entry["id"] != selected.get("id"))
            choices = []
            failures = []
            for entry in entries:
                try:
                    info = ydl.process_ie_result(recorded_video(entry), download=False)
                    choices.append(preview(info, str(entry["id"]) if carousel else None,
                                           source_url if carousel or source_url != url else None))
                except (DownloadError, MediaError) as exc:
                    failures.append(exc)
            if not choices:
                raise failures[0]
            return tuple(choices)

        if platform != "X" or not x_post_id(source_url):
            return (preview(single_item(ydl, source_url), source=source_url if source_url != url else None),)

        parts = urlsplit(source_url)
        # A link copied over the video player can point to /video/1 on the same post.
        # Extract the entire post so the quote is still discoverable.
        path = re.sub(r"/(?:video|photo)/[0-9]+/?$", "", parts.path)
        source_url = urlunsplit(parts._replace(path=path))
        ydl.params["ignore_no_formats_error"] = True  # A post without media can still link to a video.
        result = ydl.extract_info(source_url, download=False, process=False)
        if not result:
            raise MediaError(NO_VIDEO)
        choices = {}
        failures = []

        def add_entries(raw, source, origin=""):
            for entry in x_entries(raw):
                media_id = str(entry.get("id") or "")
                if not media_id or media_id in choices or not entry.get("formats"):
                    continue
                label = origin or entry.get("mv_origin") or "Video in this post"
                try:
                    info = ydl.process_ie_result(recorded_video(entry), download=False)
                    choices[media_id] = make_preview(info, platform, media_id, source, label)
                except (DownloadError, MediaError) as exc:
                    failures.append(exc)

        add_entries(result, source_url)
        def related_links(raw):
            links = list(raw.get("mv_links", ()))
            if raw.get("_type") in ("url", "url_transparent"):
                links.append((raw.get("url"), "Video in a linked post"))
            return links

        links = related_links(result)
        visited_posts = {x_post_id(source_url)}
        for link, origin in links:
            if len(visited_posts) >= 5:
                break
            status_id = x_post_id(link)
            if not status_id or status_id in visited_posts:
                continue
            visited_posts.add(status_id)
            source = parse_link(link)[1]
            try:
                related = ydl.extract_info(source, download=False, process=False)
                add_entries(related, source, origin)
                if related:
                    links.extend(related_links(related))
            except (DownloadError, MediaError) as exc:
                failures.append(exc)
        if choices:
            return tuple(choices.values())
        if failures:
            raise failures[0]
        raise MediaError(NO_VIDEO)


def analyze(url: str, platform: str, browser: str, tools: str) -> Preview:
    return analyze_choices(url, platform, browser, tools)[0]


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
    clip: ClipRange | None = None
    fragment: int | None = None
    batch: FragmentBatch | None = None
    proxy_output: Path | None = None


@dataclass(frozen=True)
class DownloadedSource:
    video: Path
    audio: Path | None


class FragmentBatch:
    """Keep one working source until all pending exports in this selection settle."""

    def __init__(self, total):
        self.total = total
        self.source: DownloadedSource | None = None
        self.temporary: tempfile.TemporaryDirectory | None = None
        self.lock = Lock()

    def get_source(self, job, update, location):
        with self.lock:
            if self.source is None:
                temporary = tempfile.TemporaryDirectory(prefix=".mediavault-", dir=job.folder)
                try:
                    self.source = download_source(job, update, location, Path(temporary.name), encode=True)
                except BaseException:
                    temporary.cleanup()
                    raise
                self.temporary = temporary
            return self.source

    def close(self):
        with self.lock:
            if self.temporary is not None:
                self.temporary.cleanup()
            self.temporary = self.source = None


class FinalPath(PostProcessor):
    def __init__(self):
        super().__init__()
        self.path: Path | None = None
        self.formats: set[str] = set()

    def run(self, info):
        self.path = Path(info["filepath"])
        self.formats = {fmt.get("format_id") for fmt in info.get("requested_formats") or (info,)}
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


def publish_pair(master, proxy, folder, cancel):
    """Use the same collision suffix for linked master/proxy names."""
    for attempt in range(20):
        suffix = "" if attempt == 0 else f" [{uuid4().hex[:8]}]"
        targets = (folder / f"{master.stem}{suffix}{master.suffix}",
                   folder / f"{master.stem}{suffix} [proxy]{proxy.suffix}")
        published = []
        try:
            for source, target in zip((master, proxy), targets):
                if cancel.is_set():
                    raise Cancelled
                if os.name == "nt":
                    source.rename(target)
                else:
                    target.hardlink_to(source)
                published.append((source, target))
            return targets
        except BaseException as exc:
            for source, target in reversed(published):
                if os.name == "nt":
                    target.rename(source)
                else:
                    target.unlink()
            if not isinstance(exc, FileExistsError):
                raise
    raise MediaError("A file operation failed. Check the destination and free space.")


def run_clip_ffmpeg(args, cancel: Event, timeout: float | None = None, stdout=subprocess.DEVNULL) -> None:
    if cancel.is_set():
        raise Cancelled
    deadline = None if timeout is None else time.monotonic() + timeout
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=stdout,
                          stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        while process.poll() is None:
            if cancel.wait(.08):
                process.kill()
                raise Cancelled
            if deadline is not None and time.monotonic() >= deadline:
                process.kill()
                raise MediaError("Could not load a preview frame.")
        if cancel.is_set():
            raise Cancelled
        if process.returncode:
            raise MediaError("FFmpeg could not process this file.")


def has_audio(path: Path, probe: Path, verify_packets=False) -> bool:
    probe_options = (["-read_intervals", "%+#800", "-count_packets", "-show_entries", "stream=nb_read_packets"]
                     if verify_packets else ["-show_entries", "stream=index"])
    try:
        result = subprocess.run(
            [str(probe), "-v", "error", "-select_streams", "a:0", *probe_options,
             "-of", "csv=p=0", str(path)], stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise MediaError("FFmpeg could not process this file.") from None
    value = result.stdout.strip()
    return (value.isdigit() and int(value) > 0) if verify_packets else bool(value)


def recover_clip_audio(ydl, info, staging: Path, final: FinalPath, probe: Path, check_cancel) -> Path | None:
    """Find an audio rendition even when the audio is only offered inside a lower-quality video."""
    candidates = {}
    for fmt in reversed(info.get("formats") or ()):
        if not fmt.get("url") or not fmt.get("format_id") or fmt["format_id"] in final.formats or fmt.get("has_drm"):
            continue
        priority = audio_priority(fmt)
        if priority:
            rank = (priority, fmt.get("vcodec") == "none", fmt.get("protocol") in ("https", "http"))
            candidates.setdefault(rank, fmt)
    for index, rank in enumerate(sorted(candidates, reverse=True)):
        check_cancel()
        final.path = None
        ydl.params["outtmpl"] = {"default": str(staging).replace("%", "%%") + f"/audio-{index}.%(ext)s"}
        ydl.format_selector = ydl.build_format_selector(exact_format(candidates[rank]))
        try:
            ydl.process_video_result(copy.deepcopy(info), download=True)
        except yt_dlp.utils.DownloadError:
            check_cancel()
            continue
        path = final.path
        if path is not None and path.resolve().parent == staging.resolve() and path.is_file() and has_audio(path, probe):
            return path
    return None


def encode_output(source: DownloadedSource, job: Job, ffmpeg: Path, output: Path, mode: str) -> Path:
    clip = job.clip
    seek = ["-ss", f"{clip.start:.3f}"] if clip else []
    args = [str(ffmpeg), "-nostdin", "-v", "error", "-n", *seek, "-i", str(source.video)]
    separate = source.audio is not None and source.audio != source.video
    if separate:
        args += [*seek, "-i", str(source.audio)]
    if clip:
        args += ["-t", f"{clip.end - clip.start:.3f}"]
    audio_map = "1:a:0" if separate else "0:a:0"
    if mode == "MP3":
        args += ["-map", audio_map, "-vn", "-c:a", "libmp3lame", "-b:a", "320k"]
    else:
        args += ["-map", "0:v:0"]
        if source.audio is not None:
            args += ["-map", audio_map]
        if mode == "PRORES":
            args += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "prores_ks", "-profile:v", "1",
                     "-pix_fmt", "yuv422p10le", "-c:a", "pcm_s24le", "-ar", "48000"]
        elif mode == "PROXY":
            scale = f"scale=w='max(2,trunc(iw*min(1,{PROXY_EDGE}/max(iw,ih))/2)*2)':"
            scale += f"h='max(2,trunc(ih*min(1,{PROXY_EDGE}/max(iw,ih))/2)*2)'"
            args += ["-vf", scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                     "-maxrate", f"{PROXY_VBV_KBPS}k", "-bufsize", f"{2 * PROXY_VBV_KBPS}k",
                     "-c:a", "aac", "-b:a", f"{PROXY_AUDIO_KBPS}k", "-ar", "48000"]
        else:
            args += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                     "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                     "-c:a", "aac", "-b:a", "256k"]
        args += ["-movflags", "+faststart"]
    run_clip_ffmpeg([*args, str(output)], job.cancel)
    if not output.is_file() or not output.stat().st_size:
        raise MediaError("FFmpeg could not process this file.")
    return output


def seek_input(ydl, info):
    url = info.get("url") or ""
    if info.get("protocol") not in {"http", "https", "m3u8", "m3u8_native"} or not url.startswith(("https://", "http://")):
        return None
    args = ["-protocol_whitelist", "http,https,tcp,tls,crypto", "-rw_timeout", "3500000"]
    headers = "".join(f"{key}: {value}\r\n" for key, value in (info.get("http_headers") or {}).items()
                      if key.lower() != "cookie" and not any(c in str(key) + str(value) for c in "\r\n"))
    if headers:
        args += ["-headers", headers]
    cookies = ydl.cookiejar.get_cookies_for_url(url)
    if cookies:
        args += ["-cookies", "".join(f"{cookie.name}={cookie.value}; path={cookie.path}; domain={cookie.domain};\r\n"
                                     for cookie in cookies)]
    return args, url


def valid_duration(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def preview_renditions(info, platform):
    """Rank preview-friendly streams independently of the export format."""
    formats = []
    for fmt in info.get("formats") or ():
        codec = fmt.get("vcodec") or ""
        if not fmt.get("format_id") or not fmt.get("url") or fmt.get("has_drm") or codec in ("none", "images"):
            continue
        if not (codec or fmt.get("height") or fmt.get("ext") in ("mp4", "webm", "mov")):
            continue
        formats.append(fmt)

    def rank(fmt):
        height = fmt.get("height") or 0
        short_side = min(height, fmt.get("width") or height)
        codec = fmt.get("vcodec") or ""
        protocol = fmt.get("protocol") or ""
        return (protocol not in ("http", "https", "m3u8", "m3u8_native"), short_side > 540,
                not codec.startswith(("avc1", "h264")) and fmt.get("ext") != "mp4",
                not codec.startswith(("avc1", "h264")) and bool(codec),
                (not protocol.startswith("m3u8")) if platform == "YouTube" else (not protocol.startswith("http")),
                abs((short_side or 480) - 360), fmt.get("filesize") or fmt.get("filesize_approx") or 0)

    return sorted(formats, key=rank)


def probe_video_duration(ydl, info, platform, tools):
    # Instagram sometimes returns MP4 renditions without a video_duration field.
    location = find_ffmpeg(tools)
    if not location:
        return None
    ffprobe = executable_in(location, "ffprobe")
    for fmt in preview_renditions(info, platform)[:3]:
        source = seek_input(ydl, fmt)
        if source is None:
            continue
        args, url = source
        try:
            completed = subprocess.run(
                [str(ffprobe), "-v", "error", *args, "-show_entries", "format=duration", "-of",
                 "default=noprint_wrappers=1:nokey=1", url], stdin=subprocess.DEVNULL,
                capture_output=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
            )
            duration = float(completed.stdout.strip())
            if valid_duration(duration):
                return duration
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return None


def audio_waveform(url, preview, browser, tools, cancel):
    """Measure timestamped audio peaks without storing the source audio."""
    location = find_ffmpeg(tools)
    if not location:
        raise MediaError("Install FFmpeg and FFprobe together, then check Settings.")
    ffmpeg = executable_in(location, "ffmpeg")
    bins = max(64, min(2400, round(preview.duration * 90)))
    sample_rate = 8000
    window = max(1, math.ceil(preview.duration / bins * sample_rate))
    measurements = (f"aresample={sample_rate},asetnsamples=n={window}:p=0,"
                    "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
                    "ametadata=mode=print:key=lavfi.astats.Overall.Peak_level:file=-")
    with PlatformDownloader(preview.platform, browser, tools, format="bestaudio/best[acodec!=?none]",
                            ignore_no_formats_error=True) as ydl:
        if cancel.is_set():
            raise Cancelled
        info = single_item(ydl, url, preview.media_id)
        if not any(audio_priority(fmt) and not fmt.get("has_drm") for fmt in info.get("formats", ())):
            return ()
        source = seek_input(ydl, info)
        if source is None or info.get("acodec") == "none":
            raise MediaError("Waveform unavailable")
        input_args, stream = source
        peaks = [0.0] * bins
        found = False
        with tempfile.TemporaryFile() as output:
            args = [str(ffmpeg), "-nostdin", "-v", "error", *input_args]
            if offset := info.get("section_start"):
                args += ["-ss", str(offset)]
            args += ["-i", stream, "-map", "0:a:0", "-vn", "-t", str(preview.duration),
                     "-af", measurements, "-f", "null", "-"]
            run_clip_ffmpeg(args, cancel, timeout=90, stdout=output)
            output.seek(0)
            position = 0
            for line in output:
                if b"pts_time:" in line:
                    seconds = float(line.split(b"pts_time:", 1)[1])
                    position = min(bins - 1, max(0, round(seconds * bins / preview.duration)))
                elif line.startswith(b"lavfi.astats.Overall.Peak_level="):
                    db = float(line.split(b"=", 1)[1])
                    if db <= 0:
                        peaks[position] = max(peaks[position], 10 ** (db / 20))
                    elif math.isfinite(db):
                        peaks[position] = 1.0
                    found = True
        if not found:
            raise MediaError("Waveform unavailable")
        return tuple(peaks)


def preview_frames(url, preview, browser, tools, cancel, requests):
    """Try different source renditions before caching one small video for local seeks."""
    location = find_ffmpeg(tools)
    if not location:
        raise MediaError("Install FFmpeg and FFprobe together, then check Settings.")
    if not valid_duration(preview.duration):
        raise MediaError("Could not load a preview frame.")
    with tempfile.TemporaryDirectory(prefix="mediavault-preview-") as directory:
        staging = Path(directory)
        ffmpeg = executable_in(location, "ffmpeg")
        limit = 32 * 1024 * 1024
        final = FinalPath()

        def check_sample(progress):
            if cancel.is_set():
                raise Cancelled
            if max(progress.get("downloaded_bytes") or 0, progress.get("total_bytes") or 0) > limit:
                raise MediaError("Could not load a preview frame.")

        options = dict(
            format="best*[vcodec!=?none]",
            outtmpl=str(staging).replace("%", "%%") + "/sample.%(ext)s",
            progress_hooks=[check_sample], postprocessor_hooks=[check_sample],
            max_filesize=limit, retries=0, fragment_retries=0, socket_timeout=5,
            noprogress=True, fixup="never",
        )
        with PlatformDownloader(preview.platform, browser, tools, **options) as ydl:
            check_sample({})
            info = single_item(ydl, url, preview.media_id)
            formats = preview_renditions(info, preview.platform)
            remote = [(fmt, source) for fmt in formats if (source := seek_input(ydl, fmt)) is not None]
            # Keep protocol and codec alternatives in the retry set, even for posts with many resolutions.
            direct = {}
            for fmt, source in remote:
                codec = (fmt.get("vcodec") or "").split(".")[0]
                direct.setdefault((fmt.get("protocol"), codec), source)
            sources = list(direct.values())[:6]
            cached = None
            attempted_cache = False
            offset = info.get("section_start") or 0
            ydl.add_post_processor(final, when="after_move")

            def cache_video():
                candidates = [fmt for fmt in formats if fmt.get("protocol") in ("http", "https")
                              and (fmt.get("filesize") or fmt.get("filesize_approx") or 0) <= limit]
                candidates.sort(key=lambda fmt: fmt.get("filesize") or fmt.get("filesize_approx") or limit)
                for fmt in candidates[:3]:
                    check_sample({})
                    final.path = None
                    ydl.format_selector = ydl.build_format_selector(exact_format(fmt))
                    try:
                        ydl.process_video_result(copy.deepcopy(info), download=True)
                        path = final.path
                        if path and path.resolve().parent == staging.resolve() and path.is_file():
                            if 0 < path.stat().st_size <= limit:
                                return path
                    except (DownloadError, ExtractorError, MediaError, OSError):
                        check_sample({})
                    for leftover in staging.iterdir():
                        leftover.unlink(missing_ok=True)
                return None

            def read_frame(source, position, size):
                args, stream = source
                width, height = size
                path = staging / "frame.png"
                seek = max(0, min(position, preview.duration - .08)) + offset
                try:
                    run_clip_ffmpeg([str(ffmpeg), "-nostdin", "-v", "error", "-y", *args,
                                     "-ss", str(seek), "-i", stream, "-map", "0:v:0", "-frames:v", "1",
                                     "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease", str(path)],
                                    cancel, timeout=6)
                    with Image.open(path) as image:
                        return image.convert("RGB")
                except (MediaError, OSError):
                    return None
                finally:
                    path.unlink(missing_ok=True)

            for position, deliver, *size in requests:
                check_sample({})
                size = size[0] if size else (640, 360)
                picture = read_frame(([], str(cached)), position, size) if cached else None
                if picture is None:
                    for index, source in enumerate(sources):
                        picture = read_frame(source, position, size)
                        if picture is not None:
                            sources.insert(0, sources.pop(index))
                            break
                if picture is None and not attempted_cache:
                    attempted_cache = True
                    cached = cache_video()
                    if cached:
                        picture = read_frame(([], str(cached)), position, size)
                deliver(picture)


def download_source(job, update, location, staging, encode):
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
            state = FETCHING_SOURCE if job.batch or job.format.mode in ("PRORES", "PROXY") else "Downloading"
            update(state, min(fraction, 0.99) if total else None, data.get("speed") or 0)
            last_update = now

    def processing(data):
        check_cancel()
        if data.get("status") == "started":
            update("Processing", None, 0)

    options = dict(
        format=job.format.selector, outtmpl={
            "default": str(staging).replace("%", "%%") + "/%(title).140B [%(id)s].%(ext)s"
        },
        progress_hooks=[progress], postprocessor_hooks=[processing],
        windowsfilenames=os.name == "nt", overwrites=False,
        concurrent_fragment_downloads=4, skip_unavailable_fragments=False,
    )
    if job.format.mode == "MP3" and not encode:
        options["postprocessors"] = [dict(key="FFmpegExtractAudio", preferredcodec="mp3", preferredquality="320")]
    elif job.format.mode != "MP3":
        options["merge_output_format"] = "mp4" if job.format.mode == "MP4" else "mkv"
        if not encode:
            options["postprocessors"] = [dict(key="FFmpegVideoRemuxer", preferedformat="mp4")]
    final = FinalPath()
    audio = None
    probe = executable_in(location, "ffprobe")
    try:
        with PlatformDownloader(job.preview.platform, job.browser, job.tools, **options) as ydl:
            info = single_item(ydl, job.url, job.preview.media_id)
            check_cancel()
            ydl.add_post_processor(final, when="after_move")
            ydl.process_video_result(copy.deepcopy(info) if encode else info, download=True)
            check_cancel()
            source = final.path
            if source is None or source.resolve().parent != staging.resolve() or not source.is_file():
                raise MediaError("FFmpeg could not process this file.")
            if encode and has_audio(source, probe):
                audio = source
            elif encode and job.format.mode != "MP3":
                known_audio = any(fmt.get("url") and not fmt.get("has_drm") and audio_priority(fmt) == 2
                                  for fmt in info.get("formats") or ())
                audio = recover_clip_audio(ydl, info, staging, final, probe, check_cancel)
                if audio is None and known_audio:
                    raise MediaError("Could not preserve the source audio. Try another format.")
    except Exception:
        check_cancel()
        raise
    check_cancel()
    return DownloadedSource(source, audio)


def download(job: Job, update: Callable[[str, float | None, float], None]) -> Path:
    if job.cancel.is_set():
        raise Cancelled
    location = find_ffmpeg(job.tools)
    if not location:
        raise MediaError("Install FFmpeg and FFprobe together, then check Settings.")
    if job.clip and not job.clip.valid(job.preview.duration):
        raise MediaError("Choose a valid start and end inside the video.")
    job.folder.mkdir(parents=True, exist_ok=True)
    encode = job.clip is not None or job.format.mode in ("PRORES", "PROXY")
    with tempfile.TemporaryDirectory(prefix=".mediavault-", dir=job.folder) as temporary:
        staging = Path(temporary)
        source = (job.batch.get_source(job, update, location) if job.batch else
                  download_source(job, update, location, staging, encode))
        if job.cancel.is_set():
            raise Cancelled
        if not encode:
            if source.video.suffix.lower() != "." + job.format.extension:
                raise MediaError("FFmpeg could not process this file.")
            return publish_file(source.video, job.folder)

        update(EXPORTING if job.batch or job.format.mode in ("PRORES", "PROXY") else "Processing", None, 0)
        suffix = f" [clip {job.fragment:02d}]" if job.fragment is not None else " [clip]" if job.clip else ""
        stem = source.video.stem + suffix
        output = staging / f"{stem}{' [proxy]' if job.format.mode == 'PROXY' else ''}.{job.format.extension}"
        # A full-length transcode still needs an output path distinct from the original.
        export_directory = staging / "export"
        export_directory.mkdir()
        output = export_directory / output.name
        ffmpeg = executable_in(location, "ffmpeg")
        probe = executable_in(location, "ffprobe")
        encode_output(source, job, ffmpeg, output, job.format.mode)
        if source.audio is not None and not has_audio(output, probe, verify_packets=True):
            raise MediaError("The chosen fragment contains no audio track.")
        if job.format.mode == "PRORES" and job.format.additional_proxy:
            update("Exporting proxy", None, 0)
            proxy = export_directory / f"{stem} [proxy].mp4"
            encode_output(source, job, ffmpeg, proxy, "PROXY")
            if source.audio is not None and not has_audio(proxy, probe, verify_packets=True):
                raise MediaError("The chosen fragment contains no audio track.")
            output, job.proxy_output = publish_pair(output, proxy, job.folder, job.cancel)
            return output
        if job.cancel.is_set():
            raise Cancelled
        return publish_file(output, job.folder)
