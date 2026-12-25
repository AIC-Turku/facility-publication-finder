# AGENTS.md: how to work on this repository

For coding agents and human contributors. Read [`docs/protocol.md`](docs/protocol.md) before
changing rules or behaviour: it holds the aim, the decisions, the yearly loop, what was measured
and the traps.

## Coding rules

* **Prefer small pure functions with typed inputs/outputs.** Network, disk and Google calls sit at
  the edges and are passed in (e.g. `fetch=`, `contacts=`, `embedder=`), so the logic is testable
  without them.
* **Keep public APIs minimal.** A module exposes what the CLI and the notebooks call; helpers are
  `_private`. Do not add a command, option or module for a one-off need.
* **Raise clear errors on ambiguous or invalid input; never silently guess.** Say what is wrong
  and what to do (e.g. an unknown verdict in validate.csv is an error, not a blank; an
  unknown source adapter is an error, not an empty candidate set).
* **Avoid hidden state and global configuration.** Pass the facility, data folder and config
  explicitly; environment variables (`PUBS_FACILITY`, `PUBS_DATA`, `PUBS_PRIVATE`) are read in
  one place, at the edge, never deep inside logic.
* **Avoid heavyweight dependencies unless they provide demonstrated value.** Core: PyYAML and
  PyMuPDF (deposited PDFs). Extras: `embed` (fastembed, scikit-learn; earned its place on held-out
  years), `openiris` (openpyxl, for the private bookings import) and `notebook` (ipywidgets, for
  the notebooks outside Colab; never installed in Colab, which ships its own).
* **Notebooks consume package APIs; they are never homes for production algorithms.** A notebook
  cell calls a package function or CLI command and shows the result. They run in Colab and in
  local Jupyter: a `# @title` first line, Colab-only code behind `ui.in_colab()`, ipywidgets (never
  Colab forms) for choices, settings through `ui.Settings` (steps: install, Drive, settings).
* **Make the smallest coherent change needed for the task.** No drive-by refactors; one concern
  per commit, with tests.

## Licences

`REUSE.toml` lists who owns each file and how others may use it. For a new picture, font, dataset or copied code, add who made it and its licence there. Ask the maintainer; do not guess, and do not choose or change a licence. Check: `python tools/check_licences.py`.

## Privacy rules (never break these)

* Never commit full text or text excerpts beyond short evidence quotes, e-mail addresses,
  private inputs (bookings, staff or user lists), rejected candidates, or which papers did not
  acknowledge the facility.
* Tests and comments use synthetic text and synthetic DOIs; only confirmed papers
  (`facilities/<facility>/papers/`) may be named.
* Corresponding-author contacts exist only in the facility's Drive (`contacts.csv`), and only for
  confirmed and validated papers.
* Working data lives in `PUBS_DATA` (the facility's Drive), private inputs in `PUBS_PRIVATE`
  (the temporary Colab disk); neither is ever inside the repository.

## Map

| area | modules |
|---|---|
| facility settings | `config.py` (facility folder, `facility.yaml`) |
| candidates and text | `sources.py`, `candidates.py`, `fulltext.py`, `http.py`, `text.py` |
| screening | `screen.py`, `sweep.py` (resumable year run, cache) |
| confirmed papers | `papers.py` (YAML, filing, pull-request check), `known.py` (Crossref / Europe PMC metadata) |
| check list | `embeddings.py` |
| validation | `sheet.py` (validate / contacts / search-misses CSV), `review.py` (notebook review widget), `contacts.py`, `validation.py` (recall, feedback) |
| reports | `report.py` (review table, techniques), `provenance.py` (rules version, intervals) |
| notebook steps | `workflow.py` (what notebook 2 calls), `ui.py` (settings form, folder browser: ipywidgets, Colab and local) |
| optional | `bookings.py` (private OpenIRIS import), `coverage.py` (rules vs the instrument database) |
| entry points | `cli.py` (`facility-pubs`), `notebooks/1_build_corpus/1_build_corpus.ipynb`, `notebooks/2_find_and_validate/2_find_and_validate.ipynb` |

Settings come from `config.py` only: `facility_dir()`, `data_root()`, `private_root()` read
`PUBS_FACILITY`, `PUBS_DATA`, `PUBS_PRIVATE` at call time; `load()` validates `facility.yaml`.
The one deliberate piece of process state is the HTTP circuit breaker in `http.py` (a host that
said it is out of budget is not asked again during the run).

## Working

* `pip install -e ".[test]"`, then what CI runs on every push: `python tools/check_shared.py`,
  `python tools/check_licences.py`, `ruff check src tests` and `pytest -q`. Do not loosen a check or a test
  to make it pass.
* Say what you changed, and what you could not check, such as a search of a live service.
* A new false match: a regression test in `tests/test_screen.py` first (synthetic text), then the
  pattern in `facilities/<facility>/facility.yaml`.
* A new instrument: its id and a name pattern under `instruments:` (`strong` = distinctive model;
  `weak` = common model, needs ≥ 2 of its components nearby). `facility-pubs coverage` lists
  instruments of the instrument database without a pattern.
* Facility-specific values belong in `facility.yaml`, never in code.
* Notebooks follow the [LabConstrictor](https://github.com/CellMigrationLab/LabConstrictor) layout, so
  they can be packaged as a desktop app: `notebooks/<name>/` holds the notebook, its pinned
  `requirements.yaml` and its `CHANGELOG.md` (a new version also goes in `notebook_latest_versions.yaml`).
* Documentation: one home per fact. README = overview, `docs/user-guide.md` = staff,
  `docs/protocol.md` = method and measurements, this file = rules for changes.
* Never edit `papers/*.yaml` by hand: file papers with `facility-pubs add-papers` (below).

## Independent review

Before a change to code, checks, Actions, schemas, licences or what becomes public is merged, an agent
that did not write it reviews it. Start one without this conversation, or ask the owner to. Give it the
number of the pull request, and say what is unfinished on purpose. A corrected typo or an ordinary new
record does not need this.

If you are the reviewer:

- Follow this section as it is on `main`. Change nothing on GitHub; work in your own new copy.
- Read the change before you run it. If it comes from a stranger, run it only where there are no
  passwords or private files. Use invented data, and keep private details out of the report.
- Check that each claim in the description is true, and that the pull request points at `main`.
- Run the checks and builds on `main` and on the change, without steps that publish or write issues.
  Compare the results: the description must explain every difference.
- Try to break it: files that passed before, things people really do, mistakes, and tests that cannot fail.
- Look for private information that becomes public, permissions that are too wide, owners or licences
  that nothing confirms, and other places that need the same change.
- Report first in two plain sentences: is it safe, and what must the owner decide? Then the verdict
  (merge, merge after corrections, or do not merge) and the commit, and the problems, the most serious
  first: where, how you showed it, what happens because of it, and the smallest correction. Say what you
  only suspect and what you could not check. No remarks about style.

If you wrote the change, check each finding before you correct it; a reviewer can be wrong. Tell the owner
which ones you did not follow and why. Do not merge unless the owner asked you to.

## Filing papers from an issue

An *Add papers* issue (`.github/ISSUE_TEMPLATE/add-papers.yml`) holds DOIs the facility staff
have already reviewed and confirmed. When asked to file them (any agent or model; GitHub's coding
agent gets the package from `.github/workflows/copilot-setup-steps.yml`, elsewhere `pip install -e .`):

1. Copy the issue's *DOIs* field into a file outside the repository (e.g. `/tmp/issue-<n>.txt`).
   The *Facility* field names the folder under `facilities/`.
2. `facility-pubs add-papers --facility <facility> /tmp/issue-<n>.txt` (it fetches the
   public metadata and files each paper by year, `source: staff-reviewed`; it prints what was
   added, already filed, and any DOI it could not resolve).
3. Commit only `facilities/<facility>/papers/*.yaml` on a new branch and open a pull request
   titled `Add <N> staff-reviewed papers`, with `Closes #<n>` and the list of DOIs, years and
   titles. The *check papers* check then confirms every new DOI resolves; a person merges it.
4. Reply on the issue: added (with years), already filed, and DOIs that did not resolve (ask for
   a corrected DOI; do not guess one).

Do not judge the papers: the staff already did. Never write, in the files, the pull request or
the issue, whether or how a paper acknowledges the facility, or any note, name or e-mail address;
do not open the papers' full text. If the issue holds anything but DOIs and years (a name, an
address, a remark), do not repeat it, and ask the author to edit it out.
