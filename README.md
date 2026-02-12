# Ad Resizer

Redesign any ad for every Meta (Facebook/Instagram) format using Gemini AI.

Feed one source image in, get perfectly composed versions out — at every aspect ratio Meta needs. No more manually cropping and hoping the text doesn't get cut off.

## The Problem

Meta runs your ads across a dozen placements — feed squares, vertical posts, Stories, Reels, landscape banners. Each one crops differently. You either:

1. Manually create 5+ versions of every ad (tedious)
2. Let Meta auto-crop and hope for the best (your headline gets chopped)
3. Use this tool and let AI redesign each format natively

## What It Does

Ad Resizer analyzes your original ad — every word of text, brand colors, layout, typography — then generates new versions purpose-built for each Meta format. Text stays accurate. Branding stays consistent. Layouts are recomposed, not just stretched.

### Supported Formats

| Format | Size | Ratio | Use Case |
|--------|------|-------|----------|
| Feed Square | 1080x1080 | 1:1 | Facebook/Instagram feed |
| Feed Vertical | 1080x1350 | 4:5 | Instagram feed (tall) |
| Stories/Reels | 1080x1920 | 9:16 | Stories, Reels, full-screen |
| Feed Landscape | 1200x628 | 1.91:1 | Facebook feed, link ads |
| Marketplace | 1200x1200 | 1:1 | Facebook Marketplace |

### Four Modes

- **Multi-format** (default) — AI generates a unique version for each format
- **Safe-zone** — AI creates one master image with all content centered in a crop-safe zone
- **Outpaint** — Places your original in the center, fills the bleed with a blurred version (no AI needed, instant)
- **Blend** — AI generates a matching background, then composites your original on top with feathered edges

## Setup

### 1. Install dependencies

```bash
pip install Pillow google-genai
```

Or using the requirements file:

```bash
pip install -r requirements.txt
```

### 2. Get a Gemini API key

Get a free key at [Google AI Studio](https://aistudio.google.com/apikey).

### 3. Set your API key

Create a `.env` file in the project root:

```
GEMINI_API_KEY=your_key_here
```

Or set it as an environment variable:

```bash
export GEMINI_API_KEY=your_key_here
```

## Usage

### Generate all 5 formats

```bash
python src/ad_resizer.py my-ad.png
```

### Pick specific formats

```bash
python src/ad_resizer.py my-ad.png --formats feed-square story landscape
```

### Safe-zone mode (one image, all placements)

```bash
python src/ad_resizer.py my-ad.png --safe-zone          # 4:5 canvas
python src/ad_resizer.py my-ad.png --safe-zone full      # 9:16 canvas (covers Stories/Reels)
```

### Outpaint mode (instant, no AI calls)

```bash
python src/ad_resizer.py my-ad.png --outpaint            # 4:5 with blurred bleed
python src/ad_resizer.py my-ad.png --outpaint full        # 9:16 with blurred bleed
```

### Blend mode (AI background + original foreground)

```bash
python src/ad_resizer.py my-ad.png --blend               # 4:5 canvas
python src/ad_resizer.py my-ad.png --blend full           # 9:16 canvas
```

### Verify text accuracy

```bash
python src/ad_resizer.py my-ad.png --verify
```

### Preview analysis without generating

```bash
python src/ad_resizer.py my-ad.png --dry-run
```

### All options

```
usage: ad_resizer.py [-h] [-s [{feed,full}]] [--outpaint [{feed,full}]]
                     [--blend [{feed,full}]] [-f FORMATS] [-o OUTPUT]
                     [-v] [--dry-run] [-q QUALITY] [--model MODEL] input

Options:
  input                   Path to the source ad image
  -s, --safe-zone         Generate one crop-safe master image (feed or full)
  --outpaint              Blurred bleed fill, no AI needed (feed or full)
  --blend                 AI background + feathered original (feed or full)
  -f, --formats           Target formats: feed-square, feed-vertical, story, landscape, marketplace, all
  -o, --output            Output directory (default: output/)
  -v, --verify            Verify text accuracy in generated images
  --dry-run               Analyze only, skip generation
  -q, --quality           JPEG quality 1-100 (default 95, use 100 for PNG)
  --model                 Override Gemini model (default: gemini-2.5-flash-image)
```

## How It Works

1. **Analyze** — Sends your ad to Gemini to extract every piece of text, brand elements, colors, layout, and visual style
2. **Generate** — For each target format, prompts Gemini to redesign the ad natively at that aspect ratio, preserving all text verbatim
3. **Resize** — Scales the AI output to exact pixel dimensions using cover-crop (no distortion)
4. **Verify** (optional) — Sends each result back to Gemini to check text accuracy against the original

## Requirements

- Python 3.10+
- [Pillow](https://pypi.org/project/Pillow/) for image processing
- [google-genai](https://pypi.org/project/google-genai/) for Gemini API access
- A [Gemini API key](https://aistudio.google.com/apikey) (free tier available)
