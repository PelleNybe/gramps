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
Open search provider for the Swedish National Archives (Riksarkivet).
"""

# ------------------------
# Python modules
# ------------------------
from typing import Any

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale

# ------------------------
# Gramps specific
# ------------------------
from ..models import PersonQuery, RecordMatch
from ..scoring import extract_year
from .base import SearchProvider, split_full_name

_ = glocale.translation.gettext


# ------------------------------------------------------------
#
# RiksarkivetProvider
#
# ------------------------------------------------------------
class RiksarkivetProvider(SearchProvider):
    """
    Search provider for Swedish National Archives (Riksarkivet) open records API.
    """

    provider_id = "riksarkivet"
    name = _("Riksarkivet (Sweden)")
    description = _(
        "Searches Swedish National Archives open records, censuses, and "
        "parish registers via data.riksarkivet.se."
    )
    region = _("Sweden")
    supports_relatives = False
    homepage_url = "https://sok.riksarkivet.se"
    endpoint_url = "https://data.riksarkivet.se/api/records"

    def _extract_first_str(self, data: dict[str, Any], keys: tuple[str, ...]) -> str:
        """
        Return the first non-empty string or scalar value matching ``keys``.

        :param data: Metadata dictionary to inspect.
        :type data: dict[str, Any]
        :param keys: Candidate key names in preference order.
        :type keys: tuple[str, ...]
        :returns: Extracted string, or empty string if absent.
        :rtype: str
        """
        for key in keys:
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, list) and val:
                first = val[0]
                if isinstance(first, str) and first.strip():
                    return first.strip()
                if isinstance(first, dict):
                    nested = (
                        first.get("name") or first.get("label") or first.get("value")
                    )
                    if isinstance(nested, str) and nested.strip():
                        return nested.strip()
            if isinstance(val, dict):
                nested = val.get("name") or val.get("label") or val.get("value")
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
        return ""

    def _extract_url(self, item: dict[str, Any], external_id: str) -> str:
        """
        Extract a user-browsable Riksarkivet URL from a record payload.

        :param item: Raw JSON item dictionary.
        :type item: dict[str, Any]
        :param external_id: Record identifier fallback.
        :type external_id: str
        :returns: Browsable URL string.
        :rtype: str
        """
        for container_key in ("_links", "links"):
            links = item.get(container_key)
            if isinstance(links, dict):
                for link_key in ("html", "self", "iiif", "url"):
                    entry = links.get(link_key)
                    if isinstance(entry, dict) and isinstance(entry.get("href"), str):
                        return entry["href"]
                    if isinstance(entry, str) and entry.startswith("http"):
                        return entry
            elif isinstance(links, list):
                for entry in links:
                    if isinstance(entry, dict) and isinstance(entry.get("href"), str):
                        return entry["href"]
        for key in ("url", "uri", "permalink"):
            val = item.get(key)
            if isinstance(val, str) and val.startswith("http"):
                return val
        if external_id:
            return f"https://sok.riksarkivet.se/bildvisning/{external_id}"
        return self.homepage_url

    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        """
        Search Riksarkivet open records for ``query``.

        :param query: Query profile for the person in Gramps.
        :type query: PersonQuery
        :param max_results: Maximum number of records to return.
        :type max_results: int
        :returns: Candidate ``RecordMatch`` list.
        :rtype: list[RecordMatch]
        """
        if not query.full_name.strip():
            return []

        search_terms = [query.full_name.strip()]
        if query.birth_year is not None:
            search_terms.append(str(query.birth_year))

        params = {
            "q": " ".join(search_terms),
            "rows": str(max(1, max_results)),
        }
        payload = self.http_client.fetch_json(self.endpoint_url, params=params)
        if not isinstance(payload, dict):
            return []

        raw_items = (
            payload.get("items")
            or payload.get("records")
            or payload.get("results")
            or payload.get("hits")
            or []
        )
        if not isinstance(raw_items, list):
            return []

        matches: list[RecordMatch] = []
        for idx, item in enumerate(raw_items[:max_results]):
            if not isinstance(item, dict):
                continue
            metadata = item.get("metadata")
            meta_dict: dict[str, Any] = metadata if isinstance(metadata, dict) else item

            external_id = str(
                item.get("id")
                or meta_dict.get("id")
                or item.get("referenceCode")
                or f"ra-{idx}"
            )
            title = self._extract_first_str(
                item, ("caption", "title", "label", "name")
            ) or self._extract_first_str(
                meta_dict, ("caption", "title", "name", "personName")
            )
            person_name = (
                self._extract_first_str(
                    meta_dict,
                    ("personName", "fullName", "name", "caption", "title"),
                )
                or title
            )
            if not person_name:
                person_name = query.full_name

            given, surname = split_full_name(person_name)
            birth_date = (
                self._extract_first_str(
                    meta_dict, ("birthDate", "birth_date", "born", "date")
                )
                or None
            )
            birth_place = (
                self._extract_first_str(
                    meta_dict,
                    ("birthPlace", "birth_place", "parish", "place", "county"),
                )
                or None
            )
            death_date = (
                self._extract_first_str(meta_dict, ("deathDate", "death_date", "died"))
                or None
            )
            death_place = (
                self._extract_first_str(meta_dict, ("deathPlace", "death_place"))
                or None
            )
            occupation = (
                self._extract_first_str(
                    meta_dict, ("occupation", "titleOccupation", "yrke")
                )
                or None
            )
            archive = self._extract_first_str(
                meta_dict, ("archive", "institution", "repository", "source")
            )
            snippet = self._extract_first_str(
                meta_dict, ("description", "summary", "text", "note", "date")
            )
            if not birth_date and snippet:
                yr = extract_year(snippet)
                if yr is not None and not death_date:
                    birth_date = str(yr)

            source_url = self._extract_url(item, external_id)
            source_title = archive or _("Riksarkivet")

            matches.append(
                RecordMatch(
                    provider_id=self.provider_id,
                    provider_name=str(self.name),
                    external_id=external_id,
                    title=title or person_name,
                    full_name=person_name,
                    given_name=given,
                    surname=surname,
                    birth_date=birth_date,
                    birth_place=birth_place,
                    death_date=death_date,
                    death_place=death_place,
                    occupation=occupation,
                    source_url=source_url,
                    source_title=source_title,
                    snippet=snippet,
                    raw_data=item,
                )
            )

        return matches
