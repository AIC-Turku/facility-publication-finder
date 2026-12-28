# User guide

For facility staff; no programming needed. Each notebook explains its own steps: this guide covers
what to prepare, how to decide, and what to do with the results.

1. **Notebook 1**, once per year: build the year.
2. **Notebook 2**, whenever you want: review the papers, then file them and contact the authors.

## Before the first time

* **Working folder**: create a folder in Google Drive (e.g. `AIC-publications`) and use it in both
  notebooks. Share it **only inside the facility**: it will hold full texts and e-mail addresses. A
  colleague who receives it adds a shortcut to it in *My Drive* (right-click → *Organize → Add
  shortcut*), otherwise Colab does not see it.
* **OpenAlex key** (recommended): get a [free key](https://openalex.org/settings/api-key) and save it
  in Colab's *Secrets* (key icon on the left) as `OPENALEX_API_KEY`, with notebook access on.
* **To file papers**: a GitHub account with write access to this repository. To let GitHub's coding
  agent do the filing, the organisation owner enables Copilot for the repository.

Notebooks run in Colab (badges in the [README](../README.md)) or [on your
computer](../README.md#run-it-on-your-computer). Run the cells one by one from the top, not *Run all*.

## 1. Build a year (notebook 1)

1. For a faster last step choose a GPU first: *Runtime → Change runtime type → T4 GPU*.
2. Run steps 1–3. In step 3 choose the folder and the **years** (Ctrl/Cmd-click for several). The
   current year is **not** selected by default. Click **Use these settings** and check that the
   facility name is right and the number of confirmed papers is not 0.
3. Skip step 4 unless you have a bookings export or a staff list.
4. Run step 5 and keep the tab open. A new year takes 3 hours or more, because UTUPub asked to be read
   slowly. A warning that `utupub` was NOT read means it blocks the tool again: tell the maintainer.
   Run this step in one place at a time: two runs together would ask UTUPub twice as fast as agreed.
5. **If it stops**: reconnect, run steps 1, 2, 3 and 5 again. It continues where it stopped.

It is finished when each year ends with `wrote …/embedding_ranked.csv`. Do not move or rename
anything in the working folder.

## 2. Review (notebook 2)

Run steps 1–5 with the **same folder**, then step 6. Papers come most likely first: those that
acknowledge the facility, those that name one of its instruments, then those that *read like*
facility papers. For each one, open a link and check the **Methods** and the **Acknowledgements**.

| click | when | what happens |
|---|---|---|
| **yes** | facility acknowledged, its instrument or staff named, or you know the project | filed; authors in `contacts.csv` |
| **likely** | probably, e.g. an instrument the facility owns, not credited | not filed; authors in `contacts.csv`, so you can ask |
| **no** | not facility use | not filed; improves the ranking |
| **skip** | decide later | comes back next time |

* A **reason** and a **note**, chosen before you click, are what improves the search.
* Each click is saved at once. To continue another day run steps 1, 2, 3 and 6.
* To change a decision, or once authors answered about a *likely* paper: *Show again: likely* in
  step 3, then step 6.
* Two people can review the same year, but not the same paper at the same moment.

## 3. File the confirmed papers

1. Step 7 prints an **Add papers** link: it opens a GitHub issue with the DOIs filled in. The issue is
   **public**: only DOIs and years, no names or remarks. Submit it. Papers you know from elsewhere can
   be filed the same way (*Issues → New issue → Add papers*).
2. Assign the issue to **Copilot**, or ask another coding agent to file it. It opens a pull request.
3. In the pull request, click *Approve and run workflows* if asked, wait for the green tick at *check
   papers*, and check that only files under `papers/` changed. Then **merge**.

Without an agent, in a clone of the repository: `facility-pubs add-papers dois.txt`, then open a pull
request. Never edit the files in `papers/` by hand.

## 4. Contact the authors

`<year>/contacts.csv` has one row per e-mail address, with that author's papers. Step 7 rewrites it
every time, so **work in a copy**. Useful filters:

* `status` *confirmed*: thank them;
* `acknowledges_facility` *no*: remind them of the acknowledgement text;
* `status` *likely*: ask whether they used the facility.

A row without an address means that none was found in the paper.

**Data protection**: the authors did not give you their address. Say where it comes from (their
paper), why you write and how to opt out; keep a do-not-contact list; delete copies afterwards; ask
your data protection officer before using a mail-merge add-on.

## 5. Improve the search

Step 8 re-ranks the other years with your decisions and writes `feedback.txt`: how reliable each kind
of candidate was, how far down the list facility papers were still found (raise or lower *Check-list
papers* accordingly), and what the rules missed. Send it **privately** to whoever maintains the
rules: it lists rejected papers.

## When

| when | what |
|---|---|
| January–February | build and review the year just ended |
| spring | build it again: repositories fill up late |
| when authors answer | review the *likely* papers again |

## Problems

| you see | do |
|---|---|
| *This notebook was not authored by Google* | *Run anyway* |
| *Cannot connect to GPU backend* | *Connect without GPU*: only the last step is slower |
| *Restart session*, *Runtime disconnected*, or `NameError` | run steps 1–3 again, then the step you were at |
| your folder is not in the list | add the shortcut (above), or run step 2 again with the right account |
| *this folder is not in your Google Drive* | choose a folder under `/content/drive/MyDrive`, or the results are lost |
| *no year is built in this folder yet* | choose the folder used in notebook 1 |
| `not saved: …` on a paper | click again; if it persists, run step 2 again |
| *check papers*: `does not resolve in Crossref` | a typing error, or a DOI only a few days old |
| *check papers*: `filed twice` | ask the agent to keep one entry |
| a paper is filed under the wrong year | a new *Add papers* issue with `DOI year` moves it |
