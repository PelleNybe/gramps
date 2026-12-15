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
Abstract base interface and registry for open genealogy search providers.
"""

# ------------------------
# Python modules
# ------------------------
from abc import ABC, abstractmethod

# ------------------------
# Gramps specific
# ------------------------
from ..http_client import HttpClient
from ..models import PersonQuery, RecordMatch


def split_full_name(full_name: str) -> tuple[str, str]:
    """
    Split a display name into ``(given_name, surname)``.

    :param full_name: Full personal name string.
    :type full_name: str
    :returns: Two-tuple of given name(s) and surname.
    :rtype: tuple[str, str]
    """
    parts = [part for part in (full_name or "").strip().split() if part]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


# ------------------------------------------------------------
#
# SearchProvider
#
# ------------------------------------------------------------
class SearchProvider(ABC):
    """
    Base class for external open genealogy and archive search providers.
    """

    provider_id: str = ""
    name: str = ""
    description: str = ""
    region: str = ""
    supports_relatives: bool = False
    homepage_url: str = ""

    def __init__(self, http_client: HttpClient | None = None) -> None:
        """
        Initialize the provider with an HTTP client instance.

        :param http_client: Shared HTTP client, or ``None`` to create a default one.
        :type http_client: HttpClient | None
        """
        self.http_client = http_client if http_client is not None else HttpClient()

    @abstractmethod
    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        """
        Search this external database for records matching ``query``.

        :param query: Query profile for the person in Gramps.
        :type query: PersonQuery
        :param max_results: Maximum number of candidate records to return.
        :type max_results: int
        :returns: List of candidate ``RecordMatch`` results.
        :rtype: list[RecordMatch]
        """


# ------------------------------------------------------------
#
# ProviderRegistry
#
# ------------------------------------------------------------
class ProviderRegistry:
    """
    Registry holding active ``SearchProvider`` implementations.
    """

    def __init__(self) -> None:
        """
        Initialize an empty ProviderRegistry.
        """
        self._providers: dict[str, SearchProvider] = {}

    def register(self, provider: SearchProvider) -> None:
        """
        Register or replace a provider by its ``provider_id``.

        :param provider: Provider instance to register.
        :type provider: SearchProvider
        :raises ValueError: If ``provider.provider_id`` is empty.
        """
        if not provider.provider_id:
            raise ValueError("Provider must define a non-empty provider_id")
        self._providers[provider.provider_id] = provider

    def unregister(self, provider_id: str) -> None:
        """
        Remove a provider from the registry if present.

        :param provider_id: Identifier of the provider to remove.
        :type provider_id: str
        """
        self._providers.pop(provider_id, None)

    def get(self, provider_id: str) -> SearchProvider | None:
        """
        Return the registered provider matching ``provider_id``, or ``None``.

        :param provider_id: Unique provider identifier.
        :type provider_id: str
        :returns: Registered ``SearchProvider`` or ``None``.
        :rtype: SearchProvider | None
        """
        return self._providers.get(provider_id)

    def list_providers(self) -> list[SearchProvider]:
        """
        Return all registered providers in registration order.

        :returns: List of registered providers.
        :rtype: list[SearchProvider]
        """
        return list(self._providers.values())
