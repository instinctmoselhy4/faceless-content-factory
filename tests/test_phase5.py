"""Phase 5 tests: Quran, hadith, economic verification + needs-review gate.

Offline by default (pinned Quran copy, fixtures, stubbed World Bank).
Set FACTORY_LIVE=1 to also run the live cross-check tests.
"""
import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from factory.verify import (  # noqa: E402
    MISMATCH, UNVERIFIED, VERIFIED,
    EconomicVerifier, FallbackHadithClient, QuranVerifier, SunnahComClient,
    VerificationReport, WorldBankClient, normalize_arabic, verify_claims)

ROOT = os.path.join(os.path.dirname(__file__), "..")
CONFIG = os.path.join(ROOT, "config")
QURAN = os.path.join(ROOT, "sources", "quran-uthmani.txt")
FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
LIVE = os.environ.get("FACTORY_LIVE") == "1"


@pytest.fixture(scope="module")
def quran():
    return QuranVerifier(QURAN)


def _ayah_text(quran, surah, ayah):
    return quran.lookup(surah, ayah)


# -- Quran -----------------------------------------------------------------
def test_quran_pinned_loads_6236(quran):
    assert len(quran._text) == 6236
    assert _ayah_text(quran, 114, 6) is not None


def test_quran_exact_match_verified(quran):
    text = _ayah_text(quran, 1, 1)
    r = quran.verify("1:1", text)
    assert r.status == VERIFIED
    assert r.retrieved == text


def test_quran_ayatul_kursi_exact(quran):
    text = _ayah_text(quran, 2, 255)
    assert quran.verify("2:255", text).status == VERIFIED


def test_quran_wrong_word_mismatch(quran):
    text = _ayah_text(quran, 1, 2).replace("ٱلْحَمْدُ", "ٱلشُّكْرُ")
    r = quran.verify("1:2", text)
    assert r.status == MISMATCH


def test_quran_unknown_reference_unverified(quran):
    r = quran.verify("999:1", "anything")
    assert r.status == UNVERIFIED


def test_quran_orthography_variant_is_mismatch_not_verified(quran):
    # Same words, dagger-alef written with tatweel (Quran.com style):
    # insert U+0640 before every U+0670 in the pinned text.
    pinned = _ayah_text(quran, 1, 1)
    text = pinned.replace("\u0670", "\u0640\u0670")
    assert text != pinned
    r = quran.verify("1:1", text)
    assert r.status == MISMATCH
    assert "letters-only comparison matches" in r.detail


def test_normalize_arabic_strips_diacritics():
    assert normalize_arabic("بِسْمِ ٱللَّهِ") == normalize_arabic("بسم الله")


# -- Hadith ----------------------------------------------------------------
@pytest.fixture
def hadith_cache(tmp_path):
    cache = tmp_path / "hadith"
    cache.mkdir()
    shutil.copy(os.path.join(FIXTURES, "bukhari-1.json"),
                cache / "ara-bukhari-1.json")
    return str(cache)


def test_hadith_fallback_exact_verified(hadith_cache):
    data = json.load(open(os.path.join(FIXTURES, "bukhari-1.json"),
                          encoding="utf-8"))
    text = data["hadiths"][0]["text"]
    client = FallbackHadithClient(hadith_cache)
    r = client.verify("bukhari", 1, text)
    assert r.status == VERIFIED


def test_hadith_fallback_altered_mismatch(hadith_cache):
    data = json.load(open(os.path.join(FIXTURES, "bukhari-1.json"),
                          encoding="utf-8"))
    # Real wrong quote: same text but "بالنيات" replaced with "بالاعمال"
    # (built from the letters-only form so no diacritic-order guessing).
    text = normalize_arabic(data["hadiths"][0]["text"]).replace(
        "بالنيات", "بالاعمال")
    assert "بالاعمال" in text
    client = FallbackHadithClient(hadith_cache)
    assert client.verify("bukhari", 1, text).status == MISMATCH


def test_hadith_fallback_offline_uncached_unverified(hadith_cache):
    client = FallbackHadithClient(hadith_cache)
    r = client.verify("bukhari", 9999, "text")
    assert r.status == UNVERIFIED


def test_sunnah_com_without_key_unverified():
    client = SunnahComClient(api_key=None)
    r = client.verify("bukhari", 1, "text")
    assert r.status == UNVERIFIED
    assert "key not configured" in r.detail


# -- Economics -------------------------------------------------------------
class FixtureWB(WorldBankClient):
    def fetch(self, country, indicator, year):
        data = json.load(open(os.path.join(FIXTURES, "wb-egy-gdp-growth.json"),
                              encoding="utf-8"))
        for row in data[1]:
            if row["date"] == str(year):
                return row["value"], str(year), "fixture"
        return None, str(year), "fixture"


def test_economic_verified_within_tolerance():
    v = EconomicVerifier(FixtureWB())
    r = v.verify("EGY", "NY.GDP.MKTP.KD.ZG", 2024, 2.4, tolerance=0.1)
    assert r.status == VERIFIED
    assert r.data_date == "2024"


def test_economic_wrong_value_mismatch():
    v = EconomicVerifier(FixtureWB())
    r = v.verify("EGY", "NY.GDP.MKTP.KD.ZG", 2024, 5.0, tolerance=0.1)
    assert r.status == MISMATCH
    assert "2.399" in r.detail


def test_economic_no_data_unverified():
    v = EconomicVerifier(FixtureWB())
    r = v.verify("EGY", "NY.GDP.MKTP.KD.ZG", 1990, 1.0)
    assert r.status == UNVERIFIED


# -- Orchestration ---------------------------------------------------------
def test_verify_claims_all_verified_no_review(quran, hadith_cache):
    text = _ayah_text(quran, 1, 1)
    report = verify_claims(
        [{"kind": "quran", "reference": "1:1", "text": text}],
        QURAN, hadith_cache, allow_network=False)
    assert report.all_verified
    assert not report.needs_review


def test_verify_claims_one_bad_claim_needs_review(quran, hadith_cache):
    text = _ayah_text(quran, 1, 1)
    report = verify_claims(
        [{"kind": "quran", "reference": "1:1", "text": text},
         {"kind": "quran", "reference": "1:2", "text": "نص خاطئ تمامًا"}],
        QURAN, hadith_cache, allow_network=False)
    assert report.needs_review
    assert [r.status for r in report.results] == [VERIFIED, MISMATCH]


def test_verify_claims_unknown_kind_unverified(quran, hadith_cache):
    report = verify_claims(
        [{"kind": "general", "text": "ادعاء بلا مصدر"}],
        QURAN, hadith_cache, allow_network=False)
    assert report.needs_review


def test_report_serializes_to_json(quran, hadith_cache):
    text = _ayah_text(quran, 1, 1)
    report = verify_claims(
        [{"kind": "quran", "reference": "1:1", "text": text}],
        QURAN, hadith_cache, allow_network=False)
    dumped = json.dumps(report.to_dict(), ensure_ascii=False)
    assert '"status": "verified"' in dumped


# -- Produce integration -----------------------------------------------
def _short_config(tmp_path):
    import dataclasses
    import yaml
    from factory.templates import load_template
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    # produce resolves the pinned Quran + hadith cache relative to the
    # config dir's parent, so mirror the sources tree too.
    shutil.copytree(os.path.join(ROOT, "sources"), tmp_path / "sources")
    tpl = load_template(str(cfg / "templates" / "general.yaml"))
    data = dataclasses.asdict(tpl)
    data["min_duration_seconds"] = 5
    (cfg / "templates" / "general.yaml").write_text(
        yaml.safe_dump(data), encoding="utf-8")
    return str(cfg)


def _claims_file(tmp_path, name, claims):
    path = tmp_path / name
    path.write_text(json.dumps(claims, ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_produce_verified_claim_ready_for_review(tmp_path, quran):
    from factory.produce import produce_video
    cfg = _short_config(tmp_path)
    claims = _claims_file(tmp_path, "claims-ok.json", [
        {"kind": "quran", "reference": "1:1",
         "text": _ayah_text(quran, 1, 1)}])
    result = produce_video(
        str(tmp_path / "factory.db"), "general", cfg, "موضوع موثق",
        script_lines=[" ".join(["كلمة"] * 12), " ".join(["كلمة"] * 12)],
        out_dir=str(tmp_path / "output"), claims_file=claims,
        allow_network=False)
    assert result["status"] == "ready-for-review"
    assert result["verification"]["all_verified"] is True
    assert os.path.exists(
        os.path.join(str(tmp_path / "output"),
                     f"{result['run_key']}-verification.json"))


def test_produce_bad_claim_goes_to_needs_review(tmp_path, quran):
    from factory.produce import produce_video
    cfg = _short_config(tmp_path)
    claims = _claims_file(tmp_path, "claims-bad.json", [
        {"kind": "quran", "reference": "1:1", "text": "نص خاطئ تمامًا"}])
    result = produce_video(
        str(tmp_path / "factory.db"), "general", cfg, "موضوع غير موثق",
        script_lines=[" ".join(["كلمة"] * 12), " ".join(["كلمة"] * 12)],
        out_dir=str(tmp_path / "output"), claims_file=claims,
        allow_network=False)
    assert result["status"] == "needs_review"
    assert result["verification"]["needs_review"] is True


# -- Live (opt-in) ---------------------------------------------------------
@pytest.mark.skipif(not LIVE, reason="live network test; set FACTORY_LIVE=1")
def test_live_quran_cross_check(quran):
    # AlQuran Cloud matches exactly; Quran.com matches letters-only
    # (dagger-alef rendered with tatweel) — both VERIFIED under the
    # cross-check policy.
    results = quran.cross_check("1:1")
    assert len(results) == 2
    assert [r.status for r in results] == [VERIFIED, VERIFIED]
    assert "exactly" in results[0].detail
    assert "letters-only" in results[1].detail


@pytest.mark.skipif(not LIVE, reason="live network test; set FACTORY_LIVE=1")
def test_live_world_bank():
    value, date, url = WorldBankClient().fetch("EGY", "NY.GDP.MKTP.KD.ZG", 2024)
    assert value is not None and abs(value - 2.399) < 0.01
    assert date == "2024"
