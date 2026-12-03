"""Render templates: config-driven styling and safe-zone geometry.

Safe-zone rule (Phase 3.5): the subtitle block's bottom edge must stay
above y=1248 (65% of a 1920-tall frame). MarginV is the distance from the
bottom edge to the bottom of the subtitle block, so MarginV >= 672.
"""
from __future__ import annotations

from dataclasses import dataclass

import yaml

FRAME_W = 1080
FRAME_H = 1920
SAFE_BOTTOM_Y = 1248          # 65% of 1920: below this, Reels UI covers text
MIN_MARGIN_V = FRAME_H - SAFE_BOTTOM_Y   # 672
SAFE_TOP_Y = 269              # 14% of 1920: above this, Reels UI covers text


@dataclass(frozen=True)
class Template:
    name: str
    font: str
    font_size: int
    bold: bool
    primary_color: str
    outline_color: str
    outline: int
    shadow: int
    margin_l: int
    margin_r: int
    margin_v: int
    alignment: int
    max_words_per_line: int
    max_lines_per_cue: int
    ken_burns: bool
    ken_burns_max_zoom: float
    fade_seconds: float
    music_volume: float
    duck_threshold_db: float
    duck_ratio: float
    loudness_target_lufs: float
    loudness_true_peak_db: float
    min_duration_seconds: float
    max_duration_seconds: float
    max_file_size_mb: float

    def subtitle_block_bottom_y(self) -> int:
        """Y of the subtitle block's bottom edge (Alignment 2)."""
        return FRAME_H - self.margin_v

    def subtitle_block_top_y(self, lines: int) -> int:
        """Y of the subtitle block's top edge for `lines` lines.

        Line height is ~1.2x the font size.
        """
        return self.subtitle_block_bottom_y() - int(lines * self.font_size * 1.2)


def load_template(path: str) -> Template:
    """Load and validate a render template YAML file."""
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"template {path} must be a YAML mapping")
    required = [f.name for f in Template.__dataclass_fields__.values()]
    missing = [k for k in required if k not in raw]
    if missing:
        raise ValueError(f"template {path} missing fields: {missing}")
    tpl = Template(**{k: raw[k] for k in required})
    if tpl.margin_v < MIN_MARGIN_V:
        raise ValueError(
            f"template {tpl.name}: margin_v {tpl.margin_v} < {MIN_MARGIN_V} "
            f"(subtitle block would end below y={SAFE_BOTTOM_Y}, inside the Reels UI zone)"
        )
    if tpl.subtitle_block_bottom_y() > SAFE_BOTTOM_Y:
        raise ValueError(f"template {tpl.name}: subtitle block bottom below safe zone")
    if not 20 <= tpl.font_size <= 120:
        raise ValueError(f"template {tpl.name}: font_size {tpl.font_size} out of range 20..120")
    if not -24 <= tpl.loudness_target_lufs <= -8:
        raise ValueError(f"template {tpl.name}: loudness target {tpl.loudness_target_lufs} out of range")
    if not 0 < tpl.music_volume <= 1:
        raise ValueError(f"template {tpl.name}: music_volume {tpl.music_volume} out of range")
    if not -60 <= tpl.duck_threshold_db <= -10:
        raise ValueError(
            f"template {tpl.name}: duck_threshold_db {tpl.duck_threshold_db} out of range -60..-10")
    if tpl.max_lines_per_cue < 1 or tpl.max_words_per_line < 1:
        raise ValueError(f"template {tpl.name}: max lines/words must be >= 1")
    if tpl.subtitle_block_top_y(tpl.max_lines_per_cue) < SAFE_TOP_Y:
        raise ValueError(
            f"template {tpl.name}: {tpl.max_lines_per_cue}-line subtitle block "
            f"would start above y={SAFE_TOP_Y}, inside the top UI zone"
        )
    return tpl
