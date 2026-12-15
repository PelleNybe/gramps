#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       Gramps Contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, see <https://www.gnu.org/licenses/>.
#

"""
Scoring, normalization, and suggestion filtering for external record matches.
"""

# ------------------------
# Python modules
# ------------------------
from difflib import SequenceMatcher
import re
import unicodedata

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.lib import Person

# ------------------------
# Gramps specific
# ------------------------
from .models import (
    FieldSuggestion,
    MissingField,
    PersonQuery,
    RecordMatch,
    RelativeSuggestion,
)

_ = glocale.translation.gettext

_YEAR_PATTERN = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")
_NON_ALNUM_PATTERN = re.compile(r"[^a-z0-9\s]")
_WHITESPACE_PATTERN = re.compile(r"\s+")

_CHAR_REPLACEMENTS = str.maketrans(
    {
        "å": "a",
        "ä": "a",
        "ö": "o",
        "æ": "ae",
        "ø": "o",
        "ß": "ss",
    }
)


def normalize_name(text: str | None) -> str:
    """
    Normalize a personal or place name for fuzzy comparison.

    Lowercases text, transliterates Nordic characters (``å``, ``ä``, ``ö``,
    ``æ``, ``ø``), strips remaining diacritics and punctuation, and normalizes
    common Swedish patronymic/spelling equivalents.

    :param text: Raw name or place text.
    :type text: str | None
    :returns: Normalized ASCII-friendly lowercase string.
    :rtype: str
    """
    if not text:
        return ""
    lowered = text.strip().lower().translate(_CHAR_REPLACEMENTS)
    decomposed = unicodedata.normalize("NFKD", lowered)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = _NON_ALNUM_PATTERN.sub(" ", ascii_only)
    collapsed = _WHITESPACE_PATTERN.sub(" ", cleaned).strip()
    return collapsed


def _phonetic_swedish_variant(normalized: str) -> str:
    """
    Produce a secondary Swedish spelling variant (e.g. ``carl`` -> ``karl``).

    :param normalized: Already normalized name string.
    :type normalized: str
    :returns: Variant string for fuzzy matching.
    :rtype: str
    """
    if not normalized:
        return ""
    variant = normalized.replace("carl", "karl").replace("christ", "krist")
    variant = variant.replace("ph", "f").replace("w", "v").replace("q", "k")
    return variant


def extract_year(date_str: str | None) -> int | None:
    """
    Extract the first four-digit year (1000-2099) from a date string.

    :param date_str: Date string in ISO, Gramps, or free-text format.
    :type date_str: str | None
    :returns: Extracted year as an integer, or ``None`` if unavailable.
    :rtype: int | None
    """
    if not date_str:
        return None
    match = _YEAR_PATTERN.search(str(date_str))
    if not match:
        return None
    return int(match.group(1))


def _name_similarity(left: str, right: str) -> float:
    """
    Compute similarity in ``[0.0, 1.0]`` between two names using token overlap
    and sequence matching across standard and Swedish phonetic variants.

    :param left: First name string.
    :type left: str
    :param right: Second name string.
    :type right: str
    :returns: Similarity score between 0.0 and 1.0.
    :rtype: float
    """
    norm_left = normalize_name(left)
    norm_right = normalize_name(right)
    if not norm_left or not norm_right:
        return 0.0

    best_seq = SequenceMatcher(None, norm_left, norm_right).ratio()
    var_left = _phonetic_swedish_variant(norm_left)
    var_right = _phonetic_swedish_variant(norm_right)
    var_seq = SequenceMatcher(None, var_left, var_right).ratio()
    seq_ratio = max(best_seq, var_seq)

    tokens_left = set(var_left.split())
    tokens_right = set(var_right.split())
    if tokens_left and tokens_right:
        overlap = len(tokens_left & tokens_right) / max(
            len(tokens_left), len(tokens_right)
        )
    else:
        overlap = 0.0

    return 0.65 * seq_ratio + 0.35 * overlap


def _place_overlap(left: str | None, right: str | None) -> float:
    """
    Compute token overlap in ``[0.0, 1.0]`` between two place descriptions.

    :param left: First place string.
    :type left: str | None
    :param right: Second place string.
    :type right: str | None
    :returns: Overlap ratio in ``[0.0, 1.0]``.
    :rtype: float
    """
    norm_left = normalize_name(left)
    norm_right = normalize_name(right)
    if not norm_left or not norm_right:
        return 0.0
    tokens_left = {tok for tok in norm_left.split() if len(tok) > 1}
    tokens_right = {tok for tok in norm_right.split() if len(tok) > 1}
    if not tokens_left or not tokens_right:
        return 0.0
    return len(tokens_left & tokens_right) / min(len(tokens_left), len(tokens_right))


def score_match(query: PersonQuery, match: RecordMatch) -> float:
    """
    Score how likely a ``RecordMatch`` refers to the queried Gramps person.

    The score ranges from ``0.0`` to ``100.0`` and combines name similarity,
    birth/death year proximity, place overlap, gender compatibility, and
    corroborating relatives.

    :param query: Query profile of the person in Gramps.
    :type query: PersonQuery
    :param match: Candidate external record match.
    :type match: RecordMatch
    :returns: Confidence percentage between ``0.0`` and ``100.0``.
    :rtype: float
    """
    score = 0.0

    candidate_name = match.full_name or " ".join(
        part for part in (match.given_name, match.surname) if part
    )
    name_sim = _name_similarity(query.full_name, candidate_name)
    score += 45.0 * name_sim

    if query.surname and match.surname:
        surname_sim = _name_similarity(query.surname, match.surname)
        if surname_sim >= 0.85:
            score += 5.0
        elif surname_sim < 0.35:
            score -= 10.0

    match_birth_year = extract_year(match.birth_date)
    if query.birth_year is not None and match_birth_year is not None:
        diff = abs(query.birth_year - match_birth_year)
        if diff == 0:
            score += 30.0
        elif diff <= 2:
            score += 20.0
        elif diff <= 5:
            score += 10.0
        elif diff > 10:
            score -= 25.0

    match_death_year = extract_year(match.death_date)
    if query.death_year is not None and match_death_year is not None:
        diff = abs(query.death_year - match_death_year)
        if diff == 0:
            score += 20.0
        elif diff <= 2:
            score += 12.0
        elif diff > 10:
            score -= 20.0

    birth_place_sim = _place_overlap(query.birth_place, match.birth_place)
    death_place_sim = _place_overlap(query.death_place, match.death_place)
    best_place_sim = max(birth_place_sim, death_place_sim)
    if best_place_sim > 0.0:
        score += 15.0 * best_place_sim

    if (
        query.gender in (Person.MALE, Person.FEMALE)
        and match.gender in (Person.MALE, Person.FEMALE)
        and query.gender != match.gender
    ):
        score -= 15.0

    if match.relative_suggestions and query.existing_relative_keys:
        corroborated = False
        for rel in match.relative_suggestions:
            rel_key = normalize_name(rel.full_name)
            if not rel_key:
                continue
            for existing in query.existing_relative_keys:
                if _name_similarity(rel_key, existing) >= 0.85:
                    corroborated = True
                    break
            if corroborated:
                break
        if corroborated:
            score += 10.0

    clamped = max(0.0, min(100.0, score))
    return round(clamped, 1)


def build_field_suggestions(
    query: PersonQuery, match: RecordMatch
) -> list[FieldSuggestion]:
    """
    Generate suggestions only for missing fields where ``match`` provides data.

    :param query: Person query specifying which fields are missing.
    :type query: PersonQuery
    :param match: Candidate external record match.
    :type match: RecordMatch
    :returns: List of applicable ``FieldSuggestion`` items.
    :rtype: list[FieldSuggestion]
    """
    missing_set = set(query.missing_fields)
    candidates: list[tuple[MissingField, str | None]] = [
        (MissingField.BIRTH_DATE, match.birth_date),
        (MissingField.BIRTH_PLACE, match.birth_place),
        (MissingField.DEATH_DATE, match.death_date),
        (MissingField.DEATH_PLACE, match.death_place),
        (MissingField.OCCUPATION, match.occupation),
    ]
    suggestions: list[FieldSuggestion] = []
    for field_kind, value in candidates:
        if field_kind in missing_set and value and value.strip():
            clean_val = value.strip()
            suggestions.append(
                FieldSuggestion(
                    field=field_kind,
                    value=clean_val,
                    label=_("%(field)s: %(value)s")
                    % {"field": field_kind.label, "value": clean_val},
                )
            )
    return suggestions


def filter_new_relatives(
    query: PersonQuery, relatives: list[RelativeSuggestion]
) -> list[RelativeSuggestion]:
    """
    Filter out relatives that appear to already exist on ``query`` or lack a name.

    :param query: Query profile containing normalized existing relative keys.
    :type query: PersonQuery
    :param relatives: Candidate relative suggestions from a provider.
    :type relatives: list[RelativeSuggestion]
    :returns: Filtered list of new relatives not yet in the person's family.
    :rtype: list[RelativeSuggestion]
    """
    filtered: list[RelativeSuggestion] = []
    seen_keys: set[str] = set()
    for rel in relatives:
        rel_key = normalize_name(rel.full_name)
        if not rel_key or rel_key in seen_keys:
            continue
        is_existing = any(
            _name_similarity(rel_key, existing) >= 0.85
            for existing in query.existing_relative_keys
        )
        if is_existing:
            continue
        seen_keys.add(rel_key)
        filtered.append(rel)
    return filtered
