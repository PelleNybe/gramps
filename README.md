<div align="center">

![Gramps PelleNybe Edition Banner](docs/assets/hero-banner.svg)

<p>
  <a href="https://github.com/PelleNybe"><img src="https://img.shields.io/badge/Developed%20by-PelleNybe-10b981?style=for-the-badge&logo=github&logoColor=white" alt="Developed by PelleNybe" /></a>
  <a href="https://github.com/PelleNybe/gramps"><img src="https://img.shields.io/badge/Base-Gramps%206.1-38bdf8?style=for-the-badge" alt="Based on Gramps 6.1" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B%20%7C%203.14-3776ab?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
  <a href="COPYING"><img src="https://img.shields.io/badge/License-GPL%20v2%2B-f59e0b?style=for-the-badge" alt="GPL v2+" /></a>
  <img src="https://img.shields.io/badge/Open%20Databases-5%20Providers-8b5cf6?style=for-the-badge" alt="5 Open Databases" />
  <img src="https://img.shields.io/badge/mypy-Checked-059669?style=for-the-badge" alt="mypy checked" />
  <img src="https://img.shields.io/badge/Code%20Style-Black-000000?style=for-the-badge" alt="Code style: black" />
</p>

<p>
  <a href="https://github.com/PelleNybe/gramps/actions/workflows/gramps-ci.yml"><img src="https://github.com/PelleNybe/gramps/actions/workflows/gramps-ci.yml/badge.svg?branch=maintenance/gramps61" alt="Gramps CI" /></a>
  <a href="https://hosted.weblate.org/engage/gramps-project"><img src="https://hosted.weblate.org/widgets/gramps-project/-/gramps/svg-badge.svg" alt="Translation status" /></a>
</p>

<h3>
  <a href="#-quick-one-line-installation">Quick Install</a> •
  <a href="#-whats-new-in-pellenybes-edition">New Features</a> •
  <a href="#-deep-dive--guides">Deep-Dive Guides</a> •
  <a href="docs/RECORD_SEARCH.md">Record Search Docs</a> •
  <a href="https://github.com/PelleNybe">PelleNybe on GitHub</a>
</h3>

</div>

> [!NOTE]
> **PelleNybe Edition** — This version of Gramps (`maintenance/gramps61`) is extended and maintained by **[PelleNybe](https://github.com/PelleNybe)** on top of upstream **[The Gramps Project](https://gramps-project.org)** (GPL-2.0-or-later). It brings automated missing-data discovery, Swedish & international open genealogy database search, automatic relative suggestions, updated dependencies, and single-command setup.

![Divider](docs/assets/divider.svg)

## ✨ What's New in PelleNybe's Edition

Unlike commercial platforms that lock record hints and relative discovery behind paid subscriptions, this edition searches **open, free Swedish and international archives & family trees** directly from Gramps — with confidence scoring, preview checkboxes, and automatic source citations.

### 🌍 Integrated Open Genealogy Databases

| Provider | Region | API Endpoint | Finds Vital Facts | Discovers New Relatives | Paywall |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Riksarkivet** | 🇸🇪 Sweden | `data.riksarkivet.se/api/records` | ✅ Birth, Death, Place, Occupation | — | **Free / Open** |
| **WikiTree** | 🌐 International | `api.wikitree.com/api.php` | ✅ Birth, Death, Locations | ✅ Parents, Spouses, Children, Siblings | **Free / Open** |
| **Wikidata** | 🌐 International / SE | `wikidata.org/w/api.php` | ✅ Dates, Places, Occupation | ✅ Father, Mother, Spouse, Child, Sibling | **Free / Open** |
| **OpenArchives** | 🇪🇺 Europe | `api.openarchieven.nl/1.1` | ✅ Civil & Parish Records | — | **Free / Open** |
| **K-samsök / SOCH** | 🇸🇪 Sweden | `kulturarvsdata.se/ksamsok/api` | ✅ Museums & Heritage Records | — | **Free / Open** |

### ⚙️ End-to-End Discovery Pipeline

```mermaid
flowchart LR
    A[("Gramps Family Tree")] --> B["MissingInfoAnalyzer\nDetects missing dates,\nplaces & relatives"]
    B --> C["RecordSearchEngine\nConcurrent query fan-out"]
    C --> D1["Riksarkivet"]
    C --> D2["WikiTree"]
    C --> D3["Wikidata"]
    C --> D4["OpenArchives"]
    C --> D5["K-samsök"]
    D1 & D2 & D3 & D4 & D5 --> E["Swedish-Aware Scoring\nå/ä/ö, Carl/Karl, dates, places"]
    E --> F{"Interactive Review\nTool & Person Gramplet"}
    F -->|User selects facts & relatives| G["MatchApplier\nSingle undoable DbTxn +\nAuto Source, Citation & Note"]
    G --> A
```

### 🚀 Highlights of Contributions by [PelleNybe](https://github.com/PelleNybe)

* **Automated Tree Scanner Tool** ([recordsearch.py](gramps/plugins/tool/recordsearch.py)) — Scans your entire tree under **Tools → Analysis and Exploration → Open Database Record Search**, ranks matches by confidence %, and lets you review and import missing facts & relatives in bulk.
* **Live Person Hints Gramplet** ([recordsearchgramplet.py](gramps/plugins/gramplet/recordsearchgramplet.py)) — Available in the **Person** view as **Record Hints**, showing missing fields at a glance with optional **Auto-search** as you navigate people.
* **Swedish & Nordic Fuzzy Matching** ([scoring.py](gramps/gen/recordsearch/scoring.py)) — Handles `å/ä/ö`, phonetic Swedish patronymic/spelling equivalents (such as `Carlsson` ↔ `Karlsson`), year tolerance, place token overlap, gender checks, and existing-relative deduplication.
* **Safe Database Writes & Auto-Citations** ([applier.py](gramps/gen/recordsearch/applier.py)) — Every approved update runs inside an undoable `DbTxn`, links new relatives with proper `Family` and `ChildRef` records, and automatically attaches `Source`, `Citation`, and `Note` objects with clickable archive URLs.
* **Updated Dependencies & Single-Line Install** — Upgraded [pyproject.toml](pyproject.toml), added [requirements.txt](requirements.txt) & [requirements-dev.txt](requirements-dev.txt) with latest PyPI releases (`orjson>=3.13.0`, `requests>=2.34.2`, `certifi>=2026.11.20`, `Pillow>=13.0.0`, `imagesize>=2.0.1`, `pycountry>=26.2.16`, `mypy>=2.4.1`, `black>=26.12.0`), and pinned GTK 3.0 for modern PyGObject.

![Divider](docs/assets/divider.svg)

## ⚡ Quick One-Line Installation

* **Ubuntu / Debian (system libraries + isolated `.venv` + Gramps + dependencies + desktop/dock icon in one line):**

  ```bash
  sudo apt-get update && sudo apt-get install -y python3-pip python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-pango-1.0 librsvg2-common gettext intltool graphviz python3-icu && python3 -m venv --system-site-packages .venv && .venv/bin/pip install --upgrade -r requirements.txt . && bash scripts/install-desktop-icon.sh
  ```

  After installation, search for **Gramps** in your app launcher to pin it to the dock, or run `gramps` (or `.venv/bin/gramps`) in the terminal.

* **Python dependencies, Gramps & desktop icon only (PEP 668-safe `.venv` when GTK system packages are already installed):**

  ```bash
  python3 -m venv --system-site-packages .venv && .venv/bin/pip install --upgrade -r requirements.txt . && bash scripts/install-desktop-icon.sh
  ```

* **Development & testing environment (`uv` + `mypy`, `black`, unit tests & `build/share`):**

  ```bash
  uv venv --python 3.14 .venv --system-site-packages && uv pip install --python .venv/bin/python --upgrade -r requirements-dev.txt && mkdir -p build/share/gramps && cp -r data/* build/share/gramps/
  ```

![Divider](docs/assets/divider.svg)

## 🔍 Deep-Dive & Guides

Click any section below to expand detailed explanations and step-by-step usage instructions.

<details>
<summary><b>🧠 How Automated Missing-Info Detection & Confidence Scoring Work</b></summary>

1. **`MissingInfoAnalyzer`** inspects every person's primary name, birth/death/burial/occupation events, places, parent families, marriages, and children. By default, **all** incomplete people in the tree are eligible (`skip_living=False`), with an optional checkbox in the UI to skip people who are probably alive.
2. **Concurrent Provider Querying:** `RecordSearchEngine` queries all enabled databases in parallel via `ThreadPoolExecutor` and isolates any network errors per provider so one slow or unreachable endpoint never blocks results from the others.
3. **Confidence Scoring (`0–100%`):** `score_match()` combines:
   - Normalized full-name and surname similarity (`å/ä/ö` transliteration + Swedish phonetic equivalences like `carl`/`karl`, `christ`/`krist`, `ph`/`f`, `w`/`v`)
   - Birth and death year proximity (exact match rewards vs. wide-gap penalties)
   - Birth/death place token overlap
   - Gender compatibility
   - Corroborating parents or spouses already present in your Gramps tree
4. **Deduplicated Relative Discovery:** Relatives returned by **WikiTree** and **Wikidata** (Father, Mother, Spouse, Child, Sibling) are filtered against people already connected in your Gramps families so you only see genuinely new candidates.

</details>

<details>
<summary><b>🖥️ Using the Tree Scanner Tool & Person Gramplet in Gramps</b></summary>

### Whole-Tree Scanner (`Open Database Record Search`)
1. Open Gramps and navigate to **Tools → Analysis and Exploration → Open Database Record Search**.
2. Choose which of the 5 open databases to query (`*` marks providers that also suggest new relatives).
3. Adjust **Max people**, **Min confidence (%)**, and optionally toggle **Skip probably living people**.
4. Click **Scan Family Tree**. Results appear in the left table sorted by person & confidence.
5. Click any match row to inspect discovered fields and relatives on the right, open the original record URL in your browser, check/uncheck individual items, and click **Apply Selected to Tree**.

### Active Person Panel (`Record Hints` Gramplet)
1. In the **People** view, click the down-arrow in the sidebar or bottombar and add **Record Hints**.
2. Missing fields for the selected person appear immediately at the top of the panel.
3. Click **Search Open Databases** (or enable **Auto-search** to search automatically as you browse people).
4. Select any match to check which facts or relatives to add, then click **Apply Selected**.

</details>

<details>
<summary><b>🔌 Extending the Engine with Additional Open Databases</b></summary>

The provider registry in [gramps/gen/recordsearch/providers/](gramps/gen/recordsearch/providers/__init__.py) is modular and easy to extend with more regional or national archives:

```python
from gramps.gen.recordsearch import (
    PersonQuery,
    RecordMatch,
    RecordSearchEngine,
    SearchProvider,
    get_default_registry,
)

class MyArchiveProvider(SearchProvider):
    provider_id = "my_archive"
    name = "My National Archive"
    region = "Nordic"
    supports_relatives = False
    homepage_url = "https://example.org"

    def search(self, query: PersonQuery, max_results: int = 5) -> list[RecordMatch]:
        data = self.http_client.fetch_json(
            "https://api.example.org/search",
            params={"q": query.full_name, "limit": str(max_results)},
        )
        return [
            RecordMatch(
                provider_id=self.provider_id,
                provider_name=self.name,
                external_id=str(item["id"]),
                title=item["title"],
                full_name=item["name"],
                birth_date=item.get("birth"),
                source_url=item["url"],
            )
            for item in data.get("results", [])
        ]

registry = get_default_registry()
registry.register(MyArchiveProvider())
engine = RecordSearchEngine(registry=registry)
```

For full architecture details, see [docs/RECORD_SEARCH.md](docs/RECORD_SEARCH.md).

</details>

<details>
<summary><b>📦 Complete Requirements, Optional Packages & Addon Prerequisites</b></summary>

### Required Core Packages
* [**Python**](https://www.python.org/) 3.10 or greater (tested up to Python 3.14)
* [**GTK**](https://www.gtk.org/) 3.24 or greater
* [**pygobject**](https://wiki.gnome.org/Projects/PyGObject) 3.12 or greater — Python bindings for GLib/GObject/GIO/GTK+
* [**cairo**](https://cairographics.org/) 1.14.0+ & [**Pycairo**](https://github.com/pygobject/pycairo) 1.13.3+
* [**pango**](http://www.pango.org/) & **pangocairo**
* [**librsvg2**](http://live.gnome.org/LibRsvg) — SVG icon rendering
* [**orjson**](https://pypi.org/project/orjson/) `>=3.13.0` — fast JSON serialization
* [**requests**](https://pypi.org/project/requests/) `>=2.34.2` & [**certifi**](https://pypi.org/project/certifi/) `>=2026.11.20` — HTTP client & root TLS certificates
* **language-pack-gnome-xx** — system GTK translations for your locale (`xx`)

### Strongly Recommended
* [**osmgpsmap**](https://nzjrs.github.io/osm-gps-map/) (`gir1.2-osmgpsmap-1.0`) — interactive Geography maps
* [**Graphviz**](https://www.graphviz.org) (`graphviz` / `python3-pygraphviz`) — graph reports
* [**PyICU**](http://pyicu.osafoundation.org/) — localized sorting across views and Narrative Web
* [**Ghostscript**](https://www.ghostscript.com) — PDF output for Graphviz reports
* [**imagesize**](https://pypi.org/project/imagesize/) `>=2.0.1` — fast image dimension detection

### Optional Packages
* [**Pillow**](https://python-pillow.org) `>=13.0.0` — image cropping and format conversion for LaTeX reports
* [**pycountry**](https://pypi.org/project/pycountry/) `>=26.2.16` — ISO language code validation
* [**bsddb3**](https://pypi.python.org/pypi/bsddb3/) — upgrading legacy Berkeley DB Gramps databases
* **gspell** — spell checking in notes
* [**rcs**](https://www.gnu.org/software/rcs/) — family tree archiving revision control
* [**gexiv2**](https://wiki.gnome.org/Projects/gexiv2) `0.5+` — Exif metadata management
* [**ttf-freefont**](https://savannah.gnu.org/projects/freefont/) — genealogical symbols & report fonts
* **geocode-glib** (`gir1.2-geocodeglib-1.0`) — place coordinate lookup

### Optional Packages for Third-Party Addons
* **Family Sheet** — Requires: `Pillow`
* **Graph View** — Requires: `PyGoocanvas` and `Goocanvas` (`gir1.2-goocanvas-2.0`)
* **Network Chart** — Requires: `networkx` and `pygraphviz`
* **PedigreeChart** — Can optionally use `numpy`

### No Longer Needed
* Since Gramps 5.2: `xdg-utils`
* Since Gramps 4.2: `gir-webkit`
* Since Gramps 4.0: `pygoocanvas`, `pygtk`, `pyexiv2`
* Since Gramps 3.3: `python-enchant`
* Since Gramps 3.2: `python` glade bindings
* Since Gramps 3.1: `yelp`

</details>

<details>
<summary><b>🧪 Development, Testing, Formatting & Static Type Checking</b></summary>

After setting up `.venv` and `build/share` with the one-line dev command above:

```bash
# Run static type checking across the entire codebase
.venv/bin/mypy --config-file mypy.ini

# Run recordsearch unit tests (analyzer, scoring, 5 mocked providers, engine & applier)
GDK_BACKEND=x11 GRAMPS_RESOURCES=build/share .venv/bin/python -m unittest discover -s gramps/gen/recordsearch/test -t . -p "*_test.py" -v

# Check formatting with Black
.venv/bin/black --check gramps/gen/recordsearch/ gramps/plugins/tool/recordsearch.py gramps/plugins/gramplet/recordsearchgramplet.py
```

</details>

![Divider](docs/assets/divider.svg)

## 📚 Documentation & Community Links

* **Record Search & PelleNybe Edition Guide:** [docs/RECORD_SEARCH.md](docs/RECORD_SEARCH.md)
* **Source Installation Guide:** [INSTALL](INSTALL)
* **License:** [COPYING](COPYING) (`GPL-2.0-or-later`)
* **Credits & Contributors:** [AUTHORS](AUTHORS)
* **Developer Profile:** [https://github.com/PelleNybe](https://github.com/PelleNybe)
* **Upstream Gramps User Manual:** [https://www.gramps-project.org/wiki/index.php?title=User_manual](https://www.gramps-project.org/wiki/index.php?title=User_manual)
* **Translations:** [Hosted Weblate](https://hosted.weblate.org/engage/gramps-project)
