"""Extract a whole-art Material You theme from the exact locally published poster."""
import argparse
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from material_color_utilities import Hct, TonalPalette, get_contrast_ratio, prominent_colors_from_array
from PIL import Image, ImageOps

ALGORITHM = "mcu-celebi-score-hct-v1"


def extract_theme(image):
    # Preserve the full composition, including edge subjects and interior colors.
    thumbnail = ImageOps.exif_transpose(image).convert("RGBA")
    thumbnail.thumbnail((128, 128), Image.Resampling.LANCZOS)
    pixels = np.asarray(thumbnail, dtype=np.uint32).reshape(-1, 4)
    pixels = pixels[pixels[:, 3] >= 128]
    if not len(pixels):
        raise ValueError("poster contains no visible colors")
    r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    argb = (np.uint32(0xff000000) | (r << 16) | (g << 8) | b).copy()
    # The C++ binding calls QuantizeCelebi (Wu + Wsmeans) and RankedSuggestions
    # (population of neighboring hues plus chroma). 128 is the quantizer budget.
    ranked = prominent_colors_from_array(argb, 128)
    srgb = pixels[:, :3] / 255.0
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    luminance = linear @ np.array([.2126, .7152, .0722])
    lstar = np.where(luminance <= 216 / 24389, luminance * 24389 / 27, 116 * np.cbrt(luminance) - 16)
    mean_tone = float(lstar.mean())
    colorful = float(np.mean(np.ptp(pixels[:, :3], axis=1) >= 24))
    if colorful < .01:
        # MCU uses a fixed fallback blue if no chromatic candidates qualify. For
        # achromatic photography, retain an achromatic seed from the actual artwork.
        gray = int(round(float(srgb.mean()) * 255))
        seed = "#{0:02x}{0:02x}{0:02x}".format(gray)
        chroma = 0
    else:
        seed = ranked[0]
        if Hct(seed).chroma < 18 and colorful >= .18:
            seed = next((color for color in ranked if Hct(color).chroma >= 24), seed)
        chroma = min(64, max(24, Hct(seed).chroma))
    hue = Hct(seed).hue
    dark = mean_tone < 48
    key = TonalPalette(hue, chroma)
    ink = TonalPalette(hue, min(16, chroma))
    if dark:
        container_tone = min(30, max(17, 16 + mean_tone * .30))
        text_tones, link_tones = (97, 100), (84, 90, 96, 100)
    else:
        container_tone = min(89, max(82, 78 + mean_tone * .13))
        text_tones, link_tones = (12, 5, 0), (32, 25, 15, 0)
    background = key.get(round(container_tone))
    def contrasted(palette, tones, target):
        for tone in tones:
            color = palette.get(tone)
            if get_contrast_ratio(background, color) >= target:
                return color
        raise ValueError("theme failed contrast validation")
    return {"background":background, "foreground":contrasted(ink, text_tones, 7),
            "link":contrasted(key, link_tones, 4.5), "dark":dark, "seed":seed.lower()}


def themed(entry, file):
    """Bind palette identity to image bytes, including replaced files at an unchanged URL."""
    payload = file.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    prior = entry.get("theme", {})
    if (entry.get("themeAlgorithm") == ALGORITHM and entry.get("themeArtworkSha256") == digest and
            all(k in prior for k in ("background", "foreground", "link", "dark", "seed"))):
        return entry
    with Image.open(io.BytesIO(payload)) as image:
        if image.width * image.height > 25_000_000:
            raise ValueError("poster exceeds image budget")
        theme = extract_theme(image)
    updated = dict(entry, theme=theme, themeArtworkSha256=digest, themeAlgorithm=ALGORITHM)
    updated.pop("backdrop", None)
    return updated


def refresh_manifest(path):
    """Backfill retained artwork locally, even when its upstream is unavailable."""
    entries = json.loads(path.read_text(encoding="utf-8"))
    updated = {}
    for key, entry in entries.items():
        file = path.parent / Path(entry["src"]).name
        if file.is_file():
            updated[key] = themed(entry, file)
        else:
            updated[key] = {k:v for k,v in entry.items() if k not in ("theme", "themeAlgorithm", "themeArtworkSha256", "backdrop")}
    if entries != updated:
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(updated,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
        tmp.replace(path)
    return updated


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--assets", type=Path, default=Path("public/assets"))
    args = cli.parse_args()
    for name in ("games", "events"):
        refresh_manifest(args.assets / (name + ".json"))
