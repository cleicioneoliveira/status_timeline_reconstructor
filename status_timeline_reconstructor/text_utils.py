from __future__ import annotations

import re
import unicodedata
from typing import Mapping


def strip_accents(value: object) -> str:
    """Return a string without diacritics.

    Parameters
    ----------
    value : object
        Value to normalize.

    Returns
    -------
    str
        ASCII-like representation with accents removed.
    """
    normalized = unicodedata.normalize("NFKD", str(value))
    return normalized.encode("ascii", "ignore").decode("ascii")


def normalize_col(name: object) -> str:
    """Normalize a column name to a stable snake_case representation.

    The function removes accents, lowercases text, replaces common separators
    with underscores and removes characters that usually make command-line and
    pipeline configuration fragile.

    Parameters
    ----------
    name : object
        Raw column name.

    Returns
    -------
    str
        Normalized column name.
    """
    normalized = strip_accents(name).strip().lower()
    normalized = re.sub(r"[\s/\-:]+", "_", normalized)
    normalized = re.sub(r"[\.\(\)\[\]\{\},;]+", "", normalized)
    normalized = re.sub(r"_+", "_", normalized)
    return normalized.strip("_")


def normalize_status_key(value: object) -> str:
    """Normalize a status value for matching aliases.

    The result is intentionally lowercase and accent-free. Empty strings and
    missing-like text are handled outside this function by pandas NA logic.
    """
    normalized = strip_accents(value).strip().lower()
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def parse_alias_map(values: list[str] | None) -> dict[str, str]:
    """Parse CLI status alias definitions.

    Each value must be in the form ``raw=canonical``. The raw side is normalized
    for matching; the canonical side is preserved.

    Examples
    --------
    ``observação=Observacao`` and ``obs=Observacao``.
    """
    aliases: dict[str, str] = {}
    if not values:
        return aliases

    for item in values:
        if "=" not in item:
            raise ValueError(
                "Invalid status alias. Use the form raw=canonical, "
                f"got: {item!r}"
            )
        raw, canonical = item.split("=", 1)
        raw_key = normalize_status_key(raw)
        canonical_value = canonical.strip()
        if not raw_key or not canonical_value:
            raise ValueError(f"Invalid status alias: {item!r}")
        aliases[raw_key] = canonical_value
    return aliases


def build_default_status_aliases(valid_statuses: list[str] | tuple[str, ...]) -> dict[str, str]:
    """Build conservative aliases from valid status labels.

    This automatically accepts differences in accents, case and extra spaces.
    Additional aliases can still be supplied by the user.
    """
    aliases: dict[str, str] = {}
    for status in valid_statuses:
        aliases[normalize_status_key(status)] = status
    return aliases


def merge_status_aliases(
    valid_statuses: list[str] | tuple[str, ...],
    custom_aliases: Mapping[str, str] | None,
) -> dict[str, str]:
    """Combine default status aliases with user-defined aliases."""
    aliases = build_default_status_aliases(valid_statuses)
    if custom_aliases:
        for raw, canonical in custom_aliases.items():
            aliases[normalize_status_key(raw)] = canonical
    return aliases
