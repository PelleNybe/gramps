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
Lightweight HTTP JSON client with caching for external genealogy APIs.
"""

# ------------------------
# Python modules
# ------------------------
from collections import OrderedDict
import json
import logging
import threading
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale

_ = glocale.translation.gettext

LOG = logging.getLogger(__name__)

_DEFAULT_USER_AGENT = "Gramps-RecordSearch/1.0 (https://gramps-project.org)"


# ------------------------------------------------------------
#
# RecordSearchHttpError
#
# ------------------------------------------------------------
class RecordSearchHttpError(Exception):
    """
    Raised when an HTTP request or JSON response parsing fails.
    """

    def __init__(self, value: str) -> None:
        """
        Create a RecordSearchHttpError instance.

        :param value: Error description message.
        :type value: str
        """
        super().__init__(value)
        self.value = value

    def __str__(self) -> str:
        """
        Return the error message string.

        :returns: Error description.
        :rtype: str
        """
        return self.value


# ------------------------------------------------------------
#
# HttpClient
#
# ------------------------------------------------------------
class HttpClient:
    """
    Thread-safe JSON HTTP client with a bounded in-memory response cache.
    """

    def __init__(
        self,
        timeout: float = 12.0,
        max_cache_entries: int = 256,
        opener: Callable[[urllib.request.Request, float], Any] | None = None,
    ) -> None:
        """
        Initialize an HttpClient instance.

        :param timeout: Default request timeout in seconds.
        :type timeout: float
        :param max_cache_entries: Maximum number of cached GET responses.
        :type max_cache_entries: int
        :param opener: Optional request opener callable for testing.
        :type opener: Callable[[urllib.request.Request, float], Any] | None
        """
        self._timeout = timeout
        self._max_cache_entries = max(0, max_cache_entries)
        self._opener = opener
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[str, tuple[tuple[str, str], ...]], Any] = (
            OrderedDict()
        )

    def clear_cache(self) -> None:
        """
        Clear all cached HTTP JSON responses.
        """
        with self._lock:
            self._cache.clear()

    def fetch_json(
        self,
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        """
        Perform an HTTP GET request and parse the JSON response body.

        :param url: Base endpoint URL.
        :type url: str
        :param params: Optional query string parameters.
        :type params: dict[str, str] | None
        :param headers: Optional HTTP headers to include.
        :type headers: dict[str, str] | None
        :param timeout: Optional per-request timeout override in seconds.
        :type timeout: float | None
        :returns: Decoded JSON payload.
        :rtype: Any
        :raises RecordSearchHttpError: If the request or JSON decoding fails.
        """
        sorted_params = tuple(sorted((params or {}).items()))
        cache_key = (url, sorted_params)

        if self._max_cache_entries > 0:
            with self._lock:
                if cache_key in self._cache:
                    self._cache.move_to_end(cache_key)
                    return self._cache[cache_key]

        full_url = url
        if sorted_params:
            query_str = urllib.parse.urlencode(sorted_params)
            separator = "&" if "?" in url else "?"
            full_url = f"{url}{separator}{query_str}"

        req_headers = {
            "User-Agent": _DEFAULT_USER_AGENT,
            "Accept": "application/json",
        }
        if headers:
            req_headers.update(headers)

        request = urllib.request.Request(full_url, headers=req_headers, method="GET")
        effective_timeout = self._timeout if timeout is None else timeout

        try:
            if self._opener is not None:
                response = self._opener(request, effective_timeout)
                raw_bytes = response.read()
            else:
                with urllib.request.urlopen(
                    request, timeout=effective_timeout
                ) as response:
                    raw_bytes = response.read()
        except urllib.error.HTTPError as err:
            raise RecordSearchHttpError(
                _("HTTP error %(code)s from %(url)s") % {"code": err.code, "url": url}
            ) from err
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise RecordSearchHttpError(
                _("Network error contacting %(url)s: %(error)s")
                % {"url": url, "error": str(err)}
            ) from err

        try:
            text = (
                raw_bytes.decode("utf-8")
                if isinstance(raw_bytes, (bytes, bytearray))
                else str(raw_bytes)
            )
            payload = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise RecordSearchHttpError(
                _("Invalid JSON response from %(url)s: %(error)s")
                % {"url": url, "error": str(err)}
            ) from err

        if self._max_cache_entries > 0:
            with self._lock:
                self._cache[cache_key] = payload
                self._cache.move_to_end(cache_key)
                while len(self._cache) > self._max_cache_entries:
                    self._cache.popitem(last=False)

        return payload
