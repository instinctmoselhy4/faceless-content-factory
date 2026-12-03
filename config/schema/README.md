# Config schema (human-readable; enforced by src/factory/config.py)
#
# Niche (config/niches/*.yaml) — all fields required unless noted:
#   slug: str, lowercase, unique (filename should match slug)
#   name: str
#   language: str (e.g. "ar")
#   dialect: str (e.g. "egyptian", "modern_standard")
#   tone: str
#   enabled: bool
#   stub: bool (optional; true for disabled stubs)
#   allowed_sources: list[str] (may be empty only when enabled is false)
#   template_set: str
#   voices: list[str], non-empty
#   hashtags: list[str]
#   schedule: {time: "HH:MM", timezone: str, videos_per_day: int >= 0}
#   approval_required: bool — MUST be true; false is rejected
#   originality: {template_rotation: bool, voice_rotation: bool,
#                 min_distinct_templates: int >= 1}
#   requires_human_review: bool
#
# Account (config/accounts/*.yaml):
#   niche: str — must match a loaded niche slug
#   platform: str (e.g. "instagram")
#   handle_placeholder: str — PLACEHOLDER only, never a real handle
#   status: str, one of: placeholder, active, paused, disabled
