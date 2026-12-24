"""Export the Windows icon and social artwork from the MediaVault mark."""

import argparse
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ASSETS = Path(__file__).resolve().parents[1] / "assets"
RESAMPLE = Image.Resampling.LANCZOS
VIOLET = "#7865F2"
INK = "#0B0D14"
PAPER = "#F4F5F7"


def prepare_mark(source: Path) -> Image.Image:
    with Image.open(source) as image:
        # Preserve the cutout and antialiased edge from the generated shape.
        alpha = image.convert("RGBA").getchannel("A")
    bounds = alpha.point(lambda value: 255 if value > 192 else 0).getbbox()
    if not bounds:
        raise ValueError("The source mark has no visible shape.")
    alpha = alpha.point(lambda value: 0 if value < 32 else 255 if value > 231 else value)
    alpha = alpha.crop(bounds)
    alpha = alpha.resize((880, round(alpha.height * 880 / alpha.width)), RESAMPLE)
    mark = Image.new("RGBA", (1024, 1024), VIOLET)
    mask = Image.new("L", mark.size)
    mask.paste(alpha, ((1024 - alpha.width) // 2, (1024 - alpha.height) // 2))
    mark.putalpha(mask)
    return mark


def recolor(mark: Image.Image, color: str) -> Image.Image:
    result = Image.new("RGBA", mark.size, color)
    result.putalpha(mark.getchannel("A"))
    return result


def export_icon(mark: Image.Image) -> None:
    mark.save(ASSETS / "MediaVault.ico", sizes=[
        (16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48),
        (64, 64), (128, 128), (256, 256),
    ])


def export_brand(mark: Image.Image) -> None:
    avatar = Image.new("RGBA", (1024, 1024), INK)
    avatar.alpha_composite(mark.resize((758, 758), RESAMPLE), (133, 133))
    avatar.convert("RGB").save(ASSETS / "mediavault-avatar.png", optimize=True)

    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    font = ImageFont.truetype(str(fonts / "segoeuib.ttf"), 151)
    name = "MediaVault"
    box = font.getbbox(name)
    mark_content = mark.crop(mark.getbbox())
    mark_content = mark_content.resize((196, round(196 * mark_content.height / mark_content.width)), RESAMPLE)
    text_x = 64 + mark_content.width + 39
    lockup = Image.new("RGBA", (text_x + box[2] + 64, 300), INK)
    lockup.alpha_composite(mark_content, (64, (300 - mark_content.height) // 2))
    ImageDraw.Draw(lockup).text((text_x, (300 - (box[3] - box[1])) // 2 - box[1]),
                               name, fill=PAPER, font=font)
    lockup.convert("RGB").save(ASSETS / "mediavault-wordmark.png", optimize=True)
    recolor(mark, INK).save(ASSETS / "mediavault-mark-mono.png", optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Prepare the transparent image-generation master.")
    parser.add_argument("--brand", action="store_true", help="Also export the wordmark and avatar.")
    args = parser.parse_args()
    master = ASSETS / "mediavault-mark.png"
    if args.source:
        mark = prepare_mark(args.source)
        mark.save(master, optimize=True)
    else:
        with Image.open(master) as image:
            mark = image.convert("RGBA")
    export_icon(mark)
    if args.brand:
        export_brand(mark)


if __name__ == "__main__":
    main()
