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
Transactional database applier that writes approved suggestions and relatives
into Gramps with automatic Source and Citation attribution.
"""

# ------------------------
# Python modules
# ------------------------
import logging
import re

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.db import DbTxn
from gramps.gen.db.base import DbWriteBase
from gramps.gen.errors import HandleError
from gramps.gen.lib import (
    ChildRef,
    Citation,
    Date,
    Event,
    EventRef,
    EventRoleType,
    EventType,
    Family,
    FamilyRelType,
    Note,
    NoteType,
    Person,
    Place,
    PlaceName,
    Source,
    Surname,
)
from gramps.gen.types import (
    CitationHandle,
    EventHandle,
    FamilyHandle,
    PersonHandle,
    PlaceHandle,
    SourceHandle,
)

# ------------------------
# Gramps specific
# ------------------------
from .models import (
    ApplyResult,
    FieldSuggestion,
    MissingField,
    RecordMatch,
    RelationKind,
    RelativeSuggestion,
)

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)

_ISO_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?$")


# ------------------------------------------------------------
#
# MatchApplier
#
# ------------------------------------------------------------
class MatchApplier:
    """
    Applies user-approved field updates and new relatives from a ``RecordMatch``
    to a Gramps database inside a single undoable transaction.
    """

    @staticmethod
    def parse_date(date_str: str) -> Date:
        """
        Convert an ISO-like or free-text date string into a Gramps ``Date``.

        :param date_str: Input date string (e.g. ``"1882-05-14"`` or ``"1882"``).
        :type date_str: str
        :returns: Populated Gramps ``Date`` instance.
        :rtype: Date
        """
        date_obj = Date()
        cleaned = (date_str or "").strip()
        if not cleaned:
            return date_obj
        iso_match = _ISO_DATE_RE.match(cleaned)
        if iso_match:
            year = int(iso_match.group(1))
            month = int(iso_match.group(2)) if iso_match.group(2) else 0
            day = int(iso_match.group(3)) if iso_match.group(3) else 0
            date_obj.set_yr_mon_day(year, month, day)
            return date_obj
        date_obj.set_as_text(cleaned)
        return date_obj

    def _get_or_create_source(
        self, db: DbWriteBase, trans: DbTxn, title: str
    ) -> SourceHandle:
        """
        Find an existing ``Source`` with ``title`` or create and add a new one.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param title: Source title (e.g. provider name).
        :type title: str
        :returns: Handle of the matching or newly created ``Source``.
        :rtype: SourceHandle
        """
        clean_title = title.strip() or _("Open Genealogy Database")
        for existing in db.iter_sources():
            if existing.get_title().strip().lower() == clean_title.lower():
                return SourceHandle(existing.get_handle())
        source = Source()
        source.set_title(clean_title)
        return SourceHandle(db.add_source(source, trans))

    def _create_citation(
        self,
        db: DbWriteBase,
        trans: DbTxn,
        source_handle: SourceHandle,
        match: RecordMatch,
    ) -> CitationHandle:
        """
        Create a ``Citation`` (plus URL/snippet ``Note``) referencing ``match``.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param source_handle: Parent ``Source`` handle.
        :type source_handle: SourceHandle
        :param match: Matched external record.
        :type match: RecordMatch
        :returns: Handle of the newly created ``Citation``.
        :rtype: CitationHandle
        """
        citation = Citation()
        citation.set_reference_handle(source_handle)

        if match.confidence >= 80.0:
            citation.set_confidence_level(Citation.CONF_HIGH)
        elif match.confidence >= 50.0:
            citation.set_confidence_level(Citation.CONF_NORMAL)
        else:
            citation.set_confidence_level(Citation.CONF_LOW)

        page_parts = [part for part in (match.source_title, match.source_url) if part]
        if page_parts:
            citation.set_page(" | ".join(page_parts))

        note_lines: list[str] = []
        if match.title:
            note_lines.append(match.title)
        if match.source_url:
            note_lines.append(_("URL: %s") % match.source_url)
        if match.snippet:
            note_lines.append(match.snippet)
        if note_lines:
            note = Note("\n".join(note_lines))
            note.set_type(NoteType(NoteType.CITATION))
            note_handle = db.add_note(note, trans)
            citation.add_note(note_handle)

        return CitationHandle(db.add_citation(citation, trans))

    def _get_or_create_place(
        self, db: DbWriteBase, trans: DbTxn, place_name: str
    ) -> PlaceHandle:
        """
        Find an existing ``Place`` matching ``place_name`` or create a new one.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param place_name: Human-readable place string.
        :type place_name: str
        :returns: Handle of the existing or new ``Place``.
        :rtype: PlaceHandle
        """
        clean = place_name.strip()
        target_lower = clean.lower()
        for existing in db.iter_places():
            title = (existing.get_title() or "").strip().lower()
            name_val = (existing.get_name().get_value() or "").strip().lower()
            if title == target_lower or name_val == target_lower:
                return PlaceHandle(existing.get_handle())
        place = Place()
        place.set_title(clean)
        pname = PlaceName()
        pname.set_value(clean)
        place.set_name(pname)
        return PlaceHandle(db.add_place(place, trans))

    def _find_or_create_person_event(
        self,
        db: DbWriteBase,
        trans: DbTxn,
        person: Person,
        event_type_val: int,
    ) -> tuple[Event, bool]:
        """
        Retrieve a person's existing event of ``event_type_val`` or create one.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param person: Target Gramps ``Person``.
        :type person: Person
        :param event_type_val: ``EventType`` constant (e.g. ``EventType.BIRTH``).
        :type event_type_val: int
        :returns: Tuple of ``(event, is_new)``.
        :rtype: tuple[Event, bool]
        """
        if event_type_val == EventType.BIRTH:
            bref = person.get_birth_ref()
            if bref is not None:
                existing = db.get_event_from_handle(bref.ref)
                if existing is not None:
                    return existing, False
        elif event_type_val == EventType.DEATH:
            dref = person.get_death_ref()
            if dref is not None:
                existing = db.get_event_from_handle(dref.ref)
                if existing is not None:
                    return existing, False

        for eref in person.get_event_ref_list():
            existing = db.get_event_from_handle(eref.ref)
            if existing is not None and int(existing.get_type()) == event_type_val:
                return existing, False

        event = Event()
        event.set_type(EventType(event_type_val))
        return event, True

    def _save_person_event(
        self,
        db: DbWriteBase,
        trans: DbTxn,
        person: Person,
        event: Event,
        is_new: bool,
        event_type_val: int,
        citation_handle: CitationHandle,
    ) -> EventHandle:
        """
        Attach ``citation_handle`` to ``event``, add or commit it, and link to ``person``.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param person: Target ``Person`` receiving the event reference.
        :type person: Person
        :param event: Modified or newly constructed ``Event``.
        :type event: Event
        :param is_new: ``True`` if ``event`` has not been added to ``db`` yet.
        :type is_new: bool
        :param event_type_val: ``EventType`` constant.
        :type event_type_val: int
        :param citation_handle: Citation to attach to the event.
        :type citation_handle: CitationHandle
        :returns: Handle of the saved ``Event``.
        :rtype: EventHandle
        """
        event.add_citation(citation_handle)
        if is_new:
            event_handle = EventHandle(db.add_event(event, trans))
            eref = EventRef()
            eref.set_reference_handle(event_handle)
            eref.set_role(EventRoleType(EventRoleType.PRIMARY))
            if event_type_val == EventType.BIRTH:
                person.set_birth_ref(eref)
            elif event_type_val == EventType.DEATH:
                person.set_death_ref(eref)
            else:
                person.add_event_ref(eref)
            return event_handle

        db.commit_event(event, trans)
        return EventHandle(event.get_handle())

    def _apply_field_suggestion(
        self,
        db: DbWriteBase,
        trans: DbTxn,
        person: Person,
        suggestion: FieldSuggestion,
        citation_handle: CitationHandle,
    ) -> bool:
        """
        Apply a single ``FieldSuggestion`` to ``person``.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param person: Target ``Person``.
        :type person: Person
        :param suggestion: Field suggestion to apply.
        :type suggestion: FieldSuggestion
        :param citation_handle: Citation handle to link to created/updated events.
        :type citation_handle: CitationHandle
        :returns: ``True`` if a change was applied.
        :rtype: bool
        """
        value = suggestion.value.strip()
        if not value:
            return False

        event_type_map = {
            MissingField.BIRTH_DATE: (EventType.BIRTH, True),
            MissingField.BIRTH_PLACE: (EventType.BIRTH, False),
            MissingField.DEATH_DATE: (EventType.DEATH, True),
            MissingField.DEATH_PLACE: (EventType.DEATH, False),
            MissingField.BURIAL_DATE: (EventType.BURIAL, True),
            MissingField.BURIAL_PLACE: (EventType.BURIAL, False),
        }

        if suggestion.field in event_type_map:
            ev_type, is_date = event_type_map[suggestion.field]
            event, is_new = self._find_or_create_person_event(
                db, trans, person, ev_type
            )
            if is_date:
                event.set_date_object(self.parse_date(value))
            else:
                place_handle = self._get_or_create_place(db, trans, value)
                event.set_place_handle(place_handle)
            self._save_person_event(
                db, trans, person, event, is_new, ev_type, citation_handle
            )
            return True

        if suggestion.field == MissingField.OCCUPATION:
            event = Event()
            event.set_type(EventType(EventType.OCCUPATION))
            event.set_description(value)
            self._save_person_event(
                db, trans, person, event, True, EventType.OCCUPATION, citation_handle
            )
            return True

        return False

    def _create_relative_person(
        self,
        db: DbWriteBase,
        trans: DbTxn,
        rel: RelativeSuggestion,
        citation_handle: CitationHandle,
    ) -> PersonHandle:
        """
        Create a new ``Person`` in ``db`` from a ``RelativeSuggestion``.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param rel: Suggested relative details.
        :type rel: RelativeSuggestion
        :param citation_handle: Citation to attach to the new person and their events.
        :type citation_handle: CitationHandle
        :returns: Handle of the newly added ``Person``.
        :rtype: PersonHandle
        """
        new_person = Person()
        new_person.set_gender(rel.gender)

        pname = new_person.get_primary_name()
        pname.set_first_name(rel.given_name.strip())
        if rel.surname.strip():
            surn = Surname()
            surn.set_surname(rel.surname.strip())
            pname.set_surname_list([surn])
        new_person.set_primary_name(pname)
        new_person.add_citation(citation_handle)

        if rel.birth_date or rel.birth_place:
            bevent = Event()
            bevent.set_type(EventType(EventType.BIRTH))
            if rel.birth_date:
                bevent.set_date_object(self.parse_date(rel.birth_date))
            if rel.birth_place:
                bevent.set_place_handle(
                    self._get_or_create_place(db, trans, rel.birth_place)
                )
            bevent.add_citation(citation_handle)
            bhandle = db.add_event(bevent, trans)
            bref = EventRef()
            bref.set_reference_handle(bhandle)
            bref.set_role(EventRoleType(EventRoleType.PRIMARY))
            new_person.set_birth_ref(bref)

        if rel.death_date or rel.death_place:
            devent = Event()
            devent.set_type(EventType(EventType.DEATH))
            if rel.death_date:
                devent.set_date_object(self.parse_date(rel.death_date))
            if rel.death_place:
                devent.set_place_handle(
                    self._get_or_create_place(db, trans, rel.death_place)
                )
            devent.add_citation(citation_handle)
            dhandle = db.add_event(devent, trans)
            dref = EventRef()
            dref.set_reference_handle(dhandle)
            dref.set_role(EventRoleType(EventRoleType.PRIMARY))
            new_person.set_death_ref(dref)

        return PersonHandle(db.add_person(new_person, trans))

    def _get_or_create_parent_family(
        self, db: DbWriteBase, trans: DbTxn, person: Person
    ) -> Family:
        """
        Return the person's main parent ``Family`` or create and attach one.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param person: Child ``Person`` whose parent family is needed.
        :type person: Person
        :returns: Existing or newly created parent ``Family``.
        :rtype: Family
        """
        parent_fams = person.get_parent_family_handle_list()
        if parent_fams:
            family = db.get_family_from_handle(parent_fams[0])
            if family is not None:
                return family

        family = Family()
        family.set_relationship(FamilyRelType(FamilyRelType.UNKNOWN))
        cref = ChildRef()
        cref.set_reference_handle(person.get_handle())
        family.add_child_ref(cref)
        fam_handle = FamilyHandle(db.add_family(family, trans))
        person.add_parent_family_handle(fam_handle)
        created = db.get_family_from_handle(fam_handle)
        return created if created is not None else family

    def _link_relative(
        self,
        db: DbWriteBase,
        trans: DbTxn,
        target_person: Person,
        rel_handle: PersonHandle,
        relation: RelationKind,
        citation_handle: CitationHandle,
    ) -> None:
        """
        Create or update ``Family`` records to connect ``target_person`` and ``rel_handle``.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param trans: Active database transaction.
        :type trans: DbTxn
        :param target_person: Existing person in Gramps.
        :type target_person: Person
        :param rel_handle: Handle of the newly added relative.
        :type rel_handle: PersonHandle
        :param relation: Relationship kind relative to ``target_person``.
        :type relation: RelationKind
        :param citation_handle: Citation attached to created/updated families.
        :type citation_handle: CitationHandle
        """
        rel_person = db.get_person_from_handle(rel_handle)
        if rel_person is None:
            return

        if relation in (
            RelationKind.FATHER,
            RelationKind.MOTHER,
            RelationKind.PARENT,
        ):
            family = self._get_or_create_parent_family(db, trans, target_person)
            assign_father = relation == RelationKind.FATHER or (
                relation == RelationKind.PARENT
                and rel_person.get_gender() != Person.FEMALE
                and not family.get_father_handle()
            )
            if assign_father and not family.get_father_handle():
                family.set_father_handle(rel_handle)
            elif not family.get_mother_handle():
                family.set_mother_handle(rel_handle)
            else:
                # Existing parent family already has both slots; create another family
                family = Family()
                cref = ChildRef()
                cref.set_reference_handle(target_person.get_handle())
                family.add_child_ref(cref)
                if rel_person.get_gender() == Person.FEMALE:
                    family.set_mother_handle(rel_handle)
                else:
                    family.set_father_handle(rel_handle)
                family.add_citation(citation_handle)
                fam_handle = FamilyHandle(db.add_family(family, trans))
                target_person.add_parent_family_handle(fam_handle)
                rel_person.add_family_handle(fam_handle)
                db.commit_person(rel_person, trans)
                return

            family.add_citation(citation_handle)
            rel_person.add_family_handle(family.get_handle())
            db.commit_family(family, trans)
            db.commit_person(rel_person, trans)
            return

        if relation == RelationKind.SIBLING:
            family = self._get_or_create_parent_family(db, trans, target_person)
            cref = ChildRef()
            cref.set_reference_handle(rel_handle)
            family.add_child_ref(cref)
            family.add_citation(citation_handle)
            rel_person.add_parent_family_handle(family.get_handle())
            db.commit_family(family, trans)
            db.commit_person(rel_person, trans)
            return

        if relation == RelationKind.SPOUSE:
            family = Family()
            family.set_relationship(FamilyRelType(FamilyRelType.MARRIED))
            if target_person.get_gender() == Person.FEMALE:
                family.set_mother_handle(target_person.get_handle())
                family.set_father_handle(rel_handle)
            else:
                family.set_father_handle(target_person.get_handle())
                family.set_mother_handle(rel_handle)
            family.add_citation(citation_handle)
            fam_handle = FamilyHandle(db.add_family(family, trans))
            target_person.add_family_handle(fam_handle)
            rel_person.add_family_handle(fam_handle)
            db.commit_person(rel_person, trans)
            return

        if relation == RelationKind.CHILD:
            fam_handles = target_person.get_family_handle_list()
            child_family: Family | None = None
            if fam_handles:
                child_family = db.get_family_from_handle(fam_handles[0])
            if child_family is None:
                child_family = Family()
                if target_person.get_gender() == Person.FEMALE:
                    child_family.set_mother_handle(target_person.get_handle())
                else:
                    child_family.set_father_handle(target_person.get_handle())
                cref = ChildRef()
                cref.set_reference_handle(rel_handle)
                child_family.add_child_ref(cref)
                child_family.add_citation(citation_handle)
                fam_handle = FamilyHandle(db.add_family(child_family, trans))
                target_person.add_family_handle(fam_handle)
                rel_person.add_parent_family_handle(fam_handle)
                db.commit_person(rel_person, trans)
            else:
                cref = ChildRef()
                cref.set_reference_handle(rel_handle)
                child_family.add_child_ref(cref)
                child_family.add_citation(citation_handle)
                rel_person.add_parent_family_handle(child_family.get_handle())
                db.commit_family(child_family, trans)
                db.commit_person(rel_person, trans)

    def apply_match(
        self,
        db: DbWriteBase,
        person_handle: PersonHandle,
        match: RecordMatch,
        selected_fields: list[FieldSuggestion] | None = None,
        selected_relatives: list[RelativeSuggestion] | None = None,
    ) -> ApplyResult:
        """
        Write selected field updates and relatives from ``match`` into ``db``.

        :param db: Writable Gramps database.
        :type db: DbWriteBase
        :param person_handle: Target person's handle in ``db``.
        :type person_handle: PersonHandle
        :param match: Candidate ``RecordMatch`` being applied.
        :type match: RecordMatch
        :param selected_fields: Field suggestions to apply; defaults to all on ``match``.
        :type selected_fields: list[FieldSuggestion] | None
        :param selected_relatives: Relative suggestions to add; defaults to all on ``match``.
        :type selected_relatives: list[RelativeSuggestion] | None
        :returns: Summary ``ApplyResult`` of database changes.
        :rtype: ApplyResult
        :raises HandleError: If ``person_handle`` does not exist in ``db``.
        """
        person = db.get_person_from_handle(person_handle)
        if person is None:
            raise HandleError(_("Invalid person handle: %s") % person_handle)

        fields_to_apply = (
            selected_fields
            if selected_fields is not None
            else list(match.field_suggestions)
        )
        relatives_to_apply = (
            selected_relatives
            if selected_relatives is not None
            else list(match.relative_suggestions)
        )

        result = ApplyResult()
        txn_msg = _("Apply record match from %s") % match.provider_name
        with DbTxn(txn_msg, db) as trans:
            source_handle = self._get_or_create_source(
                db, trans, match.provider_name or match.source_title
            )
            citation_handle = self._create_citation(db, trans, source_handle, match)
            result.citation_handle = citation_handle

            person.add_citation(citation_handle)

            for field_sug in fields_to_apply:
                if self._apply_field_suggestion(
                    db, trans, person, field_sug, citation_handle
                ):
                    result.updated_fields += 1

            for rel_sug in relatives_to_apply:
                rel_handle = self._create_relative_person(
                    db, trans, rel_sug, citation_handle
                )
                self._link_relative(
                    db,
                    trans,
                    person,
                    rel_handle,
                    rel_sug.relation,
                    citation_handle,
                )
                result.added_relatives.append(rel_handle)

            db.commit_person(person, trans)

        return result
