# Open Database Record Search & Missing-Info Finder

Developed by **[PelleNybe](https://github.com/PelleNybe)** for **Gramps 6.1 (PelleNybe Edition)**.

## Overview

The `gramps.gen.recordsearch` package adds automated missing-information detection and open-database record/relative discovery directly inside Gramps, inspired by commercial hint workflows while using only **open, free Swedish and international genealogy APIs**.

It integrates cleanly into Gramps in three layers:

1. **Core Engine (`gramps/gen/recordsearch/`)** — self-contained `gen` module with zero `gui` or `plugins` dependencies.
2. **Whole-Tree Tool (`gramps/plugins/tool/recordsearch.py`)** — registered under **Tools → Analysis and Exploration → Open Database Record Search**.
3. **Person Gramplet (`gramps/plugins/gramplet/recordsearchgramplet.py`)** — registered as **Record Hints** for the active person (`navtypes=["Person"]`).

## Built-in Open Database Providers

| ID | Provider | Region | Endpoint | Relative Discovery |
| :--- | :--- | :--- | :--- | :--- |
| `riksarkivet` | Riksarkivet | Sweden | `https://data.riksarkivet.se/api/records` | — |
| `wikitree` | WikiTree | International | `https://api.wikitree.com/api.php` | Father, Mother, Spouse, Child, Sibling |
| `wikidata` | Wikidata | International / SE | `https://www.wikidata.org/w/api.php` | Father, Mother, Spouse, Child, Sibling |
| `openarch` | OpenArchives | Europe | `https://api.openarchieven.nl/1.1/records/search.json` | — |
| `ksamsok` | K-samsök / SOCH | Sweden | `https://kulturarvsdata.se/ksamsok/api` | — |

## Architecture & Data Flow

### 1. Missing-Info Analysis (`MissingInfoAnalyzer`)
`MissingInfoAnalyzer.analyze_person()` inspects each `Person` for missing:
- `BIRTH_DATE`, `BIRTH_PLACE`
- `DEATH_DATE`, `DEATH_PLACE`
- `BURIAL_DATE`, `BURIAL_PLACE`
- `OCCUPATION`
- `PARENTS`, `SPOUSE`, `CHILDREN`

By default, `find_incomplete_people(..., skip_living=False)` searches all people in the database regardless of estimated living status; users can optionally toggle **Skip probably living people** in the UI (`probably_alive()`).

### 2. Scoring & Swedish Normalization (`scoring.py`)
`score_match()` computes a `0.0–100.0` confidence percentage combining:
- Normalized name & surname similarity (transliterating `å/ä` → `a`, `ö` → `o`, `æ` → `ae`, `ø` → `o`, plus Swedish phonetic variants such as `Carlsson` ↔ `Karlsson` and `Christina` ↔ `Kristina`)
- Birth year proximity (`+30` exact, `+20` within 2 yrs, `+10` within 5 yrs, `-25` if `>10` yrs apart)
- Death year proximity (`+20` exact, `+12` within 2 yrs, `-20` if `>10` yrs apart)
- Birth/death place token overlap (`+15` max)
- Gender compatibility (`-15` on definite mismatch)
- Corroborating relatives (`+10` when a suggested relative matches an already linked family member)

`filter_new_relatives()` compares returned relatives against `PersonQuery.existing_relative_keys` so already-known parents, siblings, spouses, or children are excluded.

### 3. Safe Transactional Updates (`MatchApplier`)
All selected field updates and new relatives are written inside a single undoable `DbTxn`:
- Finds or creates a `Source` matching the provider name, creates a `Citation` with confidence mapped from the match score (`CONF_HIGH` / `CONF_NORMAL` / `CONF_LOW`), and attaches a `Note` containing the archive URL and snippet.
- Creates or updates `Birth`, `Death`, `Burial`, and `Occupation` `Event` objects and resolves/creates `Place` records.
- Creates new `Person` objects for selected relatives and links them via `Family` and `ChildRef` (updating both `add_parent_family_handle` and `add_family_handle`).
