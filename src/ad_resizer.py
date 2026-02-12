#!/usr/bin/env python3
"""
Ad Resizer — Redesigns ads for Meta formats using Gemini AI.

Analyzes your original ad image, then generates properly-composed versions
at each Meta (Facebook/Instagram) dimension while preserving text and branding.

Usage:
    python src/ad_resizer.py input.png
    python src/ad_resizer.py input.png --formats feed-square story
    python src/ad_resizer.py input.png --verify

Environment:
    GEMINI_API_KEY   Your Google AI API key (https://aistudio.google.com/apikey)
"""

import argparse
import io
import os
import sys
import time
from pathlib import Path
from typing import Tuple

try:
    from PIL import Image
except ImportError:
    print("Pillow is required: pip install Pillow")
    sys.exit(1)

try:
    from google import genai
    from google.genai import types
except ImportError:
    print("google-genai is required: pip install google-genai")
    sys.exit(1)


# ─── Meta Ad Format Definitions ──────────────────────────────────────────────

META_FORMATS = {
    "feed-square": {
        "name": "Feed Square",
        "size": (1080, 1080),
        "ratio": "1:1",
        "gemini_ratio": "1:1",
        "safe_zone": (100, 100, 100, 100),   # T, B, L, R in px
        "safe_reason": "Meta may crop to landscape in some placements",
    },
    "feed-vertical": {
        "name": "Feed Vertical",
        "size": (1080, 1350),
        "ratio": "4:5",
        "gemini_ratio": "4:5",
        "safe_zone": (250, 250, 100, 100),
        "safe_reason": "Meta crops to 1:1 square in some feed placements",
    },
    "story": {
        "name": "Stories / Reels",
        "size": (1080, 1920),
        "ratio": "9:16",
        "gemini_ratio": "9:16",
        "safe_zone": (270, 380, 65, 65),
        "safe_reason": "Profile icon/timestamp at top, CTA button at bottom",
    },
    "landscape": {
        "name": "Feed Landscape",
        "size": (1200, 628),
        "ratio": "1.91:1",
        "gemini_ratio": "16:9",
        "safe_zone": (60, 60, 120, 120),
        "safe_reason": "Side cropping on mobile feed",
    },
    "marketplace": {
        "name": "Marketplace",
        "size": (1200, 1200),
        "ratio": "1:1",
        "gemini_ratio": "1:1",
        "safe_zone": (100, 100, 100, 100),
        "safe_reason": "Meta may crop edges in compact placements",
    },
}

# ─── Safe Zone Presets ────────────────────────────────────────────────────────
# Each preset defines a master canvas and the center safe area that survives
# Meta's auto-cropping across all placements within that category.

SAFE_ZONE_PRESETS = {
    "feed": {
        "name": "Feed-Optimized",
        "size": (1080, 1350),
        "ratio": "4:5",
        "gemini_ratio": "4:5",
        "safe_top": 235,     # 135px (1:1 crop) + 100px (feed UI margin)
        "safe_bottom": 235,
        "safe_left": 100,
        "safe_right": 100,
        "safe_size": (880, 880),
        "desc": "4:5 canvas — safe center survives 1:1 feed crop",
    },
    "full": {
        "name": "All-Placement",
        "size": (1080, 1920),
        "ratio": "9:16",
        "gemini_ratio": "9:16",
        "safe_top": 420,     # survives 1:1 center-crop (420px) + stories UI (270px)
        "safe_bottom": 420,
        "safe_left": 65,     # stories UI side margins
        "safe_right": 65,
        "safe_size": (950, 1080),
        "desc": "9:16 canvas — safe center survives all crops including stories/reels",
    },
}

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-image"


# ─── Helpers ──────────────────────────────────────────────────────────────────

def load_image_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def mime_from_path(path: str) -> str:
    ext = Path(path).suffix.lower()
    return {
        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
    }.get(ext, "image/png")


def pil_to_bytes(img: Image.Image, fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def resize_to_exact(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Resize to exact pixel dimensions without distortion.
    Scale to cover the target area, then center-crop to exact size."""
    iw, ih = img.size

    # Scale so the image fully covers the target (no empty space)
    scale = max(target_w / iw, target_h / ih)
    new_w = round(iw * scale)
    new_h = round(ih * scale)
    scaled = img.resize((new_w, new_h), Image.LANCZOS)

    # Center-crop to exact target dimensions
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return scaled.crop((left, top, left + target_w, top + target_h))


# ─── Outpaint (Pillow-based) ──────────────────────────────────────────────────

def _make_feather_mask(w: int, h: int, feather_px: int) -> Image.Image:
    """Create a grayscale mask: opaque center, smooth gradient at edges."""
    from PIL import ImageDraw, ImageFilter
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    inset = feather_px
    draw.rectangle([inset, inset, w - inset - 1, h - inset - 1], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=feather_px))
    return mask


def _fit_to_safe_zone(
    original: Image.Image, safe_size: Tuple[int, int],
) -> Tuple[Image.Image, int, int]:
    """Scale original to fit within safe zone, return (scaled_img, fit_w, fit_h)."""
    sw, sh = safe_size
    ow, oh = original.size
    scale = min(sw / ow, sh / oh)
    fit_w = int(ow * scale)
    fit_h = int(oh * scale)
    return original.resize((fit_w, fit_h), Image.LANCZOS), fit_w, fit_h


def outpaint_to_canvas(
    original: Image.Image,
    canvas_size: Tuple[int, int],
    safe_size: Tuple[int, int],
    margins: Tuple[int, int, int, int],
    blur_radius: int = 40,
    feather_px: int = 50,
) -> Image.Image:
    """Place original in center safe zone, fill bleed with blurred background.

    1. Stretch original to full canvas and blur it heavily → bleed background
    2. Scale original to fit within safe zone (no distortion)
    3. Create a feather mask so edges blend smoothly into the background
    4. Composite sharp original over blurred background using the mask
    """
    tw, th = canvas_size
    sw, sh = safe_size
    st, sb, sl, sr = margins
    original = original.convert("RGB")

    # Blurred background — stretch original to full canvas, blur
    from PIL import ImageFilter
    bg = original.resize((tw, th), Image.LANCZOS)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    # Scale original to fit within safe zone
    sharp, fit_w, fit_h = _fit_to_safe_zone(original, safe_size)

    # Feather mask for smooth edge blending
    mask = _make_feather_mask(fit_w, fit_h, feather_px)

    # Composite with feathered edges
    x_off = sl + (sw - fit_w) // 2
    y_off = st + (sh - fit_h) // 2
    bg.paste(sharp, (x_off, y_off), mask)

    return bg


def outpaint_with_ai_background(
    original: Image.Image,
    bg_image: Image.Image,
    canvas_size: Tuple[int, int],
    safe_size: Tuple[int, int],
    margins: Tuple[int, int, int, int],
    feather_px: int = 50,
) -> Image.Image:
    """Composite original over an AI-generated background with feathered edges.

    1. Resize AI-generated background to exact canvas size
    2. Scale original to fit within safe zone
    3. Feather-blend the original onto the AI background
    """
    tw, th = canvas_size
    sw, sh = safe_size
    st, sb, sl, sr = margins
    original = original.convert("RGB")

    # AI-generated background scaled to canvas
    bg = bg_image.convert("RGB").resize((tw, th), Image.LANCZOS)

    # Scale original to fit safe zone
    sharp, fit_w, fit_h = _fit_to_safe_zone(original, safe_size)

    # Feather mask
    mask = _make_feather_mask(fit_w, fit_h, feather_px)

    # Composite
    x_off = sl + (sw - fit_w) // 2
    y_off = st + (sh - fit_h) // 2
    bg.paste(sharp, (x_off, y_off), mask)

    return bg


# ─── .env loader ─────────────────────────────────────────────────────────────

def load_env():
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                val = val.strip().strip('"').strip("'")
                os.environ.setdefault(key.strip(), val)

load_env()


# ─── Step 1: Analyze ─────────────────────────────────────────────────────────

ANALYSIS_PROMPT = """Analyze this advertisement image in precise detail. I need to faithfully recreate it at different aspect ratios.

Return the following:

1. **EXACT TEXT** — Every piece of text verbatim, in reading order. Note hierarchy:
   - Headline / main text
   - Subheadline / secondary text
   - Call-to-action (button text, links)
   - Fine print / disclaimers
   - Any other text (prices, dates, codes)

2. **BRAND ELEMENTS** — Logo description, brand name, brand colors (be specific).

3. **VISUAL STYLE** — Color palette, typography feel (bold/thin, serif/sans), overall mood.

4. **LAYOUT** — How elements are arranged: product placement, text position, spacing.

5. **PRODUCT / SUBJECT** — What is being advertised. Describe product imagery in detail.

6. **BACKGROUND** — Solid color, gradient, photograph, pattern, etc. Describe precisely.

Be exhaustive. Every word of text, every visual detail matters."""


def analyze_ad(image_bytes: bytes, mime: str, model: str, client=None) -> str:
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime),
            ANALYSIS_PROMPT,
        ],
    )
    return response.text


# ─── Step 2: Generate ────────────────────────────────────────────────────────

def build_generation_prompt(analysis: str, fmt: dict) -> str:
    tw, th = fmt["size"]
    return f"""Redesign this advertisement for a {fmt['ratio']} aspect ratio ({tw}x{th} pixels).
This will be used as a {fmt['name']} ad on Meta (Facebook / Instagram).

ABSOLUTE REQUIREMENTS:
- Reproduce ALL text EXACTLY as it appears in the original — same words, same
  capitalization, same punctuation. Do NOT paraphrase, shorten, or alter any text.
- Match the brand colors, typography style, and overall aesthetic faithfully.
- Recompose the layout so it looks like it was DESIGNED for {fmt['ratio']} natively.
  Do not just stretch, pad, or letterbox the original.
- Keep the visual hierarchy: headline prominent, CTA clearly visible, product focal.
- The result must look like a polished, professional ad — clean and modern.

ORIGINAL AD ANALYSIS:
{analysis}

Generate a single clean {fmt['ratio']} advertisement image that faithfully reproduces
this ad's content and style at the new aspect ratio."""


def generate_ad(
    image_bytes: bytes,
    mime: str,
    analysis: str,
    fmt: dict,
    model: str,
    client=None,
) -> Image.Image | None:
    prompt = build_generation_prompt(analysis, fmt)

    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime),
            prompt,
        ],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE", "TEXT"],
            image_config=types.ImageConfig(
                aspect_ratio=fmt["gemini_ratio"],
            ),
        ),
    )

    # Extract the image part from the response
    if not response.candidates:
        return None
    for part in response.candidates[0].content.parts:
        if part.inline_data and part.inline_data.mime_type.startswith("image/"):
            img = Image.open(io.BytesIO(part.inline_data.data))
            print(f"[DEBUG] Gemini returned {img.size[0]}x{img.size[1]} "
                  f"(requested {fmt['gemini_ratio']})", end=" ... ", flush=True)
            return img
    return None


# ─── Safe Zone Generation ────────────────────────────────────────────────────

def build_safe_zone_prompt(analysis: str, preset: dict) -> str:
    tw, th = preset["size"]
    sw, sh = preset["safe_size"]
    st, sb, sl, sr = preset["safe_top"], preset["safe_bottom"], preset["safe_left"], preset["safe_right"]
    return f"""Redesign this advertisement as a single {preset['ratio']} image ({tw}x{th} pixels).

This ONE image will be uploaded to Meta (Facebook / Instagram) and auto-cropped
into multiple placements (feed 1:1, feed 4:5, stories 9:16, landscape 16:9).
Meta crops FROM THE CENTER, so all important content must be in the CENTER SAFE ZONE.

SAFE ZONE RULES — THIS IS CRITICAL:
- The canvas is {tw}x{th} pixels.
- The SAFE ZONE is the center {sw}x{sh} pixels ({sl}px from left, {sr}px from right,
  {st}px from top, {sb}px from bottom).
- ALL text, logos, CTAs, headlines, brand names, and key product imagery MUST be
  INSIDE the safe zone. Nothing important outside it.
- The outer area ({st}px top, {sb}px bottom, {sl}px left, {sr}px right) is the
  BLEED ZONE — only background color, patterns, or non-essential decorative elements
  should extend here. This area WILL be cropped off in some placements.

DESIGN REQUIREMENTS:
- Reproduce ALL text EXACTLY as in the original — same words, capitalization, punctuation.
- Match brand colors, typography style, and aesthetic faithfully.
- Center the composition. The ad should look great at the full {preset['ratio']} size
  AND still make sense when center-cropped to a 1:1 square.
- Keep visual hierarchy: headline prominent, CTA clearly visible, product focal.
- The result must look polished and professional.

ORIGINAL AD ANALYSIS:
{analysis}

Generate a single {preset['ratio']} advertisement image with all important content
concentrated in the center {sw}x{sh} safe zone."""


def generate_safe_zone_ad(
    image_bytes: bytes,
    mime: str,
    analysis: str,
    preset: dict,
    model: str,
    client=None,
) -> Image.Image | None:
    prompt = build_safe_zone_prompt(analysis, preset)

    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime),
            prompt,
        ],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE", "TEXT"],
            image_config=types.ImageConfig(
                aspect_ratio=preset["gemini_ratio"],
            ),
        ),
    )
    if not response.candidates:
        return None
    for part in response.candidates[0].content.parts:
        if part.inline_data and part.inline_data.mime_type.startswith("image/"):
            img = Image.open(io.BytesIO(part.inline_data.data))
            print(f"[DEBUG] Gemini returned {img.size[0]}x{img.size[1]}", end=" ... ", flush=True)
            return img
    return None


# ─── Blend: AI background + feathered composite ─────────────────────────────

BACKGROUND_PROMPT_TEMPLATE = """Look at this advertisement image carefully.

I need you to generate ONLY the background — no text, no logos, no icons, no
product imagery, no buttons, no foreground elements whatsoever.

Reproduce JUST the background at a {ratio} aspect ratio:
{bg_description}

The image must contain ONLY the background: the gradient, colors, patterns, or
photographic backdrop. It must be completely clean — no text, no shapes, no UI
elements. Think of it as the empty canvas behind the ad before any content was
placed on it.

ORIGINAL AD ANALYSIS (for reference):
{analysis}

Generate a clean {ratio} background image matching this ad's visual style."""


def generate_background(
    image_bytes: bytes,
    mime: str,
    analysis: str,
    preset: dict,
    model: str,
    client=None,
) -> Image.Image | None:
    """Ask the AI to generate just the background/gradient at the target canvas size."""
    # Extract background description from the analysis
    bg_desc = "Match the exact colors, gradient direction, and style from the original."
    for line in analysis.split("\n"):
        lower = line.lower()
        if "background" in lower or "gradient" in lower:
            bg_desc += f"\n{line.strip()}"

    prompt = BACKGROUND_PROMPT_TEMPLATE.format(
        ratio=preset["ratio"],
        bg_description=bg_desc,
        analysis=analysis,
    )

    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime),
            prompt,
        ],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE", "TEXT"],
            image_config=types.ImageConfig(
                aspect_ratio=preset["gemini_ratio"],
            ),
        ),
    )
    if not response.candidates:
        return None
    for part in response.candidates[0].content.parts:
        if part.inline_data and part.inline_data.mime_type.startswith("image/"):
            img = Image.open(io.BytesIO(part.inline_data.data))
            print(f"[DEBUG] Gemini bg {img.size[0]}x{img.size[1]}", end=" ... ", flush=True)
            return img
    return None


# ─── Step 3: Verify ──────────────────────────────────────────────────────────

VERIFY_PROMPT_TEMPLATE = """Compare the text in this generated advertisement against the original text below.

ORIGINAL AD TEXT AND DETAILS:
{analysis}

Instructions:
1. Read ALL text visible in this generated image.
2. Compare word-for-word against the original text listed above.
3. Report:
   - MATCHES: text that is reproduced correctly
   - MISSING: text from the original that is absent
   - CHANGED: text that was altered, misspelled, or reworded
   - ADDED: text that was not in the original
4. Overall verdict: PERFECT | MINOR ISSUES | MAJOR ISSUES"""


def verify_text(
    generated_bytes: bytes,
    mime: str,
    analysis: str,
    model: str,
    client=None,
) -> str:
    verify_prompt = VERIFY_PROMPT_TEMPLATE.format(analysis=analysis)
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=generated_bytes, mime_type=mime),
            verify_prompt,
        ],
    )
    return response.text


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Redesign ads for every Meta format using Gemini AI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python src/ad_resizer.py ad.png                          All 5 formats
  python src/ad_resizer.py ad.png -f feed-square story     Just those two
  python src/ad_resizer.py ad.png --verify                 Check text accuracy
  python src/ad_resizer.py ad.png --dry-run                Analyze only, no generation
  python src/ad_resizer.py ad.png --safe-zone              AI regenerates with safe zone (4:5)
  python src/ad_resizer.py ad.png --safe-zone full         AI regenerates with safe zone (9:16)
  python src/ad_resizer.py ad.png --outpaint               Outpaint: blurred bleed, instant (4:5)
  python src/ad_resizer.py ad.png --outpaint full          Outpaint for all placements (9:16)
  python src/ad_resizer.py ad.png --blend                  AI background + feathered original (4:5)
  python src/ad_resizer.py ad.png --blend full             AI background + feathered original (9:16)

environment:
  GEMINI_API_KEY  Your Google AI API key (get one at https://aistudio.google.com/apikey)
        """,
    )
    parser.add_argument("input", help="Path to the source ad image")
    parser.add_argument(
        "-s", "--safe-zone", nargs="?", const="feed",
        choices=list(SAFE_ZONE_PRESETS.keys()),
        help="Generate ONE image with a center safe zone for auto-cropping. "
             "Presets: 'feed' (4:5, default) or 'full' (9:16, covers stories/reels too)",
    )
    parser.add_argument(
        "--outpaint", nargs="?", const="feed",
        choices=list(SAFE_ZONE_PRESETS.keys()),
        help="Outpaint mode: place original in center safe zone, fill bleed "
             "with blurred background. No AI needed. "
             "Presets: 'feed' (4:5, default) or 'full' (9:16)",
    )
    parser.add_argument(
        "--blend", nargs="?", const="feed",
        choices=list(SAFE_ZONE_PRESETS.keys()),
        help="Blend mode: AI regenerates JUST the background/gradient at canvas "
             "size, then feathers the original ad on top. Best of both worlds. "
             "Presets: 'feed' (4:5, default) or 'full' (9:16)",
    )
    parser.add_argument(
        "-f", "--formats", nargs="+",
        choices=list(META_FORMATS.keys()) + ["all"], default=["all"],
        help="Target formats (default: all). Ignored when --safe-zone or --outpaint is used.",
    )
    parser.add_argument("-o", "--output", default="output", help="Output directory")
    parser.add_argument(
        "-v", "--verify", action="store_true",
        help="Verify text accuracy in each generated image",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Only analyze the original ad, don't generate",
    )
    parser.add_argument(
        "-q", "--quality", type=int, default=95,
        help="JPEG quality 1-100 (default 95). Set 100 for PNG output.",
    )
    parser.add_argument(
        "--model", default=None,
        help="Gemini model ID override (default: gemini-2.5-flash-image)",
    )
    args = parser.parse_args()

    # ── Validate ──────────────────────────────────────────────────────────
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Error: file not found: {input_path}")
        sys.exit(1)

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    src_img = Image.open(input_path)
    stem = input_path.stem

    # ── Outpaint mode: no AI needed, just Pillow ─────────────────────
    if args.outpaint:
        _run_outpaint(args, stem, src_img, output_dir)
        return

    # ── AI modes need a Gemini API key ────────────────────────────────
    image_bytes = load_image_bytes(str(input_path))
    mime = mime_from_path(str(input_path))

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY environment variable is not set.")
        print("Get a free key at https://aistudio.google.com/apikey")
        sys.exit(1)
    client = genai.Client(api_key=api_key)
    model = args.model or DEFAULT_GEMINI_MODEL

    # ── Route ─────────────────────────────────────────────────────────
    if args.blend:
        _run_blend(args, image_bytes, mime, stem, src_img,
                   client, model, output_dir)
    elif args.safe_zone:
        _run_safe_zone(args, image_bytes, mime, stem, src_img,
                       client, model, output_dir)
    else:
        formats = list(META_FORMATS.keys()) if "all" in args.formats else args.formats
        _run_multi_format(args, formats, image_bytes, mime, stem, src_img,
                          client, model, output_dir)


def _run_blend(args, image_bytes, mime, stem, src_img,
               client, model, output_dir):
    preset = SAFE_ZONE_PRESETS[args.blend]
    tw, th = preset["size"]
    sw, sh = preset["safe_size"]
    st, sb, sl, sr = preset["safe_top"], preset["safe_bottom"], preset["safe_left"], preset["safe_right"]

    print(f"  Source   : {args.input} ({src_img.size[0]}x{src_img.size[1]})")
    print(f"  Model    : {model}")
    print(f"  Mode     : Blend ({preset['name']})")
    print(f"  Canvas   : {tw}x{th} ({preset['ratio']})")
    print(f"  Safe zone: {sw}x{sh} center — original feathered on top")
    print()

    # ── Step 1: Analyze ───────────────────────────────────────────────
    print("[1/3] Analyzing original ad...")
    try:
        analysis = analyze_ad(image_bytes, mime, model, client=client)
    except Exception as e:
        print(f"  Analysis failed: {e}")
        sys.exit(1)
    print("  Done — extracted text, style, and layout details.")
    print()

    if args.dry_run:
        print("── Analysis Result ──")
        print(analysis)
        print()
        print("Dry run complete. No images generated.")
        return

    # ── Step 2: Generate background, then composite ───────────────────
    print(f"[2/3] Generating AI background ({tw}x{th}) ...", end=" ", flush=True)
    try:
        bg_image = generate_background(
            image_bytes, mime, analysis, preset, model, client=client,
        )
        if bg_image is None:
            print("FAILED — no background image in response")
            sys.exit(1)

        print("compositing ...", end=" ", flush=True)
        final = outpaint_with_ai_background(
            src_img, bg_image,
            canvas_size=(tw, th),
            safe_size=(sw, sh),
            margins=(st, sb, sl, sr),
        )

        ext = "png" if args.quality == 100 else "jpg"
        out_path = output_dir / f"{stem}_blend_{args.blend}_{tw}x{th}.{ext}"
        if ext == "jpg":
            final.save(str(out_path), "JPEG", quality=args.quality)
        else:
            final.save(str(out_path), "PNG")

        print(f"OK -> {out_path}")
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    print()

    # ── Step 3: Verify ────────────────────────────────────────────────
    if args.verify:
        print("[3/3] Verifying text accuracy...\n")
        try:
            gen_bytes = load_image_bytes(str(out_path))
            gen_mime = mime_from_path(str(out_path))
            report = verify_text(gen_bytes, gen_mime, analysis, model, client=client)
            for line in report.strip().split("\n"):
                print(f"  {line}")
        except Exception as e:
            print(f"  Verification failed: {e}")
        print()
    else:
        print("[3/3] Verification skipped (use --verify to enable)")

    # ── Summary ───────────────────────────────────────────────────────
    print()
    print(f"Done! Blended ad saved to {out_path}")
    print(f"  Background: AI-generated {preset['ratio']} gradient/pattern")
    print(f"  Foreground: original ad feathered into center {sw}x{sh} safe zone")
    print(f"  Bleed     : top {st}px, bottom {sb}px, left {sl}px, right {sr}px")


def _run_outpaint(args, stem, src_img, output_dir):
    preset = SAFE_ZONE_PRESETS[args.outpaint]
    tw, th = preset["size"]
    sw, sh = preset["safe_size"]
    st, sb, sl, sr = preset["safe_top"], preset["safe_bottom"], preset["safe_left"], preset["safe_right"]

    print(f"  Source   : {args.input} ({src_img.size[0]}x{src_img.size[1]})")
    print(f"  Mode     : Outpaint ({preset['name']})")
    print(f"  Canvas   : {tw}x{th} ({preset['ratio']})")
    print(f"  Safe zone: {sw}x{sh} center — original ad placed here (pixel-perfect)")
    print(f"  Bleed    : top {st}px, bottom {sb}px, left {sl}px, right {sr}px — blurred fill")
    print()

    print("Outpainting ...", end=" ", flush=True)
    result = outpaint_to_canvas(
        src_img,
        canvas_size=(tw, th),
        safe_size=(sw, sh),
        margins=(st, sb, sl, sr),
    )

    ext = "png" if args.quality == 100 else "jpg"
    out_path = output_dir / f"{stem}_outpaint_{args.outpaint}_{tw}x{th}.{ext}"
    if ext == "jpg":
        result.save(str(out_path), "JPEG", quality=args.quality)
    else:
        result.save(str(out_path), "PNG")

    print(f"OK -> {out_path}")
    print()
    print(f"Done! Upload {out_path} to Meta and let it auto-crop.")
    print(f"  Original ad is pixel-perfect in the center {sw}x{sh} safe zone.")
    print(f"  Bleed zone is a blurred extension — safe to crop off.")
    print(f"  No AI API calls were made (pure Pillow).")


def _run_safe_zone(args, image_bytes, mime, stem, src_img,
                   client, model, output_dir):
    preset = SAFE_ZONE_PRESETS[args.safe_zone]
    tw, th = preset["size"]
    sw, sh = preset["safe_size"]

    print(f"  Source   : {args.input} ({src_img.size[0]}x{src_img.size[1]})")
    print(f"  Model    : {model}")
    print(f"  Mode     : Safe Zone ({preset['name']})")
    print(f"  Canvas   : {tw}x{th} ({preset['ratio']})")
    print(f"  Safe zone: {sw}x{sh} center ({preset['desc']})")
    print()

    # ── Step 1: Analyze ───────────────────────────────────────────────
    print("[1/3] Analyzing original ad...")
    try:
        analysis = analyze_ad(image_bytes, mime, model, client=client)
    except Exception as e:
        print(f"  Analysis failed: {e}")
        sys.exit(1)
    print("  Done — extracted text, style, and layout details.")
    print()

    if args.dry_run:
        print("── Analysis Result ──")
        print(analysis)
        print()
        print("Dry run complete. No images generated.")
        return

    # ── Step 2: Generate one master image ─────────────────────────────
    print(f"[2/3] Generating safe-zone master ({tw}x{th}) ...", end=" ", flush=True)
    try:
        generated = generate_safe_zone_ad(
            image_bytes, mime, analysis, preset, model, client=client,
        )
        if generated is None:
            print("FAILED — no image in response")
            sys.exit(1)

        final = resize_to_exact(generated.convert("RGB"), tw, th)

        ext = "png" if args.quality == 100 else "jpg"
        out_path = output_dir / f"{stem}_safe-zone_{args.safe_zone}_{tw}x{th}.{ext}"
        if ext == "jpg":
            final.save(str(out_path), "JPEG", quality=args.quality)
        else:
            final.save(str(out_path), "PNG")

        print(f"OK -> {out_path}")
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    print()

    # ── Step 3: Verify ────────────────────────────────────────────────
    if args.verify:
        print("[3/3] Verifying text accuracy...\n")
        try:
            gen_bytes = load_image_bytes(str(out_path))
            gen_mime = mime_from_path(str(out_path))
            report = verify_text(gen_bytes, gen_mime, analysis, model, client=client)
            for line in report.strip().split("\n"):
                print(f"  {line}")
        except Exception as e:
            print(f"  Verification failed: {e}")
        print()
    else:
        print("[3/3] Verification skipped (use --verify to enable)")

    # ── Summary ───────────────────────────────────────────────────────
    print()
    print(f"Done! Safe-zone master saved to {out_path}")
    print(f"  Canvas : {tw}x{th} — upload this to Meta")
    print(f"  Safe   : {sw}x{sh} center — all text/logos/CTAs inside this area")
    print(f"  Bleed  : top {preset['safe_top']}px, bottom {preset['safe_bottom']}px, "
          f"left {preset['safe_left']}px, right {preset['safe_right']}px — decorative only")


def _run_multi_format(args, formats, image_bytes, mime, stem, src_img,
                      client, model, output_dir):
    print(f"  Source  : {args.input} ({src_img.size[0]}x{src_img.size[1]})")
    print(f"  Model   : {model}")
    print(f"  Formats : {', '.join(formats)}")
    print()

    # ── Step 1: Analyze ───────────────────────────────────────────────────
    print("[1/3] Analyzing original ad...")
    try:
        analysis = analyze_ad(image_bytes, mime, model, client=client)
    except Exception as e:
        print(f"  Analysis failed: {e}")
        sys.exit(1)
    print("  Done — extracted text, style, and layout details.")
    print()

    if args.dry_run:
        print("── Analysis Result ──")
        print(analysis)
        print()
        print("Dry run complete. No images generated.")
        return

    # ── Step 2: Generate ──────────────────────────────────────────────────
    print(f"[2/3] Generating {len(formats)} format(s)...\n")
    results = {}

    for fmt_key in formats:
        fmt = META_FORMATS[fmt_key]
        tw, th = fmt["size"]
        label = f"  {fmt['name']} ({tw}x{th}, {fmt['ratio']})"
        print(f"{label} ...", end=" ", flush=True)

        try:
            generated = generate_ad(
                image_bytes, mime, analysis, fmt, model, client=client,
            )
            if generated is None:
                print("FAILED — no image in response")
                continue

            final = resize_to_exact(generated.convert("RGB"), tw, th)

            ext = "png" if args.quality == 100 else "jpg"
            ratio_label = fmt["ratio"].replace(":", "x", 1).replace(".", "_")
            out_path = output_dir / f"{stem}_{fmt_key}_{ratio_label}_{tw}x{th}.{ext}"
            if ext == "jpg":
                final.save(str(out_path), "JPEG", quality=args.quality)
            else:
                final.save(str(out_path), "PNG")

            results[fmt_key] = out_path
            print(f"OK -> {out_path}")
        except Exception as e:
            print(f"ERROR: {e}")

        # Small delay to stay under rate limits
        if fmt_key != formats[-1]:
            time.sleep(1)

    print()

    # ── Step 3: Verify ────────────────────────────────────────────────────
    if args.verify and results:
        print(f"[3/3] Verifying text accuracy...\n")
        for fmt_key, out_path in results.items():
            fmt = META_FORMATS[fmt_key]
            print(f"  {fmt['name']}:")
            try:
                gen_bytes = load_image_bytes(str(out_path))
                gen_mime = mime_from_path(str(out_path))
                report = verify_text(gen_bytes, gen_mime, analysis, model, client=client)
                for line in report.strip().split("\n"):
                    print(f"    {line}")
            except Exception as e:
                print(f"    Verification failed: {e}")
            print()
            time.sleep(1)
    else:
        print("[3/3] Verification skipped (use --verify to enable)")

    # ── Summary ───────────────────────────────────────────────────────────
    print()
    if results:
        print(f"Done! {len(results)} ad(s) saved to {output_dir}/")
        for fmt_key, path in results.items():
            fmt = META_FORMATS[fmt_key]
            print(f"  {fmt['name']:20s} -> {path}")
    else:
        print("No ads were generated. Check errors above.")


if __name__ == "__main__":
    main()
