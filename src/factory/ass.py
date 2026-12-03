"""ASS subtitle generation from timed script cues.

Each cue is (start_seconds, end_seconds, text). Long cues are wrapped to
at most template.max_lines_per_cue lines of at most
template.max_words_per_line words. Timings are preserved per cue; the
wrapped lines share the cue's timing.
"""
from __future__ import annotations

from .templates import Template

PLAYRES_X = 1080
PLAYRES_Y = 1920


def wrap_cue(text: str, max_words: int, max_lines: int) -> list[str]:
    """Wrap text into at most max_lines lines of at most max_words words.

    If the text is too long even for max_lines, the last line keeps the
    remaining words (truncation would silently lose script words; the
    caller validates cue length separately).
    """
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current: list[str] = []
    for word in words:
        if len(current) >= max_words and len(lines) < max_lines - 1:
            lines.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    lines.append(" ".join(current))
    return lines


def _ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    h, rem = divmod(total_cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_color(hex_rgb: str) -> str:
    """ASS colour is &HBBGGRR (alpha 00 = opaque); input is RRGGBB."""
    r, g, b = hex_rgb[0:2], hex_rgb[2:4], hex_rgb[4:6]
    return f"&H00{b}{g}{r}"


def build_ass(cues: list[tuple[float, float, str]], template: Template) -> str:
    """Build a complete ASS document for the given cues and template."""
    if not cues:
        raise ValueError("no cues to render")
    for start, end, _ in cues:
        if end <= start:
            raise ValueError(f"cue with end <= start: {start}..{end}")
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {PLAYRES_X}\n"
        f"PlayResY: {PLAYRES_Y}\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Main,{template.font},{template.font_size},"
        f"{_ass_color(template.primary_color)},&H000000FF,"
        f"{_ass_color(template.outline_color)},&H80000000,"
        f"{1 if template.bold else 0},0,0,0,100,100,0,0,1,"
        f"{template.outline},{template.shadow},{template.alignment},"
        f"{template.margin_l},{template.margin_r},{template.margin_v},1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for start, end, text in cues:
        lines = wrap_cue(text, template.max_words_per_line, template.max_lines_per_cue)
        joined = "\\N".join(lines)
        events.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Main,,0,0,0,,{joined}"
        )
    return header + "\n".join(events) + "\n"
