"""Identity helpers for the supported SEMrush mirror; no network requests."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qs, urlsplit


def normalize_keyword(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip().casefold()


def url_matches_source(url: str, base_url: str = "https://sem.3ue.co") -> bool:
    try:
        actual, expected = urlsplit(str(url)), urlsplit(base_url)
        return (expected.scheme == actual.scheme == "https"
                and expected.hostname == actual.hostname == "sem.3ue.co"
                and actual.port in (None, 443)
                and actual.username is None and actual.password is None)
    except ValueError:
        return False


def keyword_from_url(url: str) -> str | None:
    if not url_matches_source(url):
        return None
    parsed = urlsplit(url)
    if parsed.path.rstrip("/") != "/analytics/keywordoverview":
        return None
    values = parse_qs(parsed.query).get("q", [])
    return normalize_keyword(values[0]) if len(values) == 1 and values[0].strip() else None
