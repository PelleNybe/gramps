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
Unit tests for ``gramps.gen.recordsearch`` missing-info analysis, scoring,
open-database providers, search engine orchestration, and match application.
"""

# ------------------------
# Python modules
# ------------------------
import io
import json
import threading
import unittest
import urllib.error
import urllib.parse

# ------------------------
# Gramps modules
# ------------------------
from gramps.gen.db import DbTxn
from gramps.gen.db.utils import make_database
from gramps.gen.lib import (
    Date,
    Event,
    EventRef,
    EventRoleType,
    EventType,
    Person,
    Place,
    PlaceName,
    Surname,
)
from gramps.gen.recordsearch import (
    FieldSuggestion,
    HttpClient,
    KSamsokProvider,
    MatchApplier,
    MissingField,
    MissingInfoAnalyzer,
    OpenArchProvider,
    PersonQuery,
    ProviderRegistry,
    RecordMatch,
    RecordSearchEngine,
    RecordSearchHttpError,
    RelationKind,
    RelativeSuggestion,
    RiksarkivetProvider,
    SearchProvider,
    WikidataProvider,
    WikiTreeProvider,
    build_field_suggestions,
    extract_year,
    filter_new_relatives,
    get_default_registry,
    normalize_name,
    score_match,
)
from gramps.gen.types import PersonGrampsID, PersonHandle


def _make_memory_db():
    """
    Create and return a fresh in-memory SQLite Gramps database.
    """
    db = make_database("sqlite")
    db.load(":memory:")
    return db


def _add_person(
    db,
    given: str,
    surname: str,
    gender: int = Person.MALE,
    birth_year: int | None = None,
    birth_place_str: str | None = None,
    death_year: int | None = None,
):
    """
    Helper to populate a Person with optional birth and death events.
    """
    with DbTxn("Add test person", db) as trans:
        person = Person()
        person.set_gender(gender)
        pname = person.get_primary_name()
        pname.set_first_name(given)
        if surname:
            surn = Surname()
            surn.set_surname(surname)
            pname.set_surname_list([surn])
        person.set_primary_name(pname)

        if birth_year is not None or birth_place_str is not None:
            bevent = Event()
            bevent.set_type(EventType(EventType.BIRTH))
            if birth_year is not None:
                bdate = Date()
                bdate.set_yr_mon_day(birth_year, 0, 0)
                bevent.set_date_object(bdate)
            if birth_place_str:
                place = Place()
                place.set_title(birth_place_str)
                pname_obj = PlaceName()
                pname_obj.set_value(birth_place_str)
                place.set_name(pname_obj)
                phandle = db.add_place(place, trans)
                bevent.set_place_handle(phandle)
            bhandle = db.add_event(bevent, trans)
            bref = EventRef()
            bref.set_reference_handle(bhandle)
            bref.set_role(EventRoleType(EventRoleType.PRIMARY))
            person.set_birth_ref(bref)

        if death_year is not None:
            devent = Event()
            devent.set_type(EventType(EventType.DEATH))
            ddate = Date()
            ddate.set_yr_mon_day(death_year, 0, 0)
            devent.set_date_object(ddate)
            dhandle = db.add_event(devent, trans)
            dref = EventRef()
            dref.set_reference_handle(dhandle)
            dref.set_role(EventRoleType(EventRoleType.PRIMARY))
            person.set_death_ref(dref)

        return PersonHandle(db.add_person(person, trans))


class _FakeHttpResponse:
    """
    Minimal file-like HTTP response returning pre-encoded JSON bytes.
    """

    def __init__(self, payload: object) -> None:
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.read()


class _FakeRouterOpener:
    """
    Injectable urllib opener routing requests based on URL/query predicates.
    """

    def __init__(self, routes: list[tuple]) -> None:
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, request, _timeout: float):
        url = request.full_url
        self.calls.append(url)
        for matcher, response_or_exc in self.routes:
            if matcher(url):
                if isinstance(response_or_exc, Exception):
                    raise response_or_exc
                return _FakeHttpResponse(response_or_exc)
        return _FakeHttpResponse({})


# ------------------------------------------------------------
#
# AnalyzerAndScoringTests
#
# ------------------------------------------------------------
class AnalyzerAndScoringTests(unittest.TestCase):
    """
    Tests for ``MissingInfoAnalyzer`` and scoring/normalization helpers.
    """

    def setUp(self) -> None:
        self.db = _make_memory_db()
        self.analyzer = MissingInfoAnalyzer()

    def tearDown(self) -> None:
        self.db.close()

    def test_analyze_detects_missing_fields_and_skip_living_option(self) -> None:
        """
        Analyzer should identify missing fields and honor ``skip_living=False``.
        """
        old_handle = _add_person(
            self.db,
            "Johan",
            "Andersson",
            gender=Person.MALE,
            birth_year=1850,
            birth_place_str="Uppsala",
        )
        young_handle = _add_person(
            self.db,
            "Anna",
            "Svensson",
            gender=Person.FEMALE,
            birth_year=1995,
        )

        old_person = self.db.get_person_from_handle(old_handle)
        query = self.analyzer.analyze_person(self.db, old_person)
        self.assertEqual(query.full_name, "Johan Andersson")
        self.assertEqual(query.birth_year, 1850)
        self.assertIn(MissingField.DEATH_DATE, query.missing_fields)
        self.assertIn(MissingField.PARENTS, query.missing_fields)
        self.assertNotIn(MissingField.BIRTH_DATE, query.missing_fields)
        self.assertNotIn(MissingField.BIRTH_PLACE, query.missing_fields)

        all_queries = self.analyzer.find_incomplete_people(self.db, skip_living=False)
        all_handles = {q.person_handle for q in all_queries}
        self.assertIn(old_handle, all_handles)
        self.assertIn(young_handle, all_handles)

        deceased_only = self.analyzer.find_incomplete_people(self.db, skip_living=True)
        dec_handles = {q.person_handle for q in deceased_only}
        self.assertIn(old_handle, dec_handles)
        self.assertNotIn(young_handle, dec_handles)

    def test_swedish_normalization_and_match_scoring(self) -> None:
        """
        Scoring should reward Swedish name variants, matching years, and places.
        """
        self.assertEqual(normalize_name("Åsa Lindström"), "asa lindstrom")
        self.assertEqual(extract_year("ca 1882-04-12"), 1882)
        self.assertIsNone(extract_year("unknown"))

        query = PersonQuery(
            person_handle=PersonHandle("p1"),
            gramps_id=PersonGrampsID("I0001"),
            given_name="Carl Johan",
            surname="Carlsson",
            full_name="Carl Johan Carlsson",
            gender=Person.MALE,
            birth_year=1864,
            birth_date="1864",
            birth_place="Skövde, Skaraborg",
            death_year=None,
            death_date=None,
            death_place=None,
            father_name=None,
            mother_name=None,
            spouse_names=[],
            existing_relative_keys={"per eriksson"},
            missing_fields=[
                MissingField.DEATH_DATE,
                MissingField.DEATH_PLACE,
                MissingField.PARENTS,
            ],
        )

        good_match = RecordMatch(
            provider_id="wikitree",
            provider_name="WikiTree",
            external_id="Karlsson-10",
            title="Karl Johan Karlsson",
            full_name="Karl Johan Karlsson",
            given_name="Karl Johan",
            surname="Karlsson",
            gender=Person.MALE,
            birth_date="1864-03-11",
            birth_place="Skövde, Sweden",
            death_date="1932-01-05",
            death_place="Göteborg",
            relative_suggestions=[
                RelativeSuggestion(
                    relation=RelationKind.FATHER,
                    given_name="Karl",
                    surname="Magnusson",
                    full_name="Karl Magnusson",
                    gender=Person.MALE,
                ),
                RelativeSuggestion(
                    relation=RelationKind.SIBLING,
                    given_name="Per",
                    surname="Eriksson",
                    full_name="Per Eriksson",
                    gender=Person.MALE,
                ),
            ],
        )
        bad_match = RecordMatch(
            provider_id="wikitree",
            provider_name="WikiTree",
            external_id="Other-1",
            title="Anna Maria Olsson",
            full_name="Anna Maria Olsson",
            given_name="Anna Maria",
            surname="Olsson",
            gender=Person.FEMALE,
            birth_date="1920",
        )

        good_score = score_match(query, good_match)
        bad_score = score_match(query, bad_match)
        self.assertGreaterEqual(good_score, 80.0)
        self.assertLess(bad_score, 20.0)

        suggestions = build_field_suggestions(query, good_match)
        sug_fields = {s.field for s in suggestions}
        self.assertEqual(
            sug_fields, {MissingField.DEATH_DATE, MissingField.DEATH_PLACE}
        )

        new_rels = filter_new_relatives(query, good_match.relative_suggestions)
        self.assertEqual([r.full_name for r in new_rels], ["Karl Magnusson"])


# ------------------------------------------------------------
#
# ProvidersTests
#
# ------------------------------------------------------------
class ProvidersTests(unittest.TestCase):
    """
    Tests for all five open database providers using mocked JSON payloads.
    """

    def _sample_query(self) -> PersonQuery:
        return PersonQuery(
            person_handle=PersonHandle("p1"),
            gramps_id=PersonGrampsID("I0001"),
            given_name="Selma",
            surname="Lagerlöf",
            full_name="Selma Lagerlöf",
            gender=Person.FEMALE,
            birth_year=1858,
            birth_date="1858-11-20",
            birth_place="Mårbacka",
            death_year=None,
            death_date=None,
            death_place=None,
            father_name=None,
            mother_name=None,
            spouse_names=[],
            existing_relative_keys=set(),
            missing_fields=[
                MissingField.DEATH_DATE,
                MissingField.DEATH_PLACE,
                MissingField.PARENTS,
            ],
        )

    def test_riksarkivet_provider(self) -> None:
        """
        Riksarkivet provider should parse record items and links cleanly.
        """
        opener = _FakeRouterOpener(
            [
                (
                    lambda url: "data.riksarkivet.se" in url,
                    {
                        "items": [
                            {
                                "id": "RA-123",
                                "caption": "Selma Lagerlöf",
                                "metadata": {
                                    "personName": "Selma Lagerlöf",
                                    "birthDate": "1858-11-20",
                                    "parish": "Östra Ämtervik",
                                    "deathDate": "1940-03-16",
                                    "archive": "Folkräkning 1890",
                                },
                                "_links": {
                                    "html": {
                                        "href": "https://sok.riksarkivet.se/RA-123"
                                    }
                                },
                            }
                        ]
                    },
                )
            ]
        )
        provider = RiksarkivetProvider(HttpClient(opener=opener))
        matches = provider.search(self._sample_query(), max_results=5)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].external_id, "RA-123")
        self.assertEqual(matches[0].death_date, "1940-03-16")
        self.assertEqual(matches[0].birth_place, "Östra Ämtervik")
        self.assertEqual(matches[0].source_url, "https://sok.riksarkivet.se/RA-123")

    def test_wikitree_provider_parses_person_and_relatives(self) -> None:
        """
        WikiTree provider should combine searchPerson and getRelatives calls.
        """
        opener = _FakeRouterOpener(
            [
                (
                    lambda url: "action=searchPerson" in url,
                    [
                        {
                            "matches": [
                                {
                                    "Id": 1001,
                                    "Name": "Lagerlof-1",
                                    "FirstName": "Selma",
                                    "LastNameAtBirth": "Lagerlöf",
                                    "BirthDate": "1858-11-20",
                                    "DeathDate": "1940-03-16",
                                    "BirthLocation": "Östra Ämtervik, Sweden",
                                    "DeathLocation": "Mårbacka, Sweden",
                                    "Gender": "Female",
                                }
                            ]
                        }
                    ],
                ),
                (
                    lambda url: "action=getRelatives" in url,
                    [
                        {
                            "items": [
                                {
                                    "key": "Lagerlof-1",
                                    "person": {
                                        "Name": "Lagerlof-1",
                                        "Parents": {
                                            "2001": {
                                                "Id": 2001,
                                                "Name": "Lagerlof-2",
                                                "FirstName": "Erik Gustaf",
                                                "LastNameAtBirth": "Lagerlöf",
                                                "BirthDate": "1819-00-00",
                                                "Gender": "Male",
                                            }
                                        },
                                        "Spouses": [],
                                        "Children": [],
                                        "Siblings": {
                                            "2002": {
                                                "Id": 2002,
                                                "Name": "Lagerlof-3",
                                                "FirstName": "Gerda",
                                                "LastNameAtBirth": "Lagerlöf",
                                                "Gender": "Female",
                                            }
                                        },
                                    },
                                }
                            ]
                        }
                    ],
                ),
            ]
        )
        provider = WikiTreeProvider(HttpClient(opener=opener))
        matches = provider.search(self._sample_query(), max_results=5)
        self.assertEqual(len(matches), 1)
        m = matches[0]
        self.assertEqual(m.death_date, "1940-03-16")
        self.assertEqual(m.death_place, "Mårbacka, Sweden")
        self.assertEqual(len(m.relative_suggestions), 2)
        rels = {r.relation: r for r in m.relative_suggestions}
        self.assertIn(RelationKind.FATHER, rels)
        self.assertEqual(rels[RelationKind.FATHER].birth_date, "1819")
        self.assertIn(RelationKind.SIBLING, rels)

    def test_wikidata_provider_parses_claims_and_relatives(self) -> None:
        """
        Wikidata provider should filter humans and resolve place/relative labels.
        """
        opener = _FakeRouterOpener(
            [
                (
                    lambda url: "action=wbsearchentities" in url,
                    {"search": [{"id": "Q44519"}]},
                ),
                (
                    lambda url: "ids=Q44519" in urllib.parse.unquote(url),
                    {
                        "entities": {
                            "Q44519": {
                                "labels": {"sv": {"value": "Selma Lagerlöf"}},
                                "descriptions": {"sv": {"value": "svensk författare"}},
                                "claims": {
                                    "P31": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {"value": {"id": "Q5"}}
                                            }
                                        }
                                    ],
                                    "P21": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {
                                                    "value": {"id": "Q6581072"}
                                                }
                                            }
                                        }
                                    ],
                                    "P569": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {
                                                    "value": {
                                                        "time": "+1858-11-20T00:00:00Z",
                                                        "precision": 11,
                                                    }
                                                }
                                            }
                                        }
                                    ],
                                    "P570": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {
                                                    "value": {
                                                        "time": "+1940-03-16T00:00:00Z",
                                                        "precision": 11,
                                                    }
                                                }
                                            }
                                        }
                                    ],
                                    "P20": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {"value": {"id": "Q1754"}}
                                            }
                                        }
                                    ],
                                    "P25": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {"value": {"id": "Q999"}}
                                            }
                                        }
                                    ],
                                },
                            }
                        }
                    },
                ),
                (
                    lambda url: "action=wbgetentities" in url,
                    {
                        "entities": {
                            "Q1754": {"labels": {"sv": {"value": "Sunne"}}},
                            "Q999": {
                                "labels": {"sv": {"value": "Louise Wallroth"}},
                                "claims": {
                                    "P21": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {
                                                    "value": {"id": "Q6581072"}
                                                }
                                            }
                                        }
                                    ]
                                },
                            },
                        }
                    },
                ),
            ]
        )
        provider = WikidataProvider(HttpClient(opener=opener))
        matches = provider.search(self._sample_query(), max_results=5)
        self.assertEqual(len(matches), 1)
        m = matches[0]
        self.assertEqual(m.death_date, "1940-03-16")
        self.assertEqual(m.death_place, "Sunne")
        self.assertEqual(len(m.relative_suggestions), 1)
        self.assertEqual(m.relative_suggestions[0].relation, RelationKind.MOTHER)
        self.assertEqual(m.relative_suggestions[0].full_name, "Louise Wallroth")

    def test_openarch_and_ksamsok_providers(self) -> None:
        """
        OpenArchives and K-samsök providers should map JSON payloads properly.
        """
        opener = _FakeRouterOpener(
            [
                (
                    lambda url: "api.openarchieven.nl" in url,
                    {
                        "response": {
                            "docs": [
                                {
                                    "id": "oa-1",
                                    "person": {
                                        "name": "Selma Lagerlöf",
                                        "firstname": "Selma",
                                        "lastname": "Lagerlöf",
                                        "gender": "female",
                                    },
                                    "event": {
                                        "type": "Death",
                                        "date": "1940-03-16",
                                        "place": "Sunne",
                                    },
                                    "source": {
                                        "archive": "Nordic Register",
                                        "type": "Civil",
                                    },
                                    "url": "https://www.openarchieven.nl/oa-1",
                                }
                            ]
                        }
                    },
                ),
                (
                    lambda url: "kulturarvsdata.se" in url,
                    {
                        "result": {
                            "records": [
                                {
                                    "record": {
                                        "pres:item": {
                                            "pres:id": "raa/kmb/1",
                                            "pres:itemLabel": "Selma Lagerlöf",
                                            "pres:description": "Författare 1858",
                                            "pres:placeLabel": "Mårbacka",
                                            "pres:timeLabel": "1858",
                                            "pres:organization": "Värmlands museum",
                                        }
                                    }
                                }
                            ]
                        }
                    },
                ),
            ]
        )
        client = HttpClient(opener=opener)
        oa = OpenArchProvider(client)
        ks = KSamsokProvider(client)

        oa_matches = oa.search(self._sample_query())
        self.assertEqual(len(oa_matches), 1)
        self.assertEqual(oa_matches[0].death_date, "1940-03-16")
        self.assertEqual(oa_matches[0].death_place, "Sunne")

        ks_matches = ks.search(self._sample_query())
        self.assertEqual(len(ks_matches), 1)
        self.assertEqual(ks_matches[0].birth_place, "Mårbacka")
        self.assertIn("kringla.nu", ks_matches[0].source_url)

    def test_http_client_caches_and_raises_on_network_error(self) -> None:
        """
        HttpClient should cache repeated GETs and wrap network errors.
        """
        opener = _FakeRouterOpener(
            [
                (lambda url: "ok" in url, {"status": "ok"}),
                (
                    lambda url: "fail" in url,
                    urllib.error.URLError("connection refused"),
                ),
            ]
        )
        client = HttpClient(opener=opener)
        first = client.fetch_json("https://example.org/ok", params={"q": "a"})
        second = client.fetch_json("https://example.org/ok", params={"q": "a"})
        self.assertEqual(first, {"status": "ok"})
        self.assertEqual(second, {"status": "ok"})
        self.assertEqual(len(opener.calls), 1)

        with self.assertRaises(RecordSearchHttpError):
            client.fetch_json("https://example.org/fail")


# ------------------------------------------------------------
#
# EngineAndApplierTests
#
# ------------------------------------------------------------
class EngineAndApplierTests(unittest.TestCase):
    """
    Tests for ``RecordSearchEngine`` orchestration and ``MatchApplier`` DB writes.
    """

    def setUp(self) -> None:
        self.db = _make_memory_db()

    def tearDown(self) -> None:
        self.db.close()

    def test_engine_aggregates_isolates_errors_and_sorts(self) -> None:
        """
        Engine should isolate failing providers and sort surviving matches.
        """
        person_handle = _add_person(
            self.db,
            "Lars",
            "Bergström",
            gender=Person.MALE,
            birth_year=1870,
        )

        class _GoodProvider(SearchProvider):
            provider_id = "good"
            name = "Good DB"

            def search(self, query, max_results=5):
                return [
                    RecordMatch(
                        provider_id="good",
                        provider_name="Good DB",
                        external_id="g1",
                        title="Lars Bergström",
                        full_name="Lars Bergström",
                        given_name="Lars",
                        surname="Bergström",
                        gender=Person.MALE,
                        birth_date="1870-02-01",
                        death_date="1945-06-10",
                        death_place="Malmö",
                        source_url="https://example.org/g1",
                        source_title="Good Archive",
                    )
                ]

        class _FailingProvider(SearchProvider):
            provider_id = "broken"
            name = "Broken DB"

            def search(self, query, max_results=5):
                raise RecordSearchHttpError("timeout")

        registry = ProviderRegistry()
        registry.register(_GoodProvider())
        registry.register(_FailingProvider())
        engine = RecordSearchEngine(registry=registry)

        res = engine.search_person(self.db, person_handle, min_confidence=40.0)
        self.assertEqual(len(res.errors), 1)
        self.assertEqual(len(res.matches), 1)
        self.assertGreaterEqual(res.matches[0].confidence, 70.0)
        self.assertTrue(
            any(
                fs.field == MissingField.DEATH_DATE
                for fs in res.matches[0].field_suggestions
            )
        )

        # Cancellation should short-circuit tree search
        cancel = threading.Event()
        cancel.set()
        cancelled_results = engine.search_tree(self.db, cancel_event=cancel)
        self.assertEqual(cancelled_results, [])

    def test_default_registry_contains_all_five_providers(self) -> None:
        """
        Default registry should register all five configured open databases.
        """
        registry = get_default_registry()
        ids = {prov.provider_id for prov in registry.list_providers()}
        self.assertEqual(
            ids, {"riksarkivet", "wikitree", "wikidata", "openarch", "ksamsok"}
        )

    def test_match_applier_updates_facts_relatives_and_citations(self) -> None:
        """
        MatchApplier should write missing fields, family links, and citations.
        """
        person_handle = _add_person(
            self.db,
            "Karin",
            "Nyman",
            gender=Person.FEMALE,
            birth_year=1880,
        )

        match = RecordMatch(
            provider_id="wikitree",
            provider_name="WikiTree",
            external_id="Nyman-99",
            title="Karin Nyman (Nyman-99)",
            full_name="Karin Nyman",
            given_name="Karin",
            surname="Nyman",
            gender=Person.FEMALE,
            birth_date="1880-04-02",
            birth_place="Linköping",
            death_date="1952-11-18",
            death_place="Norrköping",
            occupation="Lärare",
            source_url="https://www.wikitree.com/wiki/Nyman-99",
            source_title="WikiTree: Nyman-99",
            confidence=92.0,
            field_suggestions=[
                FieldSuggestion(
                    MissingField.BIRTH_PLACE, "Linköping", "Birth place: Linköping"
                ),
                FieldSuggestion(
                    MissingField.DEATH_DATE, "1952-11-18", "Death date: 1952-11-18"
                ),
                FieldSuggestion(
                    MissingField.DEATH_PLACE, "Norrköping", "Death place: Norrköping"
                ),
                FieldSuggestion(
                    MissingField.OCCUPATION, "Lärare", "Occupation: Lärare"
                ),
            ],
            relative_suggestions=[
                RelativeSuggestion(
                    relation=RelationKind.FATHER,
                    given_name="Olof",
                    surname="Nyman",
                    full_name="Olof Nyman",
                    gender=Person.MALE,
                    birth_date="1852",
                ),
                RelativeSuggestion(
                    relation=RelationKind.MOTHER,
                    given_name="Brita",
                    surname="Eklund",
                    full_name="Brita Eklund",
                    gender=Person.FEMALE,
                ),
                RelativeSuggestion(
                    relation=RelationKind.SPOUSE,
                    given_name="Sven",
                    surname="Ek",
                    full_name="Sven Ek",
                    gender=Person.MALE,
                ),
                RelativeSuggestion(
                    relation=RelationKind.CHILD,
                    given_name="Elsa",
                    surname="Ek",
                    full_name="Elsa Ek",
                    gender=Person.FEMALE,
                ),
                RelativeSuggestion(
                    relation=RelationKind.SIBLING,
                    given_name="Nils",
                    surname="Nyman",
                    full_name="Nils Nyman",
                    gender=Person.MALE,
                ),
            ],
        )

        applier = MatchApplier()
        apply_res = applier.apply_match(self.db, person_handle, match)
        self.assertEqual(apply_res.updated_fields, 4)
        self.assertEqual(len(apply_res.added_relatives), 5)
        self.assertIsNotNone(apply_res.citation_handle)

        updated = self.db.get_person_from_handle(person_handle)
        self.assertIn(apply_res.citation_handle, updated.get_citation_list())

        # Verify birth place & death date/place were written
        bref = updated.get_birth_ref()
        self.assertIsNotNone(bref)
        bevent = self.db.get_event_from_handle(bref.ref)
        bplace = self.db.get_place_from_handle(bevent.get_place_handle())
        self.assertEqual(bplace.get_title(), "Linköping")

        dref = updated.get_death_ref()
        self.assertIsNotNone(dref)
        devent = self.db.get_event_from_handle(dref.ref)
        self.assertEqual(devent.get_date_object().get_year(), 1952)

        # Verify parent family has father, mother, and sibling + child family
        parent_fams = updated.get_parent_family_handle_list()
        self.assertEqual(len(parent_fams), 1)
        pfam = self.db.get_family_from_handle(parent_fams[0])
        self.assertIsNotNone(pfam.get_father_handle())
        self.assertIsNotNone(pfam.get_mother_handle())
        self.assertEqual(len(pfam.get_child_ref_list()), 2)

        own_fams = updated.get_family_handle_list()
        self.assertEqual(len(own_fams), 1)
        ofam = self.db.get_family_from_handle(own_fams[0])
        self.assertIsNotNone(ofam.get_father_handle())
        self.assertEqual(len(ofam.get_child_ref_list()), 1)

        # Verify MissingInfoAnalyzer now recognizes the added information
        new_query = MissingInfoAnalyzer().analyze_person(self.db, updated)
        self.assertNotIn(MissingField.BIRTH_PLACE, new_query.missing_fields)
        self.assertNotIn(MissingField.DEATH_DATE, new_query.missing_fields)
        self.assertNotIn(MissingField.DEATH_PLACE, new_query.missing_fields)
        self.assertNotIn(MissingField.PARENTS, new_query.missing_fields)
        self.assertNotIn(MissingField.SPOUSE, new_query.missing_fields)
        self.assertNotIn(MissingField.CHILDREN, new_query.missing_fields)
        self.assertNotIn(MissingField.OCCUPATION, new_query.missing_fields)


if __name__ == "__main__":
    unittest.main()
