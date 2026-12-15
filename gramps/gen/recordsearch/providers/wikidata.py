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
Open search provider for Wikidata (multilingual structured knowledge base).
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
from .base import SearchProvider, split_full_name

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)

_HUMAN_QID = "Q5"
_MALE_QIDS = {"Q6581097"}
_FEMALE_QIDS = {"Q6581072"}

_PROP_INSTANCE_OF = "P31"
_PROP_GENDER = "P21"
_PROP_BIRTH_DATE = "P569"
_PROP_BIRTH_PLACE = "P19"
_PROP_DEATH_DATE = "P570"
_PROP_DEATH_PLACE = "P20"
_PROP_OCCUPATION = "P106"
_PROP_FATHER = "P22"
_PROP_MOTHER = "P25"
_PROP_SPOUSE = "P26"
_PROP_CHILD = "P40"
_PROP_SIBLING = "P3373"


def _claim_entity_ids(claims: dict[str, Any], prop_id: str) -> list[str]:
    """
    Extract linked Wikidata Q-IDs for a property from an entity's claims dict.

    :param claims: Entity ``claims`` mapping.
    :type claims: dict[str, Any]
    :param prop_id: Wikidata property ID (e.g. ``"P22"``).
    :type prop_id: str
    :returns: List of referenced Wikidata entity Q-IDs.
    :rtype: list[str]
    """
    result: list[str] = []
    for statement in claims.get(prop_id, []):
        if not isinstance(statement, dict):
            continue
        mainsnak = statement.get("mainsnak", {})
        datavalue = mainsnak.get("datavalue", {})
        value = datavalue.get("value", {})
        if isinstance(value, dict) and isinstance(value.get("id"), str):
            result.append(value["id"])
    return result


def _claim_time(claims: dict[str, Any], prop_id: str) -> str | None:
    """
    Extract and normalize the first Wikidata time claim (e.g. ``+1850-05-12T00:00:00Z``).

    :param claims: Entity ``claims`` mapping.
    :type claims: dict[str, Any]
    :param prop_id: Wikidata time property ID (e.g. ``"P569"``).
    :type prop_id: str
    :returns: Normalized ISO-like date string, or ``None`` if absent.
    :rtype: str | None
    """
    for statement in claims.get(prop_id, []):
        if not isinstance(statement, dict):
            continue
        mainsnak = statement.get("mainsnak", {})
        datavalue = mainsnak.get("datavalue", {})
        value = datavalue.get("value", {})
        if not isinstance(value, dict):
            continue
        raw_time = value.get("time")
        if not isinstance(raw_time, str) or not raw_time:
            continue
        precision = value.get("precision", 11)
        clean = raw_time.lstrip("+")
        date_part = clean.split("T", maxsplit=1)[0]
        if date_part.startswith("-"):
            continue
        parts = date_part.split("-")
        if len(parts) >= 3:
            year, month, day = parts[0], parts[1], parts[2]
            if precision <= 9 or month == "00":
                return year
            if precision == 10 or day == "00":
                return f"{year}-{month}"
            return f"{year}-{month}-{day}"
        return date_part
    return None


def _entity_label(entity: dict[str, Any]) -> str:
    """
    Select a Swedish or English label from a Wikidata entity dictionary.

    :param entity: Wikidata entity dictionary.
    :type entity: dict[str, Any]
    :returns: Entity label or empty string.
    :rtype: str
    """
    labels = entity.get("labels") or {}
    if not isinstance(labels, dict):
        return ""
    for lang in ("sv", "en"):
        entry = labels.get(lang)
        if isinstance(entry, dict) and entry.get("value"):
            return str(entry["value"]).strip()
    for entry in labels.values():
        if isinstance(entry, dict) and entry.get("value"):
            return str(entry["value"]).strip()
    return ""


def _entity_description(entity: dict[str, Any]) -> str:
    """
    Select a Swedish or English description from a Wikidata entity dictionary.

    :param entity: Wikidata entity dictionary.
    :type entity: dict[str, Any]
    :returns: Entity description or empty string.
    :rtype: str
    """
    descriptions = entity.get("descriptions") or {}
    if not isinstance(descriptions, dict):
        return ""
    for lang in ("sv", "en"):
        entry = descriptions.get(lang)
        if isinstance(entry, dict) and entry.get("value"):
            return str(entry["value"]).strip()
    return ""


def _entity_gender(claims: dict[str, Any]) -> int:
    """
    Map Wikidata ``P21`` gender claims to a Gramps ``Person`` gender integer.

    :param claims: Entity ``claims`` mapping.
    :type claims: dict[str, Any]
    :returns: Gramps gender constant.
    :rtype: int
    """
    gender_qids = set(_claim_entity_ids(claims, _PROP_GENDER))
    if gender_qids & _MALE_QIDS:
        return Person.MALE
    if gender_qids & _FEMALE_QIDS:
        return Person.FEMALE
    return Person.UNKNOWN


# ------------------------------------------------------------
#
# WikidataProvider
#
# ------------------------------------------------------------
class WikidataProvider(SearchProvider):
    """
    Search provider for Wikidata entities, vital dates/places, and relatives.
    """

    provider_id = "wikidata"
    name = _("Wikidata")
    description = _(
        "Searches Wikidata for historical and contemporary individuals, "
        "vital facts, occupations, and family relationships."
    )
    region = _("International")
    supports_relatives = True
    homepage_url = "https://www.wikidata.org"
    endpoint_url = "https://www.wikidata.org/w/api.php"

    def _fetch_entities(
        self, qids: list[str], props: str = "labels|descriptions|claims"
    ) -> dict[str, dict[str, Any]]:
        """
        Fetch a batch of Wikidata entities via ``wbgetentities``.

        :param qids: List of Wikidata Q-IDs (max 50 per request).
        :type qids: list[str]
        :param props: Pipe-separated Wikidata properties to retrieve.
        :type props: str
        :returns: Mapping of Q-ID to entity dictionary.
        :rtype: dict[str, dict[str, Any]]
        """
        unique_ids = list(dict.fromkeys(qid for qid in qids if qid))
        if not unique_ids:
            return {}
        entities: dict[str, dict[str, Any]] = {}
        for start in range(0, len(unique_ids), 45):
            chunk = unique_ids[start : start + 45]
            params = {
                "action": "wbgetentities",
                "ids": "|".join(chunk),
                "props": props,
                "languages": "sv|en",
                "format": "json",
            }
            payload = self.http_client.fetch_json(self.endpoint_url, params=params)
            if isinstance(payload, dict) and isinstance(payload.get("entities"), dict):
                for qid, entity in payload["entities"].items():
                    if isinstance(entity, dict):
                        entities[qid] = entity
        return entities

    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        """
        Search Wikidata for human entities matching ``query``.

        :param query: Query profile for the person in Gramps.
        :type query: PersonQuery
        :param max_results: Maximum number of candidate records to return.
        :type max_results: int
        :returns: Candidate ``RecordMatch`` records.
        :rtype: list[RecordMatch]
        """
        if not query.full_name.strip():
            return []

        search_params = {
            "action": "wbsearchentities",
            "search": query.full_name.strip(),
            "language": "sv",
            "uselang": "sv",
            "type": "item",
            "limit": str(max(1, min(max_results * 2, 15))),
            "format": "json",
        }
        search_payload = self.http_client.fetch_json(
            self.endpoint_url, params=search_params
        )
        if not isinstance(search_payload, dict):
            return []

        search_hits = search_payload.get("search") or []
        if not isinstance(search_hits, list):
            return []

        candidate_qids = [
            str(hit["id"])
            for hit in search_hits
            if isinstance(hit, dict) and hit.get("id")
        ]
        if not candidate_qids:
            return []

        candidate_entities = self._fetch_entities(candidate_qids)
        human_qids: list[str] = []
        ref_qids: list[str] = []

        relation_props = (
            (_PROP_FATHER, RelationKind.FATHER),
            (_PROP_MOTHER, RelationKind.MOTHER),
            (_PROP_SPOUSE, RelationKind.SPOUSE),
            (_PROP_CHILD, RelationKind.CHILD),
            (_PROP_SIBLING, RelationKind.SIBLING),
        )

        for qid in candidate_qids:
            entity = candidate_entities.get(qid)
            if not entity:
                continue
            claims = entity.get("claims") or {}
            if not isinstance(claims, dict):
                continue
            instance_of = _claim_entity_ids(claims, _PROP_INSTANCE_OF)
            if _HUMAN_QID not in instance_of:
                continue
            human_qids.append(qid)
            for prop in (_PROP_BIRTH_PLACE, _PROP_DEATH_PLACE, _PROP_OCCUPATION):
                ref_qids.extend(_claim_entity_ids(claims, prop)[:1])
            for prop, _ in relation_props:
                ref_qids.extend(_claim_entity_ids(claims, prop)[:5])
            if len(human_qids) >= max_results:
                break

        ref_entities: dict[str, dict[str, Any]] = {}
        if ref_qids:
            try:
                ref_entities = self._fetch_entities(ref_qids, props="labels|claims")
            except RecordSearchHttpError as err:
                LOG.debug("Wikidata reference lookup failed: %s", err)

        matches: list[RecordMatch] = []
        for qid in human_qids:
            entity = candidate_entities[qid]
            claims = entity.get("claims") or {}
            full_name = _entity_label(entity) or query.full_name
            given, surname = split_full_name(full_name)
            description = _entity_description(entity)

            birth_date = _claim_time(claims, _PROP_BIRTH_DATE)
            death_date = _claim_time(claims, _PROP_DEATH_DATE)

            bp_ids = _claim_entity_ids(claims, _PROP_BIRTH_PLACE)
            birth_place = (
                _entity_label(ref_entities[bp_ids[0]])
                if bp_ids and bp_ids[0] in ref_entities
                else None
            ) or None

            dp_ids = _claim_entity_ids(claims, _PROP_DEATH_PLACE)
            death_place = (
                _entity_label(ref_entities[dp_ids[0]])
                if dp_ids and dp_ids[0] in ref_entities
                else None
            ) or None

            occ_ids = _claim_entity_ids(claims, _PROP_OCCUPATION)
            occupation = (
                _entity_label(ref_entities[occ_ids[0]])
                if occ_ids and occ_ids[0] in ref_entities
                else None
            ) or None

            relatives: list[RelativeSuggestion] = []
            for prop, rel_kind in relation_props:
                for rel_qid in _claim_entity_ids(claims, prop)[:5]:
                    rel_entity = ref_entities.get(rel_qid)
                    if not rel_entity:
                        continue
                    rel_name = _entity_label(rel_entity)
                    if not rel_name:
                        continue
                    rel_claims = rel_entity.get("claims") or {}
                    rel_given, rel_surname = split_full_name(rel_name)
                    rel_gender = _entity_gender(rel_claims)
                    if rel_kind == RelationKind.FATHER and rel_gender == Person.UNKNOWN:
                        rel_gender = Person.MALE
                    elif (
                        rel_kind == RelationKind.MOTHER and rel_gender == Person.UNKNOWN
                    ):
                        rel_gender = Person.FEMALE
                    relatives.append(
                        RelativeSuggestion(
                            relation=rel_kind,
                            given_name=rel_given,
                            surname=rel_surname,
                            full_name=rel_name,
                            gender=rel_gender,
                            birth_date=_claim_time(rel_claims, _PROP_BIRTH_DATE),
                            death_date=_claim_time(rel_claims, _PROP_DEATH_DATE),
                            external_id=rel_qid,
                            source_url=f"https://www.wikidata.org/wiki/{rel_qid}",
                        )
                    )

            matches.append(
                RecordMatch(
                    provider_id=self.provider_id,
                    provider_name=str(self.name),
                    external_id=qid,
                    title=f"{full_name} ({qid})",
                    full_name=full_name,
                    given_name=given,
                    surname=surname,
                    gender=_entity_gender(claims),
                    birth_date=birth_date,
                    birth_place=birth_place,
                    death_date=death_date,
                    death_place=death_place,
                    occupation=occupation,
                    source_url=f"https://www.wikidata.org/wiki/{qid}",
                    source_title=f"Wikidata: {qid}",
                    snippet=description,
                    relative_suggestions=relatives,
                    raw_data=entity,
                )
            )

        return matches
