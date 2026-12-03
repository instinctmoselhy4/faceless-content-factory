"""Content verification: Quran, hadith, economic claims.

Rules (user-stated, non-negotiable):
- Quran/hadith text is NEVER generated or recalled from model memory.
  It is retrieved verbatim from a pinned structured source and compared
  exactly. The pinned Quran copy is the source of truth; live APIs are
  a cross-check only.
- Economic numbers must come from a retrievable, dated, reputable
  source (World Bank API v2 here); the data date is part of the report.
- Any claim that is not VERIFIED sends the video to the needs-review
  queue. Nothing unverifiable is ever auto-published.

Network use: only the `allow_network` paths touch the network (live
cross-checks and live fetches). All unit tests run offline against
pinned files and fixtures.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

# ---------------------------------------------------------------------------
# Arabic normalisation
# ---------------------------------------------------------------------------
_ARABIC_DIACRITICS = (
    "\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652"  # tanwin, harakat, shadda, sukun
    "\u0653\u0654\u0655"                                # maddah, hamza above/below
    "\u0670"                                            # superscript (dagger) alef
    "\u06d6\u06d7\u06d8\u06d9\u06da\u06db\u06dc"        # small marks
    "\u06df\u06e0\u06e1\u06e2\u06e3\u06e4"              # small marks
    "\u06e7\u06e8\u06ea\u06eb\u06ec\u06ed"              # small marks
)
_TATWEEL = "\u0640"
_ALEF_MAP = str.maketrans({"ٱ": "ا", "أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})


def normalize_arabic(text: str) -> str:
    """Letters-only form: strips BOM, tatweel, diacritics; unifies alefs.

    Used ONLY as a secondary signal ("same words, different orthography").
    The primary gate is always the exact comparison.
    """
    text = text.replace("\ufeff", "").strip()
    text = text.replace(_TATWEEL, "")
    text = text.translate(_ALEF_MAP)
    text = re.sub(f"[{_ARABIC_DIACRITICS}]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _exact(a: str, b: str) -> bool:
    return a.replace("\ufeff", "").strip() == b.replace("\ufeff", "").strip()


# ---------------------------------------------------------------------------
# Report types
# ---------------------------------------------------------------------------
VERIFIED = "verified"
MISMATCH = "mismatch"
UNVERIFIED = "unverified"


class ClaimResult:
    def __init__(self, claim: dict, status: str, source: str,
                 detail: str = "", retrieved: str = "",
                 data_date: str = "", reference: str = ""):
        self.claim = claim
        self.status = status
        self.source = source
        self.detail = detail
        self.retrieved = retrieved
        self.data_date = data_date
        self.reference = reference

    def to_dict(self) -> dict:
        return {
            "claim": self.claim,
            "status": self.status,
            "source": self.source,
            "detail": self.detail,
            "retrieved": self.retrieved,
            "data_date": self.data_date,
            "reference": self.reference,
        }


class VerificationReport:
    def __init__(self, results: list[ClaimResult]):
        self.results = results

    @property
    def all_verified(self) -> bool:
        return bool(self.results) and all(r.status == VERIFIED for r in self.results)

    @property
    def needs_review(self) -> bool:
        return not self.all_verified

    def to_dict(self) -> dict:
        return {
            "all_verified": self.all_verified,
            "needs_review": self.needs_review,
            "results": [r.to_dict() for r in self.results],
        }


# ---------------------------------------------------------------------------
# HTTP helper (stdlib only, short timeout)
# ---------------------------------------------------------------------------
def _http_get_json(url: str, headers: dict | None = None, timeout: int = 30) -> dict:
    merged = {"User-Agent": "FacelessFactory/1.0 (content-verification)"}
    merged.update(headers or {})
    req = urllib.request.Request(url, headers=merged)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Quran
# ---------------------------------------------------------------------------
class QuranVerifier:
    """Verifies a quoted ayah against the pinned local copy.

    Pinned file format: `surah|ayah|text` per line, plus `#` comment lines.
    """

    SOURCE = "pinned-quran-uthmani (Tanzil Uthmani v1.1 via AlQuran Cloud)"

    def __init__(self, pinned_path: str):
        self.pinned_path = pinned_path
        self._text: dict[tuple[int, int], str] = {}
        with open(pinned_path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                parts = line.rstrip("\n").split("|", 2)
                if len(parts) != 3:
                    continue
                try:
                    key = (int(parts[0]), int(parts[1]))
                except ValueError:
                    continue
                self._text[key] = parts[2].replace("\ufeff", "").strip()
        if len(self._text) != 6236:
            raise ValueError(
                f"pinned Quran file {pinned_path} has {len(self._text)} ayahs, expected 6236")

    def lookup(self, surah: int, ayah: int) -> str | None:
        return self._text.get((surah, ayah))

    def verify(self, reference: str, quoted: str) -> ClaimResult:
        claim = {"kind": "quran", "reference": reference, "text": quoted}
        try:
            surah, ayah = (int(p) for p in reference.split(":", 1))
        except ValueError:
            return ClaimResult(claim, UNVERIFIED, self.SOURCE,
                               detail=f"bad reference format: {reference!r}",
                               reference=reference)
        pinned = self.lookup(surah, ayah)
        if pinned is None:
            return ClaimResult(claim, UNVERIFIED, self.SOURCE,
                               detail=f"no ayah {reference} in pinned copy",
                               reference=reference)
        if _exact(quoted, pinned):
            return ClaimResult(claim, VERIFIED, self.SOURCE,
                               detail="exact match with pinned copy",
                               retrieved=pinned, reference=reference)
        letters_match = normalize_arabic(quoted) == normalize_arabic(pinned)
        return ClaimResult(
            claim, MISMATCH, self.SOURCE,
            detail=("quoted text differs from pinned copy; "
                    f"letters-only comparison {'matches' if letters_match else 'also differs'} "
                    "— needs human review"),
            retrieved=pinned, reference=reference)

    def cross_check(self, reference: str) -> list[ClaimResult]:
        """Compare the pinned text against two live APIs (same edition).

        Policy: the cross-check guards against a corrupted pinned copy,
        not against orthography. The two live editions render the dagger
        alef differently (with/without tatweel), so a cross-check passes
        when the letters-only comparison matches; it is MISMATCH only
        when the words themselves differ. The exact-match detail is
        still recorded for the human reviewer.
        """
        claim = {"kind": "quran-cross-check", "reference": reference}
        out: list[ClaimResult] = []
        try:
            surah, ayah = (int(p) for p in reference.split(":", 1))
        except ValueError:
            return out
        pinned = self.lookup(surah, ayah)
        if pinned is None:
            return out
        live = [
            ("alquran-cloud/quran-uthmani",
             f"https://api.alquran.cloud/v1/ayah/{surah}:{ayah}/quran-uthmani",
             lambda d: d["data"]["text"]),
            ("quran.com/uthmani",
             f"https://api.quran.com/api/v4/quran/verses/uthmani?verse_key={surah}:{ayah}",
             lambda d: d["verses"][0]["text_uthmani"]),
        ]
        for name, url, extract in live:
            try:
                text = extract(_http_get_json(url))
            except (urllib.error.URLError, KeyError, IndexError, ValueError) as exc:
                out.append(ClaimResult(claim, UNVERIFIED, name,
                                       detail=f"live fetch failed: {exc}",
                                       reference=reference))
                continue
            if _exact(text, pinned):
                out.append(ClaimResult(claim, VERIFIED, name,
                                       detail="live source matches pinned copy exactly",
                                       retrieved=text, reference=reference))
            elif normalize_arabic(text) == normalize_arabic(pinned):
                out.append(ClaimResult(
                    claim, VERIFIED, name,
                    detail="live source matches pinned copy letters-only "
                           "(orthography differs, e.g. dagger-alef rendering)",
                    retrieved=text, reference=reference))
            else:
                out.append(ClaimResult(
                    claim, MISMATCH, name,
                    detail="live source differs from pinned copy even letters-only — "
                           "pinned copy may be corrupt, needs human review",
                    retrieved=text, reference=reference))
        return out


# ---------------------------------------------------------------------------
# Hadith
# ---------------------------------------------------------------------------
HADITH_BOOKS = {
    "bukhari": "ara-bukhari",
    "muslim": "ara-muslim",
    "abudawud": "ara-abudawud",
    "tirmidhi": "ara-tirmidhi",
    "nasai": "ara-nasai",
    "ibnmajah": "ara-ibnmajah",
    "malik": "ara-malik",
}


class SunnahComClient:
    """sunnah.com API client. Requires an API key (requested by the user
    through a GitHub issue on sunnah.com; approval time unknown).
    Without a key every verification is UNVERIFIED, never guessed."""

    BASE = "https://api.sunnah.com/v1"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key

    def verify(self, book: str, number: int, quoted: str) -> ClaimResult:
        claim = {"kind": "hadith", "book": book, "number": number, "text": quoted}
        if not self.api_key:
            return ClaimResult(
                claim, UNVERIFIED, "sunnah.com",
                detail="sunnah.com API key not configured — key request pending; "
                       "use the fawazahmed0 fallback instead",
                reference=f"{book} #{number}")
        try:
            data = _http_get_json(
                f"{self.BASE}/collections/{book}/hadiths/{number}",
                headers={"X-API-Key": self.api_key})
            text = data["hadith"][0]["body"]
            grade = data["hadith"][0].get("grades", [{}])[0].get("grade", "")
        except (urllib.error.URLError, KeyError, IndexError, ValueError) as exc:
            return ClaimResult(claim, UNVERIFIED, "sunnah.com",
                               detail=f"live fetch failed: {exc}",
                               reference=f"{book} #{number}")
        if _exact(quoted, text):
            return ClaimResult(claim, VERIFIED, "sunnah.com",
                               detail=f"exact match; grade: {grade or 'n/a'}",
                               retrieved=text, reference=f"{book} #{number}")
        return ClaimResult(claim, MISMATCH, "sunnah.com",
                           detail="quoted text differs from sunnah.com",
                           retrieved=text, reference=f"{book} #{number}")


class FallbackHadithClient:
    """fawazahmed0/hadith-api (public, no key) via jsDelivr CDN.

    Fetches one hadith at a time and caches the JSON under cache_dir, so
    a verification can be re-run offline from the cache.
    """

    BASE = "https://cdn.jsdelivr.net/gh/fawazahmed0/hadith-api@1/editions"

    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)

    def _fetch(self, book: str, number: int) -> dict:
        edition = HADITH_BOOKS.get(book)
        if edition is None:
            raise ValueError(f"unsupported hadith book for fallback: {book!r}")
        cached = os.path.join(self.cache_dir, f"{edition}-{number}.json")
        if os.path.exists(cached):
            with open(cached, encoding="utf-8") as fh:
                return json.load(fh)
        data = _http_get_json(f"{self.BASE}/{edition}/{number}.json")
        with open(cached, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return data

    def verify(self, book: str, number: int, quoted: str) -> ClaimResult:
        claim = {"kind": "hadith", "book": book, "number": number, "text": quoted}
        try:
            data = self._fetch(book, number)
        except (urllib.error.URLError, ValueError) as exc:
            return ClaimResult(claim, UNVERIFIED, "fawazahmed0/hadith-api",
                               detail=f"fetch failed: {exc}",
                               reference=f"{book} #{number}")
        texts = [h.get("text", "") for h in data.get("hadiths", [])
                 if h.get("hadithnumber") == number and h.get("text")]
        if not texts:
            return ClaimResult(claim, UNVERIFIED, "fawazahmed0/hadith-api",
                               detail=f"no text found for {book} #{number} in this source",
                               reference=f"{book} #{number}")
        text = texts[0]
        if _exact(quoted, text):
            return ClaimResult(claim, VERIFIED, "fawazahmed0/hadith-api",
                               detail="exact match",
                               retrieved=text, reference=f"{book} #{number}")
        letters = normalize_arabic(quoted) == normalize_arabic(text)
        return ClaimResult(
            claim, MISMATCH, "fawazahmed0/hadith-api",
            detail=("quoted text differs from source; "
                    f"letters-only comparison {'matches' if letters else 'also differs'}"),
            retrieved=text, reference=f"{book} #{number}")


# ---------------------------------------------------------------------------
# Economics (World Bank API v2 — public, no key)
# ---------------------------------------------------------------------------
class WorldBankClient:
    BASE = "https://api.worldbank.org/v2"

    def fetch(self, country: str, indicator: str, year: int) -> tuple[float | None, str, str]:
        """Returns (value, data_date, source_url). value None = no data."""
        url = (f"{self.BASE}/country/{country}/indicator/{indicator}"
               f"?format=json&date={year}:{year}&per_page=5")
        data = _http_get_json(url)
        rows = data[1] if len(data) > 1 else []
        for row in rows:
            if row.get("date") == str(year):
                return row.get("value"), str(year), url
        return None, str(year), url


class EconomicVerifier:
    SOURCE = "World Bank API v2"

    def __init__(self, client: WorldBankClient | None = None):
        self.client = client or WorldBankClient()

    def verify(self, country: str, indicator: str, year: int,
               claimed_value: float, tolerance: float = 0.1) -> ClaimResult:
        claim = {"kind": "economic", "country": country, "indicator": indicator,
                 "year": year, "value": claimed_value}
        try:
            value, date, url = self.client.fetch(country, indicator, year)
        except (urllib.error.URLError, KeyError, IndexError, ValueError) as exc:
            return ClaimResult(claim, UNVERIFIED, self.SOURCE,
                               detail=f"live fetch failed: {exc}",
                               reference=f"{indicator} {country} {year}")
        if value is None:
            return ClaimResult(claim, UNVERIFIED, self.SOURCE,
                               detail=f"World Bank has no value for {indicator} {country} {year}",
                               reference=f"{indicator} {country} {year}")
        if abs(float(value) - float(claimed_value)) <= tolerance:
            return ClaimResult(claim, VERIFIED, self.SOURCE,
                               detail=(f"claimed {claimed_value} matches source "
                                       f"{value} (tolerance {tolerance})"),
                               retrieved=str(value), data_date=date,
                               reference=f"{indicator} {country} {year}")
        return ClaimResult(claim, MISMATCH, self.SOURCE,
                           detail=(f"claimed {claimed_value} but source says "
                                   f"{value} (tolerance {tolerance})"),
                           retrieved=str(value), data_date=date,
                           reference=f"{indicator} {country} {year}")


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def verify_claims(claims: list[dict], pinned_quran_path: str,
                  hadith_cache_dir: str, allow_network: bool = True,
                  sunnah_api_key: str | None = None,
                  cross_check_quran: bool = False) -> VerificationReport:
    """Verify every claim. Returns the report; needs_review gates publishing."""
    quran = QuranVerifier(pinned_quran_path)
    fallback_hadith = FallbackHadithClient(hadith_cache_dir)
    sunnah = SunnahComClient(sunnah_api_key)
    econ = EconomicVerifier()
    results: list[ClaimResult] = []
    for claim in claims:
        kind = claim.get("kind")
        if kind == "quran":
            results.append(quran.verify(claim["reference"], claim["text"]))
            if cross_check_quran and allow_network:
                results.extend(quran.cross_check(claim["reference"]))
        elif kind == "hadith":
            if claim.get("source") == "sunnah.com":
                results.append(sunnah.verify(claim["book"], int(claim["number"]),
                                             claim["text"]))
            else:
                if allow_network or _hadith_cached(fallback_hadith, claim):
                    results.append(fallback_hadith.verify(
                        claim["book"], int(claim["number"]), claim["text"]))
                else:
                    results.append(ClaimResult(
                        claim, UNVERIFIED, "fawazahmed0/hadith-api",
                        detail="offline and not in local cache",
                        reference=f"{claim['book']} #{claim['number']}"))
        elif kind == "economic":
            if allow_network:
                results.append(econ.verify(
                    claim["country"], claim["indicator"], int(claim["year"]),
                    float(claim["value"]), float(claim.get("tolerance", 0.1))))
            else:
                results.append(ClaimResult(
                    claim, UNVERIFIED, EconomicVerifier.SOURCE,
                    detail="offline: live World Bank fetch not attempted",
                    reference=f"{claim['indicator']} {claim['country']} {claim['year']}"))
        else:
            results.append(ClaimResult(
                claim, UNVERIFIED, "none",
                detail=f"claim kind {kind!r} has no verifiable source",
                reference=claim.get("reference", "")))
    return VerificationReport(results)


def _hadith_cached(client: FallbackHadithClient, claim: dict) -> bool:
    edition = HADITH_BOOKS.get(claim.get("book", ""))
    if edition is None:
        return False
    return os.path.exists(
        os.path.join(client.cache_dir, f"{edition}-{claim['number']}.json"))
