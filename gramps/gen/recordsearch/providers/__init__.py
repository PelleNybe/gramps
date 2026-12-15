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
Open database provider implementations and default registry factory.
"""

# ------------------------
# Gramps specific
# ------------------------
from ..http_client import HttpClient
from .base import ProviderRegistry, SearchProvider
from .ksamsok import KSamsokProvider
from .openarch import OpenArchProvider
from .riksarkivet import RiksarkivetProvider
from .wikidata import WikidataProvider
from .wikitree import WikiTreeProvider

__all__ = [
    "KSamsokProvider",
    "OpenArchProvider",
    "ProviderRegistry",
    "RiksarkivetProvider",
    "SearchProvider",
    "WikidataProvider",
    "WikiTreeProvider",
    "get_default_registry",
]


def get_default_registry(
    http_client: HttpClient | None = None,
) -> ProviderRegistry:
    """
    Create a ``ProviderRegistry`` populated with all built-in open providers.

    :param http_client: Optional shared ``HttpClient`` used by all providers.
    :type http_client: HttpClient | None
    :returns: Configured ``ProviderRegistry`` instance.
    :rtype: ProviderRegistry
    """
    client = http_client if http_client is not None else HttpClient()
    registry = ProviderRegistry()
    registry.register(RiksarkivetProvider(client))
    registry.register(WikiTreeProvider(client))
    registry.register(WikidataProvider(client))
    registry.register(OpenArchProvider(client))
    registry.register(KSamsokProvider(client))
    return registry
