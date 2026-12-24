![MediaVault](assets/mediavault-wordmark.png)

# MediaVault

MediaVault is a Windows desktop app for saving and organizing videos you own or have permission to download. It supports individual video links from YouTube, X, Instagram, and TikTok. The interface defaults to English and can switch to Spanish in Settings.

## What you can do

- **Download** analyzes a link and shows its title, thumbnail when available, creator, duration, and available resolutions. Choose MP4 video or MP3 audio at 320 kbps when the source has audio.
- **Queue** shows live progress and transfer speed for each job. Cancel or retry a job and open the destination of a completed download.
- **Library** lists completed downloads across sessions. Search by title or filename, filter by format, and open the containing folder.
- **Settings** saves your default destination, format, quality, and in-app notification preference. It can check the FFmpeg, FFprobe, and Deno executables and use a tools folder you select.
- **About** shows the app version, author, and third-party credits.

## Screenshots

![MediaVault Download screen on Windows](assets/download-screen.jpg)

![MediaVault Settings screen on Windows](assets/settings-screen.jpg)

## Run on Windows

Open `MediaVault.exe` on 64-bit Windows. The portable pre-release bundles Python and the app's Python dependencies. It is unsigned. Internet access is required to analyze and download links.

Install **FFmpeg and FFprobe** for downloads, plus **Deno** for full YouTube format support. With Windows Package Manager:

```powershell
winget install --id Gyan.FFmpeg --exact
winget install --id DenoLand.Deno --exact
```

Reopen MediaVault after installation. In **Settings → Media engine**, select **Refresh** to verify the tools. You can also use the [FFmpeg downloads page](https://ffmpeg.org/download.html#build-windows) and [Deno installation guide](https://docs.deno.com/runtime/getting_started/installation/). If the tools are outside PATH, select the folder containing both FFmpeg and FFprobe under **Tools folder** and add Deno to PATH.

1. Paste a link to a single recorded video and select **Analyze**.
2. Choose a format and a destination. Confirm you have permission to download the video, then select **Add to queue**.
3. Use **Queue** to follow the job or **Library** to find completed files.

The actual choices depend on what the platform exposes. A 4K preference selects the highest available quality up to 4K when possible. MediaVault uses the source streams provided by the platform and does not erase embedded watermarks. Private or restricted posts require a session that already has access. The optional selector in **Advanced options** uses cookies from the chosen local browser for the selected platform. Browser restrictions can prevent session access.

The queue lasts for the current session. Closing the app cancels queued jobs and lets active processing stop before exit. A network call or FFmpeg operation may need time to finish before cancellation takes effect.

## Run from source

Use Python 3.11 or newer with Tk, FFmpeg and FFprobe in the same directory, and Deno 2.3 or newer for full YouTube format support. Put the tools on PATH or select their directory under **Settings → Media engine**.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Build the standalone executable

Use Windows x64 with 64-bit Python 3.11 or newer from python.org. FFmpeg, FFprobe and Deno are external runtime tools and are unnecessary for the build.

```powershell
.\build.ps1
```

The build produces `dist/MediaVault.exe`, its SHA-256 checksum, the project license and third-party notices. Use `-ReleaseDirectory dist\v1.1.0-pre-release` for a separate output directory and `-SkipInstall` to reuse an existing build environment. Run the media pipeline check with `.\.venv-build\Scripts\python.exe tools\check_local.py` after installing FFmpeg. It serves a generated silent clip over loopback and checks MP4, MP3, cancellation, duplicate filenames, and persistence.

## Privacy

Preferences and completed-file paths are stored in `%LOCALAPPDATA%\MediaVault\state.json` on Windows. The app has no telemetry. Session URLs and browser cookies are kept out of this file, and logged errors use short, generic messages. Folder labels hide the parent path in the app. A failed or cancelled job removes its staging files during normal shutdown.

Spotify is outside the current feature set. A future integration is limited to metadata, playlists, and links through Spotify's official API.

## Credits

Developed by Veyr (@veyrnode).

[GitHub](https://github.com/veyrnode) · [X](https://x.com/veyrnode)

MediaVault source code and documentation are available under the [MIT License](LICENSE). Third-party components retain their own licenses. See the [third-party notices](THIRD_PARTY_NOTICES.md) for details.

The [brand assets](assets/BRAND.md) include the icon, horizontal wordmark, and social avatar.
