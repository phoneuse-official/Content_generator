from __future__ import annotations

import hashlib
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


CANVAS_SIZE = (1080, 1920)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_background(source: Path, destination: Path) -> None:
    with Image.open(source) as raw:
        raw.load()
        image = ImageOps.exif_transpose(raw).convert("RGB")
        source_ratio = image.width / image.height
        target_ratio = CANVAS_SIZE[0] / CANVAS_SIZE[1]
        if source_ratio > target_ratio:
            new_width = int(image.height * target_ratio)
            left = (image.width - new_width) // 2
            image = image.crop((left, 0, left + new_width, image.height))
        else:
            new_height = int(image.width / target_ratio)
            top = (image.height - new_height) // 2
            image = image.crop((0, top, image.width, top + new_height))
        image = image.resize(CANVAS_SIZE, Image.Resampling.LANCZOS)
        image.save(destination, format="PNG", optimize=True)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font_path: Path, max_width: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    words = text.split()
    for size in range(78, 35, -2):
        font = ImageFont.truetype(str(font_path), size)
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if draw.textbbox((0, 0), candidate, font=font, stroke_width=0)[2] <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        if len(lines) <= 5 and all(draw.textbbox((0, 0), line, font=font)[2] <= max_width for line in lines):
            return font, lines
    raise ValueError("Slide text cannot fit the configured caption area.")


def render_composite(background_path: Path, text: str, position: str, font_path: Path, destination: Path) -> None:
    if not font_path.is_file():
        raise FileNotFoundError(f"Bundled font is missing: {font_path}")
    with Image.open(background_path) as raw:
        canvas = raw.convert("RGB")
    if canvas.size != CANVAS_SIZE:
        raise ValueError(f"Background must be {CANVAS_SIZE[0]}x{CANVAS_SIZE[1]}.")
    overlay = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
    gradient = Image.new("L", (1, 700))
    for y in range(700):
        gradient.putpixel((0, y), max(0, 165 - int(y * 0.22)))
    gradient = gradient.resize((1080, 700))
    shade = Image.new("RGBA", (1080, 700), (0, 0, 0, 0))
    shade.putalpha(gradient)
    overlay.alpha_composite(shade, (0, 0 if position != "bottom" else 1220))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(canvas)
    font, lines = _wrap(draw, text, font_path, 940)
    spacing = max(5, int(font.size * 0.04))
    boxes = [draw.textbbox((0, 0), line, font=font, stroke_width=7) for line in lines]
    heights = [box[3] - box[1] for box in boxes]
    total_height = sum(heights) + spacing * (len(lines) - 1)
    if position == "bottom":
        y = 1560 - total_height
    elif position == "center":
        y = (1920 - total_height) // 2
    else:
        y = 120
    for line, box, height in zip(lines, boxes, heights):
        width = box[2] - box[0]
        x = (1080 - width) // 2
        draw.text(
            (x, y),
            line,
            font=font,
            fill="white",
            stroke_width=7,
            stroke_fill="black",
        )
        y += height + spacing
    canvas.convert("RGB").save(destination, format="PNG", optimize=True)


def contact_sheet(slides: list[Path], destination: Path) -> None:
    thumb_width = 216
    thumb_height = 384
    columns = min(5, max(1, len(slides)))
    rows = math.ceil(len(slides) / columns)
    sheet = Image.new("RGB", (columns * thumb_width, rows * thumb_height), "#111111")
    for index, path in enumerate(slides):
        with Image.open(path) as raw:
            thumb = raw.convert("RGB").resize((thumb_width, thumb_height), Image.Resampling.LANCZOS)
        sheet.paste(thumb, ((index % columns) * thumb_width, (index // columns) * thumb_height))
    sheet.save(destination, format="JPEG", quality=90, optimize=True)
