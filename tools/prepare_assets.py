"""One-time setup: fetch the clip and font, and remove the burned-in caption.

    pip install -r requirements-dev.txt
    python tools/prepare_assets.py
"""

import subprocess
import urllib.request
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np
from fontTools.ttLib import TTFont

ASSETS = Path(__file__).parent.parent / "assets"
CLIP_URL = "https://static.klipy.com/ii/d7aec6f6f171607374b2065c836f92f4/ac/f0/4d1jzpsSMfub7.mp4"
FONT_URL = "https://raw.githubusercontent.com/googlefonts/Arimo/main/fonts/ttf/Arimo-Bold.ttf"
CAPTION_ROWS, CAPTION_COLS = slice(320, 344), slice(12, 628)


def fetch(url: str, path: Path) -> None:
    if not path.exists():
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=60) as response:
            path.write_bytes(response.read())


def build_font(source: Path, out: Path) -> None:
    """Arimo matches the caption except for the foot on its "1", so drop that."""
    font = TTFont(source)
    one = font["glyf"][font.getBestCmap()[ord("1")]]
    for i, (x, y) in enumerate(one.coordinates):
        if y <= 209:  # the foot: collapse it to the width of the stem
            one.coordinates[i] = (759 if x > 600 else 478, 0)
    one.recalcBounds(font["glyf"])
    advance, _ = font["hmtx"]["one"]
    font["hmtx"]["one"] = (advance, one.xMin)
    for record in font["name"].names:
        if record.nameID in (1, 3, 4, 6, 16):
            record.string = "CaptionSans-Bold"
    font.save(out)


def remove_caption(source: Path, out: Path) -> None:
    video = cv2.VideoCapture(str(source))
    frames = []
    while (read := video.read())[0]:
        frames.append(read[1])
    frames = np.array(frames)

    # The lettering is what stays bright and colourless in every frame.
    median = np.median(frames, axis=0)
    low, high = median.min(axis=2), median.max(axis=2)
    steady = frames.astype(float).std(axis=0).max(axis=2) < 25
    letters = (low > 135) & (high - low < 40) & steady
    mask = np.zeros(letters.shape, np.uint8)
    mask[CAPTION_ROWS, CAPTION_COLS] = letters[CAPTION_ROWS, CAPTION_COLS]
    outline = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    mask = cv2.dilate(mask, outline)
    clean = b"".join(cv2.inpaint(f, mask, 4, cv2.INPAINT_TELEA).tobytes() for f in frames)

    height, width = mask.shape
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
         "-r", "100/7", "-i", "-",
         "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv444p", str(out)],
        input=clean, check=True,
    )


if __name__ == "__main__":
    ASSETS.mkdir(exist_ok=True)
    fetch(CLIP_URL, ASSETS / "original.mp4")
    remove_caption(ASSETS / "original.mp4", ASSETS / "clean.mp4")
    if not (ASSETS / "CaptionSans-Bold.ttf").exists():
        fetch(FONT_URL, ASSETS / "Arimo-Bold.ttf")
        build_font(ASSETS / "Arimo-Bold.ttf", ASSETS / "CaptionSans-Bold.ttf")
        (ASSETS / "Arimo-Bold.ttf").unlink()
    print("Assets ready in", ASSETS)
