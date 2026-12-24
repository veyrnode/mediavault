# Third-party components

MediaVault is developed by Veyr (@veyrnode) and distributed under the MIT license. Third-party components retain their own licenses and copyright notices. The build includes license files under `third-party-licenses` inside the executable and provides the same notices in a separate archive.

- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) for the interface.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), [yt-dlp-ejs](https://github.com/yt-dlp/ejs), [curl_cffi](https://github.com/lexiforest/curl_cffi) and their dependencies for extraction and transport.
- [certifi](https://github.com/certifi/python-certifi) for TLS root certificates. Source availability for its bundled Mozilla root certificate data is documented in `third-party-licenses/SOURCES.txt`.
- [Pillow](https://github.com/python-pillow/Pillow) for previews.
- [Python](https://www.python.org/), Tcl/Tk and [PyInstaller](https://pyinstaller.org/) for the runtime and Windows packaging.

## Tools installed separately

[FFmpeg and FFprobe](https://ffmpeg.org/) handle media processing, and [Deno](https://github.com/denoland/deno) provides the JavaScript runtime for YouTube extraction. MediaVault invokes the user's own installations. These executables are excluded from the Windows distribution. Download them from their official installation pages or through the package manager under their respective licenses.
