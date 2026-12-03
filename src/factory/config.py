"""Config loading and validation (plain Python, no framework).

A niche is added by adding ONE YAML file under config/niches/ — no code
change. Accounts reference a niche slug; unknown slugs are rejected.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml


class ConfigError(ValueError):
    """Raised when a config file is missing a field, has a wrong type,
    or violates a rule (e.g. approval_required is false)."""


def _require(data: dict, key: str, path: str):
    if key not in data or data[key] is None:
        raise ConfigError(f"{path}: missing required field '{key}'")
    return data[key]


def _require_type(value, expected, path: str, key: str):
    if not isinstance(value, expected):
        raise ConfigError(
            f"{path}: field '{key}' must be {expected.__name__}, "
            f"got {type(value).__name__}"
        )
    return value


@dataclass
class Niche:
    slug: str
    name: str
    language: str
    dialect: str
    tone: str
    enabled: bool
    allowed_sources: list
    template_set: str
    voices: list
    hashtags: list
    schedule: dict
    approval_required: bool
    originality: dict
    requires_human_review: bool
    stub: bool = False


@dataclass
class Account:
    niche: str
    platform: str
    handle_placeholder: str
    status: str


def validate_niche(data: dict, path: str) -> Niche:
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    slug = _require_type(_require(data, "slug", path), str, path, "slug")
    name = _require_type(_require(data, "name", path), str, path, "name")
    language = _require_type(_require(data, "language", path), str, path, "language")
    dialect = _require_type(_require(data, "dialect", path), str, path, "dialect")
    tone = _require_type(_require(data, "tone", path), str, path, "tone")
    enabled = _require_type(_require(data, "enabled", path), bool, path, "enabled")
    allowed_sources = _require_type(
        _require(data, "allowed_sources", path), list, path, "allowed_sources"
    )
    template_set = _require_type(
        _require(data, "template_set", path), str, path, "template_set"
    )
    voices = _require_type(_require(data, "voices", path), list, path, "voices")
    if enabled and not voices:
        raise ConfigError(f"{path}: field 'voices' must not be empty when enabled")
    hashtags = _require_type(_require(data, "hashtags", path), list, path, "hashtags")
    schedule = _require_type(_require(data, "schedule", path), dict, path, "schedule")
    for key in ("time", "timezone", "videos_per_day"):
        if key not in schedule:
            raise ConfigError(f"{path}: schedule is missing '{key}'")
    if not isinstance(schedule["videos_per_day"], int) or schedule["videos_per_day"] < 0:
        raise ConfigError(f"{path}: schedule.videos_per_day must be an int >= 0")
    approval_required = _require_type(
        _require(data, "approval_required", path), bool, path, "approval_required"
    )
    if approval_required is not True:
        raise ConfigError(
            f"{path}: 'approval_required' must be true — "
            "publishing without human approval is not allowed"
        )
    originality = _require_type(
        _require(data, "originality", path), dict, path, "originality"
    )
    for key in ("template_rotation", "voice_rotation", "min_distinct_templates"):
        if key not in originality:
            raise ConfigError(f"{path}: originality is missing '{key}'")
    if not isinstance(originality["min_distinct_templates"], int) or (
        originality["min_distinct_templates"] < 1
    ):
        raise ConfigError(
            f"{path}: originality.min_distinct_templates must be an int >= 1"
        )
    requires_human_review = _require_type(
        _require(data, "requires_human_review", path),
        bool,
        path,
        "requires_human_review",
    )
    stub = data.get("stub", False)
    if not isinstance(stub, bool):
        raise ConfigError(f"{path}: field 'stub' must be a bool")
    return Niche(
        slug=slug,
        name=name,
        language=language,
        dialect=dialect,
        tone=tone,
        enabled=enabled,
        allowed_sources=allowed_sources,
        template_set=template_set,
        voices=voices,
        hashtags=hashtags,
        schedule=schedule,
        approval_required=approval_required,
        originality=originality,
        requires_human_review=requires_human_review,
        stub=stub,
    )


def load_niche(path: str) -> Niche:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return validate_niche(data, path)


def load_all_niches(directory: str) -> dict[str, Niche]:
    """Load every *.yaml in a directory. Adding a niche = adding one file."""
    niches: dict[str, Niche] = {}
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yaml", ".yml")):
            continue
        niche = load_niche(os.path.join(directory, name))
        if niche.slug in niches:
            raise ConfigError(f"duplicate niche slug '{niche.slug}' in {directory}")
        niches[niche.slug] = niche
    return niches


def validate_account(data: dict, path: str, known_niches) -> Account:
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    niche = _require_type(_require(data, "niche", path), str, path, "niche")
    if niche not in known_niches:
        raise ConfigError(f"{path}: unknown niche '{niche}'")
    platform = _require_type(_require(data, "platform", path), str, path, "platform")
    handle = _require_type(
        _require(data, "handle_placeholder", path), str, path, "handle_placeholder"
    )
    status = _require_type(_require(data, "status", path), str, path, "status")
    if status not in ("placeholder", "active", "paused", "disabled"):
        raise ConfigError(
            f"{path}: status must be one of placeholder/active/paused/disabled, "
            f"got '{status}'"
        )
    return Account(niche=niche, platform=platform, handle_placeholder=handle, status=status)


def load_account(path: str, known_niches) -> Account:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return validate_account(data, path, known_niches)


def load_all_accounts(directory: str, known_niches) -> list[Account]:
    accounts: list[Account] = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yaml", ".yml")):
            continue
        accounts.append(load_account(os.path.join(directory, name), known_niches))
    return accounts
