from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from random import Random

import PIL
from PIL import Image, ImageChops, ImageDraw, PngImagePlugin, features

from .model import Assessment, Difference

FORMATS = ("png", "jpeg", "webp")
SOURCE_FORMAT = "png"
PROFILES = ("ordinary", "edge-cases")

JPEG_SETTINGS = {"quality": 80, "subsampling": 2}
WEBP_SETTINGS = {"lossless": True, "exact": True}
MATTE = (255, 255, 255, 255)


@dataclass
class Picture:
    pixels: Image.Image
    description: str | None


def generate(random: Random, profile: str) -> Picture:
    width, height = random.randint(48, 96), random.randint(48, 96)
    accent = tuple(random.randrange(256) for _ in range(3))
    picture = Image.new("RGBA", (width, height))
    picture.putdata([
        (255 * x // (width - 1), 255 * y // (height - 1), accent[2], 255)
        for y in range(height) for x in range(width)
    ])
    draw = ImageDraw.Draw(picture)
    for _ in range(5):
        x, y = random.randrange(width - 10), random.randrange(height - 10)
        draw.rectangle((x, y, x + 10, y + 10), fill=accent + (255,))
    if profile == "edge-cases":
        draw.rectangle((0, 0, width // 3, height // 3), fill=accent + (0,))
        draw.ellipse((4, 4, width // 2, height // 2), fill=accent + (96,))
        for x in range(width // 2, width, 2):
            draw.line((x, height // 2, x, height - 1), fill=(0, 0, 0, 255))
        return Picture(picture, f"Synthetic gradient {random.randrange(10_000)}")
    return Picture(picture, None)


def read(path: Path, format_name: str) -> Picture:
    with Image.open(path, formats=[format_name.upper()]) as image:
        pixels = image.convert("RGBA")
        return Picture(pixels, image.info.get("Description"))


def write(picture: Picture, path: Path, format_name: str) -> None:
    pixels = picture.pixels
    if format_name == "jpeg":
        flattened = Image.alpha_composite(Image.new("RGBA", pixels.size, MATTE), pixels)
        flattened.convert("RGB").save(path, format="JPEG", **JPEG_SETTINGS)
    elif format_name == "webp":
        pixels.save(path, format="WEBP", **WEBP_SETTINGS)
    else:
        metadata = PngImagePlugin.PngInfo()
        if picture.description is not None:
            metadata.add_text("Description", picture.description)
        pixels.save(path, format="PNG", pnginfo=metadata)


def compare(
    before: Picture, after: Picture, source: str | None, target: str
) -> list[Difference]:
    differences = []
    if before.description != after.description:
        dropped = after.description is None and target in {"jpeg", "webp"}
        differences.append(Difference(
            "metadata.description", "image", before.description, after.description,
            Assessment.EXPECTED if dropped else Assessment.UNEXPECTED,
        ))

    old = before.pixels
    new = after.pixels
    if old.size != new.size:
        differences.append(Difference(
            "image.dimensions", "image", old.size, new.size, Assessment.UNEXPECTED
        ))
        return differences

    count = old.width * old.height
    delta = ImageChops.difference(old, new)
    red, green, blue, alpha = delta.split()
    alpha_changed = count - alpha.histogram()[0]
    if alpha_changed:
        differences.append(Difference(
            "image.alpha", "image", old.getchannel("A").getextrema(),
            {"range": new.getchannel("A").getextrema(), "pixels_changed": alpha_changed},
            Assessment.EXPECTED if target == "jpeg" else Assessment.UNEXPECTED,
        ))

    max_rgb = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    rgb_changed = count - max_rgb.histogram()[0]
    if rgb_changed:
        absolute_error = sum(
            level * frequency
            for channel in (red, green, blue)
            for level, frequency in enumerate(channel.histogram())
        )
        differences.append(Difference(
            "image.rgb", "image", {"pixels_changed": 0, "mean_absolute_error": 0},
            {"pixels_changed": rgb_changed, "total_pixels": count,
             "mean_absolute_error": round(absolute_error / (3 * count), 6)},
            Assessment.EXPECTED if target == "jpeg" else Assessment.UNEXPECTED,
        ))
    return differences


def recipe(picture: Picture) -> dict:
    return {
        "size": picture.pixels.size,
        "rgba_sha256": sha256(picture.pixels.tobytes()).hexdigest(),
        "description": picture.description,
    }


def converter(target: str) -> dict:
    settings = {}
    codec = None
    if target == "jpeg":
        settings = {**JPEG_SETTINGS, "matte": MATTE}
        codec = features.version("jpg")
    elif target == "webp":
        settings = WEBP_SETTINGS
        codec = features.version("webp")
    else:
        codec = features.version("zlib")
    return {"name": "Pillow", "version": PIL.__version__, "codec_version": codec,
            "settings": settings}
