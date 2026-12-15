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
Open search provider for OpenArchives / OpenArchieven (European historical records).
"""

# ------------------------
# Python modules
# ------------------------
from typing import Any

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.lib import Person

# ------------------------
# Gramps specific
# ------------------------
from ..models import PersonQuery, RecordMatch
from .base import SearchProvider, split_full_name

_ = glocale.translation.gettext


def _map_openarch_gender(raw_gender: str | None) -> int:
    """
    Map OpenArchives gender string to a Gramps ``Person`` gender integer.

    :param raw_gender: Raw gender label from OpenArchives.
    :type raw_gender: str | None
    :returns: Gramps gender constant.
    :rtype: int
    """
    val = (raw_gender or "").strip().lower()
    if val in ("male", "man", "m"):
        return Person.MALE
    if val in ("female", "vrouw", "woman", "f"):
        return Person.FEMALE
    return Person.UNKNOWN


# ------------------------------------------------------------
#
# OpenArchProvider
#
# ------------------------------------------------------------
class OpenArchProvider(SearchProvider):
    """
    Search provider for European parish and civil records on OpenArchives.
    """

    provider_id = "openarch"
    name = _("OpenArchives (Europe)")
    description = _(
        "Searches European civil and parish archives via the OpenArchives "
        "(api.openarchieven.nl) open search API."
    )
    region = _("Europe")
    supports_relatives = False
    homepage_url = "https://www.openarchieven.nl"
    endpoint_url = "https://api.openarchieven.nl/1.1/records/search.json"

    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        """
        Search OpenArchives for European records matching ``query``.

        :param query: Query profile for the person in Gramps.
        :type query: PersonQuery
        :param max_results: Maximum number of candidate records to return.
        :type max_results: int
        :returns: List of candidate ``RecordMatch`` items.
        :rtype: list[RecordMatch]
        """
        if not query.full_name.strip():
            return []

        name_query = query.full_name.strip()
        if query.birth_year is not None:
            name_query = f"{name_query} {query.birth_year}"

        params = {
            "name": name_query,
            "number_show": str(max(1, min(max_results, 100))),
            "lang": "en",
        }
        payload = self.http_client.fetch_json(self.endpoint_url, params=params)
        if not isinstance(payload, dict):
            return []

        response = payload.get("response")
        if not isinstance(response, dict):
            return []
        docs = response.get("docs") or []
        if not isinstance(docs, list):
            return []

        matches: list[RecordMatch] = []
        for idx, doc in enumerate(docs[:max_results]):
            if not isinstance(doc, dict):
                continue

            raw_person = doc.get("person")
            person_info: dict[str, Any] = (
                raw_person if isinstance(raw_person, dict) else {}
            )
            raw_event = doc.get("event")
            event_info: dict[str, Any] = (
                raw_event if isinstance(raw_event, dict) else {}
            )
            raw_source = doc.get("source")
            source_info: dict[str, Any] = (
                raw_source if isinstance(raw_source, dict) else {}
            )

            given = str(person_info.get("firstname") or "").strip()
            surname = str(person_info.get("lastname") or "").strip()
            full_name = str(person_info.get("name") or "").strip()
            if not full_name:
                full_name = " ".join(part for part in (given, surname) if part)
            if not full_name:
                full_name = str(doc.get("personname") or "").strip()
            if not given and not surname and full_name:
                given, surname = split_full_name(full_name)

            event_type = str(
                event_info.get("type") or doc.get("eventtype") or ""
            ).strip()
            event_date = (
                str(event_info.get("date") or doc.get("eventdate") or "").strip()
                or None
            )
            event_place = (
                str(event_info.get("place") or doc.get("eventplace") or "").strip()
                or None
            )

            lowered_event = event_type.lower()
            birth_date: str | None = None
            birth_place: str | None = None
            death_date: str | None = None
            death_place: str | None = None

            if any(
                kw in lowered_event
                for kw in ("birth", "baptism", "christening", "geboorte", "doop")
            ):
                birth_date = event_date
                birth_place = event_place
            elif any(
                kw in lowered_event
                for kw in ("death", "burial", "overlijden", "begraven")
            ):
                death_date = event_date
                death_place = event_place

            archive = str(
                source_info.get("archive") or doc.get("archive") or ""
            ).strip()
            source_type = str(
                source_info.get("type") or doc.get("sourcetype") or ""
            ).strip()
            source_title = " - ".join(
                part for part in (archive, source_type) if part
            ) or _("OpenArchives")

            external_id = str(doc.get("id") or f"oa-{idx}")
            source_url = str(doc.get("url") or self.homepage_url)
            role = str(person_info.get("role") or "").strip()
            snippet_parts = [
                part for part in (event_type, event_date, event_place, role) if part
            ]

            matches.append(
                RecordMatch(
                    provider_id=self.provider_id,
                    provider_name=str(self.name),
                    external_id=external_id,
                    title=f"{full_name} — {event_type or source_title}",
                    full_name=full_name or query.full_name,
                    given_name=given,
                    surname=surname,
                    gender=_map_openarch_gender(person_info.get("gender")),
                    birth_date=birth_date,
                    birth_place=birth_place,
                    death_date=death_date,
                    death_place=death_place,
                    source_url=source_url,
                    source_title=source_title,
                    snippet=", ".join(snippet_parts),
                    raw_data=doc,
                )
            )

        return matches
