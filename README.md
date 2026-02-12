# Ad Resizer

One command. All 3 Meta ad ratios. Done.

```bash
python src/ad_resizer.py my-ad.png --formats feed-square feed-vertical story
```

That single command takes your source ad and generates all 3 Meta ad formats at once — properly composed, not just cropped or stretched.

## Why This Exists

Meta runs your ads across three aspect ratios: square feeds, vertical feeds, and full-screen Stories/Reels. Each one crops differently, and Meta will auto-crop your image to fit.

The result: headlines get cut off, CTAs disappear, layouts look broken.

Your options are to manually resize every ad into 3 versions, or let Meta butcher them. This tool gives you a third option — feed in one ad, get back all 3 Meta ratios with the layout intelligently recomposed by AI.

## The 3 Meta Ad Ratios

| Format | Pixels | Ratio | Where It Runs |
|--------|--------|-------|---------------|
| **Feed Square** | 1080x1080 | 1:1 | Facebook feed, Instagram feed |
| **Feed Vertical** | 1080x1350 | 4:5 | Instagram feed (takes up more screen = better engagement) |
| **Stories / Reels** | 1080x1920 | 9:16 | Instagram Stories, Facebook Stories, Reels |

These three ratios cover every major Meta ad placement.

## Quick Start

### 1. Install

```bash
pip install -r requirements.txt
```

### 2. Add your Gemini API key

Create a `.env` file in the project root:

```
GEMINI_API_KEY=your_key_here
```

Get a free key at [Google AI Studio](https://aistudio.google.com/apikey).

### 3. Generate all 3 Meta ad ratios

```bash
python src/ad_resizer.py my-ad.png --formats feed-square feed-vertical story
```

All 3 formats land in the `output/` folder, ready to upload to Ads Manager.

## How It Works

1. **Analyzes** your ad — extracts every word of text, brand colors, typography, layout, and visual style
2. **Redesigns** each format from scratch — the AI recomposes the layout natively for each ratio instead of just cropping
3. **Preserves text exactly** — headlines, CTAs, fine print are reproduced verbatim
4. **Resizes to exact pixels** — output matches Meta's spec precisely, no distortion

## Usage

### Generate all 3 Meta ratios (the main use case)

```bash
python src/ad_resizer.py my-ad.png --formats feed-square feed-vertical story
```

### Just one or two formats

```bash
python src/ad_resizer.py my-ad.png --formats feed-square story
python src/ad_resizer.py my-ad.png --formats feed-vertical
```

### Verify text accuracy

Add `--verify` to have the AI check that all text was reproduced correctly:

```bash
python src/ad_resizer.py my-ad.png --formats feed-square feed-vertical story --verify
```

### Preview the analysis without generating

```bash
python src/ad_resizer.py my-ad.png --dry-run
```

### Alternative modes

If you'd rather not have the AI fully regenerate your ad, there are three other approaches:

**Safe-zone** — AI creates one master image with all content centered so Meta's auto-crop can't cut anything important:

```bash
python src/ad_resizer.py my-ad.png --safe-zone          # 4:5 master
python src/ad_resizer.py my-ad.png --safe-zone full      # 9:16 master (covers Stories/Reels)
```

**Outpaint** — Places your original ad in the center and fills the extra space with a blurred version. Instant, no AI calls:

```bash
python src/ad_resizer.py my-ad.png --outpaint            # 4:5 canvas
python src/ad_resizer.py my-ad.png --outpaint full        # 9:16 canvas
```

**Blend** — AI generates a matching background/gradient, then composites your original on top with feathered edges:

```bash
python src/ad_resizer.py my-ad.png --blend               # 4:5 canvas
python src/ad_resizer.py my-ad.png --blend full           # 9:16 canvas
```

### All options

```
python src/ad_resizer.py [input] [options]

Options:
  -f, --formats       feed-square, feed-vertical, story, landscape, marketplace, all (default: all)
  -s, --safe-zone     One crop-safe master image (feed or full)
  --outpaint          Blurred bleed fill, no AI needed (feed or full)
  --blend             AI background + feathered original (feed or full)
  -o, --output        Output directory (default: output/)
  -v, --verify        Check text accuracy in generated images
  --dry-run           Analyze only, skip generation
  -q, --quality       JPEG quality 1-100 (default: 95, use 100 for PNG)
  --model             Gemini model override (default: gemini-2.5-flash-image)
```

## Requirements

- Python 3.10+
- [Pillow](https://pypi.org/project/Pillow/)
- [google-genai](https://pypi.org/project/google-genai/)
- [Gemini API key](https://aistudio.google.com/apikey) (free tier available)
