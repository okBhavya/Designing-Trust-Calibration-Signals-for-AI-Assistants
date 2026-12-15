"""Turns raw captures into the stills the teaser uses (assets/ui, assets/platforms).

Inputs are real: overlay states and the settings tab captured from the current build by
capture.mjs, and the signed-in platform captures in docs/blog/screenshots (cropped to the
question and answer, as in the blog, which already removed account details).
"""

import json
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
RAW = HERE / "assets" / "raw"
UI = HERE / "assets" / "ui"
PLATFORMS = HERE / "assets" / "platforms"
SHOTS = HERE.parent / "docs" / "blog" / "screenshots"
UI.mkdir(parents=True, exist_ok=True)
PLATFORMS.mkdir(parents=True, exist_ok=True)

PAD = 28  # capture.mjs pads each overlay by 14 CSS px, captured at 2x


def trim_overlay(name: str) -> None:
    im = Image.open(RAW / f"{name}.png").convert("RGB")
    # Drop the padding above (it shows the sample answer's last line) and below.
    im = im.crop((PAD - 8, PAD - 4, im.width, im.height - PAD + 6))
    # Trim empty card colour on the right.
    bg = im.getpixel((2, im.height // 2))
    right = 0
    px = im.load()
    for x in range(im.width - 1, 0, -1):
        if any(sum(abs(a - b) for a, b in zip(px[x, y], bg)) > 30 for y in range(0, im.height, 2)):
            right = x
            break
    im = im.crop((0, 0, min(im.width, right + 24), im.height))
    im.save(UI / f"{name}.png")
    print("ui", name, im.size)


for state in ["checking", "high", "partial", "medium", "capped", "low", "unable", "failed",
              "high-expanded", "low-expanded"]:
    trim_overlay(state)

# Settings tab: keep the whole page, and record where the consent controls are so the
# camera can travel to them.
opt = Image.open(RAW / "options-research.png").convert("RGB")
opt.save(UI / "options-research.png")
px = opt.load()
blue_rows = [y for y in range(opt.height) if sum(
    1 for x in range(0, opt.width, 4) if abs(px[x, y][0] - 37) < 20 and abs(px[x, y][1] - 99) < 25 and px[x, y][2] > 200
) > 40]
layout = {"width": opt.width, "height": opt.height,
          "buttonTop": blue_rows[0] if blue_rows else None, "buttonBottom": blue_rows[-1] if blue_rows else None}
(HERE / "assets" / "layout.json").write_text(json.dumps(layout, indent=1))
print("options layout", layout)

# Platform question + answer crops (pixel boxes measured on the originals).
CROPS = {
    "chatgpt": ("01-chatgpt-high-confidence.png", (190, 30, 1190, 222)),
    "claude": ("05-claude-high-confidence.png", (510, 105, 1650, 325)),
    "gemini": ("03-gemini-high-confidence.png", (430, 95, 1530, 470)),
    "chatgpt-notice": ("01-chatgpt-high-confidence.png", (490, 724, 890, 754)),
    "claude-notice": ("05-claude-high-confidence.png", (895, 1298, 1265, 1342)),
}
for name, (file, box) in CROPS.items():
    im = Image.open(SHOTS / file).convert("RGB").crop(box)
    im.save(PLATFORMS / f"{name}.png")
    print("platform", name, im.size)
