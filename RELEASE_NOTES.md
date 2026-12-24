# MediaVault 1.1.0 — Windows pre-release

MediaVault is a desktop app for saving and organizing videos you own or have permission to download. This pre-release includes the redesigned English and Spanish interface, media previews, MP4 and MP3 output, a cancellable download queue, and a local library.

## Install

1. Download `MediaVault.exe` for Windows x64. The binary is portable and unsigned.
2. Install [FFmpeg and FFprobe](https://ffmpeg.org/download.html#build-windows) for downloads and [Deno](https://docs.deno.com/runtime/getting_started/installation/) for full YouTube format support. Windows Package Manager users can run:

   ```powershell
   winget install --id Gyan.FFmpeg --exact
   winget install --id DenoLand.Deno --exact
   ```

3. Reopen MediaVault and check **Settings → Media engine → Refresh**. Use **Tools folder** if FFmpeg and FFprobe are in a separate folder.
4. Paste an authorized media link, analyze it, choose an available format, and add it to the queue.

## Release assets

- `MediaVault.exe`
- `MediaVault.exe.sha256`
- `third-party-licenses.zip`
- `THIRD_PARTY_NOTICES.md`
- `LICENSE`

Platform availability can change. Some posts require a browser session that already has access, and available resolutions depend on the source. Please include the Windows version, platform, and the error shown by MediaVault when reporting a problem. Keep account details, cookies and private links out of reports.

Developed by Veyr ([@veyrnode](https://github.com/veyrnode)).
