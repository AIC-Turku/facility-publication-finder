# Instructions for coding agents

A public tool that finds the papers that used a core facility's microscopes. The facility's staff run two notebooks and
confirm each paper. [README](README.md) = overview, [user guide](docs/user-guide.md) = steps for staff,
[protocol](docs/protocol.md) = method, decisions, measurements and traps. Write each fact in one of them only.

Read the protocol before you change the rules, a source, the text matching or the ranking. Its
[decisions](docs/protocol.md#2-decisions-do-not-re-litigate) are settled, and its
[traps](docs/protocol.md#7-traps-each-cost-time-once) cannot be seen in the code.

## Where each fact lives

| what | where |
|---|---|
| everything specific to a facility: names, sources, instruments, patterns, scores | `facilities/<facility>/facility.yaml`, never in code |
| confirmed papers | `facilities/<facility>/papers/<year>.yaml`, written by `facility-pubs add-papers`; never edit them by hand |
| code | `src/facility_pubs/`; [what each module and dependency is for](docs/protocol.md#where-the-code-is) |
| notebooks | `notebooks/<name>/`, in the layout of [LabConstrictor](https://github.com/CellMigrationLab/LabConstrictor) |
| checks shared with our other projects | `tools/check_licences.py`, `tools/check_shared.py`; never change them here (`check_shared.py` says where) |

## What must never happen

* **Never guess.** Ambiguous or invalid input is an error that says what is wrong and what to do: an unknown verdict in
  `validate.csv` is not a blank, an unknown source adapter is not an empty list of candidates.
* UTUPub, the university's repository, lets the tool in by its user agent and asked it to read slowly. Keep `USER_AGENT`
  in `http.py` and `seconds_between_requests` in `facility.yaml`. If it blocks the tool again, do not work around it:
  ask the library.
* Do not loosen a check or a test to make it pass.

## Private and public

* Never commit full text or text excerpts beyond short evidence quotes, e-mail addresses, private inputs (bookings, staff
  or user lists), rejected candidates, or which papers did not acknowledge the facility. The same holds for issues, pull
  requests and reports. `feedback.txt` holds the staff's counts and reasons, so it is private too.
* Tests and comments use synthetic text and synthetic DOIs; only confirmed papers (`facilities/<facility>/papers/`) may
  be named.
* Contacts of corresponding authors exist only in the facility's working folder (`contacts.csv`), and only for papers
  that the staff marked *yes* or *likely*, or that are already filed.
* Working data goes to `PUBS_DATA` (the facility's working folder, usually on Google Drive), private inputs to
  `PUBS_PRIVATE` (the temporary disk in Colab), never to Drive. When they are not set, the folders are `data/` and
  `private/` in your copy of the repository: Git ignores both, and nothing in them may be committed.
* `facility_staff` in `facility.yaml` stays empty: the staff list is a private input.

## Requests in an issue

An *Add papers* issue (`.github/ISSUE_TEMPLATE/add-papers.yml`) holds DOIs that the staff have already reviewed and
confirmed. Anybody can open this form: if you do not know that the author belongs to the staff, ask the maintainer before
you file anything. When asked to file them (`pip install -e .` first; GitHub's own coding agent gets the package from
`.github/workflows/copilot-setup-steps.yml`):

1. Copy the issue's *DOIs* field into a file outside the repository, such as `/tmp/issue-<n>.txt`. The *Facility* field
   names the folder under `facilities/`.
2. Run `facility-pubs add-papers --facility <facility> /tmp/issue-<n>.txt`. It fetches the public metadata and files each
   paper by year with `source: staff-reviewed`. A year after a DOI sets its year, and moves a paper that is already
   filed. It prints the DOIs it added and those it could not file, and counts the papers moved or already filed; `git diff` shows
   which ones moved.
3. Commit only `facilities/<facility>/papers/*.yaml` on a new branch. Open a pull request titled
   `Add <N> staff-reviewed papers`, with `Closes #<n>` and the list of DOIs, years and titles. Its *check papers* check
   confirms that every new DOI resolves; a person merges it.
4. Reply on the issue: added (with years), moved, already filed, and the DOIs that were not filed. Ask for a corrected
   DOI, or for the year when none is known; do not guess one.

Do not judge the papers: the staff already did. Never write, in the files, the pull request or the issue, whether or how
a paper acknowledges the facility, or any note, name or e-mail address; do not open the papers' full text. If the issue
holds anything but DOIs and years (a name, an address, a remark), do not repeat it, and ask the author to edit it out.

## Changing the code

* **Pure functions.** Network, disk and Google calls sit at the edges and are passed in (`fetch=`, `contacts=`,
  `embedder=`), so that tests need none of them.
* **No hidden settings.** `PUBS_FACILITY`, `PUBS_DATA` and `PUBS_PRIVATE` are read only in `config.py`, when a function
  is called.
* **Notebooks hold no logic.** A cell calls a function or command of the package and shows the result. Notebooks run in
  Colab and in local Jupyter: code for Colab only is behind `ui.in_colab()`, and choices are ipywidgets, never Colab
  forms.
* **Few commands, options and dependencies.** Do not add one for a single need. A heavy dependency or a new source must
  first show its value on a real year, and stays optional until then.

Common tasks:

* **A false match:** first a regression test in `tests/test_screen.py` that fails (synthetic text), then the pattern in
  `facility.yaml`.
* **A new instrument:** its id and a name pattern under `instruments:`. `strong` = a distinctive model; `weak` = a common
  model, which needs at least 2 of its components nearby. `facility-pubs coverage` lists the instruments of the
  instrument database that have no pattern.
* **A changed notebook:** raise its version in three places that must agree: `current_version` in the notebook, its
  `CHANGELOG.md`, and `notebooks/notebook_latest_versions.yaml`. Its `requirements.yaml` holds exact versions. Save it
  without outputs.
* **A new picture, font, dataset or copied code:** add who made it and its licence to `REUSE.toml`. Ask the maintainer;
  do not guess, and do not choose or change a licence.

## Before you say it is done

```bash
pip install -e ".[test]"
ruff check src tests
python tools/check_shared.py
python tools/check_licences.py
pytest -q
```

GitHub runs the same on every pull request. Say what you changed, and
what you could not check, such as a search of a live service.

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
