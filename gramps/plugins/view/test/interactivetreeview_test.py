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
Tests for the modern GTK3 CSS theme and Interactive Family Tree view layout.
"""

# ------------------------
# Python modules
# ------------------------
import os
import unittest

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.config import config
from gramps.gen.db import DbTxn
from gramps.gen.db.utils import make_database
from gramps.gen.lib import ChildRef, Family, Person, Surname
from gramps.gen.plug._pluginreg import PluginRegister
from gramps.gen.types import FamilyHandle, PersonHandle
from gramps.plugins.view.interactivetreeview import build_tree_layout


def _create_person(db, trans, given: str, surname: str, gender: int) -> PersonHandle:
    """
    Create and add a Person to an in-memory database inside a transaction.
    """
    person = Person()
    person.set_gender(gender)
    pname = person.get_primary_name()
    pname.set_first_name(given)
    surn = Surname()
    surn.set_surname(surname)
    pname.set_surname_list([surn])
    person.set_primary_name(pname)
    return PersonHandle(db.add_person(person, trans))


# ------------------------------------------------------------
#
# InteractiveTreeViewTests
#
# ------------------------------------------------------------
class InteractiveTreeViewTests(unittest.TestCase):
    """
    Tests for ``data/gramps.css``, ``build_tree_layout``, and plugin registration.
    """

    def setUp(self) -> None:
        config.set("interface.ignore-osmgpsmap", True)
        self.db = make_database("sqlite")
        self.db.load(":memory:")

    def tearDown(self) -> None:
        self.db.close()

    def test_gramps_css_loads_cleanly_in_gtk3(self) -> None:
        """
        Modern data/gramps.css must parse cleanly via Gtk.CssProvider.
        """
        css_path = os.path.join(os.getcwd(), "data", "gramps.css")
        provider = Gtk.CssProvider()
        self.assertTrue(provider.load_from_path(css_path))

    def test_build_tree_layout_hourglass_and_non_overlapping(self) -> None:
        """
        Layout builder should position ancestors, spouses, and descendants cleanly.
        """
        with DbTxn("Build sample tree", self.db) as trans:
            father_h = _create_person(self.db, trans, "Erik", "Lind", Person.MALE)
            mother_h = _create_person(self.db, trans, "Anna", "Berg", Person.FEMALE)
            focus_h = _create_person(self.db, trans, "Karl", "Lind", Person.MALE)
            spouse_h = _create_person(self.db, trans, "Maria", "Ek", Person.FEMALE)
            child_h = _create_person(self.db, trans, "Sofia", "Lind", Person.FEMALE)

            parent_fam = Family()
            parent_fam.set_father_handle(father_h)
            parent_fam.set_mother_handle(mother_h)
            cref1 = ChildRef()
            cref1.set_reference_handle(focus_h)
            parent_fam.add_child_ref(cref1)
            pfam_h = FamilyHandle(self.db.add_family(parent_fam, trans))

            own_fam = Family()
            own_fam.set_father_handle(focus_h)
            own_fam.set_mother_handle(spouse_h)
            cref2 = ChildRef()
            cref2.set_reference_handle(child_h)
            own_fam.add_child_ref(cref2)
            ofam_h = FamilyHandle(self.db.add_family(own_fam, trans))

            for ph, fams, pfams in (
                (father_h, [pfam_h], []),
                (mother_h, [pfam_h], []),
                (focus_h, [ofam_h], [pfam_h]),
                (spouse_h, [ofam_h], []),
                (child_h, [], [ofam_h]),
            ):
                pobj = self.db.get_person_from_handle(ph)
                for fh in fams:
                    pobj.add_family_handle(fh)
                for pfh in pfams:
                    pobj.add_parent_family_handle(pfh)
                self.db.commit_person(pobj, trans)

        nodes, edges = build_tree_layout(
            self.db,
            focus_h,
            max_ancestors=2,
            max_descendants=1,
            show_spouses=True,
        )
        self.assertEqual(len(nodes), 5)
        self.assertGreaterEqual(len(edges), 4)

        by_handle = {n.person_handle: n for n in nodes}
        self.assertEqual(by_handle[father_h].generation, -1)
        self.assertEqual(by_handle[mother_h].generation, -1)
        self.assertEqual(by_handle[focus_h].generation, 0)
        self.assertEqual(by_handle[spouse_h].generation, 0)
        self.assertEqual(by_handle[child_h].generation, 1)
        self.assertTrue(by_handle[focus_h].is_active)
        self.assertTrue(by_handle[spouse_h].is_spouse)
        self.assertGreater(by_handle[focus_h].missing_count, 0)

        # Verify no two cards overlap
        for idx, left in enumerate(nodes):
            for right in nodes[idx + 1 :]:
                x_overlap = (
                    left.x < right.x + right.width and left.x + left.width > right.x
                )
                y_overlap = (
                    left.y < right.y + right.height and left.y + left.height > right.y
                )
                self.assertFalse(x_overlap and y_overlap)

    def test_view_plugin_registration(self) -> None:
        """
        view.gpr.py should register InteractiveTreeView cleanly.
        """
        reg = PluginRegister.get_instance()
        reg.scan_dir("gramps/plugins/view", ["view.gpr.py"])
        pdata = reg.get_plugin("interactivetreeview")
        self.assertIsNotNone(pdata)
        self.assertEqual(pdata.viewclass, "InteractiveTreeView")


if __name__ == "__main__":
    unittest.main()
