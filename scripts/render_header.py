#!/usr/bin/env python3
"""Draw the README header art (`docs/header.png`, 1200x630) from the app's own theme.

The image is drawn at twice its size and scaled down, which gives smoother text edges. Colors,
the font, the corner radius and the type sizes all come from `agent_desk.theme`, and the frame
on the right is a real approval frame from `ApprovalView().mock_frames()`, so the header follows
the theme when it changes. The text is English, like the README. Same input, same bytes.

    uv run python scripts/render_header.py --out docs/header.png
"""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from agent_desk.theme import Theme, font_path, get_theme
from agent_desk.views.approval import ApprovalView

SIZE = (1200, 630)
SCALE = 2
FRAME = "short-landscape"
NAME = "agent-desk"
TAGLINE = "Approve coding-agent prompts from your desk"
SUMMARY = (
    "A physical desk companion for coding agents: approve prompts and watch usage "
    "from a macro pad and a small display."
)
FOOTER = "MIT · macOS · Python 3.14"


def _wrap(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int
) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=font) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def render(theme: Theme) -> Image.Image:
    palette, material, sizes = theme.palette, theme.material, theme.font_sizes
    space = material.spacing
    width, height = SIZE[0] * SCALE, SIZE[1] * SCALE
    margin = space.lg * 2 * SCALE
    image = Image.new("RGB", (width, height), palette.background)
    draw = ImageDraw.Draw(image)

    frame = ApprovalView(mode=theme.mode, loc="en").mock_frames()[FRAME].convert("RGB")
    frame = frame.resize((frame.width * SCALE, frame.height * SCALE), Image.Resampling.NEAREST)
    pad = space.sm * SCALE
    box_right = width - margin
    box_left = box_right - frame.width - 2 * pad
    box_top = (height - frame.height) // 2 - pad
    box_bottom = box_top + frame.height + 2 * pad
    draw.rounded_rectangle(
        (box_left, box_top, box_right, box_bottom),
        radius=material.radius * SCALE,
        fill=palette.background,
        outline=palette.border,
        width=material.border_width * 2 * SCALE,
    )
    image.paste(frame, (box_left + pad, box_top + pad))

    bold, regular = font_path("bold"), font_path("regular")
    name_font = ImageFont.truetype(bold, sizes.title * 3 * SCALE)
    tag_font = ImageFont.truetype(bold, sizes.body * 3 // 2 * SCALE)
    text_font = ImageFont.truetype(regular, sizes.body * 3 // 2 * SCALE)
    foot_font = ImageFont.truetype(regular, sizes.body * SCALE)
    column = box_left - margin - space.lg * SCALE

    y = margin + space.lg * SCALE
    draw.text((margin, y), NAME, font=name_font, fill=palette.foreground)
    y += sizes.title * 3 * SCALE + space.lg * SCALE
    for line in _wrap(draw, TAGLINE, tag_font, column):
        draw.text((margin, y), line, font=tag_font, fill=palette.primary)
        y += (sizes.body * 3 // 2 + space.sm) * SCALE
    y += space.md * SCALE
    for line in _wrap(draw, SUMMARY, text_font, column):
        draw.text((margin, y), line, font=text_font, fill=palette.muted_foreground)
        y += (sizes.body * 3 // 2 + space.sm) * SCALE
    foot_y = height - margin - sizes.body * SCALE
    draw.text((margin, foot_y), FOOTER, font=foot_font, fill=palette.muted_foreground)

    return image.resize(SIZE, Image.Resampling.LANCZOS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the README header art.")
    parser.add_argument("--out", type=Path, default=Path("docs/header.png"))
    args = parser.parse_args(argv)
    out: Path = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    render(get_theme("dark")).save(out, format="PNG", optimize=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
