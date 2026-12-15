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
Open search provider for K-samsök / SOCH (Swedish Open Cultural Heritage).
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


def _unwrap_record(record_entry: Any) -> dict[str, Any]:
    """
    Unwrap nested SOCH presentation JSON objects into a flat dictionary.

    :param record_entry: Raw item from K-samsök ``records`` array.
    :type record_entry: Any
    :returns: Normalized dictionary of record fields.
    :rtype: dict[str, Any]
    """
    if not isinstance(record_entry, dict):
        return {}
    if "record" in record_entry and isinstance(record_entry["record"], dict):
        record_entry = record_entry["record"]
    pres = record_entry.get("pres:item")
    if isinstance(pres, dict):
        return pres
    return record_entry


def _pick_str(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    """
    Return the first non-empty string value from ``data`` for ``keys``.

    :param data: Dictionary of SOCH fields.
    :type data: dict[str, Any]
    :param keys: Candidate keys in priority order.
    :type keys: tuple[str, ...]
    :returns: Extracted string or empty string.
    :rtype: str
    """
    for key in keys:
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, dict):
            text = val.get("content") or val.get("value") or val.get("@value")
            if isinstance(text, str) and text.strip():
                return text.strip()
        if isinstance(val, list) and val:
            first = val[0]
            if isinstance(first, str) and first.strip():
                return first.strip()
            if isinstance(first, dict):
                text = first.get("content") or first.get("value") or first.get("@value")
                if isinstance(text, str) and text.strip():
                    return text.strip()
    return ""


# ------------------------------------------------------------
#
# KSamsokProvider
#
# ------------------------------------------------------------
class KSamsokProvider(SearchProvider):
    """
    Search provider for Swedish museums and heritage records via K-samsök / SOCH.
    """

    provider_id = "ksamsok"
    name = _("K-samsök / SOCH (Sweden)")
    description = _(
        "Searches Swedish cultural heritage archives, museums, and local "
        "historical records via Riksantikvarieämbetet K-samsök."
    )
    region = _("Sweden")
    supports_relatives = False
    homepage_url = "https://www.kringla.nu"
    endpoint_url = "https://kulturarvsdata.se/ksamsok/api"

    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        """
        Search K-samsök / SOCH for heritage records mentioning ``query``.

        :param query: Query profile for the person in Gramps.
        :type query: PersonQuery
        :param max_results: Maximum number of candidate records to return.
        :type max_results: int
        :returns: List of candidate ``RecordMatch`` records.
        :rtype: list[RecordMatch]
        """
        if not query.full_name.strip():
            return []

        escaped_name = query.full_name.strip().replace('"', "")
        params = {
            "method": "search",
            "query": f'text="{escaped_name}"',
            "hitsPerPage": str(max(1, min(max_results, 100))),
            "recordSchema": "presentation",
        }
        payload = self.http_client.fetch_json(
            self.endpoint_url,
            params=params,
            headers={"Accept": "application/json"},
        )
        if not isinstance(payload, dict):
            return []

        result_block = payload.get("result")
        if isinstance(result_block, dict):
            raw_records = result_block.get("records") or []
        else:
            raw_records = payload.get("records") or []
        if not isinstance(raw_records, list):
            return []

        matches: list[RecordMatch] = []
        for idx, raw_entry in enumerate(raw_records[:max_results]):
            rec = _unwrap_record(raw_entry)
            if not rec:
                continue

            title = _pick_str(
                rec,
                ("pres:itemLabel", "itemLabel", "title", "pres:type", "itemName"),
            )
            description = _pick_str(
                rec,
                (
                    "pres:description",
                    "itemDescription",
                    "description",
                    "pres:contextLabel",
                ),
            )
            place = (
                _pick_str(
                    rec,
                    (
                        "pres:placeLabel",
                        "place",
                        "parishName",
                        "municipalityName",
                        "countyName",
                    ),
                )
                or None
            )
            time_label = _pick_str(
                rec, ("pres:timeLabel", "timeLabel", "fromTime", "toTime")
            )
            institution = _pick_str(
                rec,
                (
                    "pres:organization",
                    "serviceOrganization",
                    "institution",
                    "collection",
                ),
            )
            item_uri = _pick_str(rec, ("pres:id", "itemId", "url", "rdf:about", "uri"))
            external_id = item_uri or f"soch-{idx}"
            if item_uri.startswith("http"):
                source_url = item_uri
            elif item_uri:
                source_url = (
                    f"https://www.kringla.nu/kringla/objekt?referens={item_uri}"
                )
            else:
                source_url = self.homepage_url

            person_name = title or query.full_name
            given, surname = split_full_name(person_name)
            year = extract_year(time_label) or extract_year(description)

            matches.append(
                RecordMatch(
                    provider_id=self.provider_id,
                    provider_name=str(self.name),
                    external_id=external_id,
                    title=title or description or person_name,
                    full_name=person_name,
                    given_name=given,
                    surname=surname,
                    birth_date=str(year) if year is not None else None,
                    birth_place=place,
                    source_url=source_url,
                    source_title=institution or _("K-samsök / SOCH"),
                    snippet=description or time_label,
                    raw_data=rec,
                )
            )

        return matches
