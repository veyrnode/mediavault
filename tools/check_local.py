"""Verify the download and FFmpeg pipeline with a silent, locally generated fixture."""

import functools
import http.server
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import (Cancelled, Job, LocalStore, PlatformDownloader, Preview, available_formats,
                  default_format, download, find_binary, parse_link)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def verify(root):
    binary = find_binary("ffmpeg")
    probe = find_binary("ffprobe")
    assert binary and probe
    subprocess.run([
        str(binary), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=24",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1",
        "-c:v", "libx264", "-c:a", "aac", str(root / "fixture.mp4")
    ], check=True)
    with http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(QuietHandler, directory=root)
    ) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            verify_pipeline(root, server.server_port, probe)
        finally:
            server.shutdown()
            thread.join()


def verify_pipeline(root, port, probe):
    assert parse_link("youtu.be/example")[0] == "YouTube"
    assert parse_link("https://x.com/name/status/1")[0] == "X"
    assert parse_link("https://www.instagram.com/reel/1")[0] == "Instagram"
    assert parse_link("https://vm.tiktok.com/123")[0] == "TikTok"
    for bad in ("file:///sample", "https://youtube.com.evil/watch", "https://[bad", "https://x.com@evil/1"):
        assert parse_link(bad) is None

    media_url = f"http://127.0.0.1:{port}/fixture.mp4"
    formats = [dict(format_id="local", url=media_url, ext="mp4", width=320, height=180,
                    vcodec="h264", acodec="aac")]
    preview = Preview("Authorized fixture", "YouTube", "", 1, available_formats(dict(formats=formats)), None)
    assert [option.mode for option in preview.formats] == ["MP4", "MP3"]
    assert not available_formats(dict(formats=[dict(formats[0], has_drm=True)]))
    store = LocalStore(root / "state")
    store.settings["language"] = "es"
    destination = root / "files % test"

    def extract(ydl, url, download=False):
        return ydl.process_video_result(dict(
            id="fixture", title=preview.title, extractor="local", extractor_key="Local",
            webpage_url=url, formats=[dict(item) for item in formats],
        ), download=download)

    with patch.object(PlatformDownloader, "extract_info", extract):
        jobs = []
        for mode, codec in (("MP4", "h264"), ("MP3", "mp3"), ("MP4", "h264")):
            job = Job(mode, "https://youtu.be/example", preview, default_format(preview.formats, mode, 1080),
                      destination, "", "", threading.Event())
            output = download(job, lambda *_: None)
            jobs.append(output)
            result = subprocess.check_output(
                [str(probe), "-v", "error", "-show_entries", "stream=codec_name", str(output)], text=True
            )
            assert f"codec_name={codec}" in result
            store.record(preview.title, output, preview.platform, mode)
        assert len(set(jobs)) == 3
        job.cancel.set()
        try:
            download(job, lambda *_: None)
        except Cancelled:
            pass
        else:
            raise AssertionError("Cancelled work continued")
        job.cancel.clear()
        try:
            download(job, lambda *_: job.cancel.set())
        except Cancelled:
            pass
        else:
            raise AssertionError("Active work ignored cancellation")
    assert len(list(destination.iterdir())) == 3
    restored = LocalStore(store.directory)
    assert restored.settings["language"] == "es" and len(restored.library) == 3
    assert "youtu.be" not in store.path.read_text(encoding="utf-8")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mediavault-test-") as directory:
        verify(Path(directory))
    print("Link validation, MP4, silent MP3, cancellation, collision handling and local persistence OK")
