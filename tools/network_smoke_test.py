"""Prueba manual de extracción sin descargar medios."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import analyze, error_key

URLS = {
    "YouTube": "https://www.youtube.com/watch?v=YE7VzlLtp-4&t=1s&end=9",
    "X": "https://twitter.com/captainamerica/status/719944021058060289",
    "Instagram": "https://www.instagram.com/reel/Chunk8-jurw/",
    "TikTok": "https://www.tiktok.com/@scout2015/video/6718335390845095173",
}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    failures = 0
    for platform, url in URLS.items():
        try:
            preview = analyze(url, platform, "", "")
            print(f"OK {platform}: {len(preview.formats)} format choices")
        except Exception as exc:
            failures += 1
            print(f"ERROR {platform}: {error_key(exc)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
