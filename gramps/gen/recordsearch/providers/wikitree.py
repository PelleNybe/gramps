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
Open search provider for WikiTree (global collaborative genealogy tree).
"""

# ------------------------
# Python modules
# ------------------------
import logging
from typing import Any

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.lib import Person

# ------------------------
# Gramps specific
# ------------------------
from ..http_client import RecordSearchHttpError
from ..models import PersonQuery, RecordMatch, RelationKind, RelativeSuggestion
from .base import SearchProvider

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)

_WIKITREE_FIELDS = (
    "Id,Name,FirstName,MiddleName,LastNameAtBirth,LastNameCurrent,"
    "BirthDate,DeathDate,BirthLocation,DeathLocation,Gender"
)


def _map_wikitree_gender(raw_gender: str | None) -> int:
    """
    Map WikiTree's Gender string to a Gramps ``Person`` gender integer.

    :param raw_gender: WikiTree gender value (e.g. ``"Male"`` or ``"Female"``).
    :type raw_gender: str | None
    :returns: Gramps gender constant.
    :rtype: int
    """
    val = (raw_gender or "").strip().lower()
    if val in ("male", "m"):
        return Person.MALE
    if val in ("female", "f"):
        return Person.FEMALE
    return Person.UNKNOWN


def _clean_wikitree_date(raw_date: str | None) -> str | None:
    """
    Clean WikiTree placeholder dates such as ``"0000-00-00"`` or ``"-00-00"``.

    :param raw_date: Raw WikiTree date string.
    :type raw_date: str | None
    :returns: Cleaned date string or ``None`` if empty/unknown.
    :rtype: str | None
    """
    if not raw_date:
        return None
    cleaned = raw_date.strip()
    if not cleaned or cleaned.startswith("0000"):
        return None
    if cleaned.endswith("-00-00"):
        return cleaned[:4]
    if cleaned.endswith("-00"):
        return cleaned[:-3]
    return cleaned


def _iter_relative_entries(container: Any) -> list[dict[str, Any]]:
    """
    Normalize WikiTree relative containers (dict keyed by ID or list) into dicts.

    :param container: Raw ``Parents``, ``Spouses``, ``Children``, or ``Siblings``.
    :type container: Any
    :returns: List of profile dictionaries.
    :rtype: list[dict[str, Any]]
    """
    if isinstance(container, dict):
        return [val for val in container.values() if isinstance(val, dict)]
    if isinstance(container, list):
        return [val for val in container if isinstance(val, dict)]
    return []


# ------------------------------------------------------------
#
# WikiTreeProvider
#
# ------------------------------------------------------------
class WikiTreeProvider(SearchProvider):
    """
    Search provider for the open WikiTree genealogy API, including relatives.
    """

    provider_id = "wikitree"
    name = _("WikiTree")
    description = _(
        "Searches the open international WikiTree family tree and retrieves "
        "parents, spouses, children, and siblings."
    )
    region = _("International")
    supports_relatives = True
    homepage_url = "https://www.wikitree.com"
    endpoint_url = "https://api.wikitree.com/api.php"

    def _build_relative(
        self, rel_data: dict[str, Any], relation: RelationKind
    ) -> RelativeSuggestion | None:
        """
        Convert a WikiTree relative profile dictionary into a ``RelativeSuggestion``.

        :param rel_data: WikiTree profile dictionary.
        :type rel_data: dict[str, Any]
        :param relation: Relationship kind relative to the searched person.
        :type relation: RelationKind
        :returns: ``RelativeSuggestion`` or ``None`` if no usable name exists.
        :rtype: RelativeSuggestion | None
        """
        first = (rel_data.get("FirstName") or "").strip()
        middle = (rel_data.get("MiddleName") or "").strip()
        given = " ".join(part for part in (first, middle) if part)
        surname = (
            rel_data.get("LastNameAtBirth") or rel_data.get("LastNameCurrent") or ""
        ).strip()
        full_name = " ".join(part for part in (given, surname) if part)
        if not full_name:
            return None

        gender = _map_wikitree_gender(rel_data.get("Gender"))
        resolved_relation = relation
        if relation == RelationKind.PARENT:
            if gender == Person.MALE:
                resolved_relation = RelationKind.FATHER
            elif gender == Person.FEMALE:
                resolved_relation = RelationKind.MOTHER

        wt_name = (rel_data.get("Name") or "").strip()
        source_url = f"https://www.wikitree.com/wiki/{wt_name}" if wt_name else None

        return RelativeSuggestion(
            relation=resolved_relation,
            given_name=given,
            surname=surname,
            full_name=full_name,
            gender=gender,
            birth_date=_clean_wikitree_date(rel_data.get("BirthDate")),
            birth_place=(rel_data.get("BirthLocation") or "").strip() or None,
            death_date=_clean_wikitree_date(rel_data.get("DeathDate")),
            death_place=(rel_data.get("DeathLocation") or "").strip() or None,
            external_id=wt_name or str(rel_data.get("Id") or ""),
            source_url=source_url,
        )

    def _fetch_relatives_map(
        self, keys: list[str]
    ) -> dict[str, list[RelativeSuggestion]]:
        """
        Fetch parents, spouses, children, and siblings for WikiTree profile keys.

        :param keys: List of WikiTree profile keys (e.g. ``["Andersson-42"]``).
        :type keys: list[str]
        :returns: Mapping from WikiTree profile key to list of ``RelativeSuggestion``.
        :rtype: dict[str, list[RelativeSuggestion]]
        """
        if not keys:
            return {}

        params = {
            "action": "getRelatives",
            "keys": ",".join(keys),
            "getParents": "1",
            "getSpouses": "1",
            "getChildren": "1",
            "getSiblings": "1",
            "fields": _WIKITREE_FIELDS,
            "format": "json",
        }
        try:
            payload = self.http_client.fetch_json(self.endpoint_url, params=params)
        except RecordSearchHttpError as err:
            LOG.debug("WikiTree getRelatives failed: %s", err)
            return {}

        if not isinstance(payload, list) or not payload:
            return {}
        root = payload[0]
        if not isinstance(root, dict):
            return {}

        items = root.get("items") or []
        if not isinstance(items, list):
            return {}

        rel_map: dict[str, list[RelativeSuggestion]] = {}
        relation_keys = (
            ("Parents", RelationKind.PARENT),
            ("Spouses", RelationKind.SPOUSE),
            ("Children", RelationKind.CHILD),
            ("Siblings", RelationKind.SIBLING),
        )
        for item in items:
            if not isinstance(item, dict):
                continue
            person = item.get("person")
            if not isinstance(person, dict):
                continue
            key = str(person.get("Name") or item.get("key") or "")
            if not key:
                continue

            suggestions: list[RelativeSuggestion] = []
            for container_name, rel_kind in relation_keys:
                for rel_entry in _iter_relative_entries(person.get(container_name)):
                    suggestion = self._build_relative(rel_entry, rel_kind)
                    if suggestion is not None:
                        suggestions.append(suggestion)
            rel_map[key] = suggestions

        return rel_map

    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        """
        Search WikiTree profiles and enrich top candidates with family relatives.

        :param query: Query profile for the person in Gramps.
        :type query: PersonQuery
        :param max_results: Maximum number of candidate records to return.
        :type max_results: int
        :returns: List of candidate ``RecordMatch`` records.
        :rtype: list[RecordMatch]
        """
        if not query.full_name.strip():
            return []

        params: dict[str, str] = {
            "action": "searchPerson",
            "fields": _WIKITREE_FIELDS,
            "limit": str(max(1, max_results)),
            "format": "json",
        }
        if query.given_name:
            params["FirstName"] = query.given_name
        if query.surname:
            params["LastNameAtBirth"] = query.surname
        if not query.given_name and not query.surname:
            params["FirstName"] = query.full_name
        if query.birth_year is not None:
            params["BirthDate"] = str(query.birth_year)
        if query.death_year is not None:
            params["DeathDate"] = str(query.death_year)

        payload = self.http_client.fetch_json(self.endpoint_url, params=params)
        if not isinstance(payload, list) or not payload:
            return []
        root = payload[0]
        if not isinstance(root, dict):
            return []

        raw_matches = root.get("matches") or []
        if not isinstance(raw_matches, list):
            return []

        candidate_keys: list[str] = []
        for entry in raw_matches[: min(max_results, 3)]:
            if isinstance(entry, dict) and entry.get("Name"):
                candidate_keys.append(str(entry["Name"]))
        relatives_map = self._fetch_relatives_map(candidate_keys)

        matches: list[RecordMatch] = []
        for entry in raw_matches[:max_results]:
            if not isinstance(entry, dict):
                continue
            first = (entry.get("FirstName") or "").strip()
            middle = (entry.get("MiddleName") or "").strip()
            given = " ".join(part for part in (first, middle) if part)
            surname = (
                entry.get("LastNameAtBirth") or entry.get("LastNameCurrent") or ""
            ).strip()
            full_name = " ".join(part for part in (given, surname) if part)
            wt_name = str(entry.get("Name") or "")
            external_id = wt_name or str(entry.get("Id") or "")
            source_url = (
                f"https://www.wikitree.com/wiki/{wt_name}"
                if wt_name
                else self.homepage_url
            )

            birth_date = _clean_wikitree_date(entry.get("BirthDate"))
            death_date = _clean_wikitree_date(entry.get("DeathDate"))
            birth_place = (entry.get("BirthLocation") or "").strip() or None
            death_place = (entry.get("DeathLocation") or "").strip() or None
            relatives = relatives_map.get(wt_name, [])

            snippet_parts = []
            if birth_date or birth_place:
                snippet_parts.append(
                    _("b. %(date)s %(place)s")
                    % {"date": birth_date or "?", "place": birth_place or ""}
                )
            if death_date or death_place:
                snippet_parts.append(
                    _("d. %(date)s %(place)s")
                    % {"date": death_date or "?", "place": death_place or ""}
                )

            matches.append(
                RecordMatch(
                    provider_id=self.provider_id,
                    provider_name=str(self.name),
                    external_id=external_id,
                    title=f"{full_name} ({wt_name})" if wt_name else full_name,
                    full_name=full_name or wt_name,
                    given_name=given,
                    surname=surname,
                    gender=_map_wikitree_gender(entry.get("Gender")),
                    birth_date=birth_date,
                    birth_place=birth_place,
                    death_date=death_date,
                    death_place=death_place,
                    source_url=source_url,
                    source_title=f"WikiTree: {wt_name}" if wt_name else "WikiTree",
                    snippet="; ".join(snippet_parts).strip(),
                    relative_suggestions=relatives,
                    raw_data=entry,
                )
            )

        return matches
