# MediaVault 1.2.0 — Windows preview

**Support Veyr** has its own page in the sidebar with an optional link to Ko-fi.

Fragments queued together share one source download. The queue shows which fragments share a source and which are being encoded. The source is temporary and is cleaned up when the batch settles.

Export **ProRes 422 LT + PCM** in MOV or a **H.264 proxy** in MP4 at up to 720 pixels on the long edge without upscaling. Enable the companion proxy on a ProRes export to produce matching filenames from the same source. The cut workspace inspector shows the target format and an approximate size when supported by the source metadata.

MediaVault normalizes mobile links, YouTube Shorts and embeds, X status links, Instagram share and post links, and TikTok share and embed links. Expired short links, inaccessible posts and posts without downloadable video have separate messages. Instagram carousels list the available videos and keep the selected clip through preview and export.

The cut workspace can switch video renditions when a preview stream fails on YouTube, Instagram, or TikTok. It reuses the working stream, can seek a small temporary local copy when necessary, and probes the duration when the platform omits it.

When X rejects guest access, MediaVault tries yt-dlp's public embed route, then retries guest access once if needed. Advanced options opens if a signed-in session is needed. Locked, protected and missing browser sessions have separate messages.

The cut workspace combines the filmstrip and an audio waveform with 1×–32× timeline zoom. Create or split multiple fragments and send the selection to the queue as separate files. The media inspector compares the chosen source stream with its MP4 or MP3 export and shows when an operation copies streams or encodes a clip. Waveform availability depends on the source stream.

The clip editor seeks frames directly from compatible streams, loads lighter timeline thumbnails, and reuses recently viewed frames while scrubbing. X links with multiple downloadable videos now offer a video selector for the post, its quote, and linked X posts.

The mascot occasionally says “The world is yours, take it!” with a two-beat gesture for editors. Play it on demand from **Settings → MediaVault companion → Play the motto**.

MP4 clip exports check for a real audio track. If the selected video rendition is silent, MediaVault can use audio from another rendition while retaining the selected video resolution.

The clip editor adds a thumbnail timeline, a frame preview, draggable endpoints and millisecond time fields. Export profiles save format, quality and destination together. Completed items in the queue and library can be dragged as files into Windows editors that accept file drops.

MediaVault has a redesigned monochrome interface with dark and light themes. Buttons respond to hover, press, release and keyboard focus. Menus open with a short transition and support arrow keys, Enter and Escape. Progress bars, advanced options and completion notices use the same motion settings. Choose a theme or turn off interface animations in **Settings → Appearance**.

MediaVault is a desktop app for saving and organizing videos you own or have permission to download. In this preview, the mascot changes its resting posture, waves, dances, and speaks in timed English or Spanish bubbles. Veyr occasionally walks in and strokes the top of the mascot's head, and the mascot leans into the touch. Open **Settings → MediaVault companion** to preview a visit or choose animated, still, or hidden mode.

Veyr walks in a sequence of full-body illustrations, with distinct contact, passing and settling poses. His hand stays in front of the mascot during the approach and contact. The mascot peeks towards a pasted link, watches the progress of an active download, and celebrates with a jump when the finished file is saved.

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
