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
Gramps GUI tool for automatically detecting missing person data and searching
open Swedish and international genealogy databases for matches and new relatives.
"""

# ------------------------
# Python modules
# ------------------------
from dataclasses import dataclass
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
from gramps.gen.recordsearch import (
    FieldSuggestion,
    MatchApplier,
    PersonSearchResult,
    RecordMatch,
    RecordSearchEngine,
    RelativeSuggestion,
    get_default_registry,
)
from gramps.gui.display import display_url
from gramps.gui.managedwindow import ManagedWindow
from gramps.gui.plug import tool

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)


# ------------------------------------------------------------
#
# _MatchRowItem
#
# ------------------------------------------------------------
@dataclass
class _MatchRowItem:
    """
    Internal container pairing a search result query with a matched record.
    """

    result: PersonSearchResult
    match: RecordMatch
    status: str = ""
    dismissed: bool = False


# ------------------------------------------------------------
#
# RecordSearchOptions
#
# ------------------------------------------------------------
class RecordSearchOptions(tool.ToolOptions):
    """
    Options definition for the Record Search & Tree Completion tool.
    """

    def __init__(self, name: str, person_id: str | None = None) -> None:
        """
        Initialize tool options.

        :param name: Tool plugin name.
        :type name: str
        :param person_id: Optional active person Gramps ID.
        :type person_id: str | None
        """
        super().__init__(name, person_id)


# ------------------------------------------------------------
#
# RecordSearchTool
#
# ------------------------------------------------------------
class RecordSearchTool(tool.Tool, ManagedWindow):
    """
    Interactive tool window that scans the tree for missing facts, searches
    open databases, and lets the user review and apply facts and relatives.
    """

    def __init__(
        self,
        dbstate: Any,
        user: Any,
        options_class: Any,
        name: str,
        callback: Any = None,
    ) -> None:
        """
        Initialize and display the Record Search tool window.

        :param dbstate: Gramps database state object.
        :type dbstate: Any
        :param user: Gramps user interface wrapper.
        :type user: Any
        :param options_class: Tool options class.
        :type options_class: Any
        :param name: Registered tool name.
        :type name: str
        :param callback: Optional completion callback.
        :type callback: Any
        """
        uistate = user.uistate
        super().__init__(dbstate, options_class, name)
        ManagedWindow.__init__(self, uistate, [], self.__class__)

        self.dbstate = dbstate
        self.uistate = uistate
        self.db = dbstate.db

        self._registry = get_default_registry()
        self._engine = RecordSearchEngine(registry=self._registry)
        self._applier = MatchApplier()
        self._cancel_event: threading.Event | None = None
        self._worker_thread: threading.Thread | None = None
        self._items: list[_MatchRowItem] = []
        self._current_index: int | None = None
        self._field_checks: list[tuple[Gtk.CheckButton, FieldSuggestion]] = []
        self._relative_checks: list[tuple[Gtk.CheckButton, RelativeSuggestion]] = []

        self._build_ui()
        self.show()

    def build_menu_names(self, obj: Any) -> tuple[str, str | None]:
        """
        Return the menu title and optional submenu label for ManagedWindow.

        :param obj: Window key object.
        :type obj: Any
        :returns: Tuple of ``(menu_label, submenu_label)``.
        :rtype: tuple[str, str | None]
        """
        return (_("Record Search & Tree Completion"), None)

    def _build_ui(self) -> None:
        """
        Build the GTK3 window, controls, match list, and review panel.
        """
        window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        window.set_border_width(8)
        self.set_window(window, None, _("Open Database Search & Missing Info Finder"))
        self.setup_configs("interface.recordsearch", 1040, 640)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        window.add(root)

        # Styled header banner
        banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        banner.get_style_context().add_class("gramps-header-banner")
        banner_title = Gtk.Label(xalign=0.0)
        banner_title.set_markup(
            f"<b><big>{GLib.markup_escape_text(_('Open Database Record Search'))}</big></b>"
        )
        banner.pack_start(banner_title, False, False, 0)
        banner_sub = Gtk.Label(
            label=_(
                "Scan your family tree for missing dates, places, and relatives "
                "across Swedish and international open archives."
            ),
            xalign=0.0,
        )
        banner_sub.set_line_wrap(True)
        banner_sub.get_style_context().add_class("gramps-header-subtitle")
        banner.pack_start(banner_sub, False, False, 0)
        root.pack_start(banner, False, False, 0)

        # Provider selection bar
        provider_frame = Gtk.Frame(label=_("Open Databases"))
        provider_frame.get_style_context().add_class("gramps-card")
        provider_box = Gtk.FlowBox()
        provider_box.set_selection_mode(Gtk.SelectionMode.NONE)
        provider_box.set_border_width(6)
        self._provider_checks: dict[str, Gtk.CheckButton] = {}
        for provider in self._registry.list_providers():
            label = _("%(name)s [%(region)s]") % {
                "name": provider.name,
                "region": provider.region,
            }
            if provider.supports_relatives:
                label += " *"
            chk = Gtk.CheckButton(label=label)
            chk.set_active(True)
            chk.set_tooltip_text(str(provider.description))
            provider_box.add(chk)
            self._provider_checks[provider.provider_id] = chk
        provider_frame.add(provider_box)
        root.pack_start(provider_frame, False, False, 0)

        # Search configuration & action bar
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        controls.pack_start(Gtk.Label(label=_("Max people:")), False, False, 0)
        self._max_people_spin = Gtk.SpinButton.new_with_range(1, 500, 1)
        self._max_people_spin.set_value(25)
        controls.pack_start(self._max_people_spin, False, False, 0)

        controls.pack_start(Gtk.Label(label=_("Min confidence (%):")), False, False, 0)
        self._min_conf_spin = Gtk.SpinButton.new_with_range(0, 100, 5)
        self._min_conf_spin.set_value(30)
        controls.pack_start(self._min_conf_spin, False, False, 0)

        self._skip_living_check = Gtk.CheckButton(
            label=_("Skip probably living people")
        )
        self._skip_living_check.set_active(False)
        controls.pack_start(self._skip_living_check, False, False, 0)

        self._scan_btn = Gtk.Button(label=_("Scan Family Tree"))
        self._scan_btn.get_style_context().add_class("gramps-primary-btn")
        self._scan_btn.connect("clicked", self.cb_scan_clicked)
        controls.pack_end(self._scan_btn, False, False, 0)

        self._stop_btn = Gtk.Button(label=_("Stop"))
        self._stop_btn.set_sensitive(False)
        self._stop_btn.connect("clicked", self.cb_stop_clicked)
        controls.pack_end(self._stop_btn, False, False, 0)

        root.pack_start(controls, False, False, 0)

        # Progress bar & status
        self._progress = Gtk.ProgressBar()
        self._progress.set_show_text(True)
        self._progress.set_text(
            _("Ready. * Databases marked with * can also suggest new relatives.")
        )
        root.pack_start(self._progress, False, False, 0)

        # Main split view: left match table, right review panel
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_position(560)
        root.pack_start(paned, True, True, 0)

        # Left tree view
        # Columns: index(int), person, missing, provider, match, conf, rels, status
        self._store = Gtk.ListStore(int, str, str, str, str, str, int, str)
        self._tree = Gtk.TreeView(model=self._store)
        self._tree.get_selection().connect("changed", self.cb_selection_changed)

        col_specs = [
            (_("Person"), 1, 140),
            (_("Missing Info"), 2, 130),
            (_("Database"), 3, 110),
            (_("Match"), 4, 140),
            (_("Match %"), 5, 65),
            (_("New Relatives"), 6, 85),
            (_("Status"), 7, 80),
        ]
        for title, col_idx, width in col_specs:
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            column.set_resizable(True)
            column.set_sort_column_id(col_idx)
            column.set_min_width(width)
            self._tree.append_column(column)

        left_scroll = Gtk.ScrolledWindow()
        left_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        left_scroll.add(self._tree)
        paned.pack1(left_scroll, True, False)

        # Right review panel
        right_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right_box.set_border_width(8)
        right_box.get_style_context().add_class("gramps-card")
        paned.pack2(right_box, True, False)

        self._detail_label = Gtk.Label(
            label=_("Select a match to review suggested facts and relatives."),
            xalign=0.0,
        )
        self._detail_label.set_line_wrap(True)
        self._detail_label.set_selectable(True)
        right_box.pack_start(self._detail_label, False, False, 0)

        self._open_url_btn = Gtk.Button(label=_("Open Source in Browser"))
        self._open_url_btn.set_sensitive(False)
        self._open_url_btn.connect("clicked", self.cb_open_url)
        right_box.pack_start(self._open_url_btn, False, False, 0)

        detail_scroll = Gtk.ScrolledWindow()
        detail_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self._suggestions_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        detail_scroll.add(self._suggestions_box)
        right_box.pack_start(detail_scroll, True, True, 0)

        action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._apply_btn = Gtk.Button(label=_("Apply Selected to Tree"))
        self._apply_btn.get_style_context().add_class("gramps-primary-btn")
        self._apply_btn.set_sensitive(False)
        self._apply_btn.connect("clicked", self.cb_apply_clicked)
        action_box.pack_start(self._apply_btn, True, True, 0)

        self._dismiss_btn = Gtk.Button(label=_("Dismiss"))
        self._dismiss_btn.set_sensitive(False)
        self._dismiss_btn.connect("clicked", self.cb_dismiss_clicked)
        action_box.pack_start(self._dismiss_btn, False, False, 0)
        right_box.pack_start(action_box, False, False, 0)

        # Bottom close bar
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        close_btn = Gtk.Button(label=_("Close"))
        close_btn.connect("clicked", self.cb_close)
        footer.pack_end(close_btn, False, False, 0)
        root.pack_start(footer, False, False, 0)

    def _selected_provider_ids(self) -> list[str]:
        """
        Return the list of provider IDs currently checked in the UI.

        :returns: Enabled provider identifier list.
        :rtype: list[str]
        """
        return [pid for pid, chk in self._provider_checks.items() if chk.get_active()]

    def _clear_review_panel(self) -> None:
        """
        Remove all dynamic checkboxes from the review panel.
        """
        for child in list(self._suggestions_box.get_children()):
            self._suggestions_box.remove(child)
        self._field_checks.clear()
        self._relative_checks.clear()
        self._apply_btn.set_sensitive(False)
        self._dismiss_btn.set_sensitive(False)
        self._open_url_btn.set_sensitive(False)

    def _populate_review_panel(self, item_idx: int) -> None:
        """
        Render details, field checkboxes, and relative checkboxes for ``item_idx``.

        :param item_idx: Index into ``self._items``.
        :type item_idx: int
        """
        self._clear_review_panel()
        if item_idx < 0 or item_idx >= len(self._items):
            return

        self._current_index = item_idx
        item = self._items[item_idx]
        match = item.match
        query = item.result.query

        summary_lines = [
            f"<b>{GLib.markup_escape_text(query.full_name)}</b> "
            f"({GLib.markup_escape_text(query.gramps_id)})",
            _("Database: %(db)s | Confidence: %(conf).1f%%")
            % {"db": match.provider_name, "conf": match.confidence},
            _("Matched record: %s") % match.title,
        ]
        if match.birth_date or match.birth_place:
            summary_lines.append(
                _("Birth: %(date)s %(place)s")
                % {
                    "date": match.birth_date or "",
                    "place": match.birth_place or "",
                }
            )
        if match.death_date or match.death_place:
            summary_lines.append(
                _("Death: %(date)s %(place)s")
                % {
                    "date": match.death_date or "",
                    "place": match.death_place or "",
                }
            )
        if match.snippet:
            summary_lines.append(match.snippet)

        self._detail_label.set_markup(
            "\n".join(
                line if line.startswith("<b>") else GLib.markup_escape_text(line)
                for line in summary_lines
            )
        )
        self._open_url_btn.set_sensitive(bool(match.source_url))

        if match.field_suggestions:
            hdr = Gtk.Label(xalign=0.0)
            hdr.set_markup(
                f"<b>{GLib.markup_escape_text(_('Missing Facts Found'))}</b>"
            )
            self._suggestions_box.pack_start(hdr, False, False, 2)
            for fsug in match.field_suggestions:
                chk = Gtk.CheckButton(label=fsug.label)
                chk.set_active(True)
                self._suggestions_box.pack_start(chk, False, False, 0)
                self._field_checks.append((chk, fsug))

        if match.relative_suggestions:
            hdr = Gtk.Label(xalign=0.0)
            hdr.set_markup(
                f"<b>{GLib.markup_escape_text(_('New Relatives Found'))}</b>"
            )
            self._suggestions_box.pack_start(hdr, False, False, 4)
            for rsug in match.relative_suggestions:
                dates = " - ".join(
                    part
                    for part in (rsug.birth_date or "", rsug.death_date or "")
                    if part
                )
                label = f"{rsug.relation.label}: {rsug.full_name}"
                if dates:
                    label += f" ({dates})"
                chk = Gtk.CheckButton(label=label)
                chk.set_active(True)
                self._suggestions_box.pack_start(chk, False, False, 0)
                self._relative_checks.append((chk, rsug))

        if not match.field_suggestions and not match.relative_suggestions:
            note_lbl = Gtk.Label(
                label=_(
                    "No new missing fields or relatives extracted; you can still "
                    "open the source URL or attach the citation."
                ),
                xalign=0.0,
            )
            note_lbl.set_line_wrap(True)
            self._suggestions_box.pack_start(note_lbl, False, False, 4)

        self._suggestions_box.show_all()
        can_act = not item.dismissed and item.status != _("Applied")
        self._apply_btn.set_sensitive(can_act)
        self._dismiss_btn.set_sensitive(can_act)

    def _update_row_status(self, item_idx: int, status_text: str) -> None:
        """
        Update the status column in the ListStore for ``item_idx``.

        :param item_idx: Index into ``self._items``.
        :type item_idx: int
        :param status_text: New status string to display.
        :type status_text: str
        """
        for row in self._store:
            if row[0] == item_idx:
                row[7] = status_text
                break

    def cb_scan_clicked(self, _widget: Gtk.Widget) -> None:
        """
        Start scanning the family tree on a background worker thread.

        :param _widget: Triggering GTK button.
        :type _widget: Gtk.Widget
        """
        if not self.db.is_open():
            self._progress.set_text(_("No Family Tree is currently open."))
            return

        provider_ids = self._selected_provider_ids()
        if not provider_ids:
            self._progress.set_text(_("Select at least one open database."))
            return

        self._store.clear()
        self._items.clear()
        self._current_index = None
        self._clear_review_panel()
        self._detail_label.set_text(_("Scanning tree and searching open databases..."))

        self._scan_btn.set_sensitive(False)
        self._stop_btn.set_sensitive(True)
        self._progress.set_fraction(0.0)
        self._progress.set_text(_("Analyzing incomplete people..."))

        cancel_event = threading.Event()
        self._cancel_event = cancel_event
        max_people = int(self._max_people_spin.get_value())
        min_conf = float(self._min_conf_spin.get_value())
        skip_living = bool(self._skip_living_check.get_active())

        def _worker() -> None:
            errors_seen: list[str] = []

            def _progress_cb(curr: int, total: int, person_name: str) -> None:
                GLib.idle_add(self._on_scan_progress, curr, total, person_name)

            try:
                results = self._engine.search_tree(
                    self.db,
                    provider_ids=provider_ids,
                    skip_living=skip_living,
                    min_confidence=min_conf,
                    max_results_per_provider=5,
                    max_people=max_people,
                    progress_cb=_progress_cb,
                    cancel_event=cancel_event,
                )
            except Exception as err:  # pylint: disable=broad-except
                LOG.error("Record search scan failed: %s", err, exc_info=True)
                results = []
                errors_seen.append(str(err))

            GLib.idle_add(self._on_scan_finished, results, errors_seen)

        self._worker_thread = threading.Thread(target=_worker, daemon=True)
        self._worker_thread.start()

    def _on_scan_progress(self, current: int, total: int, person_name: str) -> bool:
        """
        Update the progress bar on the GTK main loop.

        :param current: 1-based current person index.
        :type current: int
        :param total: Total people queued to search.
        :type total: int
        :param person_name: Display name of the person being searched.
        :type person_name: str
        :returns: ``False`` so GLib removes the idle source.
        :rtype: bool
        """
        if not getattr(self, "opened", False):
            return False
        frac = current / total if total > 0 else 0.0
        self._progress.set_fraction(min(1.0, max(0.0, frac)))
        self._progress.set_text(
            _("Searching %(curr)d/%(total)d: %(name)s")
            % {"curr": current, "total": total, "name": person_name}
        )
        return False

    def _on_scan_finished(
        self, results: list[PersonSearchResult], errors: list[str]
    ) -> bool:
        """
        Populate the match table once background searching completes.

        :param results: Aggregated ``PersonSearchResult`` objects.
        :type results: list[PersonSearchResult]
        :param errors: Any fatal scan-level errors.
        :type errors: list[str]
        :returns: ``False`` so GLib removes the idle source.
        :rtype: bool
        """
        if not getattr(self, "opened", False):
            return False

        self._scan_btn.set_sensitive(True)
        self._stop_btn.set_sensitive(False)
        self._progress.set_fraction(1.0)

        match_count = 0
        for res in results:
            missing_summary = ", ".join(
                field.label for field in res.query.missing_fields[:3]
            )
            if len(res.query.missing_fields) > 3:
                missing_summary += "…"
            for match in res.matches:
                idx = len(self._items)
                item = _MatchRowItem(result=res, match=match, status=_("Pending"))
                self._items.append(item)
                self._store.append(
                    [
                        idx,
                        res.query.full_name,
                        missing_summary,
                        match.provider_name,
                        match.title,
                        f"{match.confidence:.0f}%",
                        len(match.relative_suggestions),
                        item.status,
                    ]
                )
                match_count += 1

        if errors:
            self._progress.set_text(_("Search completed with error: %s") % errors[0])
        else:
            self._progress.set_text(
                _("Done. Scanned %(people)d people, found %(matches)d matches.")
                % {"people": len(results), "matches": match_count}
            )
        if match_count == 0:
            self._detail_label.set_text(
                _("No matches met the minimum confidence threshold.")
            )
        return False

    def cb_stop_clicked(self, _widget: Gtk.Widget) -> None:
        """
        Signal cancellation of an active scan.

        :param _widget: Triggering GTK button.
        :type _widget: Gtk.Widget
        """
        if self._cancel_event is not None:
            self._cancel_event.set()
        self._stop_btn.set_sensitive(False)
        self._progress.set_text(_("Stopping search..."))

    def cb_selection_changed(self, selection: Gtk.TreeSelection) -> None:
        """
        Load the selected match into the right-hand review panel.

        :param selection: TreeView selection object.
        :type selection: Gtk.TreeSelection
        """
        model, tree_iter = selection.get_selected()
        if tree_iter is None:
            return
        item_idx = int(model.get_value(tree_iter, 0))
        self._populate_review_panel(item_idx)

    def cb_open_url(self, _widget: Gtk.Widget) -> None:
        """
        Open the selected match's external source URL in the user's browser.

        :param _widget: Triggering GTK button.
        :type _widget: Gtk.Widget
        """
        if self._current_index is None:
            return
        url = self._items[self._current_index].match.source_url
        if url:
            display_url(url)

    def cb_apply_clicked(self, _widget: Gtk.Widget) -> None:
        """
        Apply checked field and relative suggestions to the Gramps database.

        :param _widget: Triggering GTK button.
        :type _widget: Gtk.Widget
        """
        if self._current_index is None:
            return
        item = self._items[self._current_index]
        selected_fields = [fsug for chk, fsug in self._field_checks if chk.get_active()]
        selected_relatives = [
            rsug for chk, rsug in self._relative_checks if chk.get_active()
        ]
        try:
            apply_res = self._applier.apply_match(
                self.db,
                item.result.query.person_handle,
                item.match,
                selected_fields=selected_fields,
                selected_relatives=selected_relatives,
            )
        except DatabaseError as err:
            self._progress.set_text(_("Failed to apply match: %s") % str(err))
            return

        item.status = _("Applied")
        self._update_row_status(self._current_index, item.status)
        self._apply_btn.set_sensitive(False)
        self._dismiss_btn.set_sensitive(False)
        self._progress.set_text(
            _(
                "Applied %(fields)d field(s) and added %(rels)d relative(s) "
                "with source citation."
            )
            % {
                "fields": apply_res.updated_fields,
                "rels": len(apply_res.added_relatives),
            }
        )

    def cb_dismiss_clicked(self, _widget: Gtk.Widget) -> None:
        """
        Mark the currently selected match as dismissed.

        :param _widget: Triggering GTK button.
        :type _widget: Gtk.Widget
        """
        if self._current_index is None:
            return
        item = self._items[self._current_index]
        item.dismissed = True
        item.status = _("Dismissed")
        self._update_row_status(self._current_index, item.status)
        self._apply_btn.set_sensitive(False)
        self._dismiss_btn.set_sensitive(False)

    def cb_close(self, *args: Any) -> None:
        """
        Cancel any running background search and close the managed window.

        :param args: Optional GTK callback arguments.
        :type args: Any
        """
        if self._cancel_event is not None:
            self._cancel_event.set()
        self.close(*args)
