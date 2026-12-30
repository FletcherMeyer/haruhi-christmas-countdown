"""Draws the caption for a date onto the clip and encodes it as a GIF."""

import datetime as dt
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parent / "assets"
ORIGINAL = ASSETS / "original.mp4"  # untouched clip, captioned "December 16th"
CLEAN = ASSETS / "clean.mp4"  # same clip with the caption removed
FONT = ASSETS / "CaptionSans-Bold.ttf"

ORIGINAL_MONTH, ORIGINAL_DAY = 12, 16
MONTHS = (
    "January February March April May June July "
    "August September October November December"
).split()

# Measured from the original caption.
WIDTH, HEIGHT = 640, 358
BASELINE, CENTER_X = 339, 320
FONT_SIZE, H_SCALE, OUTLINE = 22.5, 0.8216, 2
MAX_TEXT_WIDTH = 616
SUPERSAMPLE = 4


def ordinal(day: int) -> str:
    if 11 <= day <= 13:
        return f"{day}th"
    return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th') }"


def time_left(date: dt.date) -> str:
    """Weeks and days until the next December 24th."""
    if date.month == 12 and date.day in (24, 25):  # Christmas Day still reads zero
        return "0 weeks and 0 days"
    target = dt.date(date.year, 12, 24)
    if date > target:
        target = target.replace(year=date.year + 1)
    weeks, days = divmod((target - date).days, 7)
    return f"{weeks} week{'s' * (weeks != 1)} plus {days} day{'s' * (days != 1)}"


def caption(date: dt.date) -> str:
    if (date.month, date.day) == (ORIGINAL_MONTH, ORIGINAL_DAY):
        left = "a week plus a day"  # the original wording
    else:
        left = time_left(date)
    return (
        f"Today's {MONTHS[date.month - 1]} {ordinal(date.day)}, "
        f"so we have {left} until the 24th."
    )


def draw_caption(text: str) -> Image.Image:
    """Return a transparent frame-sized image containing only the caption."""
    s = SUPERSAMPLE
    font = ImageFont.truetype(str(FONT), FONT_SIZE * s)
    left, _, right, _ = font.getbbox(text, anchor="ls")
    pad = 10 * s
    strip = Image.new("RGBA", (right - left + 2 * pad, 48 * s), (0, 0, 0, 0))
    ImageDraw.Draw(strip).text(
        (pad - left, 30 * s), text, font=font, anchor="ls",
        fill="white", stroke_width=OUTLINE * s, stroke_fill="black",
    )
    scale = min(H_SCALE, MAX_TEXT_WIDTH * s / (right - left))
    strip = strip.resize(
        (round(strip.width * scale / s), 48), Image.Resampling.LANCZOS
    )
    frame = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    frame.paste(strip, (round(CENTER_X - strip.width / 2), BASELINE - 30))
    return frame


def render(date: dt.date, out: Path) -> Path:
    """Write the GIF for `date` to `out`, replacing it atomically."""
    palette = (
        "split[a][b];[a]palettegen=stats_mode=full[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        if (date.month, date.day) == (ORIGINAL_MONTH, ORIGINAL_DAY):
            inputs, graph = ["-i", str(ORIGINAL)], palette
        else:
            overlay = Path(tmp) / "caption.png"
            draw_caption(caption(date)).save(overlay)
            inputs = ["-i", str(CLEAN), "-i", str(overlay)]
            graph = f"[0][1]overlay=format=auto,{palette}"
        gif = Path(tmp) / "out.gif"
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", *inputs,
             "-filter_complex", graph, "-loop", "0", str(gif)],
            check=True, stdin=subprocess.DEVNULL, timeout=300,
        )
        gif.replace(out)
    return out


if __name__ == "__main__":
    import sys

    day = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today()
    print(render(day, Path(f"{day}.gif")))
