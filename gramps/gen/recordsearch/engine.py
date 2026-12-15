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
Orchestration engine for searching external open genealogy databases.
"""

# ------------------------
# Python modules
# ------------------------
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import threading
from typing import Callable

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.db.base import DbReadBase
from gramps.gen.errors import HandleError
from gramps.gen.types import PersonHandle

# ------------------------
# Gramps specific
# ------------------------
from .analyzer import MissingInfoAnalyzer
from .models import MissingField, PersonQuery, PersonSearchResult, RecordMatch
from .providers import ProviderRegistry, SearchProvider, get_default_registry
from .scoring import build_field_suggestions, filter_new_relatives, score_match

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)


# ------------------------------------------------------------
#
# RecordSearchEngine
#
# ------------------------------------------------------------
class RecordSearchEngine:
    """
    Coordinates missing-information detection and concurrent external searches
    across registered open genealogy database providers.
    """

    def __init__(
        self,
        registry: ProviderRegistry | None = None,
        analyzer: MissingInfoAnalyzer | None = None,
    ) -> None:
        """
        Initialize a ``RecordSearchEngine`` instance.

        :param registry: Provider registry; defaults to all built-in providers.
        :type registry: ProviderRegistry | None
        :param analyzer: Missing-info analyzer; creates a default one if omitted.
        :type analyzer: MissingInfoAnalyzer | None
        """
        self.registry = registry if registry is not None else get_default_registry()
        self.analyzer = analyzer if analyzer is not None else MissingInfoAnalyzer()

    def _select_providers(self, provider_ids: list[str] | None) -> list[SearchProvider]:
        """
        Resolve enabled ``SearchProvider`` instances from optional ID filter.

        :param provider_ids: Optional list of provider IDs, or ``None`` for all.
        :type provider_ids: list[str] | None
        :returns: List of active providers.
        :rtype: list[SearchProvider]
        """
        all_providers = self.registry.list_providers()
        if provider_ids is None:
            return all_providers
        wanted = set(provider_ids)
        return [prov for prov in all_providers if prov.provider_id in wanted]

    def search_query(
        self,
        query: PersonQuery,
        provider_ids: list[str] | None = None,
        min_confidence: float = 25.0,
        max_results_per_provider: int = 5,
        cancel_event: threading.Event | None = None,
    ) -> PersonSearchResult:
        """
        Search registered providers concurrently for a built ``PersonQuery``.

        :param query: Prepared query profile for a Gramps person.
        :type query: PersonQuery
        :param provider_ids: Optional list of provider IDs to query.
        :type provider_ids: list[str] | None
        :param min_confidence: Minimum match score ``[0, 100]`` to include.
        :type min_confidence: float
        :param max_results_per_provider: Maximum raw matches fetched per provider.
        :type max_results_per_provider: int
        :param cancel_event: Optional threading event to abort pending work.
        :type cancel_event: threading.Event | None
        :returns: Aggregated ``PersonSearchResult`` sorted by confidence descending.
        :rtype: PersonSearchResult
        """
        result = PersonSearchResult(query=query)
        providers = self._select_providers(provider_ids)
        if not providers or not query.full_name.strip():
            return result
        if cancel_event is not None and cancel_event.is_set():
            return result

        def _run_provider(prov: SearchProvider) -> list[RecordMatch]:
            return prov.search(query, max_results=max_results_per_provider)

        raw_matches: list[RecordMatch] = []
        worker_count = min(5, len(providers))
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            future_map = {
                executor.submit(_run_provider, prov): prov for prov in providers
            }
            for future in as_completed(future_map):
                prov = future_map[future]
                if cancel_event is not None and cancel_event.is_set():
                    break
                try:
                    hits = future.result()
                    raw_matches.extend(hits)
                except Exception as err:  # pylint: disable=broad-except
                    LOG.warning(
                        "Provider %s failed for %s: %s",
                        prov.provider_id,
                        query.full_name,
                        err,
                    )
                    result.errors.append(
                        _("%(provider)s: %(error)s")
                        % {"provider": prov.name, "error": str(err)}
                    )

        scored_matches: list[RecordMatch] = []
        for match in raw_matches:
            match.confidence = score_match(query, match)
            match.field_suggestions = build_field_suggestions(query, match)
            match.relative_suggestions = filter_new_relatives(
                query, match.relative_suggestions
            )
            if match.confidence >= min_confidence:
                scored_matches.append(match)

        scored_matches.sort(key=lambda item: item.confidence, reverse=True)
        result.matches = scored_matches
        return result

    def search_person(
        self,
        db: DbReadBase,
        person_handle: PersonHandle,
        provider_ids: list[str] | None = None,
        min_confidence: float = 25.0,
        max_results_per_provider: int = 5,
        cancel_event: threading.Event | None = None,
    ) -> PersonSearchResult:
        """
        Analyze a person in ``db`` and search external open databases for hints.

        :param db: Open Gramps database instance.
        :type db: DbReadBase
        :param person_handle: Handle of the target person.
        :type person_handle: PersonHandle
        :param provider_ids: Optional list of provider IDs to query.
        :type provider_ids: list[str] | None
        :param min_confidence: Minimum match score ``[0, 100]`` to return.
        :type min_confidence: float
        :param max_results_per_provider: Maximum raw matches fetched per provider.
        :type max_results_per_provider: int
        :param cancel_event: Optional threading event to cancel search.
        :type cancel_event: threading.Event | None
        :returns: Aggregated ``PersonSearchResult`` for the person.
        :rtype: PersonSearchResult
        :raises HandleError: If ``person_handle`` does not exist in ``db``.
        """
        person = db.get_person_from_handle(person_handle)
        if person is None:
            raise HandleError(_("Invalid person handle: %s") % person_handle)
        query = self.analyzer.analyze_person(db, person)
        return self.search_query(
            query,
            provider_ids=provider_ids,
            min_confidence=min_confidence,
            max_results_per_provider=max_results_per_provider,
            cancel_event=cancel_event,
        )

    def search_tree(
        self,
        db: DbReadBase,
        person_handles: list[PersonHandle] | None = None,
        provider_ids: list[str] | None = None,
        skip_living: bool = False,
        min_confidence: float = 30.0,
        max_results_per_provider: int = 5,
        max_people: int = 25,
        required_missing: set[MissingField] | None = None,
        progress_cb: Callable[[int, int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[PersonSearchResult]:
        """
        Scan incomplete people in the tree and search open databases for matches.

        :param db: Open Gramps database instance.
        :type db: DbReadBase
        :param person_handles: Optional subset of handles; scans entire tree if ``None``.
        :type person_handles: list[PersonHandle] | None
        :param provider_ids: Optional list of provider IDs to query.
        :type provider_ids: list[str] | None
        :param skip_living: Skip people considered probably alive when ``True``.
        :type skip_living: bool
        :param min_confidence: Minimum match score ``[0, 100]`` to include.
        :type min_confidence: float
        :param max_results_per_provider: Maximum raw matches fetched per provider.
        :type max_results_per_provider: int
        :param max_people: Maximum number of incomplete people to search.
        :type max_people: int
        :param required_missing: Optional filter of missing field types.
        :type required_missing: set[MissingField] | None
        :param progress_cb: Optional callback ``(current_index, total, person_name)``.
        :type progress_cb: Callable[[int, int, str], None] | None
        :param cancel_event: Optional threading event to cancel scanning early.
        :type cancel_event: threading.Event | None
        :returns: List of ``PersonSearchResult`` objects for scanned people.
        :rtype: list[PersonSearchResult]
        """
        queries = self.analyzer.find_incomplete_people(
            db,
            person_handles=person_handles,
            skip_living=skip_living,
            required_missing=required_missing,
        )
        limited_queries = queries[: max(0, max_people)]
        total = len(limited_queries)
        results: list[PersonSearchResult] = []

        for idx, query in enumerate(limited_queries, start=1):
            if cancel_event is not None and cancel_event.is_set():
                break
            if progress_cb is not None:
                progress_cb(idx, total, query.full_name)
            person_res = self.search_query(
                query,
                provider_ids=provider_ids,
                min_confidence=min_confidence,
                max_results_per_provider=max_results_per_provider,
                cancel_event=cancel_event,
            )
            results.append(person_res)

        return results
