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
Analyzer for identifying missing facts and missing relatives in a Gramps tree.
"""

# ------------------------
# Python modules
# ------------------------
import logging

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.datehandler import get_date
from gramps.gen.db.base import DbReadBase
from gramps.gen.display.name import displayer as name_displayer
from gramps.gen.display.place import displayer as place_displayer
from gramps.gen.lib import Event, EventType, Person
from gramps.gen.types import FamilyHandle, PersonGrampsID, PersonHandle
from gramps.gen.utils.alive import probably_alive

# ------------------------
# Gramps specific
# ------------------------
from .models import MissingField, PersonQuery
from .scoring import extract_year, normalize_name

LOG = logging.getLogger(__name__)


# ------------------------------------------------------------
#
# MissingInfoAnalyzer
#
# ------------------------------------------------------------
class MissingInfoAnalyzer:
    """
    Inspects people in a Gramps database to build search queries and determine
    which vital events or family relationships are missing.
    """

    def _get_event_details(
        self, db: DbReadBase, event: Event | None
    ) -> tuple[str | None, int | None, str | None]:
        """
        Extract formatted date string, 4-digit year, and place string from an Event.

        :param db: Database instance to resolve place handles.
        :type db: DbReadBase
        :param event: Event object, or ``None``.
        :type event: Event | None
        :returns: Tuple of ``(date_str, year, place_str)``.
        :rtype: tuple[str | None, int | None, str | None]
        """
        if event is None:
            return None, None, None

        date_obj = event.get_date_object()
        date_str: str | None = None
        year: int | None = None
        if date_obj and not date_obj.is_empty():
            raw_date = get_date(event)
            date_str = raw_date.strip() if raw_date else None
            yr = date_obj.get_year()
            if yr:
                year = yr
            else:
                year = extract_year(date_str)

        place_str: str | None = None
        place_handle = event.get_place_handle()
        if place_handle:
            place = db.get_place_from_handle(place_handle)
            if place is not None:
                displayed = place_displayer.display(db, place, date_obj)
                if not displayed:
                    displayed = place.get_title() or place.get_name().get_value()
                place_str = displayed.strip() if displayed else None

        return date_str, year, place_str

    def _person_display_name(self, person: Person) -> tuple[str, str, str]:
        """
        Extract ``(given_name, surname, full_name)`` from a Person's primary name.

        :param person: Gramps Person object.
        :type person: Person
        :returns: Tuple of given name, primary surname, and full display name.
        :rtype: tuple[str, str, str]
        """
        pname = person.get_primary_name()
        given = (pname.get_first_name() or "").strip()
        surname = (pname.get_surname() or "").strip()
        full = " ".join(part for part in (given, surname) if part)
        if not full:
            full = (name_displayer.display(person) or "").strip()
        return given, surname, full

    def _find_event_by_type(
        self, db: DbReadBase, person: Person, event_type_val: int
    ) -> Event | None:
        """
        Find the first primary-role or matching event of a given ``EventType``.

        :param db: Database instance.
        :type db: DbReadBase
        :param person: Person whose events are inspected.
        :type person: Person
        :param event_type_val: Integer constant from ``EventType``.
        :type event_type_val: int
        :returns: Matching ``Event`` or ``None``.
        :rtype: Event | None
        """
        for event_ref in person.get_event_ref_list():
            event = db.get_event_from_handle(event_ref.ref)
            if event is not None and int(event.get_type()) == event_type_val:
                return event
        return None

    def analyze_person(self, db: DbReadBase, person: Person) -> PersonQuery:
        """
        Build a ``PersonQuery`` describing known facts and missing fields.

        :param db: Database instance to read events, places, and families.
        :type db: DbReadBase
        :param person: Target person in the database.
        :type person: Person
        :returns: Constructed ``PersonQuery`` for this person.
        :rtype: PersonQuery
        """
        given, surname, full = self._person_display_name(person)

        birth_event: Event | None = None
        birth_ref = person.get_birth_ref()
        if birth_ref is not None:
            birth_event = db.get_event_from_handle(birth_ref.ref)
        if birth_event is None:
            birth_event = self._find_event_by_type(db, person, EventType.BIRTH)
        birth_date, birth_year, birth_place = self._get_event_details(db, birth_event)

        death_event: Event | None = None
        death_ref = person.get_death_ref()
        if death_ref is not None:
            death_event = db.get_event_from_handle(death_ref.ref)
        if death_event is None:
            death_event = self._find_event_by_type(db, person, EventType.DEATH)
        death_date, death_year, death_place = self._get_event_details(db, death_event)

        burial_event = self._find_event_by_type(db, person, EventType.BURIAL)
        burial_date, _, burial_place = self._get_event_details(db, burial_event)

        occupation_event = self._find_event_by_type(db, person, EventType.OCCUPATION)
        has_occupation = bool(
            occupation_event is not None and occupation_event.get_description().strip()
        )

        existing_relative_keys: set[str] = set()
        father_name: str | None = None
        mother_name: str | None = None
        has_father = False
        has_mother = False

        parent_fams: list[FamilyHandle] = list(person.get_parent_family_handle_list())
        for fam_handle in parent_fams:
            family = db.get_family_from_handle(fam_handle)
            if family is None:
                continue
            f_handle = family.get_father_handle()
            if f_handle:
                has_father = True
                father = db.get_person_from_handle(f_handle)
                if father is not None:
                    _, _, fname = self._person_display_name(father)
                    if fname:
                        if father_name is None:
                            father_name = fname
                        existing_relative_keys.add(normalize_name(fname))
            m_handle = family.get_mother_handle()
            if m_handle:
                has_mother = True
                mother = db.get_person_from_handle(m_handle)
                if mother is not None:
                    _, _, mname = self._person_display_name(mother)
                    if mname:
                        if mother_name is None:
                            mother_name = mname
                        existing_relative_keys.add(normalize_name(mname))
            for child_ref in family.get_child_ref_list():
                if child_ref.ref == person.get_handle():
                    continue
                sibling = db.get_person_from_handle(child_ref.ref)
                if sibling is not None:
                    _, _, sname = self._person_display_name(sibling)
                    if sname:
                        existing_relative_keys.add(normalize_name(sname))

        spouse_names: list[str] = []
        has_spouse = False
        has_children = False
        for fam_handle in person.get_family_handle_list():
            family = db.get_family_from_handle(fam_handle)
            if family is None:
                continue
            for parent_handle in (
                family.get_father_handle(),
                family.get_mother_handle(),
            ):
                if parent_handle and parent_handle != person.get_handle():
                    has_spouse = True
                    spouse = db.get_person_from_handle(parent_handle)
                    if spouse is not None:
                        _, _, sp_name = self._person_display_name(spouse)
                        if sp_name:
                            spouse_names.append(sp_name)
                            existing_relative_keys.add(normalize_name(sp_name))
            for child_ref in family.get_child_ref_list():
                has_children = True
                child = db.get_person_from_handle(child_ref.ref)
                if child is not None:
                    _, _, ch_name = self._person_display_name(child)
                    if ch_name:
                        existing_relative_keys.add(normalize_name(ch_name))

        existing_relative_keys.discard("")

        missing_fields: list[MissingField] = []
        if not birth_date and birth_year is None:
            missing_fields.append(MissingField.BIRTH_DATE)
        if not birth_place:
            missing_fields.append(MissingField.BIRTH_PLACE)
        if not death_date and death_year is None:
            missing_fields.append(MissingField.DEATH_DATE)
        if not death_place:
            missing_fields.append(MissingField.DEATH_PLACE)
        if not (has_father and has_mother):
            missing_fields.append(MissingField.PARENTS)
        if not has_spouse:
            missing_fields.append(MissingField.SPOUSE)
        if not has_children:
            missing_fields.append(MissingField.CHILDREN)
        if not has_occupation:
            missing_fields.append(MissingField.OCCUPATION)
        if not burial_date:
            missing_fields.append(MissingField.BURIAL_DATE)
        if not burial_place:
            missing_fields.append(MissingField.BURIAL_PLACE)

        return PersonQuery(
            person_handle=PersonHandle(person.get_handle()),
            gramps_id=PersonGrampsID(person.get_gramps_id()),
            given_name=given,
            surname=surname,
            full_name=full,
            gender=person.get_gender(),
            birth_year=birth_year,
            birth_date=birth_date,
            birth_place=birth_place,
            death_year=death_year,
            death_date=death_date,
            death_place=death_place,
            father_name=father_name,
            mother_name=mother_name,
            spouse_names=spouse_names,
            existing_relative_keys=existing_relative_keys,
            missing_fields=missing_fields,
        )

    def find_incomplete_people(
        self,
        db: DbReadBase,
        person_handles: list[PersonHandle] | None = None,
        skip_living: bool = False,
        required_missing: set[MissingField] | None = None,
    ) -> list[PersonQuery]:
        """
        Scan the database and return queries for people missing information.

        :param db: Database instance to scan.
        :type db: DbReadBase
        :param person_handles: Optional subset of handles to inspect; scans all if ``None``.
        :type person_handles: list[PersonHandle] | None
        :param skip_living: If ``True``, skip people considered probably alive.
        :type skip_living: bool
        :param required_missing: Optional filter requiring at least one matching missing field.
        :type required_missing: set[MissingField] | None
        :returns: List of ``PersonQuery`` sorted with most missing fields first.
        :rtype: list[PersonQuery]
        """
        queries: list[PersonQuery] = []
        handles = (
            person_handles
            if person_handles is not None
            else list(db.get_person_handles())
        )

        for handle in handles:
            person = db.get_person_from_handle(handle)
            if person is None:
                continue
            if skip_living and probably_alive(person, db):
                continue
            query = self.analyze_person(db, person)
            if not query.full_name.strip():
                continue
            if not query.missing_fields:
                continue
            if required_missing and not (set(query.missing_fields) & required_missing):
                continue
            queries.append(query)

        queries.sort(key=lambda item: len(item.missing_fields), reverse=True)
        return queries
