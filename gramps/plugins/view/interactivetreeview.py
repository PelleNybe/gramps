#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       PelleNybe <pelle.nyberg@gmail.com>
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
Interactive, zoomable, pan-friendly family tree canvas view with hover
relationship highlighting, missing-info badges, minimap, and quick search.
"""

# ------------------------
# Python modules
# ------------------------
from dataclasses import dataclass
import logging
import math
from typing import Any, Callable

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gtk, Pango, PangoCairo

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.db.base import DbReadBase
from gramps.gen.display.name import displayer as name_displayer
from gramps.gen.errors import WindowActiveError
from gramps.gen.lib import Person
from gramps.gen.recordsearch import MissingInfoAnalyzer
from gramps.gen.types import PersonHandle
from gramps.gui.editors import EditPerson
from gramps.gui.plug import tool
from gramps.gui.user import User
from gramps.gui.utils import is_right_click
from gramps.gui.views.bookmarks import PersonBookmarks
from gramps.gui.views.navigationview import NavigationView

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)

_CARD_WIDTH = 216.0
_CARD_HEIGHT = 80.0
_H_GAP = 28.0
_V_GAP = 66.0


# ------------------------------------------------------------
#
# _TreeNode
#
# ------------------------------------------------------------
@dataclass
class _TreeNode:
    """
    Positioned person card node on the interactive family tree canvas.
    """

    person_handle: PersonHandle
    gramps_id: str
    full_name: str
    lifespan: str
    place: str
    gender: int
    generation: int
    x: float
    y: float
    width: float
    height: float
    is_active: bool
    is_spouse: bool
    missing_count: int
    missing_summary: str
    initials: str


# ------------------------------------------------------------
#
# _TreeEdge
#
# ------------------------------------------------------------
@dataclass
class _TreeEdge:
    """
    Relationship edge connecting two positioned ``_TreeNode`` cards.
    """

    src_handle: PersonHandle
    dst_handle: PersonHandle
    kind: str


def _compute_initials(full_name: str) -> str:
    """
    Return up to two uppercase initials for a person's display name.

    :param full_name: Display name string.
    :type full_name: str
    :returns: One- or two-letter monogram string.
    :rtype: str
    """
    parts = [part for part in full_name.strip().split() if part]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _format_lifespan(birth_date: str | None, death_date: str | None) -> str:
    """
    Format a concise lifespan string such as ``"1858 – 1940"`` or ``"* 1858"``.

    :param birth_date: Birth date string or ``None``.
    :type birth_date: str | None
    :param death_date: Death date string or ``None``.
    :type death_date: str | None
    :returns: Formatted lifespan summary.
    :rtype: str
    """
    if birth_date and death_date:
        return f"{birth_date} – {death_date}"
    if birth_date:
        return f"* {birth_date}"
    if death_date:
        return f"† {death_date}"
    return _("Dates unknown")


def _make_node(
    analyzer: MissingInfoAnalyzer,
    db: DbReadBase,
    person: Person,
    generation: int,
    is_active: bool = False,
    is_spouse: bool = False,
) -> _TreeNode:
    """
    Analyze ``person`` and construct an unpositioned ``_TreeNode``.

    :param analyzer: Missing-info analyzer instance.
    :type analyzer: MissingInfoAnalyzer
    :param db: Open Gramps database.
    :type db: DbReadBase
    :param person: Gramps ``Person`` instance.
    :type person: Person
    :param generation: Generation offset (``<0`` ancestors, ``0`` focus, ``>0`` descendants).
    :type generation: int
    :param is_active: ``True`` if this person is the focus node.
    :type is_active: bool
    :param is_spouse: ``True`` if placed on the focus row as a spouse.
    :type is_spouse: bool
    :returns: Initialized ``_TreeNode``.
    :rtype: _TreeNode
    """
    query = analyzer.analyze_person(db, person)
    display_name = query.full_name or name_displayer.display(person) or _("Unknown")
    lifespan = _format_lifespan(query.birth_date, query.death_date)
    place = query.birth_place or query.death_place or ""
    missing_summary = ", ".join(f.label for f in query.missing_fields[:4])
    if len(query.missing_fields) > 4:
        missing_summary += "…"

    return _TreeNode(
        person_handle=PersonHandle(person.get_handle()),
        gramps_id=str(person.get_gramps_id() or ""),
        full_name=display_name,
        lifespan=lifespan,
        place=place,
        gender=person.get_gender(),
        generation=generation,
        x=0.0,
        y=0.0,
        width=_CARD_WIDTH,
        height=_CARD_HEIGHT,
        is_active=is_active,
        is_spouse=is_spouse,
        missing_count=len(query.missing_fields),
        missing_summary=missing_summary,
        initials=_compute_initials(display_name),
    )


def build_tree_layout(
    db: DbReadBase,
    center_handle: PersonHandle,
    max_ancestors: int = 3,
    max_descendants: int = 2,
    show_spouses: bool = True,
) -> tuple[list[_TreeNode], list[_TreeEdge]]:
    """
    Build a non-overlapping hourglass tree layout centered on ``center_handle``.

    :param db: Open Gramps database instance.
    :type db: DbReadBase
    :param center_handle: Handle of the focus person.
    :type center_handle: PersonHandle
    :param max_ancestors: Maximum ancestor generations above center (``0-5``).
    :type max_ancestors: int
    :param max_descendants: Maximum descendant generations below center (``0-3``).
    :type max_descendants: int
    :param show_spouses: Whether to place spouses beside the center person.
    :type show_spouses: bool
    :returns: Tuple of positioned ``_TreeNode`` cards and ``_TreeEdge`` links.
    :rtype: tuple[list[_TreeNode], list[_TreeEdge]]
    """
    if not db.is_open() or not center_handle:
        return [], []
    center_person = db.get_person_from_handle(center_handle)
    if center_person is None:
        return [], []

    analyzer = MissingInfoAnalyzer()
    nodes_by_handle: dict[PersonHandle, _TreeNode] = {}
    rows: dict[int, list[_TreeNode]] = {}
    edges: list[_TreeEdge] = []

    def _register_node(node: _TreeNode) -> bool:
        if node.person_handle in nodes_by_handle:
            return False
        nodes_by_handle[node.person_handle] = node
        rows.setdefault(node.generation, []).append(node)
        return True

    center_node = _make_node(analyzer, db, center_person, generation=0, is_active=True)
    _register_node(center_node)

    # Ancestors BFS upward
    anc_queue: list[tuple[PersonHandle, int]] = [(center_handle, 0)]
    while anc_queue:
        curr_handle, gen = anc_queue.pop(0)
        if abs(gen) >= max_ancestors:
            continue
        curr_person = db.get_person_from_handle(curr_handle)
        if curr_person is None:
            continue
        fam_handle = curr_person.get_main_parents_family_handle()
        if not fam_handle:
            parent_fams = curr_person.get_parent_family_handle_list()
            fam_handle = parent_fams[0] if parent_fams else None
        if not fam_handle:
            continue
        family = db.get_family_from_handle(fam_handle)
        if family is None:
            continue
        for parent_raw in (
            family.get_father_handle(),
            family.get_mother_handle(),
        ):
            if not parent_raw:
                continue
            parent_handle = PersonHandle(parent_raw)
            parent_obj = db.get_person_from_handle(parent_handle)
            if parent_obj is None:
                continue
            if _register_node(_make_node(analyzer, db, parent_obj, generation=gen - 1)):
                anc_queue.append((parent_handle, gen - 1))
            edges.append(
                _TreeEdge(
                    src_handle=parent_handle,
                    dst_handle=curr_handle,
                    kind="parent",
                )
            )

    # Spouses on generation 0
    if show_spouses:
        for fam_handle in center_person.get_family_handle_list():
            family = db.get_family_from_handle(fam_handle)
            if family is None:
                continue
            for p_raw in (
                family.get_father_handle(),
                family.get_mother_handle(),
            ):
                if not p_raw or p_raw == center_handle:
                    continue
                sp_handle = PersonHandle(p_raw)
                sp_person = db.get_person_from_handle(sp_handle)
                if sp_person is None:
                    continue
                _register_node(
                    _make_node(
                        analyzer,
                        db,
                        sp_person,
                        generation=0,
                        is_spouse=True,
                    )
                )
                edges.append(
                    _TreeEdge(
                        src_handle=center_handle,
                        dst_handle=sp_handle,
                        kind="spouse",
                    )
                )

    # Descendants BFS downward
    desc_queue: list[tuple[PersonHandle, int]] = [(center_handle, 0)]
    while desc_queue:
        curr_handle, gen = desc_queue.pop(0)
        if gen >= max_descendants:
            continue
        curr_person = db.get_person_from_handle(curr_handle)
        if curr_person is None:
            continue
        for fam_handle in curr_person.get_family_handle_list():
            family = db.get_family_from_handle(fam_handle)
            if family is None:
                continue
            for cref in family.get_child_ref_list():
                child_handle = PersonHandle(cref.ref)
                child_obj = db.get_person_from_handle(child_handle)
                if child_obj is None:
                    continue
                if _register_node(
                    _make_node(analyzer, db, child_obj, generation=gen + 1)
                ):
                    desc_queue.append((child_handle, gen + 1))
                edges.append(
                    _TreeEdge(
                        src_handle=curr_handle,
                        dst_handle=child_handle,
                        kind="child",
                    )
                )

    # Assign centered horizontal & vertical coordinates per generation row
    for gen, row_nodes in rows.items():
        count = len(row_nodes)
        total_w = count * _CARD_WIDTH + max(0, count - 1) * _H_GAP
        start_x = -total_w / 2.0
        y_pos = gen * (_CARD_HEIGHT + _V_GAP) - (_CARD_HEIGHT / 2.0)
        for idx, node in enumerate(row_nodes):
            node.x = start_x + idx * (_CARD_WIDTH + _H_GAP)
            node.y = y_pos

    return list(nodes_by_handle.values()), edges


def _rounded_rect(
    ctx: cairo.Context,
    x: float,
    y: float,
    w: float,
    h: float,
    radius: float,
) -> None:
    """
    Append a rounded rectangle path to a Cairo context.

    :param ctx: Active Cairo context.
    :type ctx: cairo.Context
    :param x: Left coordinate.
    :type x: float
    :param y: Top coordinate.
    :type y: float
    :param w: Box width.
    :type w: float
    :param h: Box height.
    :type h: float
    :param radius: Corner radius.
    :type radius: float
    """
    r = min(radius, w / 2.0, h / 2.0)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
    ctx.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
    ctx.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
    ctx.close_path()


# ------------------------------------------------------------
#
# _InteractiveTreeCanvas
#
# ------------------------------------------------------------
class _InteractiveTreeCanvas(Gtk.DrawingArea):
    """
    Custom Cairo drawing canvas supporting zoom, pan, hover highlighting,
    clickable person cards, missing-info badges, and a translucent minimap.
    """

    def __init__(
        self,
        on_select: Callable[[PersonHandle], None],
        on_activate: Callable[[PersonHandle], None],
        on_context: Callable[[PersonHandle, Gdk.EventButton], None],
        on_hover: Callable[[_TreeNode | None], None],
    ) -> None:
        """
        Initialize the interactive tree canvas and connect pointer signals.

        :param on_select: Called on single-click of a person card.
        :type on_select: Callable[[PersonHandle], None]
        :param on_activate: Called on double-click of a person card.
        :type on_activate: Callable[[PersonHandle], None]
        :param on_context: Called on right-click of a person card.
        :type on_context: Callable[[PersonHandle, Gdk.EventButton], None]
        :param on_hover: Called when hovered card changes.
        :type on_hover: Callable[[_TreeNode | None], None]
        """
        super().__init__()
        self._on_select = on_select
        self._on_activate = on_activate
        self._on_context = on_context
        self._on_hover = on_hover

        self._nodes: list[_TreeNode] = []
        self._nodes_by_handle: dict[PersonHandle, _TreeNode] = {}
        self._edges: list[_TreeEdge] = []
        self._hovered_handle: PersonHandle | None = None

        self._scale = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._dragging = False
        self._drag_moved = False
        self._drag_start_x = 0.0
        self._drag_start_y = 0.0
        self._pan_start_x = 0.0
        self._pan_start_y = 0.0

        self.show_details = True
        self.highlight_missing = True

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("draw", self.cb_draw)
        self.connect("scroll-event", self.cb_scroll)
        self.connect("button-press-event", self.cb_button_press)
        self.connect("button-release-event", self.cb_button_release)
        self.connect("motion-notify-event", self.cb_motion)
        self.connect("leave-notify-event", self.cb_leave)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.cb_query_tooltip)

    def set_graph(self, nodes: list[_TreeNode], edges: list[_TreeEdge]) -> None:
        """
        Replace the rendered nodes and edges and trigger a canvas redraw.

        :param nodes: List of positioned ``_TreeNode`` cards.
        :type nodes: list[_TreeNode]
        :param edges: List of relationship ``_TreeEdge`` links.
        :type edges: list[_TreeEdge]
        """
        self._nodes = nodes
        self._nodes_by_handle = {n.person_handle: n for n in nodes}
        self._edges = edges
        self._hovered_handle = None
        self.queue_draw()

    def get_zoom(self) -> float:
        """
        Return the current zoom factor.

        :returns: Current zoom scale multiplier.
        :rtype: float
        """
        return self._scale

    def set_zoom(self, factor: float) -> None:
        """
        Set zoom scale clamped to ``[0.35, 2.2]`` and redraw.

        :param factor: Desired zoom multiplier.
        :type factor: float
        """
        self._scale = max(0.35, min(2.2, factor))
        self.queue_draw()

    def zoom_by(self, multiplier: float) -> None:
        """
        Multiply the current zoom level by ``multiplier``.

        :param multiplier: Relative zoom multiplier.
        :type multiplier: float
        """
        self.set_zoom(self._scale * multiplier)

    def center_view(self) -> None:
        """
        Reset pan and zoom so the focus person sits at the canvas center.
        """
        self._scale = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self.queue_draw()

    def fit_to_view(self) -> None:
        """
        Automatically scale and pan so the entire tree fits comfortably.
        """
        if not self._nodes:
            self.center_view()
            return
        alloc = self.get_allocation()
        vw = max(100.0, float(alloc.width) - 60.0)
        vh = max(100.0, float(alloc.height) - 60.0)
        min_x = min(n.x for n in self._nodes)
        max_x = max(n.x + n.width for n in self._nodes)
        min_y = min(n.y for n in self._nodes)
        max_y = max(n.y + n.height for n in self._nodes)
        tree_w = max(1.0, max_x - min_x)
        tree_h = max(1.0, max_y - min_y)
        self._scale = max(0.35, min(1.35, min(vw / tree_w, vh / tree_h)))
        cx = (min_x + max_x) / 2.0
        cy = (min_y + max_y) / 2.0
        self._pan_x = -cx * self._scale
        self._pan_y = -cy * self._scale
        self.queue_draw()

    def _screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """
        Convert widget pixel coordinates to world graph coordinates.

        :param sx: Screen X coordinate.
        :type sx: float
        :param sy: Screen Y coordinate.
        :type sy: float
        :returns: World ``(x, y)`` tuple.
        :rtype: tuple[float, float]
        """
        alloc = self.get_allocation()
        cx = alloc.width / 2.0 + self._pan_x
        cy = alloc.height / 2.0 + self._pan_y
        return (sx - cx) / self._scale, (sy - cy) / self._scale

    def _hit_test(self, sx: float, sy: float) -> _TreeNode | None:
        """
        Return the node under widget coordinates ``(sx, sy)``, or ``None``.

        :param sx: Screen X coordinate.
        :type sx: float
        :param sy: Screen Y coordinate.
        :type sy: float
        :returns: Hit ``_TreeNode`` or ``None``.
        :rtype: _TreeNode | None
        """
        wx, wy = self._screen_to_world(sx, sy)
        for node in reversed(self._nodes):
            if (
                node.x <= wx <= node.x + node.width
                and node.y <= wy <= node.y + node.height
            ):
                return node
        return None

    def _is_dark_theme(self) -> bool:
        """
        Detect whether the active GTK theme uses a dark background.

        :returns: ``True`` if background luminance is dark.
        :rtype: bool
        """
        style_ctx = self.get_style_context()
        found, color = style_ctx.lookup_color("theme_bg_color")
        if not found:
            return False
        lum = 0.2126 * color.red + 0.7152 * color.green + 0.0722 * color.blue
        return lum < 0.45

    def cb_scroll(self, _widget: Gtk.Widget, event: Gdk.EventScroll) -> bool:
        """
        Handle mouse wheel zooming anchored around the pointer position.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param event: GDK scroll event.
        :type event: Gdk.EventScroll
        :returns: ``True`` when handled.
        :rtype: bool
        """
        if event.direction == Gdk.ScrollDirection.UP or (
            event.direction == Gdk.ScrollDirection.SMOOTH and event.delta_y < 0
        ):
            factor = 1.12
        elif event.direction == Gdk.ScrollDirection.DOWN or (
            event.direction == Gdk.ScrollDirection.SMOOTH and event.delta_y > 0
        ):
            factor = 1.0 / 1.12
        else:
            return False

        old_wx, old_wy = self._screen_to_world(event.x, event.y)
        new_scale = max(0.35, min(2.2, self._scale * factor))
        alloc = self.get_allocation()
        self._scale = new_scale
        self._pan_x = event.x - alloc.width / 2.0 - old_wx * self._scale
        self._pan_y = event.y - alloc.height / 2.0 - old_wy * self._scale
        self.queue_draw()
        return True

    def cb_button_press(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        """
        Handle drag start, double-click edit, and right-click context menu.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param event: GDK button event.
        :type event: Gdk.EventButton
        :returns: ``True`` when handled.
        :rtype: bool
        """
        hit = self._hit_test(event.x, event.y)
        if is_right_click(event):
            if hit is not None:
                self._on_context(hit.person_handle, event)
            return True

        if event.button == 1:
            if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS and hit is not None:
                self._on_activate(hit.person_handle)
                return True
            self._dragging = True
            self._drag_moved = False
            self._drag_start_x = event.x
            self._drag_start_y = event.y
            self._pan_start_x = self._pan_x
            self._pan_start_y = self._pan_y
            return True
        return False

    def cb_button_release(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        """
        End panning or trigger person selection when a card was clicked.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param event: GDK button event.
        :type event: Gdk.EventButton
        :returns: ``True`` when handled.
        :rtype: bool
        """
        if event.button == 1:
            was_click = self._dragging and not self._drag_moved
            self._dragging = False
            if was_click:
                hit = self._hit_test(event.x, event.y)
                if hit is not None:
                    self._on_select(hit.person_handle)
            return True
        return False

    def cb_motion(self, _widget: Gtk.Widget, event: Gdk.EventMotion) -> bool:
        """
        Update pan offset while dragging or update hovered person card.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param event: GDK motion event.
        :type event: Gdk.EventMotion
        :returns: ``True`` when handled.
        :rtype: bool
        """
        if self._dragging:
            dx = event.x - self._drag_start_x
            dy = event.y - self._drag_start_y
            if abs(dx) > 4 or abs(dy) > 4:
                self._drag_moved = True
            if self._drag_moved:
                self._pan_x = self._pan_start_x + dx
                self._pan_y = self._pan_start_y + dy
                self.queue_draw()
            return True

        hit = self._hit_test(event.x, event.y)
        new_hover = hit.person_handle if hit is not None else None
        if new_hover != self._hovered_handle:
            self._hovered_handle = new_hover
            self._on_hover(hit)
            self.queue_draw()
        return False

    def cb_leave(self, _widget: Gtk.Widget, _event: Gdk.EventCrossing) -> bool:
        """
        Clear hover state when pointer exits the canvas.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param _event: GDK crossing event.
        :type _event: Gdk.EventCrossing
        :returns: ``False``.
        :rtype: bool
        """
        if self._hovered_handle is not None:
            self._hovered_handle = None
            self._on_hover(None)
            self.queue_draw()
        return False

    def cb_query_tooltip(
        self,
        _widget: Gtk.Widget,
        x: int,
        y: int,
        _keyboard_mode: bool,
        tooltip: Gtk.Tooltip,
    ) -> bool:
        """
        Show rich tooltip with person dates, place, and missing fields on hover.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param x: Pointer X coordinate.
        :type x: int
        :param y: Pointer Y coordinate.
        :type y: int
        :param _keyboard_mode: Whether triggered via keyboard.
        :type _keyboard_mode: bool
        :param tooltip: GTK tooltip object.
        :type tooltip: Gtk.Tooltip
        :returns: ``True`` if a node tooltip is shown.
        :rtype: bool
        """
        hit = self._hit_test(float(x), float(y))
        if hit is None:
            return False
        lines = [f"{hit.full_name} ({hit.gramps_id})", hit.lifespan]
        if hit.place:
            lines.append(hit.place)
        if hit.missing_count > 0:
            lines.append(
                _("Missing (%(count)d): %(fields)s")
                % {"count": hit.missing_count, "fields": hit.missing_summary}
            )
        tooltip.set_text("\n".join(lines))
        return True

    def _draw_dot_grid(
        self, ctx: cairo.Context, width: float, height: float, dark: bool
    ) -> None:
        """
        Draw a subtle world-aligned dot grid background.

        :param ctx: Cairo context.
        :type ctx: cairo.Context
        :param width: Canvas width in pixels.
        :type width: float
        :param height: Canvas height in pixels.
        :type height: float
        :param dark: Whether the active GTK theme is dark.
        :type dark: bool
        """
        if dark:
            ctx.set_source_rgb(0.07, 0.09, 0.13)
        else:
            ctx.set_source_rgb(0.95, 0.96, 0.98)
        ctx.paint()

        step = max(20.0, 28.0 * self._scale)
        offset_x = (width / 2.0 + self._pan_x) % step
        offset_y = (height / 2.0 + self._pan_y) % step

        if dark:
            ctx.set_source_rgba(1.0, 1.0, 1.0, 0.08)
        else:
            ctx.set_source_rgba(0.15, 0.25, 0.35, 0.10)

        x = offset_x
        while x < width:
            y = offset_y
            while y < height:
                ctx.arc(x, y, 1.2, 0.0, 2.0 * math.pi)
                ctx.fill()
                y += step
            x += step

    def _draw_edges(self, ctx: cairo.Context, dark: bool) -> None:
        """
        Draw Bezier curves for parent/child links and dashed lines for spouses.

        :param ctx: Transformed world-space Cairo context.
        :type ctx: cairo.Context
        :param dark: Whether the active GTK theme is dark.
        :type dark: bool
        """
        for edge in self._edges:
            src = self._nodes_by_handle.get(edge.src_handle)
            dst = self._nodes_by_handle.get(edge.dst_handle)
            if src is None or dst is None:
                continue

            highlighted = self._hovered_handle in (
                edge.src_handle,
                edge.dst_handle,
            )

            ctx.save()
            if edge.kind == "spouse":
                y_mid = src.y + src.height / 2.0
                if src.x < dst.x:
                    x1, x2 = src.x + src.width, dst.x
                else:
                    x1, x2 = dst.x + dst.width, src.x
                ctx.set_dash([5.0, 4.0])
                ctx.set_line_width(2.6 if highlighted else 1.8)
                ctx.set_source_rgba(0.96, 0.62, 0.04, 0.95 if highlighted else 0.75)
                ctx.move_to(x1, y_mid)
                ctx.line_to(x2, y_mid)
                ctx.stroke()
                ctx.restore()
                continue

            # Parent -> Child vertical cubic curve
            sx = src.x + src.width / 2.0
            sy = src.y + src.height
            dx = dst.x + dst.width / 2.0
            dy = dst.y
            mid_y = (sy + dy) / 2.0

            if highlighted:
                ctx.set_source_rgba(0.06, 0.73, 0.51, 0.95)
                ctx.set_line_width(2.8)
            elif dark:
                ctx.set_source_rgba(0.58, 0.64, 0.72, 0.45)
                ctx.set_line_width(1.6)
            else:
                ctx.set_source_rgba(0.28, 0.36, 0.48, 0.45)
                ctx.set_line_width(1.6)

            ctx.move_to(sx, sy)
            ctx.curve_to(sx, mid_y, dx, mid_y, dx, dy)
            ctx.stroke()
            ctx.restore()

    def _draw_node(self, ctx: cairo.Context, node: _TreeNode, dark: bool) -> None:
        """
        Render a single modern rounded person card with avatar, info, and badge.

        :param ctx: Transformed world-space Cairo context.
        :type ctx: cairo.Context
        :param node: Positioned ``_TreeNode``.
        :type node: _TreeNode
        :param dark: Whether the active GTK theme is dark.
        :type dark: bool
        """
        is_hovered = node.person_handle == self._hovered_handle
        x, y, w, h = node.x, node.y, node.width, node.height

        # Soft drop shadow
        _rounded_rect(ctx, x + 2.0, y + 3.0, w, h, 10.0)
        ctx.set_source_rgba(0.0, 0.0, 0.0, 0.30 if dark else 0.13)
        ctx.fill()

        # Card body fill
        _rounded_rect(ctx, x, y, w, h, 10.0)
        if node.is_active:
            if dark:
                ctx.set_source_rgb(0.08, 0.22, 0.21)
            else:
                ctx.set_source_rgb(0.92, 0.99, 0.97)
        elif dark:
            ctx.set_source_rgb(0.13, 0.16, 0.22)
        else:
            ctx.set_source_rgb(1.0, 1.0, 1.0)
        ctx.fill_preserve()

        # Border
        if node.is_active:
            ctx.set_source_rgb(0.06, 0.73, 0.51)
            ctx.set_line_width(2.4)
        elif is_hovered:
            ctx.set_source_rgb(0.22, 0.74, 0.97)
            ctx.set_line_width(2.0)
        elif dark:
            ctx.set_source_rgba(0.58, 0.64, 0.72, 0.35)
            ctx.set_line_width(1.2)
        else:
            ctx.set_source_rgba(0.39, 0.45, 0.55, 0.28)
            ctx.set_line_width(1.2)
        ctx.stroke()

        # Gender accent color
        if node.gender == Person.MALE:
            accent = (0.22, 0.74, 0.97)
        elif node.gender == Person.FEMALE:
            accent = (0.96, 0.45, 0.71)
        else:
            accent = (0.58, 0.64, 0.72)

        # Left clipped gender strip
        ctx.save()
        _rounded_rect(ctx, x, y, w, h, 10.0)
        ctx.clip()
        ctx.set_source_rgb(*accent)
        ctx.rectangle(x, y, 5.0, h)
        ctx.fill()
        ctx.restore()

        # Circular monogram avatar
        av_x = x + 28.0
        av_y = y + h / 2.0
        av_r = 16.0
        ctx.arc(av_x, av_y, av_r, 0.0, 2.0 * math.pi)
        ctx.set_source_rgba(accent[0], accent[1], accent[2], 0.22)
        ctx.fill_preserve()
        ctx.set_source_rgba(accent[0], accent[1], accent[2], 0.75)
        ctx.set_line_width(1.4)
        ctx.stroke()

        layout = PangoCairo.create_layout(ctx)
        layout.set_font_description(Pango.FontDescription("Sans Bold 9"))
        layout.set_text(node.initials, -1)
        ink, logical = layout.get_pixel_extents()
        ctx.set_source_rgb(*accent)
        ctx.move_to(
            av_x - logical.width / 2.0,
            av_y - logical.height / 2.0 - ink.y / 4.0,
        )
        PangoCairo.show_layout(ctx, layout)

        # Person text area
        text_x = x + 52.0
        text_w = int((w - 60.0) * Pango.SCALE)

        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_width(text_w)
        layout.set_font_description(Pango.FontDescription("Sans Bold 9.5"))
        layout.set_text(node.full_name, -1)
        if dark:
            ctx.set_source_rgb(0.95, 0.97, 0.99)
        else:
            ctx.set_source_rgb(0.08, 0.12, 0.18)
        ctx.move_to(text_x, y + 12.0)
        PangoCairo.show_layout(ctx, layout)

        if self.show_details:
            layout.set_font_description(Pango.FontDescription("Sans 8"))
            layout.set_text(node.lifespan, -1)
            if dark:
                ctx.set_source_rgb(0.75, 0.80, 0.88)
            else:
                ctx.set_source_rgb(0.32, 0.38, 0.47)
            ctx.move_to(text_x, y + 34.0)
            PangoCairo.show_layout(ctx, layout)

            if node.place:
                layout.set_font_description(Pango.FontDescription("Sans 7.5"))
                layout.set_text(node.place, -1)
                if dark:
                    ctx.set_source_rgb(0.60, 0.67, 0.76)
                else:
                    ctx.set_source_rgb(0.42, 0.49, 0.58)
                ctx.move_to(text_x, y + 52.0)
                PangoCairo.show_layout(ctx, layout)

        # Missing-info indicator pill in top-right corner
        if self.highlight_missing and node.missing_count > 0:
            badge_w = 24.0
            badge_h = 16.0
            bx = x + w - badge_w - 6.0
            by = y - 6.0
            _rounded_rect(ctx, bx, by, badge_w, badge_h, 8.0)
            ctx.set_source_rgb(0.96, 0.62, 0.04)
            ctx.fill()
            layout.set_width(-1)
            layout.set_ellipsize(Pango.EllipsizeMode.NONE)
            layout.set_font_description(Pango.FontDescription("Sans Bold 7.5"))
            layout.set_text(f"!{node.missing_count}", -1)
            _, b_log = layout.get_pixel_extents()
            ctx.set_source_rgb(1.0, 1.0, 1.0)
            ctx.move_to(
                bx + (badge_w - b_log.width) / 2.0,
                by + (badge_h - b_log.height) / 2.0,
            )
            PangoCairo.show_layout(ctx, layout)

    def _draw_minimap(
        self, ctx: cairo.Context, width: float, height: float, dark: bool
    ) -> None:
        """
        Draw a translucent bottom-right minimap and current zoom percentage.

        :param ctx: Screen-space Cairo context.
        :type ctx: cairo.Context
        :param width: Canvas width in pixels.
        :type width: float
        :param height: Canvas height in pixels.
        :type height: float
        :param dark: Whether the active GTK theme is dark.
        :type dark: bool
        """
        if not self._nodes or width < 320 or height < 240:
            return

        map_w = 156.0
        map_h = 96.0
        mx = width - map_w - 14.0
        my = height - map_h - 14.0

        _rounded_rect(ctx, mx, my, map_w, map_h, 8.0)
        if dark:
            ctx.set_source_rgba(0.08, 0.11, 0.16, 0.85)
        else:
            ctx.set_source_rgba(1.0, 1.0, 1.0, 0.88)
        ctx.fill_preserve()
        ctx.set_source_rgba(0.45, 0.55, 0.65, 0.35)
        ctx.set_line_width(1.0)
        ctx.stroke()

        min_x = min(n.x for n in self._nodes) - 40.0
        max_x = max(n.x + n.width for n in self._nodes) + 40.0
        min_y = min(n.y for n in self._nodes) - 40.0
        max_y = max(n.y + n.height for n in self._nodes) + 40.0
        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)
        m_scale = min((map_w - 16.0) / span_x, (map_h - 24.0) / span_y)
        ox = mx + (map_w - span_x * m_scale) / 2.0
        oy = my + 8.0

        for node in self._nodes:
            nx = ox + (node.x - min_x) * m_scale
            ny = oy + (node.y - min_y) * m_scale
            nw = max(4.0, node.width * m_scale)
            nh = max(2.5, node.height * m_scale)
            ctx.rectangle(nx, ny, nw, nh)
            if node.is_active:
                ctx.set_source_rgb(0.06, 0.73, 0.51)
            else:
                ctx.set_source_rgba(0.38, 0.65, 0.98, 0.75)
            ctx.fill()

        # Zoom label in bottom-left of minimap
        layout = PangoCairo.create_layout(ctx)
        layout.set_font_description(Pango.FontDescription("Sans Bold 7.5"))
        layout.set_text(f"{self._scale * 100:.0f}%", -1)
        if dark:
            ctx.set_source_rgba(0.85, 0.90, 0.95, 0.85)
        else:
            ctx.set_source_rgba(0.20, 0.28, 0.38, 0.85)
        ctx.move_to(mx + 8.0, my + map_h - 16.0)
        PangoCairo.show_layout(ctx, layout)

    def cb_draw(self, _widget: Gtk.Widget, ctx: cairo.Context) -> bool:
        """
        Render background grid, relationship curves, person cards, and minimap.

        :param _widget: Drawing area widget.
        :type _widget: Gtk.Widget
        :param ctx: Cairo drawing context.
        :type ctx: cairo.Context
        :returns: ``False``.
        :rtype: bool
        """
        alloc = self.get_allocation()
        width = float(alloc.width)
        height = float(alloc.height)
        dark = self._is_dark_theme()

        self._draw_dot_grid(ctx, width, height, dark)

        if not self._nodes:
            layout = PangoCairo.create_layout(ctx)
            layout.set_font_description(Pango.FontDescription("Sans 11"))
            layout.set_text(
                _("Select a person or open a Family Tree to view the chart."),
                -1,
            )
            _ink, logical = layout.get_pixel_extents()
            ctx.set_source_rgba(
                0.7 if dark else 0.3,
                0.75 if dark else 0.35,
                0.8 if dark else 0.4,
                0.85,
            )
            ctx.move_to(
                (width - logical.width) / 2.0,
                (height - logical.height) / 2.0,
            )
            PangoCairo.show_layout(ctx, layout)
            return False

        ctx.save()
        ctx.translate(width / 2.0 + self._pan_x, height / 2.0 + self._pan_y)
        ctx.scale(self._scale, self._scale)

        self._draw_edges(ctx, dark)
        for node in self._nodes:
            self._draw_node(ctx, node, dark)

        ctx.restore()
        self._draw_minimap(ctx, width, height, dark)
        return False


# ------------------------------------------------------------
#
# InteractiveTreeView
#
# ------------------------------------------------------------
class InteractiveTreeView(NavigationView):
    """
    Modern interactive family tree chart view with pan/zoom, missing-info
    badges, context actions, and integrated open-database record search.
    """

    def __init__(
        self, pdata: Any, dbstate: Any, uistate: Any, nav_group: int = 0
    ) -> None:
        """
        Initialize the Interactive Tree view.

        :param pdata: Plugin data descriptor.
        :type pdata: Any
        :param dbstate: Gramps database state.
        :type dbstate: Any
        :param uistate: Gramps UI display state.
        :type uistate: Any
        :param nav_group: Navigation group index.
        :type nav_group: int
        """
        super().__init__(
            _("Interactive Tree"),
            pdata,
            dbstate,
            uistate,
            PersonBookmarks,
            nav_group,
        )
        self._canvas: _InteractiveTreeCanvas | None = None
        self._anc_spin: Gtk.SpinButton | None = None
        self._desc_spin: Gtk.SpinButton | None = None
        self._spouses_chk: Gtk.CheckButton | None = None
        self._details_chk: Gtk.CheckButton | None = None
        self._missing_chk: Gtk.CheckButton | None = None
        self._status_lbl: Gtk.Label | None = None
        self._active_node_summary = ""
        self._rebuild_pending = False

        dbstate.connect("active-changed", self.active_changed)
        dbstate.connect("database-changed", self.change_db)

    def navigation_type(self) -> str:
        """
        Return the primary object navigation type for history & bookmarks.

        :returns: ``"Person"``.
        :rtype: str
        """
        return "Person"

    def get_stock(self) -> str:
        """
        Return the stock icon name for the Charts category.

        :returns: Icon identifier.
        :rtype: str
        """
        return "gramps-pedigree"

    def get_viewtype_stock(self) -> str:
        """
        Return the view-specific stock icon name.

        :returns: Icon identifier.
        :rtype: str
        """
        return "gramps-pedigree"

    def build_widget(self) -> Gtk.Box:
        """
        Build the HUD control strip, interactive canvas, and status bar.

        :returns: Top-level container widget for this view.
        :rtype: Gtk.Box
        """
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        hud = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hud.get_style_context().add_class("tree-hud")

        hud.pack_start(Gtk.Label(label=_("Ancestors:")), False, False, 0)
        self._anc_spin = Gtk.SpinButton.new_with_range(0, 5, 1)
        self._anc_spin.set_value(3)
        self._anc_spin.connect("value-changed", self.cb_layout_changed)
        hud.pack_start(self._anc_spin, False, False, 0)

        hud.pack_start(Gtk.Label(label=_("Descendants:")), False, False, 0)
        self._desc_spin = Gtk.SpinButton.new_with_range(0, 3, 1)
        self._desc_spin.set_value(2)
        self._desc_spin.connect("value-changed", self.cb_layout_changed)
        hud.pack_start(self._desc_spin, False, False, 0)

        self._spouses_chk = Gtk.CheckButton(label=_("Spouses"))
        self._spouses_chk.set_active(True)
        self._spouses_chk.connect("toggled", self.cb_layout_changed)
        hud.pack_start(self._spouses_chk, False, False, 0)

        self._details_chk = Gtk.CheckButton(label=_("Dates & Places"))
        self._details_chk.set_active(True)
        self._details_chk.connect("toggled", self.cb_display_toggled)
        hud.pack_start(self._details_chk, False, False, 0)

        self._missing_chk = Gtk.CheckButton(label=_("Highlight Missing"))
        self._missing_chk.set_active(True)
        self._missing_chk.connect("toggled", self.cb_display_toggled)
        hud.pack_start(self._missing_chk, False, False, 0)

        zoom_out_btn = Gtk.Button(label="-")
        zoom_out_btn.set_tooltip_text(_("Zoom out"))
        zoom_out_btn.connect("clicked", self.cb_zoom_out)
        hud.pack_start(zoom_out_btn, False, False, 0)

        fit_btn = Gtk.Button(label=_("Fit"))
        fit_btn.set_tooltip_text(_("Fit entire tree to view"))
        fit_btn.connect("clicked", self.cb_fit_view)
        hud.pack_start(fit_btn, False, False, 0)

        zoom_in_btn = Gtk.Button(label="+")
        zoom_in_btn.set_tooltip_text(_("Zoom in"))
        zoom_in_btn.connect("clicked", self.cb_zoom_in)
        hud.pack_start(zoom_in_btn, False, False, 0)

        center_btn = Gtk.Button(label=_("Center"))
        center_btn.set_tooltip_text(_("Center on active person"))
        center_btn.connect("clicked", self.cb_center_view)
        hud.pack_start(center_btn, False, False, 0)

        search_btn = Gtk.Button(label=_("Search Open DBs"))
        search_btn.get_style_context().add_class("gramps-primary-btn")
        search_btn.set_tooltip_text(
            _("Scan tree for missing facts and open database matches")
        )
        search_btn.connect("clicked", self.cb_open_record_search)
        hud.pack_end(search_btn, False, False, 0)

        root.pack_start(hud, False, False, 0)

        self._canvas = _InteractiveTreeCanvas(
            on_select=self.cb_node_selected,
            on_activate=self.cb_node_activated,
            on_context=self.cb_node_context_menu,
            on_hover=self.cb_node_hovered,
        )
        root.pack_start(self._canvas, True, True, 0)

        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_bar.get_style_context().add_class("tree-statusbar")
        self._status_lbl = Gtk.Label(
            label=_(
                "Scroll to zoom • Drag to pan • Click to focus • Double-click to edit"
            ),
            xalign=0.0,
        )
        status_bar.pack_start(self._status_lbl, True, True, 0)
        root.pack_start(status_bar, False, False, 0)

        root.show_all()
        return root

    def _connect_db_signals(self) -> None:
        """
        Subscribe to person and family database mutation signals.
        """
        for signal in (
            "person-add",
            "person-update",
            "person-delete",
            "person-rebuild",
            "family-add",
            "family-update",
            "family-delete",
            "family-rebuild",
        ):
            self._add_db_signal(signal, self.cb_db_rebuild)

    def change_db(self, db: Any) -> None:
        """
        Handle database change and refresh the tree canvas.

        :param db: Newly opened database object.
        :type db: Any
        """
        self._change_db(db)
        if self.active:
            self.bookmarks.redraw()
        self.build_tree()

    def build_tree(self) -> None:
        """
        Recompute and render the interactive tree around the active person.
        """
        if self._canvas is None:
            return
        db = self.dbstate.db
        if not db.is_open():
            self._canvas.set_graph([], [])
            self._active_node_summary = ""
            return

        raw_handle = self.get_active()
        if not raw_handle:
            initial = db.find_initial_person()
            raw_handle = initial.get_handle() if initial else None
        if not raw_handle:
            self._canvas.set_graph([], [])
            return

        max_anc = int(self._anc_spin.get_value()) if self._anc_spin else 3
        max_desc = int(self._desc_spin.get_value()) if self._desc_spin else 2
        show_sp = bool(self._spouses_chk.get_active()) if self._spouses_chk else True

        nodes, edges = build_tree_layout(
            db,
            PersonHandle(raw_handle),
            max_ancestors=max_anc,
            max_descendants=max_desc,
            show_spouses=show_sp,
        )
        self._canvas.set_graph(nodes, edges)
        active_node = next((n for n in nodes if n.is_active), None)
        if active_node is not None:
            self._active_node_summary = self._format_node_status(active_node)
            if self._status_lbl is not None:
                self._status_lbl.set_text(self._active_node_summary)

    def _format_node_status(self, node: _TreeNode) -> str:
        """
        Format a concise one-line summary for the bottom status strip.

        :param node: Node to summarize.
        :type node: _TreeNode
        :returns: Human-readable status text.
        :rtype: str
        """
        parts = [f"{node.full_name} ({node.gramps_id})", node.lifespan]
        if node.place:
            parts.append(node.place)
        if node.missing_count > 0:
            parts.append(
                _("Missing (%(c)d): %(s)s")
                % {"c": node.missing_count, "s": node.missing_summary}
            )
        return "  •  ".join(parts)

    def active_changed(self, _handle: Any) -> None:
        """
        Redraw when the active person changes.

        :param _handle: Newly selected person handle.
        :type _handle: Any
        """
        self.build_tree()

    def goto_handle(self, handle: Any) -> None:
        """
        Center the view on ``handle`` via ``NavigationView`` history.

        :param handle: Target person handle.
        :type handle: Any
        """
        self.change_active(handle)
        self.build_tree()

    def cb_db_rebuild(self, *_args: Any) -> None:
        """
        Refresh tree layout when underlying people or families change.

        :param _args: Unused DB signal arguments.
        :type _args: Any
        """
        self.build_tree()

    def cb_layout_changed(self, _widget: Gtk.Widget) -> None:
        """
        Rebuild layout when ancestor/descendant depth or spouse toggle changes.

        :param _widget: Triggering HUD widget.
        :type _widget: Gtk.Widget
        """
        self.build_tree()

    def cb_display_toggled(self, _widget: Gtk.Widget) -> None:
        """
        Toggle card detail lines or missing-info badges without recalculating layout.

        :param _widget: Triggering HUD check button.
        :type _widget: Gtk.Widget
        """
        if self._canvas is None:
            return
        if self._details_chk is not None:
            self._canvas.show_details = bool(self._details_chk.get_active())
        if self._missing_chk is not None:
            self._canvas.highlight_missing = bool(self._missing_chk.get_active())
        self._canvas.queue_draw()

    def cb_zoom_in(self, _widget: Gtk.Widget) -> None:
        """
        Zoom into the interactive tree canvas.

        :param _widget: Triggering button.
        :type _widget: Gtk.Widget
        """
        if self._canvas is not None:
            self._canvas.zoom_by(1.18)

    def cb_zoom_out(self, _widget: Gtk.Widget) -> None:
        """
        Zoom out of the interactive tree canvas.

        :param _widget: Triggering button.
        :type _widget: Gtk.Widget
        """
        if self._canvas is not None:
            self._canvas.zoom_by(1.0 / 1.18)

    def cb_fit_view(self, _widget: Gtk.Widget) -> None:
        """
        Scale the canvas so all visible nodes fit in the viewport.

        :param _widget: Triggering button.
        :type _widget: Gtk.Widget
        """
        if self._canvas is not None:
            self._canvas.fit_to_view()

    def cb_center_view(self, _widget: Gtk.Widget) -> None:
        """
        Reset zoom/pan to center on the active person.

        :param _widget: Triggering button.
        :type _widget: Gtk.Widget
        """
        if self._canvas is not None:
            self._canvas.center_view()

    def cb_node_selected(self, handle: PersonHandle) -> None:
        """
        Focus the clicked person in the interactive tree.

        :param handle: Clicked person handle.
        :type handle: PersonHandle
        """
        self.goto_handle(handle)

    def cb_node_activated(self, handle: PersonHandle) -> None:
        """
        Open the person editor on double-click of a tree card.

        :param handle: Activated person handle.
        :type handle: PersonHandle
        """
        person = self.dbstate.db.get_person_from_handle(handle)
        if person is None:
            return
        try:
            EditPerson(self.dbstate, self.uistate, [], person)
        except WindowActiveError:
            pass

    def cb_node_hovered(self, node: _TreeNode | None) -> None:
        """
        Update the bottom status strip with hovered person details.

        :param node: Currently hovered ``_TreeNode`` or ``None``.
        :type node: _TreeNode | None
        """
        if self._status_lbl is None:
            return
        if node is not None:
            self._status_lbl.set_text(self._format_node_status(node))
        elif self._active_node_summary:
            self._status_lbl.set_text(self._active_node_summary)

    def cb_node_context_menu(
        self, handle: PersonHandle, event: Gdk.EventButton
    ) -> None:
        """
        Show a context popup menu for a right-clicked person card.

        :param handle: Target person handle.
        :type handle: PersonHandle
        :param event: GDK button event.
        :type event: Gdk.EventButton
        """
        menu = Gtk.Menu()

        focus_item = Gtk.MenuItem(label=_("Center Tree on Person"))
        focus_item.connect("activate", lambda _w: self.goto_handle(handle))
        menu.append(focus_item)

        edit_item = Gtk.MenuItem(label=_("Edit Person"))
        edit_item.connect("activate", lambda _w: self.cb_node_activated(handle))
        menu.append(edit_item)

        search_item = Gtk.MenuItem(label=_("Search Open Databases"))
        search_item.connect("activate", self.cb_open_record_search)
        menu.append(search_item)

        menu.show_all()
        menu.popup_at_pointer(event)

    def cb_open_record_search(self, _widget: Any) -> None:
        """
        Launch the Open Database Record Search tool directly from the tree HUD.

        :param _widget: Triggering button or menu item.
        :type _widget: Any
        """
        from gramps.plugins.tool.recordsearch import (  # pylint: disable=import-outside-toplevel
            RecordSearchOptions,
            RecordSearchTool,
        )

        user = User(uistate=self.uistate)
        try:
            RecordSearchTool(self.dbstate, user, RecordSearchOptions, "recordsearch")
        except WindowActiveError:
            pass
