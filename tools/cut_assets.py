"""Cut the interface's images out of the asset sheet, into autostepper/web.

    python tools/cut_assets.py

The positions are those of the sheet as delivered: run this again if it changes. The sheet is
flattened on black, so the transparency of what isn't rectangular is worked out here.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
SHEET = ROOT / "_assets" / "a_high_resolution_ui_asset_sheet_on_a_transparent.png"
WEB = ROOT / "autostepper" / "web"

# (left, top, right, bottom) in the sheet. The first two are cut inside their borders and rounded corners.
BACKGROUND = (20, 20, 710, 484)
ROOM = (745, 23, 1081, 492)
PAD = (610, 520, 1035, 756)
# Seen from behind, like the pad: otherwise it would mirror the arrows.
ROBOT = (432, 499, 600, 826)
FRAME = (1098, 5, 1532, 508)
# Outline of each key, in the pad's own coordinates, inside the bright borders between the panels.
KEYS = {
    "left": [(60, 75), (156, 75), (151, 132), (42, 132)],
    "down": [(153, 137), (275, 137), (282, 202), (145, 202)],
    "up": [(166, 17), (264, 17), (268, 70), (159, 70)],
    "right": [(276, 75), (367, 75), (386, 132), (278, 132)],
}
KEY_FEATHER = 1.2
# Inside the frame's own coordinates: the part of the header band that holds the icons.
HEADER = (18, 19, 420, 64)
# A stretch of the header with nothing on it, and how far to blend back into the original.
HEADER_CLEAN = (102, 272)
HEADER_BLEND = 6
# Rows added to the header band, which also holds the player profile and the step by step: the stage below keeps
# its size. The page shows them 0.8 times as large: --pip-profile in style.css.
HEADER_EXTRA = 122


def without_black(cut: Image.Image, solid: int, fill: bool = True, halo: int = 10) -> Image.Image:
    """An element of the sheet, with the black around it made transparent.

    The element is the largest patch brighter than `solid`. It is opaque, along with the dark
    parts it encloses if `fill` is set. Over `halo` pixels around it, what glows gets the alpha
    and colour that look the same on black, and stays a glow over anything else.
    """
    rgb = np.asarray(cut.convert("RGB"), dtype=np.float32)
    level = rgb.max(axis=2)
    labels, _ = ndimage.label(level > solid)
    body = labels == np.bincount(labels[labels > 0]).argmax()
    if fill:
        body = ndimage.binary_fill_holes(ndimage.binary_closing(body, iterations=2))
    near = ndimage.binary_dilation(body, iterations=halo)
    # Rises to fully opaque on reaching `solid`: no visible step at the edge of the element.
    glow = np.maximum(level / 255, np.clip(level / (solid / 2) - 1, 0, 1))
    alpha = np.where(body, 1.0, np.where(near, glow, 0.0))[..., None]
    colour = np.minimum(rgb / np.maximum(alpha, 1 / 255), 255) * (alpha > 0)
    return Image.fromarray(np.round(np.dstack((colour, alpha * 255))).astype(np.uint8))


def clean_frame(frame: Image.Image) -> Image.Image:
    """The frame without its icons: the real controls are drawn over it by the page.

    The sheet's buttons are part of the picture. Left there, they would look clickable
    without being so, and would stretch with the frame.
    """
    pixels = np.asarray(frame, dtype=np.float32).copy()
    left, top, right, bottom = HEADER
    clean = pixels[top:bottom, HEADER_CLEAN[0]:HEADER_CLEAN[1]].mean(axis=1, keepdims=True)
    # Weight of the clean band: 0 at the borders, 1 as soon as past the blend.
    distance = np.minimum(np.arange(left, right) - left, right - 1 - np.arange(left, right))
    weight = np.clip(distance / HEADER_BLEND, 0, 1)[None, :, None]
    pixels[top:bottom, left:right] = pixels[top:bottom, left:right] * (1 - weight) + clean * weight
    return Image.fromarray(np.round(pixels).astype(np.uint8))


def taller_header(frame: Image.Image, extra: int) -> Image.Image:
    """The frame with its header band stretched by `extra` rows, rim included: it is straight there.

    The page's border-image stretches its top slice whole, corners too, so the room must be in the picture.
    """
    _, top, _, bottom = HEADER
    width, height = frame.size
    band = frame.crop((0, top, width, bottom)).resize((width, bottom - top + extra), Image.Resampling.BICUBIC)
    taller = Image.new(frame.mode, (width, height + extra))
    taller.paste(frame.crop((0, 0, width, top)), (0, 0))
    taller.paste(band, (0, top))
    taller.paste(frame.crop((0, bottom, width, height)), (0, bottom + extra))
    return taller


def cut_key(pad: Image.Image, outline: list[tuple[int, int]]) -> Image.Image:
    """One key of the pad, on a canvas of the pad's size: the layers then stack with no placing."""
    shape = Image.new("L", pad.size, 0)
    ImageDraw.Draw(shape).polygon(outline, fill=255)
    shape = shape.filter(ImageFilter.GaussianBlur(KEY_FEATHER))
    pixels = np.array(pad)
    pixels[..., 3] = pixels[..., 3] * (np.asarray(shape) / 255)
    pixels[pixels[..., 3] == 0] = 0  # nothing kept under the transparency: a much lighter file
    return Image.fromarray(pixels)


def main() -> None:
    sheet = Image.open(SHEET).convert("RGB")
    (WEB / "pip").mkdir(exist_ok=True)
    sheet.crop(BACKGROUND).save(WEB / "background.png", optimize=True)
    sheet.crop(ROOM).save(WEB / "pip" / "room.png", optimize=True)
    without_black(sheet.crop(ROBOT), solid=30, halo=2).save(WEB / "pip" / "robot.png", optimize=True)
    frame = clean_frame(without_black(sheet.crop(FRAME), solid=40, fill=False))
    taller_header(frame, HEADER_EXTRA).save(WEB / "pip" / "frame.png", optimize=True)
    pad = without_black(sheet.crop(PAD), solid=40)
    pad.save(WEB / "pip" / "pad.png", optimize=True)
    for key, outline in KEYS.items():
        cut_key(pad, outline).save(WEB / "pip" / f"key-{key}.png", optimize=True)


if __name__ == "__main__":
    main()
