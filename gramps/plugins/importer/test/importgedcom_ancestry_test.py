#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026  Pelle Nyberg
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
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.
#

"""Unit tests for Ancestry.com and MyHeritage GEDCOM extension handling."""

# -------------------------------------------------------------------------
#
# Python modules
#
# -------------------------------------------------------------------------
import io
import os
import tempfile
import unittest
from typing import cast

# -------------------------------------------------------------------------
#
# Gramps modules
#
# -------------------------------------------------------------------------
from gramps.cli.user import User as CliUser
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.db.base import DbReadBase
from gramps.gen.db.utils import import_as_dict
from gramps.gen.lib import StyledTextTagType
from gramps.gen.user import User as GenUser
from gramps.plugins.lib.libgedcom import _extract_ancestry_meta_text

_ = glocale.translation.gettext

GEDCOM_ANCESTRY_FIXTURE = """\
0 HEAD
1 SOUR Ancestry.com Family Trees
2 VERS (2026.1)
2 _TREE Nyberg, MyHeritage
3 RIN 183203155
3 _ENV prd
1 GEDC
2 VERS 5.5.1
2 FORM LINEAGE-LINKED
1 CHAR UTF-8
1 SUBM @SUBM@
0 @SUBM@ SUBM
1 NAME Pelle Nyberg
0 @S1@ SOUR
1 TITL Sveriges Kyrkbocker
1 WWW https://sok.riksarkivet.se/
0 @M1@ OBJE
1 FILE http://www.ancestry.se/media/photo1.jpg
2 FORM jpg
3 _MTYPE photo
3 _STYPE image/jpeg
3 _SIZE 45678
3 _WDTH 800
3 _HGHT 600
1 _DSCR Portratt pa Anders
2 CONT Taget i Uppsala
1 _META <metadataxml><content><line>&amp;lt;p&amp;gt;F&amp;amp;ouml;dd i &amp;lt;strong&amp;gt;Uppsala&amp;lt;/strong&amp;gt;&amp;lt;/p&amp;gt;&amp;lt;p&amp;gt;Utvandrad 1890&amp;lt;/p&amp;gt;</line></content></metadataxml>
1 PLAC Uppsala, Sverige
1 _OID 11111111-2222-3333-4444-555555555555
1 _CREA 2025-01-01 12:00:00.000
1 _USER user123
2 _ENCR abcdef
1 _CLON
2 _TID 12345
2 _PID 67890
2 _OID 99999999-8888-7777-6666-555555555555
2 _USER user123
3 _ENCR abcdef
2 _DATE 2025-01-02 10:00:00.000
1 _ORIG u
1 _MSER
2 _LKID 987654
1 _ATL N
0 @M2@ OBJE
1 FILE http://www.ancestry.se/media/empty_meta.jpg
2 FORM jpg
3 _MTYPE document
3 _STYPE image/jpeg
3 _SIZE 100
3 _WDTH 100
3 _HGHT 100
1 _META <metadataxml><cemetery /><transcription /></metadataxml>
0 @I1@ INDI
1 NAME Anders /Nyberg/
1 SEX M
1 BIRT
2 DATE 10 MAY 1870
2 SOUR @S1@
3 PAGE Sida 42
3 _APID 1,2262::153812680
3 WWW https://www.findagrave.com/memorial/220865333/ivar-hermelin
3 DATA
4 WWW http://www.ancestry.se/s70229/t34446/rd.ashx
1 FAMS @F1@
2 SOUR @S1@
3 PAGE Vigselboken 1895
3 _APID 1,60492::605190764
1 OBJE @M1@
2 _PRIM Y
2 _CROP
3 _LEFT 0
3 _TOP 0
3 _WDTH 0
3 _HGHT 0
3 _TYPE primary
1 OBJE @M2@
1 OBJE
2 FILE http://www.ancestry.se/media/inline_doc.jpg
2 FORM jpg
3 _MTYPE document
2 _DSCR Inline anteckning
2 _META <metadataxml><transcription>Gravsten i Uppsala</transcription></metadataxml>
2 PLAC Gamla kyrkogarden, Uppsala
2 SOUR @S1@
3 PAGE Inline sida 7
3 _APID 1,7572::17560906
0 @I2@ INDI
1 NAME Anna /Lind/
1 SEX F
1 FAMS @F1@
0 @I3@ INDI
1 NAME Erik /Nyberg/
1 SEX M
1 FAMC @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 CHIL @I3@
2 SOUR @S1@
3 PAGE Fodelseboken 1896
3 _APID 1,61363::2242459
1 MARR
2 DATE 12 JUN 1895
2 SOUR @S1@
3 _HPID 1,60363::719121
3 _WPID 1,60363::719122
3 _APID 1,2765::3313210
0 TRLR
"""


# -------------------------------------------------------------------------
#
# _CapturingUser
#
# -------------------------------------------------------------------------
class _CapturingUser(CliUser):
    """CLI ``User`` capturing info and error output for assertions."""

    def __init__(self) -> None:
        self.buf: io.StringIO = io.StringIO()
        super().__init__(error=self.buf, callback=lambda *a, **k: None)
        self._fileout = self.buf


# -------------------------------------------------------------------------
#
# ExtractMetaTextTest
#
# -------------------------------------------------------------------------
class ExtractMetaTextTest(unittest.TestCase):
    """Tests for :func:`_extract_ancestry_meta_text` helper."""

    def test_empty_or_whitespace_returns_empty(self) -> None:
        """Empty XML payloads and blank strings produce no text."""
        self.assertEqual(_extract_ancestry_meta_text(""), "")
        self.assertEqual(_extract_ancestry_meta_text("   \n\t "), "")
        self.assertEqual(_extract_ancestry_meta_text("<metadataxml />"), "")
        self.assertEqual(
            _extract_ancestry_meta_text(
                "<metadataxml><cemetery /><transcription /></metadataxml>"
            ),
            "",
        )

    def test_decodes_double_escaped_swedish_html(self) -> None:
        """Double-escaped HTML entities inside ``<line>`` are decoded cleanly."""
        raw = (
            "<metadataxml><content><line>"
            "&amp;lt;p&amp;gt;F&amp;amp;ouml;dd i "
            "&amp;lt;b&amp;gt;&amp;amp;Aring;bo&amp;lt;/b&amp;gt;"
            "&amp;lt;/p&amp;gt;"
            "</line></content></metadataxml>"
        )
        self.assertEqual(_extract_ancestry_meta_text(raw), "Född i Åbo")

    def test_malformed_xml_uses_regex_fallback(self) -> None:
        """Malformed ``_META`` XML with unescaped ampersands still extracts text."""
        raw = "<metadataxml><content><line>Jan &amp; Anna<br/>Rad 2"
        self.assertEqual(_extract_ancestry_meta_text(raw), "")
        raw_closed = "<metadataxml><content><line>Jan & Anna<br/>Rad 2</line>"
        self.assertEqual(_extract_ancestry_meta_text(raw_closed), "Jan & Anna\nRad 2")


# -------------------------------------------------------------------------
#
# AncestryGedcomImportTest
#
# -------------------------------------------------------------------------
class AncestryGedcomImportTest(unittest.TestCase):
    """End-to-end tests importing Ancestry/MyHeritage GEDCOM extensions."""

    def setUp(self) -> None:
        """Write GEDCOM fixture to a temporary file."""
        fd, self.path = tempfile.mkstemp(suffix=".ged", text=True)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(GEDCOM_ANCESTRY_FIXTURE)
        self.user = _CapturingUser()

    def tearDown(self) -> None:
        """Remove temporary GEDCOM fixture."""
        os.unlink(self.path)

    def _import_db(self) -> tuple[DbReadBase, str]:
        """Run ``import_as_dict`` and return the database and captured report."""
        db = import_as_dict(self.path, cast(GenUser, self.user))
        assert db is not None, "import_as_dict returned None — import failed"
        return db, self.user.buf.getvalue()

    def test_zero_unsupported_or_ignored_warnings(self) -> None:
        """All Ancestry/MyHeritage tags import without ignored/skipped noise."""
        _db, report = self._import_db()
        self.assertIn(_("GEDCOM import report: No errors detected"), report)
        self.assertNotIn(_("Line ignored as not understood"), report)
        self.assertNotIn(_("Tag recognized but not supported"), report)
        self.assertNotIn(_("Skipped subordinate line"), report)

    def test_media_dscr_meta_and_plac_preserved(self) -> None:
        """Media ``_DSCR``, ``_META``, and ``PLAC`` are preserved; empty ``_META`` is ignored."""
        db, _report = self._import_db()
        media_by_path = {m.get_path(): m for m in db.iter_media()}

        m1 = media_by_path["http://www.ancestry.se/media/photo1.jpg"]
        m1_notes = [db.get_note_from_handle(nh).get() for nh in m1.get_note_list()]
        self.assertIn("Portratt pa Anders\nTaget i Uppsala", m1_notes)
        self.assertTrue(
            any("Född i Uppsala" in n and "Utvandrad 1890" in n for n in m1_notes),
            f"Decoded _META text missing from media notes: {m1_notes}",
        )
        m1_attrs = {str(a.get_type()): a.get_value() for a in m1.get_attribute_list()}
        self.assertEqual(m1_attrs.get(_("Place")), "Uppsala, Sverige")

        m2 = media_by_path["http://www.ancestry.se/media/empty_meta.jpg"]
        self.assertEqual(m2.get_note_list(), [])

        inline = media_by_path["http://www.ancestry.se/media/inline_doc.jpg"]
        inline_notes = [
            db.get_note_from_handle(nh).get() for nh in inline.get_note_list()
        ]
        self.assertIn("Inline anteckning", inline_notes)
        self.assertIn("Gravsten i Uppsala", inline_notes)
        inline_attrs = {
            str(a.get_type()): a.get_value() for a in inline.get_attribute_list()
        }
        self.assertEqual(inline_attrs.get(_("Place")), "Gamla kyrkogarden, Uppsala")
        self.assertEqual(len(inline.get_citation_list()), 1)

    def test_citation_and_source_www_links_preserved(self) -> None:
        """``3 WWW``, ``4 WWW``, and ``1 WWW`` become clickable ``LINK`` notes."""
        db, _report = self._import_db()
        link_urls: set[str] = set()
        for note in db.iter_notes():
            for tag in note.get_styledtext().get_tags():
                if int(tag.name) == StyledTextTagType.LINK:
                    link_urls.add(str(tag.value))

        self.assertIn("https://sok.riksarkivet.se/", link_urls)
        self.assertIn(
            "https://www.findagrave.com/memorial/220865333/ivar-hermelin",
            link_urls,
        )
        self.assertIn("http://www.ancestry.se/s70229/t34446/rd.ashx", link_urls)

    def test_fams_and_chil_citations_preserved_with_apid(self) -> None:
        """Citations on ``1 FAMS`` and ``1 CHIL`` attach to Person and ChildRef."""
        db, _report = self._import_db()

        anders = next(
            p
            for p in db.iter_people()
            if p.get_primary_name().get_first_name() == "Anders"
        )
        fams_citations = [
            db.get_citation_from_handle(ch) for ch in anders.get_citation_list()
        ]
        fams_apids = {
            a.get_value()
            for cit in fams_citations
            for a in cit.get_attribute_list()
            if a.get_type() == "_APID"
        }
        self.assertIn("1,60492::605190764", fams_apids)
        self.assertIn("Vigselboken 1895", [c.get_page() for c in fams_citations])

        fam = next(db.iter_families())
        child_refs = fam.get_child_ref_list()
        self.assertEqual(len(child_refs), 1)
        chil_citations = [
            db.get_citation_from_handle(ch) for ch in child_refs[0].get_citation_list()
        ]
        chil_apids = {
            a.get_value()
            for cit in chil_citations
            for a in cit.get_attribute_list()
            if a.get_type() == "_APID"
        }
        self.assertIn("1,61363::2242459", chil_apids)
        self.assertIn("Fodelseboken 1896", [c.get_page() for c in chil_citations])


if __name__ == "__main__":
    unittest.main()
