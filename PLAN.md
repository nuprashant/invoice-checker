# Invoice checker: pipeline design

## Rules that always hold

1. **One bad invoice never stops the others.** Each invoice is processed and saved separately. An error is recorded on that invoice, and the run continues.
2. **Nothing is exported unless a person approved it.** Only the review page can record an approval. There is no auto-approve and no export override.
3. **A repeated invoice number is flagged even if the vendor is different.** Every invoice sharing the number is flagged, not just the later one.

## Version 1

Version 1 is three steps, run from the repo root:

1. `uv run extract.py` reads the PDFs into `extracted.json`.
2. `uv run streamlit run app.py` opens the review page, which runs the checks itself.
3. The person ticks invoices on the page and downloads the approved ones as a CSV.

**It doesn't save decisions between visits.** Ticks and notes are lost when the page is closed or reloaded, and cleared if the invoice data changes. The downloaded CSV is the only record, so nothing stops an invoice being downloaded again on a later visit.

The database, the statuses, the `invoice-checker` commands, and separate review and export steps are for a later version. Where the rest of this plan describes them, it is describing that later version.

## Overview (later version)

```
invoices/*.pdf ─────┐
purchase_orders.csv ┴> intake > extract > check > review (person) > export > exports/*.csv
                                   │       └─ data/invoices.db ─┴──────────┘
                                   └> extracted.json
```

| Command | Steps |
|---|---|
| `invoice-checker run` | intake, extract, check |
| `invoice-checker review` | opens the review page |
| `invoice-checker export` | export |

**Built so far:** extract, check and the version 1 review page, all in the repo root (`extract.py`, `checks.py`, `app.py`). Extract reads `invoices/*.pdf` directly and saves to `extracted.json`, not the database. Check runs inside the page, or alone with `uv run checks.py`, which prints the flags; neither saves them or uses a database yet. So the `new`, `extracted` and `failed` statuses, skipping unchanged files, and retrying from review (described below) don't apply to `extract.py`: every run reads every invoice again. Settle how those should work with `extracted.json` before building intake and the database.

All other code goes in `src/invoice_checker/`. Besides the step files below:

- `models.py`: the invoice fields and statuses
- `store.py`: all reads and writes to `data/invoices.db` (SQLite, in Python's standard library)
- `cli.py`: the three commands, called by the existing `main()` in `__init__.py`

**Statuses:** `new` > `extracted` > `needs_review` > `approved` or `rejected`; `approved` > `exported`. An invoice that can't be read is `failed`, with a reason. Retrying an invoice in review sets it back to `new`, and the next `run` takes it through every step again.

**Database and commands, on failure:**

- Database can't be opened, is damaged, or can't be written: the command stops with a clear message. It never starts a fresh empty database in place of a damaged one, because that would lose the approvals and the duplicate history.
- Each change is saved whole or not at all, so stopping a command midway leaves every invoice in a valid status, and running it again carries on.
- `run` and `export` can't overlap: the second one stops and says the other is running. So an approval can't be cancelled while it is being exported.
- A command exits with an error code if it stopped early or any invoice failed.

## Fields

| Field | Type | Note |
|---|---|---|
| vendor | text | |
| invoice number | text | stored as printed; compared ignoring case, spaces, punctuation and leading zeros, so `INV-1002`, `inv 1002` and `INV-01002` match |
| date | date | |
| total | decimal | never a float, so cents compare exactly |
| PO number | text | |
| line items | list of description + amount | |

Vendor and PO number are compared ignoring case and extra spaces. Any field may be empty. The model is told to leave a missing value empty, not guess, and the check step flags it.

## Steps

### 1. Intake: `intake.py`

- **Input:** every PDF in `invoices/`, and `purchase_orders.csv` (`po_number, vendor, amount`).
- **Output:** one `new` record per PDF (file name, content hash), and the PO list in memory. Unchanged files already in the database are not processed again unless they were set back to `new`.
- **On failure:**
  - PDF empty, unreadable, not really a PDF, or over 20 MB: that invoice is `failed`; continue.
  - PO file missing or its columns wrong: stop before any API call, because no invoice could be checked.
  - One bad or repeated PO row: report it and continue. No amount is taken from it (for a repeated PO, no amount or vendor from any of its rows), and invoices using that PO are flagged "could not check".
  - PDF replaced under the same name: treated as a new invoice needing its own approval. The old record can no longer be exported.
  - Same PDF under two names: both are kept, and the duplicate rule flags them.

### 2. Extract: `extract.py`

- **Input:** every PDF in `invoices/`. `pypdf` extracts the text, and only that text is sent to the Claude API, not the PDF. One call per invoice.
- **Output:** `extracted.json` (not committed), a list of `{file, invoice or null, needs_review or null}`. `invoice` holds the six fields, with amounts as text such as `"1234.50"` so cents stay exact. `needs_review` is the reason there is no invoice. The file is replaced only when the whole run finishes.
- **How:** Anthropic Python SDK with structured output (`messages.parse` and a Pydantic model), using `claude-haiku-5-5` and `max_tokens` 2048. The model gets no tools, and the invoice text is treated as data: instructions inside it are ignored. It only reads fields; it never judges or approves.
- **API key:** `ANTHROPIC_API_KEY` is read from `~/.config/clickahead/anthropic.env` with `python-dotenv`, giving that full path (with `~` expanded) and passing the key to the client directly. No other key file is searched, and a key set in the shell is not used.
- **Ends with:** how many worked, how many need review, and the tokens used. Replies that couldn't be parsed aren't in the token count, because the SDK raises an error without giving their usage.
- **On failure:**
  - PDF unreadable or password-protected, or no text in it (likely a scan): `needs_review` with the reason, no API call; continue.
  - Timeout, connection, server or rate limit error: the SDK retries twice, then `needs_review`; continue.
  - Reply refused, cut off or not matching the fields: discard it, `needs_review`; continue.
  - Key missing or refused, no credit, or spending limit reached: stop with a clear message that never shows the key, and an error code. The old `extracted.json` is left alone, and results from the stopped run are not saved.

### 3. Check: `checks.py`

- **Built so far:** every rule below, on the invoices in `extracted.json` only. Still to come with the database: comparing with earlier invoices, saving flags and statuses, and rechecking or cancelling approvals.
- **Input:** the invoices in `extracted.json`, the PO list, and earlier invoices in the database. Runs after extraction finishes, because duplicates need the whole set. Every `run` also rechecks invoices that are `needs_review` or `approved`.
- **Output:** a list of flags per invoice (text, `rule: plain-English reason`), status `needs_review`. Plain code, no AI. Flags inform the reviewer; they never reject.

| Rule | Flags when |
|---|---|
| Missing field | any of the six is empty (a missing PO number is also flagged by PO exists) |
| Date | not a valid date, or in the future |
| Amounts | the total or a line amount isn't a plain number such as `1234.50`; an unclear one such as `1.234,50` is flagged, never guessed |
| Line items | they don't add up to the total |
| PO exists | the PO number is empty or isn't in the list |
| PO vendor | the vendor differs from the PO's vendor |
| PO amount | the total differs from the PO amount by any cent; `check_amount` can take a tolerance, a fraction of the PO amount such as 0.20, but the run uses 0 |
| PO reused | another invoice uses the same PO |
| Duplicate number | any other invoice has the same number, **whatever the vendor**; includes rejected and exported ones |

- **On failure:** if a rule crashes or lacks the data it needs, it adds the flag "could not check". It never counts as a pass. So an unknown PO also gives "could not check" for PO vendor and PO amount, and a missing invoice number gives it for the duplicate rule. An entry with no invoice gets its `needs_review` reason as its flag. Other rules and invoices continue.
- **If flags change after approval** (say a duplicate arrives later), an unexported approval is cancelled and the invoice returns to `needs_review`. If already exported, it stays exported and the new invoice's flag names it.

### 4. Review

#### Version 1: `app.py` (built)

- **Input:** `extracted.json` and `purchase_orders.csv`. The page runs the checks itself. If a file is missing or unusable, it says so in plain English.
- **Page:** a Streamlit table with one row per invoice, flagged ones first with a warning icon. Only Approve and Note can be edited. It shows how many invoices there are, how many are flagged and how many are approved.
  - Every row starts unticked. "Tick all clean rows" never ticks a flagged one.
  - Approving a flagged invoice requires a note. Until it has one, the page names the row and the download is disabled.
  - An invoice that couldn't be read can't be approved. Ticking it also disables the download until it is unticked.
  - The PDF isn't shown. The page reminds the reviewer to compare each invoice with its PDF.
- **Output:** "Download approved CSV", with the ticked rows only: file, vendor, invoice number, date, total, PO number, flags, note. Totals are written exactly as extracted. Text that a spreadsheet would run as a formula is made harmless. It is disabled when nothing is ticked.
- **Not in version 1:** saved decisions, rejecting or retrying, and the reviewer's name.

#### Later version: `review.py`

- **Input:** `needs_review` and `failed` invoices.
- **Output:** a decision: approved or rejected, by whom, when, an optional note, and the exact version of the data they saw.
- **Page:** a small Flask app, reachable only from this computer (`127.0.0.1`). It shows the PDF beside the fields, with flags at the top. Decisions are made one invoice at a time.
  - The page reminds the reviewer to compare the fields with the PDF even when there are no flags, because the checks can't tell if a value was misread.
  - The reviewer types their name, and a decision without one is refused. The name is recorded, not verified.
  - Approving a flagged invoice requires a note.
  - A `failed` invoice can be retried or rejected, not approved.
  - Fields can't be edited: a misread invoice is retried or rejected.
- **On failure:**
  - Decision can't be saved: show an error; the invoice stays undecided.
  - Data changed since the page opened: refuse the decision and reload.
  - Request not from our own page: refuse it (form token), so another website can't trigger an approval.
  - One invoice can't be displayed: show the error on that one; the rest still work.

### 5. Export: `export.py` (later version)

In version 1, the download button on the review page does this job.

- **Input:** `approved` invoices not yet exported. It rechecks that each approval matches the current data.
- **Output:** a new `exports/approved_<date-time>.csv`, one row per invoice: vendor, invoice number, date, total, PO number, line items (as JSON), approved by, approved at, note, source file. Those invoices become `exported`, so a later export doesn't repeat them.
- **On failure:**
  - Approval missing or out of date: leave the invoice out and say so.
  - One row can't be written: leave it `approved`, report it, export the rest.
  - Disk or file error: the CSV is written under a temporary name and renamed only when complete, so no partial file appears. Nothing is marked `exported`.
  - Crash between renaming and marking: the batch is recorded before writing, so the next export finishes marking it instead of exporting twice.
  - Nothing approved: say so and create no file.
  - Text that a spreadsheet would run as a formula (starting with `=`, `+`, `-`, `@`) is made harmless.

Every command ends with counts and the name and reason for each failure.

## Data and privacy

- The text of each invoice is sent to the Claude API, not the PDF itself. `claude-haiku-5-5` is not one of the models for which Anthropic requires 30-day retention. That doesn't mean nothing is kept: the API account's own retention terms still apply, so check them before using real client invoices ([Anthropic's retention page](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)).
- Everything else stays on this computer. `extracted.json` is in `.gitignore`. Add `data/` and `exports/` to `.gitignore`. Before real invoices go in, add `invoices/` and `purchase_orders.csv` too, so client files can't be committed.
- The API key stays in `~/.config/clickahead/anthropic.env`, outside the repo. It is never copied into the repo, the database or a log.

## Expected result on the sample invoices

`make_invoices.py` plants three errors, which affect four invoices:

| Invoice | Expected flag |
|---|---|
| 04 | PO-9999 isn't in the list, so PO vendor and PO amount say "could not check" |
| 07 | total 891.25, PO-5007 is 775.00 |
| 02 and 09 | both use INV-1002, from Northwind Parts and Globex Office |
| 01, 03, 05, 06, 08, 10 | none |

## Build order

Version 1 is built: `extract.py`, `checks.py`, `app.py`. For the later version:

1. Add `anthropic`, `pydantic`, `python-dotenv` and `flask`, confirming they install on Python 3.15. Then `models.py`, `store.py`.
2. `intake.py`; `checks.py` (built, with tests that need no API).
3. `extract.py` (built, with offline tests using a fake client), then one real run on the 10 samples.
4. `review.py`, then `export.py`.

**Tests that must pass for version 1:** `uv run pytest -q`, which needs no API.

**Tests that must pass for the later version:**
- The sample results match the table above.
- With a corrupt PDF added, the other 10 still reach review.
- Export with no approvals creates no file.
- An approval is cancelled when the data or flags change.
- Exporting twice doesn't repeat an invoice.
- `INV-1002` and `inv 1002` from different vendors are flagged as duplicates.
- A run stopped midway or by a rate limit can be run again, and every invoice reaches review.
- A retried invoice goes through every check before it can be approved.
