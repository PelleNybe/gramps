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
Data models for automated missing-information analysis and external record search.
"""

# ------------------------
# Python modules
# ------------------------
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.types import CitationHandle, PersonGrampsID, PersonHandle

_ = glocale.translation.gettext


# ------------------------------------------------------------
#
# MissingField
#
# ------------------------------------------------------------
class MissingField(Enum):
    """
    Types of genealogical information that may be missing for a person.
    """

    BIRTH_DATE = "birth_date"
    BIRTH_PLACE = "birth_place"
    DEATH_DATE = "death_date"
    DEATH_PLACE = "death_place"
    PARENTS = "parents"
    SPOUSE = "spouse"
    CHILDREN = "children"
    OCCUPATION = "occupation"
    BURIAL_DATE = "burial_date"
    BURIAL_PLACE = "burial_place"

    @property
    def label(self) -> str:
        """
        Return the localized human-readable label for this field.

        :returns: Localized field label.
        :rtype: str
        """
        labels = {
            MissingField.BIRTH_DATE: _("Birth date"),
            MissingField.BIRTH_PLACE: _("Birth place"),
            MissingField.DEATH_DATE: _("Death date"),
            MissingField.DEATH_PLACE: _("Death place"),
            MissingField.PARENTS: _("Parents"),
            MissingField.SPOUSE: _("Spouse"),
            MissingField.CHILDREN: _("Children"),
            MissingField.OCCUPATION: _("Occupation"),
            MissingField.BURIAL_DATE: _("Burial date"),
            MissingField.BURIAL_PLACE: _("Burial place"),
        }
        return labels[self]


# ------------------------------------------------------------
#
# RelationKind
#
# ------------------------------------------------------------
class RelationKind(Enum):
    """
    Kind of relationship between a suggested relative and a person in Gramps.
    """

    FATHER = "father"
    MOTHER = "mother"
    PARENT = "parent"
    SPOUSE = "spouse"
    CHILD = "child"
    SIBLING = "sibling"

    @property
    def label(self) -> str:
        """
        Return the localized human-readable label for this relationship kind.

        :returns: Localized relationship label.
        :rtype: str
        """
        labels = {
            RelationKind.FATHER: _("Father"),
            RelationKind.MOTHER: _("Mother"),
            RelationKind.PARENT: _("Parent"),
            RelationKind.SPOUSE: _("Spouse"),
            RelationKind.CHILD: _("Child"),
            RelationKind.SIBLING: _("Sibling"),
        }
        return labels[self]


# ------------------------------------------------------------
#
# PersonQuery
#
# ------------------------------------------------------------
@dataclass
class PersonQuery:
    """
    Normalized query parameters and missing-field profile for a Gramps person.
    """

    person_handle: PersonHandle
    gramps_id: PersonGrampsID
    given_name: str
    surname: str
    full_name: str
    gender: int
    birth_year: int | None
    birth_date: str | None
    birth_place: str | None
    death_year: int | None
    death_date: str | None
    death_place: str | None
    father_name: str | None
    mother_name: str | None
    spouse_names: list[str]
    existing_relative_keys: set[str]
    missing_fields: list[MissingField]


# ------------------------------------------------------------
#
# FieldSuggestion
#
# ------------------------------------------------------------
@dataclass
class FieldSuggestion:
    """
    A suggested value for a missing field on a person.
    """

    field: MissingField
    value: str
    label: str


# ------------------------------------------------------------
#
# RelativeSuggestion
#
# ------------------------------------------------------------
@dataclass
class RelativeSuggestion:
    """
    A suggested relative to add and link to an existing person in Gramps.
    """

    relation: RelationKind
    given_name: str
    surname: str
    full_name: str
    gender: int
    birth_date: str | None = None
    birth_place: str | None = None
    death_date: str | None = None
    death_place: str | None = None
    external_id: str | None = None
    source_url: str | None = None


# ------------------------------------------------------------
#
# RecordMatch
#
# ------------------------------------------------------------
@dataclass
class RecordMatch:
    """
    A candidate record returned by an external genealogy database provider.
    """

    provider_id: str
    provider_name: str
    external_id: str
    title: str
    full_name: str
    given_name: str = ""
    surname: str = ""
    gender: int | None = None
    birth_date: str | None = None
    birth_place: str | None = None
    death_date: str | None = None
    death_place: str | None = None
    occupation: str | None = None
    source_url: str = ""
    source_title: str = ""
    snippet: str = ""
    confidence: float = 0.0
    field_suggestions: list[FieldSuggestion] = field(default_factory=list)
    relative_suggestions: list[RelativeSuggestion] = field(default_factory=list)
    raw_data: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------
#
# PersonSearchResult
#
# ------------------------------------------------------------
@dataclass
class PersonSearchResult:
    """
    Aggregated search matches and provider errors for one Gramps person.
    """

    query: PersonQuery
    matches: list[RecordMatch] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ------------------------------------------------------------
#
# ApplyResult
#
# ------------------------------------------------------------
@dataclass
class ApplyResult:
    """
    Summary of changes applied to the Gramps database from a RecordMatch.
    """

    updated_fields: int = 0
    added_relatives: list[PersonHandle] = field(default_factory=list)
    citation_handle: CitationHandle | None = None
