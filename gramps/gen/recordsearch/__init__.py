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
Core engine for finding missing genealogy information and searching external
open genealogy and archival databases.
"""

# ------------------------
# Gramps specific
# ------------------------
from .analyzer import MissingInfoAnalyzer
from .applier import MatchApplier
from .engine import RecordSearchEngine
from .http_client import HttpClient, RecordSearchHttpError
from .models import (
    ApplyResult,
    FieldSuggestion,
    MissingField,
    PersonQuery,
    PersonSearchResult,
    RecordMatch,
    RelationKind,
    RelativeSuggestion,
)
from .providers import (
    KSamsokProvider,
    OpenArchProvider,
    ProviderRegistry,
    RiksarkivetProvider,
    SearchProvider,
    WikidataProvider,
    WikiTreeProvider,
    get_default_registry,
)
from .scoring import (
    build_field_suggestions,
    extract_year,
    filter_new_relatives,
    normalize_name,
    score_match,
)

__all__ = [
    "ApplyResult",
    "FieldSuggestion",
    "HttpClient",
    "KSamsokProvider",
    "MatchApplier",
    "MissingField",
    "MissingInfoAnalyzer",
    "OpenArchProvider",
    "PersonQuery",
    "PersonSearchResult",
    "ProviderRegistry",
    "RecordMatch",
    "RecordSearchEngine",
    "RecordSearchHttpError",
    "RelationKind",
    "RelativeSuggestion",
    "RiksarkivetProvider",
    "SearchProvider",
    "WikidataProvider",
    "WikiTreeProvider",
    "build_field_suggestions",
    "extract_year",
    "filter_new_relatives",
    "get_default_registry",
    "normalize_name",
    "score_match",
]
