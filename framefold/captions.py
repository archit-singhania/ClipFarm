"""Portable burned captions for FFmpeg builds without the libass filter."""
import os
from pathlib import Path
import textwrap
import re

from .config import setting

PRESETS = {
    "bold": {"font": "bold", "size": 6.5, "color": "#ffffff", "outline": 3, "shadow": 2, "background": False},
    "clean": {"font": "regular", "size": 5.5, "color": "#ffffff", "outline": 2, "shadow": 0, "background": False},
    "contrast": {"font": "bold", "size": 6.5, "color": "#ffffff", "outline": 3, "shadow": 0, "background": True},
}
FONT_DIR = Path(__file__).resolve().parents[1] / "web" / "fonts"
BUNDLED_FONTS = {"bold": "barlow-condensed-semibold.ttf", "regular": "dm-sans.ttf"}


def caption_style(value):
    if not isinstance(value, dict) or value.get("preset", "bold") not in tuple(PRESETS):
        raise ValueError("Choose a valid caption style.")
    preset = value.get("preset", "bold")
    defaults = PRESETS[preset] | {"preset": preset, "highlight": "#ffbf55", "position": "auto",
                                "x": 50, "y": 83, "emphasis": "word", "highlight_colors": []}
    style = defaults | {key: value[key] for key in defaults.keys() & value.keys()}
    if (style["font"] not in ("bold", "regular", "mono") or style["position"] not in
            ("auto", "top", "middle", "bottom", "custom") or style["emphasis"] not in ("line", "word")
            or type(style["background"]) is not bool):
        raise ValueError("Choose a valid caption style.")
    for key, low, high in (("size", 3, 9), ("outline", 0, 6), ("shadow", 0, 6), ("x", 10, 90), ("y", 15, 85)):
        if type(style[key]) not in (float, int) or not low <= style[key] <= high:
            raise ValueError("Caption size or position is outside the supported range.")
    for key in ("color", "highlight"):
        if not isinstance(style[key], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", style[key]):
            raise ValueError("Choose a valid caption color.")
    palette = style["highlight_colors"]
    if (not isinstance(palette, list) or len(palette) > 8 or any(
            not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
            for color in palette)):
        raise ValueError("Choose up to eight valid caption highlight colors.")
    return style


def overlay_inputs(cues, directory, width, height, duration, style):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise ValueError("Install Pillow or use an FFmpeg build with the subtitles filter, then retry.") from exc
    font_path = setting("CAPTION_FONT")
    font_size = round(min(width, height) * style["size"] / 100)
    try:
        fonts = ("arialbd.ttf", "arial.ttf", "consola.ttf") if os.name == "nt" else (
            "DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "DejaVuSansMono.ttf")
        default_font = dict(zip(("bold", "regular", "mono"), fonts))[style["font"]]
        bundled = BUNDLED_FONTS.get(style["font"])
        # The website fonts are Latin subsets. Use a system font for other scripts.
        use_bundled = bundled and not any(
            0x024f < ord(char) < 0x2000 or ord(char) > 0x214f for cue in cues for char in cue[2])
        preferred = str(FONT_DIR / bundled) if use_bundled else default_font
        font = ImageFont.truetype(font_path or preferred, font_size)
    except OSError:
        font = ImageFont.load_default(size=font_size)
    strip = font_size * 5
    Image.new("RGBA", (width, strip)).save(directory / "blank.png")
    playlist = ["ffconcat version 1.0"]
    position = 0

    def show(name, millis):
        if millis > 0:
            playlist.extend((f"file '{name}'", f"duration {millis/1000:.3f}"))

    for index, (start, end, text, *emphasis) in enumerate(cues):
        if end <= position:
            continue
        start = max(start, position)
        show("blank.png", start-position)
        name = f"cue-{index}.png"
        image = Image.new("RGBA", (width, strip))
        draw = ImageDraw.Draw(image)
        lines = textwrap.fill(text, width=max(12, int(width / font_size * 1.35)), max_lines=3, placeholder="…")
        spacing = round(font_size*.12)
        stroke = round(style["outline"] * min(width, height) / 1080)
        left, top, right, bottom = draw.multiline_textbbox((0, 0), lines, font=font,
            spacing=spacing, align="center", stroke_width=stroke)
        text_width = right-left
        margin = max(font_size//4, stroke+2)
        if text_width > width-4*margin:
            lines = textwrap.fill(text, width=max(8, int(width / font_size)), max_lines=3, placeholder="…")
            left, top, right, bottom = draw.multiline_textbbox((0, 0), lines, font=font,
                spacing=spacing, align="center", stroke_width=stroke)
            text_width = right-left
        center = width*style["x"]/100 if style["position"] == "custom" else width/2
        x = min(width-text_width-margin*2, max(margin*2, center-text_width/2))
        y = (strip-bottom+top)//2
        if style["background"]:
            draw.rounded_rectangle((x-margin,y-margin,x+text_width+margin,y+bottom-top+margin),
                                   radius=margin, fill="#111016e8")
        shadow = round(style["shadow"] * min(width, height) / 1080)
        if shadow:
            draw.multiline_text((x-left+shadow,y-top+shadow), lines, font=font, align="center",
                                fill="#111016", spacing=spacing)
        draw.multiline_text((x-left,y-top), lines, font=font, align="center", fill=style["color"],
                            stroke_width=stroke, stroke_fill="#111016", spacing=spacing)
        if emphasis:
            mask = Image.new("L", image.size)
            mask_draw = ImageDraw.Draw(mask)
            # Match the layout of Pillow's centered multiline text.
            baseline = draw.textbbox((0, 0), "A", font=font, stroke_width=stroke)[3] + stroke + spacing
            for line_index, line in enumerate(lines.splitlines()):
                match = re.search(r"(?<!\S)" + re.escape(emphasis[0]) + r"(?!\S)", line)
                if match:
                    length = draw.textlength(line, font=font)
                    widest = max(draw.textlength(row, font=font) for row in lines.splitlines())
                    start_x = x-left+(widest-length)/2+draw.textlength(line[:match.start()],font=font)
                    mask_draw.text((start_x,y-top+line_index*baseline),match.group(),font=font,fill=255)
                    palette = style.get("highlight_colors") or [style["highlight"]]
                    image.paste(palette[index % len(palette)], (0,0,width,strip), mask)
                    break
        image.save(directory / name)
        show(name, end-start)
        position = end
    show("blank.png", round(duration*1000)-position)
    playlist.append("file 'blank.png'")
    path = directory / "cues.ffconcat"
    path.write_text("\n".join(playlist) + "\n")
    return ["-protocol_whitelist", "file", "-f", "concat", "-safe", "1", "-i", str(path)]
