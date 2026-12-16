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
Gramplet displaying missing facts and open-database hints for the active person.
"""

# ------------------------
# Python modules
# ------------------------
import logging
import threading
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.errors import DatabaseError
from gramps.gen.plug import Gramplet
from gramps.gen.recordsearch import (
    FieldSuggestion,
    MatchApplier,
    MissingInfoAnalyzer,
    PersonSearchResult,
    RecordMatch,
    RecordSearchEngine,
    RelativeSuggestion,
    get_default_registry,
)
from gramps.gen.types import PersonHandle
from gramps.gui.display import display_url

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)


# ------------------------------------------------------------
#
# RecordSearchGramplet
#
# ------------------------------------------------------------
class RecordSearchGramplet(Gramplet):
    """
    Person Gramplet that detects missing information for the active person and
    searches open Swedish and international genealogy databases for matches.
    """

    def init(self) -> None:
        """
        Initialize the Gramplet widget tree and core search helpers.
        """
        self._analyzer = MissingInfoAnalyzer()
        self._engine = RecordSearchEngine(
            registry=get_default_registry(), analyzer=self._analyzer
        )
        self._applier = MatchApplier()
        self._active_handle: PersonHandle | None = None
        self._cancel_event: threading.Event | None = None
        self._matches: list[RecordMatch] = []
        self._selected_match_idx: int | None = None
        self._field_checks: list[tuple[Gtk.CheckButton, FieldSuggestion]] = []
        self._relative_checks: list[tuple[Gtk.CheckButton, RelativeSuggestion]] = []

        self.gui.WIDGET = self._build_gui()
        self.gui.get_container_widget().remove(self.gui.textview)
        self.gui.get_container_widget().add(self.gui.WIDGET)
        self.gui.WIDGET.show_all()

    def _build_gui(self) -> Gtk.Box:
        """
        Construct the compact GTK3 Gramplet interface.

        :returns: Top-level container widget.
        :rtype: Gtk.Box
        """
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_border_width(6)

        # Header controls inside a card container
        top_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top_card.get_style_context().add_class("gramps-card")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._search_btn = Gtk.Button(label=_("Search Open Databases"))
        self._search_btn.get_style_context().add_class("gramps-primary-btn")
        self._search_btn.connect("clicked", self.cb_search_clicked)
        header.pack_start(self._search_btn, False, False, 0)

        self._auto_check = Gtk.CheckButton(label=_("Auto-search"))
        self._auto_check.set_active(False)
        self._auto_check.connect("toggled", self.cb_auto_toggled)
        header.pack_start(self._auto_check, False, False, 0)

        self._status_lbl = Gtk.Label(label="", xalign=1.0)
        self._status_lbl.get_style_context().add_class("gramps-badge")
        header.pack_end(self._status_lbl, True, True, 0)
        top_card.pack_start(header, False, False, 0)

        self._missing_lbl = Gtk.Label(label=_("No active person selected."), xalign=0.0)
        self._missing_lbl.set_line_wrap(True)
        top_card.pack_start(self._missing_lbl, False, False, 0)
        root.pack_start(top_card, False, False, 0)

        # Match list
        # Columns: idx(int), conf(str), provider(str), name(str), summary(str)
        self._store = Gtk.ListStore(int, str, str, str, str)
        self._tree = Gtk.TreeView(model=self._store)
        self._tree.get_selection().connect("changed", self.cb_selection_changed)

        cols = [
            (_("%"), 1, 45),
            (_("Database"), 2, 105),
            (_("Match"), 3, 130),
            (_("Details"), 4, 180),
        ]
        for title, col_idx, min_width in cols:
            renderer = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(min_width)
            self._tree.append_column(col)

        tree_scroll = Gtk.ScrolledWindow()
        tree_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        tree_scroll.set_min_content_height(130)
        tree_scroll.add(self._tree)
        root.pack_start(tree_scroll, True, True, 0)

        # Suggestion checkboxes for the selected match
        detail_scroll = Gtk.ScrolledWindow()
        detail_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        detail_scroll.set_min_content_height(100)
        self._suggestions_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        detail_scroll.add(self._suggestions_box)
        root.pack_start(detail_scroll, True, True, 0)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._apply_btn = Gtk.Button(label=_("Apply Selected"))
        self._apply_btn.get_style_context().add_class("gramps-primary-btn")
        self._apply_btn.set_sensitive(False)
        self._apply_btn.connect("clicked", self.cb_apply_clicked)
        footer.pack_start(self._apply_btn, False, False, 0)

        self._open_btn = Gtk.Button(label=_("Open Source"))
        self._open_btn.set_sensitive(False)
        self._open_btn.connect("clicked", self.cb_open_url)
        footer.pack_start(self._open_btn, False, False, 0)
        root.pack_start(footer, False, False, 0)

        return root

    def db_changed(self) -> None:
        """
        Reconnect person update signals when the active database changes.
        """
        self.connect(self.dbstate.db, "person-update", self.update)

    def active_changed(self, _handle: Any) -> None:
        """
        Refresh displayed missing info when the selected person changes.

        :param _handle: Newly selected person handle.
        :type _handle: Any
        """
        self.update()

    def _clear_suggestions(self) -> None:
        """
        Remove dynamic suggestion widgets and reset action button states.
        """
        for child in list(self._suggestions_box.get_children()):
            self._suggestions_box.remove(child)
        self._field_checks.clear()
        self._relative_checks.clear()
        self._apply_btn.set_sensitive(False)
        self._open_btn.set_sensitive(False)

    def main(self) -> None:
        """
        Inspect the active person's missing info and optionally start searching.
        """
        if self._cancel_event is not None:
            self._cancel_event.set()

        self._store.clear()
        self._matches.clear()
        self._selected_match_idx = None
        self._clear_suggestions()
        self._status_lbl.set_text("")

        active_handle = self.get_active("Person")
        self._active_handle = PersonHandle(active_handle) if active_handle else None
        if not active_handle or not self.dbstate.db.is_open():
            self._missing_lbl.set_text(_("No active person selected."))
            self._search_btn.set_sensitive(False)
            self.set_has_data(False)
            return

        person = self.dbstate.db.get_person_from_handle(active_handle)
        if person is None:
            self._missing_lbl.set_text(_("No active person selected."))
            self._search_btn.set_sensitive(False)
            self.set_has_data(False)
            return

        query = self._analyzer.analyze_person(self.dbstate.db, person)
        if query.missing_fields:
            missing_text = ", ".join(field.label for field in query.missing_fields)
            self._missing_lbl.set_text(
                _("%(name)s — Missing: %(fields)s")
                % {"name": query.full_name, "fields": missing_text}
            )
        else:
            self._missing_lbl.set_text(
                _("%s — All tracked fields present") % query.full_name
            )

        self._search_btn.set_sensitive(bool(query.full_name.strip()))
        self.set_has_data(bool(query.missing_fields))

        if self._auto_check.get_active() and query.full_name.strip():
            self._start_search(PersonHandle(active_handle))

    def _start_search(self, person_handle: PersonHandle) -> None:
        """
        Run an external open-database search for ``person_handle`` asynchronously.

        :param person_handle: Handle of the person to search.
        :type person_handle: PersonHandle
        """
        if self._cancel_event is not None:
            self._cancel_event.set()
        cancel_event = threading.Event()
        self._cancel_event = cancel_event

        self._store.clear()
        self._matches.clear()
        self._selected_match_idx = None
        self._clear_suggestions()
        self._search_btn.set_sensitive(False)
        self._status_lbl.set_text(_("Searching..."))

        def _worker() -> None:
            try:
                res = self._engine.search_person(
                    self.dbstate.db,
                    person_handle,
                    min_confidence=25.0,
                    max_results_per_provider=5,
                    cancel_event=cancel_event,
                )
            except Exception as err:  # pylint: disable=broad-except
                LOG.warning("Gramplet record search failed: %s", err)
                res = None
            GLib.idle_add(self._on_search_complete, person_handle, res)

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()

    def _on_search_complete(
        self,
        searched_handle: PersonHandle,
        result: PersonSearchResult | None,
    ) -> bool:
        """
        Render search results if ``searched_handle`` is still active.

        :param searched_handle: Person handle searched by the background thread.
        :type searched_handle: PersonHandle
        :param result: Search result object or ``None`` on error.
        :type result: PersonSearchResult | None
        :returns: ``False`` so GLib removes the idle callback.
        :rtype: bool
        """
        if searched_handle != self._active_handle:
            return False

        self._search_btn.set_sensitive(True)
        if result is None:
            self._status_lbl.set_text(_("Search error"))
            return False

        self._matches = list(result.matches)
        for idx, match in enumerate(self._matches):
            parts = []
            if match.field_suggestions:
                parts.append(_("%d facts") % len(match.field_suggestions))
            if match.relative_suggestions:
                parts.append(_("%d relatives") % len(match.relative_suggestions))
            if not parts and match.snippet:
                parts.append(match.snippet[:60])
            self._store.append(
                [
                    idx,
                    f"{match.confidence:.0f}%",
                    match.provider_name,
                    match.full_name,
                    ", ".join(parts),
                ]
            )

        self._status_lbl.set_text(_("%d match(es)") % len(self._matches))
        return False

    def cb_search_clicked(self, _widget: Gtk.Widget) -> None:
        """
        Trigger search for the active person on button click.

        :param _widget: Triggering button widget.
        :type _widget: Gtk.Widget
        """
        if self._active_handle is not None:
            self._start_search(self._active_handle)

    def cb_auto_toggled(self, toggle: Gtk.CheckButton) -> None:
        """
        Immediately search when Auto-search is enabled for an active person.

        :param toggle: Auto-search check button.
        :type toggle: Gtk.CheckButton
        """
        if toggle.get_active() and self._active_handle is not None:
            self._start_search(self._active_handle)

    def cb_selection_changed(self, selection: Gtk.TreeSelection) -> None:
        """
        Display selectable field and relative suggestions for the clicked match.

        :param selection: TreeView selection object.
        :type selection: Gtk.TreeSelection
        """
        self._clear_suggestions()
        model, tree_iter = selection.get_selected()
        if tree_iter is None:
            self._selected_match_idx = None
            return

        idx = int(model.get_value(tree_iter, 0))
        if idx < 0 or idx >= len(self._matches):
            return
        self._selected_match_idx = idx
        match = self._matches[idx]

        self._open_btn.set_sensitive(bool(match.source_url))
        self._apply_btn.set_sensitive(True)

        for fsug in match.field_suggestions:
            chk = Gtk.CheckButton(label=fsug.label)
            chk.set_active(True)
            self._suggestions_box.pack_start(chk, False, False, 0)
            self._field_checks.append((chk, fsug))

        for rsug in match.relative_suggestions:
            label = _("%(rel)s: %(name)s") % {
                "rel": rsug.relation.label,
                "name": rsug.full_name,
            }
            chk = Gtk.CheckButton(label=label)
            chk.set_active(True)
            self._suggestions_box.pack_start(chk, False, False, 0)
            self._relative_checks.append((chk, rsug))

        if not match.field_suggestions and not match.relative_suggestions:
            info = Gtk.Label(label=match.snippet or match.source_title, xalign=0.0)
            info.set_line_wrap(True)
            self._suggestions_box.pack_start(info, False, False, 0)

        self._suggestions_box.show_all()

    def cb_open_url(self, _widget: Gtk.Widget) -> None:
        """
        Open the selected match's external source URL in the browser.

        :param _widget: Triggering button widget.
        :type _widget: Gtk.Widget
        """
        if self._selected_match_idx is None:
            return
        url = self._matches[self._selected_match_idx].source_url
        if url:
            display_url(url)

    def cb_apply_clicked(self, _widget: Gtk.Widget) -> None:
        """
        Apply checked suggestions and relatives to the active person in Gramps.

        :param _widget: Triggering button widget.
        :type _widget: Gtk.Widget
        """
        if self._active_handle is None or self._selected_match_idx is None:
            return
        match = self._matches[self._selected_match_idx]
        selected_fields = [fsug for chk, fsug in self._field_checks if chk.get_active()]
        selected_relatives = [
            rsug for chk, rsug in self._relative_checks if chk.get_active()
        ]
        try:
            apply_res = self._applier.apply_match(
                self.dbstate.db,
                self._active_handle,
                match,
                selected_fields=selected_fields,
                selected_relatives=selected_relatives,
            )
        except DatabaseError as err:
            self._status_lbl.set_text(_("Error: %s") % str(err))
            return

        self._apply_btn.set_sensitive(False)
        self._status_lbl.set_text(
            _("Applied %(f)d field(s), %(r)d relative(s)")
            % {
                "f": apply_res.updated_fields,
                "r": len(apply_res.added_relatives),
            }
        )
