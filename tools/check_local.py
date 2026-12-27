"""Verify the download and FFmpeg pipeline with locally generated fixtures."""

import array
import functools
import http.server
import io
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError as URLHTTPError
from urllib.parse import urlsplit

from yt_dlp.extractor.twitter import TwitterIE
from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import HTTPError
from yt_dlp.utils import DownloadError, ExtractorError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import (BROWSER_SESSION_LOCKED, BROWSER_SESSION_PROTECTED, INSTAGRAM_SHARE_UNRESOLVED,
                  X_GUEST_DENIED, Cancelled, ClipRange,
                  ExportProfile, FragmentBatch, Job, LocalStore, MediaError, PlatformDownloader, Preview, analyze_choices,
                  audio_waveform, available_formats, default_format, download, download_source, find_binary, parse_link,
                  parse_timecode, preview_frames, resolve_instagram_share, resolve_share, single_item,
                  error_key, LIVE_VIDEO, NO_VIDEO, PROTECTED_VIDEO, SHARE_UNRESOLVED)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/forbidden.mp4":
            self.send_error(403)
            return
        super().do_GET()


def verify(root):
    binary = find_binary("ffmpeg")
    probe = find_binary("ffprobe")
    assert binary and probe
    subprocess.run([
        str(binary), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=24",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1",
        "-c:v", "libx264", "-c:a", "aac", str(root / "fixture.mp4")
    ], check=True)
    subprocess.run([
        str(binary), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=24:d=2",
        "-c:v", "libx264", str(root / "video-only.mp4")
    ], check=True)
    subprocess.run([
        str(binary), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=24:d=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
        "-c:v", "libx264", "-c:a", "aac", str(root / "video-audio.mp4")
    ], check=True)
    subprocess.run([
        str(binary), "-v", "error", "-i", str(root / "video-audio.mp4"),
        "-map", "0:a:0", "-c", "copy", str(root / "audio.m4a")
    ], check=True)
    subprocess.run([
        str(binary), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(root / "editing.mp4"),
    ], check=True)
    with http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(QuietHandler, directory=root)
    ) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            verify_pipeline(root, server.server_port, probe)
            verify_preview_recovery(server.server_port)
            verify_editing_exports(root, server.server_port, probe)
            verify_trim_audio(root, server.server_port, binary, probe)
            verify_x_quotes(root, server.server_port, probe)
        finally:
            server.shutdown()
            thread.join()


def verify_pipeline(root, port, probe):
    assert parse_link("youtu.be/YE7VzlLtp-4")[0] == "YouTube"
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
        job.cancel.clear()
        clip = ClipRange(parse_timecode("00:00.250"), parse_timecode("0,750"))
        for mode, codec in (("MP4", "h264"), ("MP3", "mp3")):
            job = Job(mode, "https://youtu.be/example", preview,
                      default_format(preview.formats, mode, 1080), destination, "", "", threading.Event(), clip=clip)
            output = download(job, lambda *_: None)
            result = subprocess.check_output(
                [str(probe), "-v", "error", "-show_entries", "stream=codec_name:format=duration", str(output)],
                text=True,
            )
            duration = float(next(line.split("=")[1] for line in result.splitlines() if line.startswith("duration=")))
            assert f"codec_name={codec}" in result and abs(duration - .5) < .09, result
            assert "[clip]" in output.name
        batch_folder = root / "batch"
        for index, span in enumerate((ClipRange(.12, .37), ClipRange(.42, .90)), 1):
            job = Job(f"fragment-{index}", "https://youtu.be/example", preview, preview.formats[0],
                      batch_folder, "", "", threading.Event(), clip=span, fragment=index)
            output = download(job, lambda *_: None)
            assert output.name.endswith(f"[clip {index:02d}].mp4")
            length = subprocess.check_output([
                str(probe), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(output),
            ], text=True).strip()
            assert abs(float(length) - (span.end - span.start)) < .09
        frames = []
        process_video_result = PlatformDownloader.process_video_result

        def verify_direct(ydl, info, download=False):
            assert not download, "Direct preview should avoid downloading and transcoding a sample clip"
            return process_video_result(ydl, info, download=False)

        requests = ((.25, frames.append), (.65, frames.append))
        with patch.object(PlatformDownloader, "process_video_result", verify_direct):
            preview_frames("https://youtu.be/example", preview, "", "", threading.Event(), requests)
        assert len(frames) == 2 and all(frame is not None and frame.width == 640 for frame in frames), frames
        frames.clear()
        with patch("core.seek_input", return_value=None):
            preview_frames("https://youtu.be/example", preview, "", "", threading.Event(), requests[:1])
        assert len(frames) == 1 and frames[0] is not None
    assert len(list(destination.iterdir())) == 5
    store.profiles["b-roll"] = ExportProfile("B-roll", "MP4", 1080, str(destination))
    store.save()
    restored = LocalStore(store.directory)
    assert restored.settings["language"] == "es" and len(restored.library) == 3
    assert restored.profiles == store.profiles
    assert "youtu.be" not in store.path.read_text(encoding="utf-8")


def verify_preview_recovery(port):
    base = f"http://127.0.0.1:{port}"
    good = dict(url=f"{base}/fixture.mp4", format_id="good", ext="mp4", width=320, height=180,
                vcodec="vp9", acodec="aac")
    bad = dict(good, url=f"{base}/forbidden.mp4", format_id="bad", vcodec="avc1.4D401E")
    url = "https://www.instagram.com/reel/fixture/"

    def extract(ydl, url, download=False, process=True):
        info = dict(
            id="fixture-reel", title="Missing duration", extractor="local", extractor_key="Local",
            webpage_url=url, formats=[dict(bad), dict(good)],
        )
        return ydl.process_video_result(info, download=download) if process else info

    from core import run_clip_ffmpeg

    attempts = []

    def tracked_ffmpeg(args, cancel, **kwargs):
        attempts.append(urlsplit(args[args.index("-i") + 1]).path)
        return run_clip_ffmpeg(args, cancel, **kwargs)

    with patch.object(PlatformDownloader, "extract_info", extract):
        preview, = analyze_choices(url, "Instagram", "", "")
        assert abs(preview.duration - 1.0) < .05
        frames = []
        with patch("core.run_clip_ffmpeg", tracked_ffmpeg):
            preview_frames(url, preview, "", "", threading.Event(),
                           ((.15, frames.append), (.4, frames.append, (192, 108))))
        assert [frame.size for frame in frames] == [(640, 360), (192, 108)]
        assert attempts == ["/forbidden.mp4", "/fixture.mp4", "/fixture.mp4"], attempts


def verify_instagram_share():
    short = "https://www.instagram.com/share/reel/FixtureCode"
    canonical = "https://www.instagram.com/reel/FixturePost/?img_index=2"

    def redirect(path, status=302):
        return URLHTTPError(short, status, "fixture", {"Location": path}, io.BytesIO())

    def redirect_to(location):
        def open_request(*args, **kwargs):
            raise redirect(location)
        return open_request

    def extract(ydl, url, download=False, process=True):
        assert url == canonical
        info = dict(
            id="fixture-reel", title="Shared reel", extractor="local", extractor_key="Local",
            webpage_url=url, duration=2, formats=[dict(format_id="local", url="https://cdninstagram.com/test.mp4",
                                                     ext="mp4", width=320, height=180, vcodec="h264")],
        )
        return ydl.process_video_result(info, download=download) if process else info

    with patch("core.build_opener") as make_opener, patch.object(PlatformDownloader, "extract_info", extract):
        opener = make_opener.return_value
        opener.open.side_effect = [redirect("", status=405), redirect("/reel/FixturePost/?img_index=2")]
        preview, = analyze_choices(short, "Instagram", "", "")
        assert preview.source_url == canonical
        assert [call.args[0].get_method() for call in opener.open.call_args_list] == ["HEAD", "GET"]

    for location, message in (("//example.test/reel/FixturePost/", INSTAGRAM_SHARE_UNRESOLVED),
                              ("/accounts/login/?next=/reel/FixturePost/", "This post requires an accessible browser session."),
                              (short, INSTAGRAM_SHARE_UNRESOLVED)):
        with patch("core.build_opener") as make_opener:
            opener = make_opener.return_value
            opener.open.side_effect = redirect_to(location)
            try:
                resolve_instagram_share(short, None)
            except MediaError as exc:
                assert str(exc) == message
            else:
                raise AssertionError("Expected an invalid or inaccessible Instagram destination")
            opener.open.assert_called_once()


def verify_editing_exports(root, port, probe):
    from dataclasses import replace

    url = "https://youtu.be/editing"
    media = dict(format_id="local", url=f"http://127.0.0.1:{port}/editing.mp4", ext="mp4", width=1280,
                 height=720, fps=25, vcodec="h264", acodec="aac", asr=44100, audio_channels=1)

    def extract(ydl, url, download=False):
        return ydl.process_video_result(dict(
            id="editing", title="Editing fixture", extractor="local", extractor_key="Local",
            webpage_url=url, duration=2, formats=[dict(media)],
        ), download=download)

    def streams(path):
        data = subprocess.check_output([str(probe), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
        info = json.loads(data)
        return (*info["streams"], float(info["format"]["duration"]))

    destination = root / "editing output"
    batch = FragmentBatch(2)
    with patch.object(PlatformDownloader, "extract_info", extract), patch("core.download_source", wraps=download_source) as fetch:
        preview, = analyze_choices(url, "YouTube", "", "")
        option = replace(default_format(preview.formats, "PRORES", 0), additional_proxy=True)
        jobs = [Job(str(index), url, preview, option, destination, "", "", threading.Event(),
                    clip=clip, fragment=index, batch=batch)
                for index, clip in enumerate((ClipRange(.12, .68), ClipRange(.72, 1.48)), 1)]
        try:
            for job in jobs:
                stages = []
                if job.fragment == 2:
                    # A cancelled encode must leave the reusable source and earlier outputs intact.
                    job.cancel.set()
                    try:
                        download(job, lambda *_: None)
                    except Cancelled:
                        assert batch.source.video.is_file()
                    else:
                        raise AssertionError("Expected the fragment export to stop")
                    finally:
                        job.cancel.clear()
                exported = download(job, lambda stage, *_: stages.append(stage))
                master, audio, seconds = streams(exported)
                assert exported.suffix == ".mov" and master["codec_tag_string"] == "apcs"
                assert master["codec_name"] == "prores" and master["pix_fmt"] == "yuv422p10le"
                assert master["width"] == 1280 and master["height"] == 720
                assert audio["codec_name"] == "pcm_s24le" and audio["sample_rate"] == "48000"
                assert job.proxy_output.name == exported.stem + " [proxy].mp4"
                proxy, audio, proxy_seconds = streams(job.proxy_output)
                assert proxy["codec_name"] == "h264" and proxy["pix_fmt"] == "yuv420p" and proxy["width"] == 720
                assert audio["codec_name"] == "aac" and audio["sample_rate"] == "48000"
                assert abs(seconds - (job.clip.end - job.clip.start)) < .07 and abs(seconds - proxy_seconds) < .07
                assert stages[-2:] == ["Exporting", "Exporting proxy"]
            assert fetch.call_count == 1
            independent = Job("proxy", url, preview, default_format(preview.formats, "PROXY", 0),
                              destination, "", "", threading.Event())
            standalone = download(independent, lambda *_: None)
            assert streams(standalone)[0]["codec_name"] == "h264" and standalone.name.endswith(" [proxy].mp4")
        finally:
            batch.close()
    assert not list(destination.glob(".mediavault-*"))

    store = LocalStore(root / "editing state")
    store.profiles["editing"] = ExportProfile("Editing", "PRORES", 1080, str(destination))
    store.profiles["proxies"] = ExportProfile("Proxies", "PROXY", 0, str(destination))
    store.save()
    assert LocalStore(store.directory).profiles == store.profiles


def verify_trim_audio(root, port, ffmpeg, probe):
    base = f"http://127.0.0.1:{port}"
    video = dict(format_id="hls-720", url=f"{base}/video-only.mp4", ext="mp4", width=640,
                 height=360, vcodec="h264", acodec=None)
    muxed = dict(format_id="http-320", url=f"{base}/video-audio.mp4", ext="mp4",
                 width=320, height=180)
    separate = dict(format_id="hls-audio", url=f"{base}/audio.m4a", ext="m4a",
                    vcodec="none", acodec="aac")
    duplicate = dict(video, format_id="duplicate", url=muxed["url"], acodec="aac")
    assert 'format_id="duplicate"' in available_formats({"formats": [duplicate, video]})[0].selector
    assert 'format_id="http-320"' in available_formats({"formats": [muxed]})[0].selector
    destination = root / "export X"

    def run(formats):
        def extract(ydl, url, download=False):
            return ydl.process_video_result(dict(
                id="fixture-x", title="X source with an audible tone", extractor="local",
                extractor_key="Local", webpage_url=url, formats=[dict(item) for item in formats],
            ), download=download)

        preview = Preview("Fixture X", "X", "", 2, available_formats({"formats": formats}), None)
        job = Job("clip", "https://x.com/fixture/status/1", preview, preview.formats[0],
                  destination, "", "", threading.Event(), clip=ClipRange(.45, 1.15))
        with patch.object(PlatformDownloader, "extract_info", extract):
            return download(job, lambda *_: None)

    for formats in ([video, muxed], [dict(video, acodec="none"), muxed],
                    [dict(video, acodec="none"), separate]):
        output = run(formats)
        samples = subprocess.check_output([
            str(ffmpeg), "-v", "error", "-i", str(output), "-map", "0:a:0", "-f", "s16le", "-"
        ])
        audio = array.array("h")
        audio.frombytes(samples)
        assert max(map(abs, audio)) > 1000, "The recovered audio must be audible"
        dimensions = subprocess.check_output([
            str(probe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
            "-of", "csv=p=0", str(output)
        ], text=True)
        assert dimensions.strip() == "640", "Keep the requested video when obtaining audio separately"

    silent = run([dict(video, acodec="none"), dict(muxed, url=video["url"], vcodec="h264", acodec="none")])
    assert not subprocess.check_output([
        str(probe), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
        "-of", "csv=p=0", str(silent)
    ]).strip()


def verify_x_quotes(root, port, probe):
    def video(id, filename, dimensions):
        folder = root / dimensions
        folder.mkdir(exist_ok=True)
        (folder / filename).write_bytes((root / filename).read_bytes())
        return {"type": "video", "id_str": id, "video_info": {
            "variants": [{"url": f"http://127.0.0.1:{port}/{dimensions}/{filename}", "bitrate": 500000}],
            "duration_millis": 2000,
        }}

    quoted = {"id_str": "200", "full_text": "Quoted post", "user": {"name": "Second editor"},
              "extended_entities": {"media": [video("202", "video-audio.mp4", "320x180")]}}
    post = {"id_str": "100", "full_text": "First post", "user": {"name": "First editor"},
            "extended_entities": {"media": [video("101", "video-only.mp4", "640x360")]}, "quoted_status": quoted}
    linked = {"id_str": "300", "full_text": "A link to another post", "entities": {"urls": [
        {"expanded_url": "https://x.com/second/status/200?s=20"},
        {"expanded_url": "https://twitter.com/second/status/200"},
        {"expanded_url": "https://example.com/not-an-x-post"},
    ]}}
    posts = {"100": post, "200": quoted, "300": linked}
    url = "https://x.com/first/status/100/video/1"
    with patch.object(TwitterIE, "_extract_status", lambda _, id: posts[id]):
        choices = analyze_choices(url, "X", "", "")
        assert [(item.media_id, item.origin) for item in choices] == [
            ("101", "Video in this post"), ("202", "Video in the quoted post"),
        ]
        assert choices[1].creator == "Second editor"
        for choice, width in zip(choices, (640, 320)):
            job = Job(choice.media_id, choice.source_url, choice, choice.formats[0], root / "quote export",
                      "", "", threading.Event())
            output = download(job, lambda *_: None)
            actual_width = subprocess.check_output([
                str(probe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                "-of", "csv=p=0", str(output),
            ], text=True).strip()
            assert actual_width == str(width), (output, actual_width)
            frames = []
            preview_frames(choice.source_url, choice, "", "", threading.Event(),
                           ((.35, frames.append, (192, 108)), (.5, frames.append)))
            assert [frame.size for frame in frames] == [(192, 108), (640, 360)]

        peaks = audio_waveform(choices[1].source_url, choices[1], "", "", threading.Event())
        assert len(peaks) == 180 and sum(value > .05 for value in peaks) >= 160, peaks[:12]
        try:
            audio_waveform(choices[0].source_url, choices[0], "", "", threading.Event())
        except MediaError:
            pass  # The progressive endpoint advertises no codec metadata for this silent fixture.
        else:
            raise AssertionError("Expected no graph from an audio-free source with unknown codecs")

        # A stale UI selection must fail instead of substituting the other video.
        post.pop("quoted_status")
        try:
            download(job, lambda *_: None)
        except MediaError as exc:
            assert "selected video" in str(exc)
        else:
            raise AssertionError("A replaced video was silently downloaded")

        # The extractor also returns a URL result if the pasted post only links to a post.
        alternatives = analyze_choices("https://x.com/first/status/300", "X", "", "")
        assert len(alternatives) == 1 and alternatives[0].media_id == "202"
        assert alternatives[0].source_url == "https://x.com/i/web/status/200?s=20"


def verify_link_variants():
    watch = "https://www.youtube.com/watch?v=YE7VzlLtp-4"
    x = "https://x.com/i/web/status/100"
    ig = "https://www.instagram.com"
    tt = "https://www.tiktok.com"
    cases = (
        ("<youtu.be/YE7VzlLtp-4?t=6#player>", "YouTube", watch + "&t=6"),
        ("https://m.youtube.com/shorts/YE7VzlLtp-4", "YouTube", watch),
        ("https://www.youtube.com/live/YE7VzlLtp-4", "YouTube", watch),
        ("https://www.youtube-nocookie.com/embed/YE7VzlLtp-4?start=12&end=16", "YouTube", watch + "&start=12&end=16"),
        ("http://music.youtube.com:80/watch?v=YE7VzlLtp-4&list=PLabc", "YouTube", watch + "&list=PLabc"),
        ("https://mobile.twitter.com/name/status/100/video/1?s=20", "X", x + "/video/1?s=20"),
        ("https://x.com/i/status/100", "X", x),
        ("https://t.co/Abcd", "X", "https://t.co/Abcd"),
        ("https://m.instagram.com/reel/Ab_c/embed/captioned/", "Instagram", ig + "/reel/Ab_c/"),
        ("https://instagram.com/share/p/Ab_c?igsh=abc", "Instagram", ig + "/share/p/Ab_c/?igsh=abc"),
        (ig + "/stories/editor/123", "Instagram", ig + "/stories/editor/123/"),
        ("https://tiktok.com/@creator/video/123", "TikTok", tt + "/@creator/video/123"),
        (tt + "/@/video/123", "TikTok", tt + "/@/video/123"),
        ("https://m.tiktok.com/embed/v2/123", "TikTok", tt + "/embed/123"),
        ("https://vt.tiktok.com/Abcd?x=1", "TikTok", "https://vt.tiktok.com/Abcd/?x=1"),
        (tt + "/t/Abcd", "TikTok", tt + "/t/Abcd/"),
    )
    for pasted, platform, expected in cases:
        assert parse_link(pasted) == (platform, expected), pasted
        assert parse_link(expected) == (platform, expected), expected
    for url in (watch + "&v=ZZZZZZZZZZZ", "https://www.youtube.com/playlist?list=PLabc", "www.youtube.com/@creator",
                "www.youtube.com/watch?v=short", "x.com/i/status/100text", "x.com/name", "x.com:444/i/status/100",
                "x.com/search?q=editor", "https://evil.x.com/i/status/100", "https://x.com@evil.test/i/status/100",
                ig + "/reels/audio/123", ig + "/stories/editor/", ig + "/explore/", tt + "/@creator",
                tt + "/@creator/photo/123", tt + "/@creator/live", "https://vt.tiktok.com.evil.test/Abcd"):
        assert parse_link(url) is None, url

    def response(target):
        return URLHTTPError("https://t.co/Abcd", 302, "fixture", {"Location": target}, io.BytesIO())

    with patch("core.build_opener") as make_opener:
        request = make_opener.return_value.open
        request.side_effect = [response("https://twitter.com/editor/status/100/video/1")]
        assert resolve_share("https://t.co/Abcd", None, "X") == x + "/video/1"
        request.side_effect = [response(tt + "/@/video/123")]
        assert resolve_share("https://vt.tiktok.com/Abcd", None, "TikTok") == tt + "/@/video/123"
        request.side_effect = [response("https://example.test/unrelated")]
        try:
            resolve_share("https://t.co/Abcd", None, "X")
        except MediaError as exc:
            assert str(exc) == SHARE_UNRESOLVED
        else:
            raise AssertionError("A cross-platform short link was accepted")

    for message, expected in (("DRM protected formats", PROTECTED_VIDEO), ("This live event will begin shortly", LIVE_VIDEO),
                              ("There is no video in this post", NO_VIDEO),
                              ("Your IP address is blocked from accessing this post", "The platform blocked the request. Try again later."),
                              ("HTTP Error 404", "This post is unavailable."),
                              ("This video is private", "This post requires an accessible browser session.")):
        assert error_key(DownloadError(message)) == expected


def verify_instagram_carousel():
    url = "https://www.instagram.com/p/Fixture/"
    video = dict(format_id="local", url="https://cdninstagram.com/test.mp4", ext="mp4",
                 width=320, height=180, vcodec="h264", acodec="aac")
    entries = [dict(id="photo", formats=[]),
               dict(id="first", title="First video", duration=2, formats=[video]),
               dict(id="second", title="Second video", duration=3, formats=[video])]

    def extract(ydl, source, download=False, process=True):
        assert not process and source == url
        return dict(_type="playlist", extractor="instagram", extractor_key="Instagram",
                    webpage_url=source, entries=entries.copy())

    with patch.object(PlatformDownloader, "extract_info", extract):
        choices = analyze_choices(url, "Instagram", "", "")
        assert [choice.media_id for choice in choices] == ["first", "second"]
        with PlatformDownloader("Instagram", "", "") as ydl:
            entries.reverse()
            assert single_item(ydl, url, choices[1].media_id)["title"] == "Second video"
            entries.pop(0)
            try:
                single_item(ydl, url, choices[1].media_id)
            except MediaError as exc:
                assert "selected video" in str(exc)
            else:
                raise AssertionError("A missing carousel video was substituted")
        entries[:] = [dict(id="photo", formats=[])]
        try:
            analyze_choices(url, "Instagram", "", "")
        except MediaError as exc:
            assert str(exc) == NO_VIDEO
        else:
            raise AssertionError("An image-only carousel was accepted")


def verify_x_access():
    url = "https://x.com/fixture/status/100"
    denied = ExtractorError("Guest request denied", cause=HTTPError(Response(
        io.BytesIO(), "https://api.x.com/1.1/guest/activate.json", {}, status=403,
    )))
    fallback = {"id_str": "100", "full_text": "Public fixture", "extended_entities": {"media": [{
        "type": "video", "id_str": "101", "video_info": {"duration_millis": 1500, "variants": [
            {"url": "https://video.twimg.com/ext_tw_video/101/pu/vid/320x180/fixture.mp4", "bitrate": 320000},
        ]},
    }]}}
    with patch.object(TwitterIE, "_extract_status", side_effect=denied):
        with patch.object(TwitterIE, "_call_syndication_api", return_value=fallback) as retry:
            assert analyze_choices(url, "X", "", "")[0].media_id == "101"
            retry.assert_called_once_with("100")
        with patch.object(TwitterIE, "_call_syndication_api", side_effect=denied) as retry:
            try:
                analyze_choices(url, "X", "", "")
            except MediaError as exc:
                assert str(exc) == X_GUEST_DENIED
            else:
                raise AssertionError("Expected an actionable guest-access error")
            retry.assert_called_once()
    with patch.object(TwitterIE, "_extract_status", side_effect=[denied, fallback]) as guest:
        with patch.object(TwitterIE, "_call_syndication_api", side_effect=denied):
            assert analyze_choices(url, "X", "", "")[0].media_id == "101"
        assert guest.call_count == 2
    for message, expected in (("Could not copy Chrome cookie database.", BROWSER_SESSION_LOCKED),
                              ("Failed to decrypt with DPAPI.", BROWSER_SESSION_PROTECTED)):
        with patch("yt_dlp.cookies.extract_cookies_from_browser", side_effect=DownloadError(message)):
            try:
                analyze_choices(url, "X", "brave", "")
            except MediaError as exc:
                assert str(exc) == expected
            else:
                raise AssertionError("Expected an actionable browser-session error")


if __name__ == "__main__":
    verify_link_variants()
    verify_instagram_carousel()
    verify_x_access()
    verify_instagram_share()
    with tempfile.TemporaryDirectory(prefix="mediavault-test-") as directory:
        verify(Path(directory))
    print("Shared source, ProRes LT + PCM, H.264 proxy, profiles, and existing download/preview flows OK")
