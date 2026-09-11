#!/usr/bin/env python3
"""Resolve a Similarweb UI origin without sending the Chrome session to arbitrary hosts."""

from __future__ import annotations

import os
import urllib.parse

import config


DEFAULT_BASE_URL = "https://pro.similarweb.com"
ALLOWED_SOURCE_HOSTS = frozenset({"pro.similarweb.com", "sim.3ue.co"})
ENV_NAME = "OVERSEA_SIMILARWEB_BASE_URL"


class SimilarwebSourceError(ValueError):
    pass


def normalize_base_url(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        text = DEFAULT_BASE_URL
    parsed = urllib.parse.urlsplit(text)
    host = (parsed.hostname or "").casefold().rstrip(".")
    try:
        port = parsed.port
    except ValueError as error:
        raise SimilarwebSourceError(f"invalid Similarweb base URL port: {text}") from error
    if parsed.scheme.casefold() != "https":
        raise SimilarwebSourceError("Similarweb base URL must use https")
    if parsed.username or parsed.password:
        raise SimilarwebSourceError("Similarweb base URL must not contain credentials")
    if port not in (None, 443):
        raise SimilarwebSourceError("Similarweb base URL only permits the default HTTPS port")
    if host not in ALLOWED_SOURCE_HOSTS:
        allowed = ", ".join(sorted(ALLOWED_SOURCE_HOSTS))
        raise SimilarwebSourceError(f"untrusted Similarweb source host: {host or 'missing'}; allowed: {allowed}")
    return f"https://{host}"


def resolve_base_url(cli_value: object = None) -> str:
    """Resolve CLI > environment > package-external config > official default."""
    value = cli_value
    if value in (None, ""):
        value = os.environ.get(ENV_NAME)
    if value in (None, ""):
        value = config.get("similarweb_base_url", DEFAULT_BASE_URL)
    return normalize_base_url(value)


def source_host(base_url: object) -> str:
    return urllib.parse.urlsplit(normalize_base_url(base_url)).hostname or ""


def activation_url(base_url: object) -> str:
    return normalize_base_url(base_url) + "/#/activation/home"


def build_hash_url(base_url: object, fragment: str) -> str:
    route = str(fragment or "").lstrip("/#")
    if not route:
        raise SimilarwebSourceError("Similarweb hash route is empty")
    return normalize_base_url(base_url) + "/#/" + route


def hash_route_path(value: object) -> str:
    """Return the SPA hash path, ignoring the query string inside the fragment."""
    if not isinstance(value, str) or not value.strip():
        return ""
    fragment = urllib.parse.urlsplit(value).fragment
    if not fragment:
        return ""
    return urllib.parse.urlsplit(fragment).path


def hash_route_query_params(value: object) -> dict[str, list[str]]:
    """Parse query parameters embedded inside a SPA hash route."""
    if not isinstance(value, str) or not value.strip():
        return {}
    fragment = urllib.parse.urlsplit(value).fragment
    if not fragment:
        return {}
    return urllib.parse.parse_qs(urllib.parse.urlsplit(fragment).query)


def url_matches_source(value: object, base_url: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urllib.parse.urlsplit(value)
    try:
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme.casefold() == "https"
        and (parsed.hostname or "").casefold().rstrip(".") == source_host(base_url)
        and parsed.username is None
        and parsed.password is None
        and port in (None, 443)
    )


def require_matching_source(value: object, base_url: object) -> str:
    if not url_matches_source(value, base_url):
        raise SimilarwebSourceError(
            f"Similarweb navigation left the selected source host: {value!r}"
        )
    return str(value)
