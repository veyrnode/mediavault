# MediaVault identity

The MediaVault mark combines the shoulders of an **M** with a lower **V**. The cutout is a single play symbol. The primary mark uses iris violet `#7865F2`, with ink `#0B0D14` and off-white `#F4F5F7` for the brand lockup.

| Asset | Use |
| --- | --- |
| [Primary mark](mediavault-mark.png) | Transparent master for product and presentations |
| [Monochrome mark](mediavault-mark-mono.png) | Transparent ink mark for light backgrounds and single-color work |
| [Horizontal wordmark](mediavault-wordmark.png) | GitHub README and dark launch graphics |
| [Square avatar](mediavault-avatar.png) | X, GitHub, and profile images that may be cropped to a circle |
| [Windows icon](MediaVault.ico) | Explorer, window title, and taskbar, with sizes from 16 to 256 px |

Use the symbol by itself at small sizes. Keep the play cutout transparent and leave space around the silhouette.

## Design and export

The concept and clean geometry pass were generated with the built-in ImageGen tool. The asset exporter normalizes the violet ink, preserves the transparent cutout, sets optical margins, and creates the Windows and social exports. The wordmark is typeset in Segoe UI Bold.

The concept brief was “a broad angular M whose central folded valley doubles as a V, with a single bold right-facing play aperture cut out in the counter”, in flat `#7865F2` on transparent background. The refinement brief was “keep exactly the current strong geometry and proportions” with “a completely uniform solid #7865F2 fill and clean, precise antialiased edges.”

Regenerate the ICO from the master with `python tools/create_icon.py`. Add `--brand` on Windows to regenerate the other exports.
