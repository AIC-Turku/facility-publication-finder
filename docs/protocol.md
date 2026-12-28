# Protocol: how it works and why

For whoever changes the method or adapts it to another facility. Staff instructions are in the
[user guide](user-guide.md); coding and privacy rules in [AGENTS.md](../AGENTS.md).

## 1. Aim

A core facility is evaluated on the publications that used it, but users forget to report them. The
goal is a yearly, mostly automatic list of papers that **acknowledge** the facility (to report) or
**used its instruments without saying so** (to confirm with the authors), each with its evidence. The
tool proposes, people confirm. Minimise human work; never publish anything private.

## 2. Decisions (do not re-litigate)

* **Transferable**: everything facility-specific is in `facilities/<facility>/facility.yaml`.
* **Rules are the core**; the embedding check list ranks what the rules rank low. Model output is
  never ground truth: staff verdicts are.
* **The confirmed papers are the known set**: the benchmark for each year and the examples the
  ranking learns from. They grow with every review.
* **Private inputs** (bookings, staff list) only add a private score, kept in `PUBS_PRIVATE`; they
  never change published or validated outputs.
* **Measured defaults win over plausible ones.** A new source stays optional until it has shown extra
  facility papers on a real year.
* **Contacts, minimally**: looked up only for confirmed and validated papers, and kept only in the
  facility's working folder.
* AIC-specific (owner's decisions): the Institute of Biomedicine Imaging Center and the Medisiina
  Imaging Centre are part of AIC; flow cytometry at the former Cell Imaging and Cytometry Core
  counts as AIC use.

## 3. The yearly loop

| step | command or function | output |
|---|---|---|
| build a year (notebook 1) | `facility-pubs sweep`, `facility-pubs embed` | candidates, full text, screening, embeddings |
| search and rank (notebook 2) | `facility-pubs rescreen`, `validate`, `workflow.prepare` | `validate.csv`, most likely first |
| review | `review.start` | decisions in `validate.csv` |
| contacts and filing | `workflow.collect`, an *Add papers* issue | `contacts.csv`, `papers/<year>.yaml` |
| learn | `workflow.learn`, `workflow.feedback` | other years re-ranked, `feedback.txt` |
| improve the rules (maintainer) | *no* reasons → a test and a pattern fix; papers only the check list found → new patterns | next year's run |

## 4. Pipeline (what the code does)

1. **Candidates** (`candidates.py`, `sources.py`): every record of the year with a DOI in the
   institutional sources (`institutional_sources`: adapters `dspace7`, `pure_oai`, `openalex`), plus
   Europe PMC: facility names and grants in acknowledgements and methods (any affiliation), and
   facility or instrument names anywhere in papers with a local affiliation
   (`europepmc_fulltext_terms`).
2. **Full text** (`fulltext.py`): repository text, deposited PDF, Europe PMC (journal version or
   preprint), Crossref full-text links, open PDFs listed by OpenAlex (more with `OPENALEX_API_KEY`).
   A text must look like an article and belong to the paper (its DOI or ≥ 50 % of the title words). A
   failed new attempt never replaces a text found earlier.
3. **Screen** (`screen.py`, patterns in `facility.yaml`): acknowledgement, instrument models, their
   components within ±600 characters, techniques, imaging credited elsewhere, affiliation-only
   mentions, known false matches, paper-level signals (single local author, review, dataset, preprint).
4. **Score**, with `score_reasons`: *report* (≥ 10 and acknowledged), *check* (≥ 5), *low*.
5. **Embedding check list** (`embeddings.py`): each paper's 6 most imaging-heavy ~500-character
   chunks, without acknowledgement and facility-name sentences, embedded with
   `BAAI/bge-small-en-v1.5`. Score: logistic regression, confirmed papers of the **other** years
   against the other years' remaining papers; with no other year, similarity to the 5 nearest
   confirmed papers. A TF-IDF score is a second column. A year's own confirmed papers never score it,
   and near-duplicates (cosine > 0.97, e.g. a preprint and its journal version) are left out of
   training. *Yes* verdicts count as examples straight away, *no* verdicts as counter-examples.
6. **Review tables** (`sheet.py`, `review.py`, `contacts.py`): verdicts are always carried over, also
   for papers that leave the list. Corresponding authors are addresses printed near a correspondence
   marker, named from the author lists; publisher addresses are dropped, ambiguous names left blank.
7. **Confirmed papers** (`papers.py`): `add-papers` fetches the public metadata and files by year (a
   year given after the DOI wins, and moves a paper already filed). `check-papers`, run on pull
   requests, accepts only public fields and DOIs that resolve.

Every check list carries `rules_version` (config hash and code commit).

### Where the code is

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
The only deliberate process state is in `http.py`: a host that said it is out of budget is not asked again
during the run, and a host with `seconds_between_requests` gets one request at a time, at that pace, from
all threads together (`load()` sets it).

Dependencies. Core: PyYAML and PyMuPDF (deposited PDFs). Extras: `embed` (fastembed, scikit-learn; earned
its place on held-out years), `openiris` (openpyxl, for the private bookings import) and `notebook`
(ipywidgets, for the notebooks outside Colab; never installed in Colab, which ships its own).

## 5. Adapting to another facility

1. Fork the repository and enable Actions in the fork.
2. Copy `facilities/template/` to `facilities/<your-facility>/` and fill in the `FILL IN` parts;
   `facilities/aic-turku/facility.yaml` is a complete example. Set your facility as the default in
   `.github/ISSUE_TEMPLATE/add-papers.yml`.
3. `facility-pubs check-facility --facility <your-facility>` shows what was loaded and which
   placeholders are left.
4. File the papers you already know (an *Add papers* issue): they are the benchmark and the examples.
5. Set `REPO` in step 1 of both notebooks to your fork; your facility then appears in step 3.

Without a DSpace 7 or Pure OAI-PMH repository, use the `openalex` adapter (any institution with a ROR
id). Another platform needs a function in `sources.py`, a branch in `candidates._source_items` and its
name in `config.ADAPTERS`. The bookings import and `import-website` are AIC-specific and optional.

## 6. What was measured (AIC, 2025, 40 papers on the facility website)

| approach | result | verdict |
|---|---|---|
| institutional repositories (green OA) | all 40 website papers have a record; 38 with text | **backbone** |
| instrument model names (from the instrument database) | contain 33 of 38 screenable website papers | high-yield |
| component fingerprints, techniques | supporting evidence; techniques alone score low | kept |
| "credited elsewhere", paper-level rules | removed most instrument false positives | kept |
| generic microscopy keywords | half of all papers | far too broad |
| corresponding e-mail at a local domain as a gate | only 30 of 40 have one | signal, never a gate |
| Europe PMC acknowledgement search alone | 12 of 40 | third net, not a backbone |
| + Europe PMC full-text search (instrument or facility name, local affiliation) | 2021-2025: 109 of 199 confirmed papers instead of 70, ~20 more candidates a year; 2025: 3 papers outside the other sources, 1 flagged and already confirmed under 2024; 2024 from Europe PMC alone: 29 papers to validate, 10 acknowledging the facility | added |
| OpenAlex, by institution (ROR) | 2025: all 40 confirmed papers, 149 of 150 sampled UTUPub records; 2022-2024: 92 of 118 (the rest mostly preprints merged into the journal version, or another year); 13 s a year. The rules without UTUPub at all: 34 of 40 (36 with it), 2 of them new; the 7 flagged papers lost all lack an open text elsewhere | **added**: stands in for UTUPub when that is blocked |
| every Europe PMC paper with a Turku affiliation (2025) | 647 papers outside the other sources, only 3 naming an instrument | not added |
| check-list length (2025) | the 2 rule misses with text are 70th and 103rd among unflagged papers | the default of 200 covers both |
| Europe PMC methods search for host-institute names | 39 extra papers, none real (software citations) | not added |
| embedding check list, held out | 2024: top 200 held 19 of 20 known papers with text (TF-IDF 20, term count 17), all 4 rule misses in the top 125; 2025: top 200 held 37 of 38, the 2 rule misses at 110 and 146 | **in the protocol** |
| LLM second opinion (3B on CPU) | works; ~2.5 min per paper; says "yes" where rules say "likely" | removed (not benchmarked; heavy) |
| plan runner, extra discovery channels (Crossref awards, DataCite), ORCID user recall | no extra facility papers measured | removed |

Rules on 2025: recall against the website list 36/40 = 0.90 (95 % CI 0.77–0.96); precision
among flagged papers 0.98 (0.90–1.00) counting "likely" as use, 0.67 (0.53–0.78) counting only
"yes". Labels were drafted, not yet reviewed by facility staff: provisional.

## 7. Traps (each cost time once)

Data access:
* UTUPub blocks unknown automated clients with a Cloudflare browser check (`cf-mitigated: challenge`).
  In December 2026 the National Library of Finland, which runs it, let the tool in by its user agent and
  asked for a slow rate: one request every 2 seconds, about 3 hours for a new year. If it is blocked
  again, the sweep warns, uses the other sources and keeps the papers of earlier harvests
  (`optional: true`). Do not work around it: ask the library.
* Europe PMC answers HTTP 500 for the full text of papers that are not open access: skip those
  (`isOpenAccess`), retrying costs ~10 s each.
* UTUPub query that works: `dc.year.issued:Y AND dc.relation.doi:[* TO *]`.
* UTUPub `dc.okm.affiliatedauthor` holds placeholder "Dataimport, …" entries: filter them.
* Pure OAI file links sit in `<dc:identifier type="...">` (with an attribute).
* DOIs come with trailing punctuation, URL suffixes and query strings: normalise them.
* A WordPress publication page may be cached with a stale AJAX nonce: load it with a
  cache-busting query first.
* Europe PMC: `nextCursorMark` can be missing on the last page; decode HTML entities in XML;
  preprint full text needs the PPR id.
* An exhausted API (OpenAlex without a key) must trip a circuit breaker, not retry for minutes.
* Colab: an editable install is importable only after `sys.path` includes the source folder;
  data written to Drive mid-save can be truncated (write atomically).

Text matching:
* Undo PDF line-break hyphenation before matching.
* Acronyms (SIM, STED, FRAP, FLIM, PALM, STORM) must be case-sensitive: `(?-i:...)`.
* False matches seen: software credited to a facility and cited worldwide, the facility as an
  author affiliation (incl. postal addresses and superscript letters), reagent vendors that are
  also microscope makers, newer instrument models with the same prefix, species names, "squared
  residuals", author surnames equal to a product name, "FCS" = fetal calf serum, key-resource
  tables read as one giant sentence.
* Every false match gets a regression test in `tests/test_screen.py` before the pattern changes,
  with synthetic text and a synthetic DOI (never a rejected paper's DOI or verbatim text).

## 8. Ideas not yet implemented (ranked)

1. **Section-aware matching**: keep the Europe PMC XML sections (acknowledgements, methods,
   references, affiliations) instead of stripping tags; count acknowledgements only in their
   section and weight methods above introduction and references.
2. A citable identifier for the facility (RRID) that users quote.
3. Pattern spot checks (10–20 random hits per weak pattern) instead of a large blind sample.
4. Learn the score weights from the accumulated verdicts; embedding and TF-IDF scores as features.
5. A public "what we recognise" page generated from `facility.yaml`, for acknowledgement campaigns.
6. Scopus / Web of Science funding-text search for paywalled papers.
7. Active-learning review order with a stopping rule (as in ASReview), using the verdicts in `validate.csv`.
