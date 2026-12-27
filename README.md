<div align="center">
  <img src="assets/mediavault-avatar.png" alt="" width="90" height="90">
  <h1>MediaVault</h1>
  <p>A Windows desktop app for saving clips and getting them ready to edit.</p>
  <p><strong>YouTube · X · Instagram · TikTok</strong></p>
  <a href="https://github.com/veyrnode/mediavault/releases/tag/v1.2.0"><img src="https://img.shields.io/badge/Windows_x64-v1.2.0_preview-3456ef?style=for-the-badge" alt="Get the Windows x64 preview"></a>
  <a href="https://ko-fi.com/veyrnode"><img src="https://img.shields.io/badge/Support_Veyr-Ko--fi-BC2844?style=for-the-badge&amp;logo=kofi&amp;logoColor=white" alt="Support Veyr on Ko-fi"></a>
  <p><a href="#quick-start">Quick start</a> · <a href="#cut-workspace">Cut workspace</a> · <a href="#build-from-source">Build from source</a> · <a href="LICENSE">MIT license</a></p>
</div>

![MediaVault Download screen with the analyzed demo clip and output controls](assets/download-screen.jpg)

## What you can do

- **Save a video or its audio.** Analyze a link, inspect the available formats and choose MP4 up to 2160p or MP3 at 320 kbps. Quality depends on the source.
- **Choose the right video.** Pick among supported videos in X posts and quotes or Instagram carousels when the analysis finds multiple items.
- **Prepare media for your editor.** Save export profiles, track jobs in the queue, search your download history, and drag finished files into Windows editors that accept file drops.
- **Make it your workspace.** Switch between dark and light themes, use English or Spanish, and customize interface motion and the sidebar companion.

## Cut workspace

Scrub the filmstrip, inspect frames, and zoom the audio waveform up to 32×. Set precise in/out points or split one video into multiple fragments. The **Media Inspector** compares the source and export settings side by side.

![Cut workspace showing three fragments, waveform and a ProRes 422 LT export with a companion proxy](assets/cut-workspace.jpg)

| Output | Use it for |
| --- | --- |
| MP4 or MP3 | Video clips and audio, at qualities available for the source |
| ProRes 422 LT + PCM (MOV) | An editing file with uncompressed audio when the source has audio |
| H.264 proxy (MP4) | A lightweight editing copy up to 720 px on the longest side |

Add a matching H.264 proxy to a ProRes export if your workflow uses both. Fragments queued together share one source download. The queue tracks the shared download and the individual exports.

![MediaVault Queue in light mode showing three fragments sharing one source download](assets/queue-screen.jpg)

Screenshots show the app with demonstration media and sample queue entries.

## Quick start

1. Open the **[v1.2.0 Windows preview](https://github.com/veyrnode/mediavault/releases/tag/v1.2.0)** and download `MediaVault.exe`. The app is portable, unsigned, and built for 64-bit Windows.
2. Install **FFmpeg and FFprobe** for downloads and exports. Install **Deno** for full YouTube format support. In PowerShell, with Windows Package Manager:

   ```powershell
   winget install --id Gyan.FFmpeg --exact
   winget install --id DenoLand.Deno --exact
   ```

3. Reopen MediaVault. In **Settings → Media engine**, select **Refresh**. If FFmpeg and FFprobe are outside PATH, select their folder with **Tools folder**. Manual installers are available from [FFmpeg](https://ffmpeg.org/download.html#build-windows) and [Deno](https://docs.deno.com/runtime/getting_started/installation/).
4. Paste a link to a video you own or have permission to download. Select **Analyze**, choose an output, and select **Add to queue**. Open **Cut workspace** after analysis to export selected ranges.

The release includes a SHA-256 checksum. In the folder where you saved the EXE, run the following and compare the hash with `MediaVault.exe.sha256`.

```powershell
Get-FileHash .\MediaVault.exe -Algorithm SHA256
```

## Access and privacy

MediaVault analyzes individual recorded-video links and saves the streams the platform makes available. Platform access and formats can change. If a link requires sign-in, **Advanced options** can optionally use a local browser session that already has permission to view it. Browser protections can prevent session access.

The app has no telemetry. Preferences and completed-file paths are stored in `%LOCALAPPDATA%\MediaVault\state.json`; browser cookies and session URLs are kept out of this file. Queue state is session-only. MediaVault cleans up temporary source files during normal completion or shutdown.

## Build from source

Use Python 3.11+ with Tk and the external media tools above. From the repository root on Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

To package the Windows x64 executable with its checksum and notices, run `.\build.ps1`. The output is in `dist\`. The local media pipeline check is `.\.venv-build\Scripts\python.exe tools\check_local.py` after installing FFmpeg.

## Support and license

Developed by [Veyr](https://github.com/veyrnode). If MediaVault helps you edit, you can contribute from **Support Veyr** in the sidebar or support the project directly on Ko-fi. Contributions are optional and help maintain MediaVault and build more free tools. **[♡ Support Veyr on Ko-fi](https://ko-fi.com/veyrnode)**

MediaVault is released under the [MIT License](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) and [release notes](RELEASE_NOTES.md) for bundled components and version details.
