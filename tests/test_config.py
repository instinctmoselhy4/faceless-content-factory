"""Config validation tests."""

import os

import pytest

from factory.config import (
    ConfigError,
    load_account,
    load_all_niches,
    load_niche,
)


def _write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_valid_general_niche_loads(config_dir):
    niches = load_all_niches(os.path.join(config_dir, "niches"))
    assert niches["general"].enabled is True
    assert niches["general"].approval_required is True
    assert niches["religious"].enabled is False
    assert niches["religious"].stub is True
    assert niches["economic"].enabled is False


def test_invalid_niche_missing_field(tmp_path):
    path = tmp_path / "bad.yaml"
    _write(path, "slug: bad\nname: Bad\n")
    with pytest.raises(ConfigError, match="missing required field"):
        load_niche(str(path))


def test_invalid_niche_wrong_type(tmp_path):
    path = tmp_path / "bad.yaml"
    _write(
        path,
        "slug: bad\nname: Bad\nlanguage: ar\ndialect: egyptian\ntone: x\n"
        'enabled: "true"\nallowed_sources: []\ntemplate_set: t\nvoices: [v]\n'
        "hashtags: []\nschedule: {time: '09:00', timezone: UTC, videos_per_day: 1}\n"
        "approval_required: true\n"
        "originality: {template_rotation: true, voice_rotation: true, "
        "min_distinct_templates: 1}\nrequires_human_review: true\n",
    )
    with pytest.raises(ConfigError, match="must be bool"):
        load_niche(str(path))


def test_invalid_niche_voices_wrong_type(tmp_path):
    path = tmp_path / "bad.yaml"
    _write(
        path,
        "slug: bad\nname: Bad\nlanguage: ar\ndialect: egyptian\ntone: x\n"
        "enabled: true\nallowed_sources: []\ntemplate_set: t\nvoices: single\n"
        "hashtags: []\nschedule: {time: '09:00', timezone: UTC, videos_per_day: 1}\n"
        "approval_required: true\n"
        "originality: {template_rotation: true, voice_rotation: true, "
        "min_distinct_templates: 1}\nrequires_human_review: true\n",
    )
    with pytest.raises(ConfigError, match="must be list"):
        load_niche(str(path))


def test_approval_required_false_is_rejected(tmp_path):
    path = tmp_path / "bad.yaml"
    _write(
        path,
        "slug: bad\nname: Bad\nlanguage: ar\ndialect: egyptian\ntone: x\n"
        "enabled: true\nallowed_sources: []\ntemplate_set: t\nvoices: [v]\n"
        "hashtags: []\nschedule: {time: '09:00', timezone: UTC, videos_per_day: 1}\n"
        "approval_required: false\n"
        "originality: {template_rotation: true, voice_rotation: true, "
        "min_distinct_templates: 1}\nrequires_human_review: true\n",
    )
    with pytest.raises(ConfigError, match="approval_required.*must be true"):
        load_niche(str(path))


def test_account_unknown_niche_rejected(config_dir):
    path = os.path.join(config_dir, "accounts", "bad.yaml")
    _write(path, "niche: nope\nplatform: instagram\n"
                 "handle_placeholder: example_account\nstatus: placeholder\n")
    niches = load_all_niches(os.path.join(config_dir, "niches"))
    with pytest.raises(ConfigError, match="unknown niche"):
        load_account(path, niches)


def test_new_niche_by_yaml_only(tmp_path):
    """Adding ONE YAML file makes a new niche loadable — zero code changes."""
    niches_dir = tmp_path / "niches"
    niches_dir.mkdir()
    _write(
        niches_dir / "space.yaml",
        "slug: space\nname: Space\nlanguage: ar\ndialect: egyptian\ntone: curious\n"
        "enabled: true\nallowed_sources: [wikidata]\ntemplate_set: space-v1\n"
        "voices: [mock-voice-ar-eg-1]\nhashtags: ['#فضاء']\n"
        "schedule: {time: '10:00', timezone: Africa/Cairo, videos_per_day: 1}\n"
        "approval_required: true\n"
        "originality: {template_rotation: true, voice_rotation: true, "
        "min_distinct_templates: 2}\nrequires_human_review: true\n",
    )
    niches = load_all_niches(str(niches_dir))
    assert "space" in niches
    assert niches["space"].originality["min_distinct_templates"] == 2
