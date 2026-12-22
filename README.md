# Facility publication finder

Finds the publications that used a core facility, so nobody has to rely on users reporting them.
Built for the **Advanced Imaging Core (AIC), Turku Bioscience Centre**; everything specific to the
facility is in one YAML file, so another facility can reuse it.

It proposes papers with the evidence, staff decide **yes / likely / no** in a notebook, and the
confirmed DOIs are filed in this repository.

| notebook | what it does | when |
|---|---|---|
| [1 · Build the corpus](notebooks/1_build_corpus/1_build_corpus.ipynb) [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/AIC-Turku/facility-publication-finder/blob/main/notebooks/1_build_corpus/1_build_corpus.ipynb) | finds the candidate papers of a year, reads their full text, screens and ranks them | once per year; slow, resumable |
| [2 · Find and validate](notebooks/2_find_and_validate/2_find_and_validate.ipynb) [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/AIC-Turku/facility-publication-finder/blob/main/notebooks/2_find_and_validate/2_find_and_validate.ipynb) | review the papers, list the authors to contact, file the confirmed papers | as often as needed |

* **Staff**: follow the [user guide](docs/user-guide.md).
* **Method, measurements, another facility**: [protocol](docs/protocol.md).
* **Changing the code or the rules**: [AGENTS.md](AGENTS.md).

## Run it on your computer

Python 3.11 or newer, and git:

```bash
git clone https://github.com/AIC-Turku/facility-publication-finder
cd facility-publication-finder
pip install -e ".[embed,openiris,notebook]" jupyterlab
jupyter lab notebooks/
```

Or without the notebooks. Results go to `data/` (ignored by git), or to the folder in `PUBS_DATA`:

```bash
facility-pubs sweep    --year 2026        # candidates, full text, screening (resumable)
facility-pubs embed    --years 2025 2026  # ranking (better with several years)
facility-pubs tables   --year 2026        # validate.csv, contacts.csv, search_misses.csv
facility-pubs validate --years 2026       # how many confirmed papers the rules find
facility-pubs --help                      # everything else
```

An optional free [OpenAlex key](https://openalex.org/settings/api-key) in `OPENALEX_API_KEY` raises
the daily request budget.

## What is public and what is not

| where | what |
|---|---|
| this repository (public) | code, notebooks, rules, and the confirmed papers (DOI and public metadata) |
| the facility's working folder (Google Drive or your computer) | candidates, full texts, decisions, author e-mail addresses |
| temporary Colab disk | optional private inputs (bookings export, staff list) |

Never published: full texts, e-mail addresses, private inputs, rejected candidates, or which papers
did not acknowledge the facility.
