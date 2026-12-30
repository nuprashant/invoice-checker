# Invoice checker: pipeline design

## Rules that always hold

1. **One bad invoice never stops the others.** Each invoice is processed and saved separately. An error is recorded on that invoice, and the run continues.
2. **Nothing is exported unless a person approved it.** Only the review page can record an approval. There is no auto-approve and no export override.
3. **A repeated invoice number is flagged even if the vendor is different.** Every invoice sharing the number is flagged, not just the later one.

## Overview

```
invoices/*.pdf ─────┐
purchase_orders.csv ┴> intake > extract > check > review (person) > export > exports/*.csv
                          └────────┴───── data/invoices.db ─┴──────────┘
```

| Command | Steps |
|---|---|
| `invoice-checker run` | intake, extract, check |
| `invoice-checker review` | opens the review page |
| `invoice-checker export` | export |

All code goes in `src/invoice_checker/`. Besides the five step files below:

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
  - One bad or repeated PO row: report it and continue. No amount is taken from it (for a repeated PO, from any of its rows), and invoices using that PO are flagged "could not check".
  - PDF replaced under the same name: treated as a new invoice needing its own approval. The old record can no longer be exported.
  - Same PDF under two names: both are kept, and the duplicate rule flags them.

### 2. Extract: `extract.py`

- **Input:** one `new` invoice's PDF, sent to the Claude API as a document. One call per invoice.
- **Output:** the six fields, saved immediately as `extracted`, so a crash loses at most one call.
- **How:** Anthropic Python SDK with structured output (`messages.parse` and a Pydantic model), using `claude-haiku-5-5`. The model gets no tools, and text inside a PDF is treated as data. It only reads fields; it never judges or approves.
- **API key:** `run` loads `ANTHROPIC_API_KEY` from `~/.config/clickahead/anthropic.env` with `python-dotenv`, giving that full path (with `~` expanded) and passing the key to the client directly. No other key file is searched, and this key wins over one already set in the shell.
- **On failure:**
  - Key file missing or unreadable, or no `ANTHROPIC_API_KEY` in it: stop before any API call, naming the path and the variable but never the value. Invoices stay `new`.
  - Timeout, connection or server error: the SDK retries twice, then the invoice is `failed`; continue. Three such failures in a row mean an outage: stop calling and set those three back to `new`.
  - Rate or spending limit still hit after the retries: stop calling. That invoice and the remaining ones stay `new`.
  - Reply refused, cut off or not matching the fields: discard it. Retry once unless refused, then `failed`; continue.
  - PDF rejected by the API (such as password-protected): `failed`; continue.
  - Bad credentials or no credit: stop calling, since every call would fail. That invoice and the remaining ones stay `new` for the next run.
  - However extraction ends, the check step still runs on everything extracted so far.

### 3. Check: `check.py`

- **Input:** all `extracted` invoices, including any left by an interrupted run, the PO list, and earlier invoices in the database. Runs after extraction finishes, because duplicates need the whole set. Every `run` also rechecks invoices that are `needs_review` or `approved`.
- **Output:** a list of flags per invoice (rule + plain-English reason), status `needs_review`. Plain code, no AI. Flags inform the reviewer; they never reject.

| Rule | Flags when |
|---|---|
| Missing field | any of the six is empty |
| Date | not a valid date, or in the future |
| Amounts | the total or a line amount isn't a plain number such as `1234.50`; an unclear one such as `1.234,50` is flagged, never guessed |
| Line items | they don't add up to the total |
| PO exists | the PO number isn't in the list |
| PO vendor | the vendor differs from the PO's vendor |
| PO amount | the total differs from the PO amount by any cent |
| PO reused | another invoice uses the same PO |
| Duplicate number | any other invoice has the same number, **whatever the vendor**; includes rejected and exported ones |

- **On failure:** if a rule crashes or lacks the data it needs, it adds the flag "could not check". It never counts as a pass. Other rules and invoices continue.
- **If flags change after approval** (say a duplicate arrives later), an unexported approval is cancelled and the invoice returns to `needs_review`. If already exported, it stays exported and the new invoice's flag names it.

### 4. Review: `review.py`

- **Input:** `needs_review` and `failed` invoices.
- **Output:** a decision: approved or rejected, by whom, when, an optional note, and the exact version of the data they saw.
- **Page:** a small Flask app, reachable only from this computer (`127.0.0.1`). It shows the PDF beside the fields, with flags at the top. Decisions are made one invoice at a time.
  - The page reminds the reviewer to compare the fields with the PDF even when there are no flags, because the checks can't tell if a value was misread.
  - The reviewer types their name, and a decision without one is refused. The name is recorded, not verified.
  - Approving a flagged invoice requires a note.
  - A `failed` invoice can be retried or rejected, not approved.
  - Fields can't be edited in version 1: a misread invoice is retried or rejected.
- **On failure:**
  - Decision can't be saved: show an error; the invoice stays undecided.
  - Data changed since the page opened: refuse the decision and reload.
  - Request not from our own page: refuse it (form token), so another website can't trigger an approval.
  - One invoice can't be displayed: show the error on that one; the rest still work.

### 5. Export: `export.py`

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

- Invoice PDFs are sent to the Claude API. `claude-haiku-5-5` is not one of the models for which Anthropic requires 30-day retention. That doesn't mean nothing is kept: the API account's own retention terms still apply, so check them before using real client invoices ([Anthropic's retention page](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)).
- Everything else stays on this computer. Add `data/` and `exports/` to `.gitignore`. Before real invoices go in, add `invoices/` and `purchase_orders.csv` too, so client files can't be committed.
- The API key stays in `~/.config/clickahead/anthropic.env`, outside the repo. It is never copied into the repo, the database or a log.

## Expected result on the sample invoices

`make_invoices.py` plants three errors, which affect four invoices:

| Invoice | Expected flag |
|---|---|
| 04 | PO-9999 isn't in the list |
| 07 | total 891.25, PO-5007 is 775.00 |
| 02 and 09 | both use INV-1002, from Northwind Parts and Globex Office |
| 01, 03, 05, 06, 08, 10 | none |

## Build order

1. Add `anthropic`, `pydantic`, `python-dotenv` and `flask`, confirming they install on Python 3.15. Then `models.py`, `store.py`.
2. `intake.py`, `check.py`, with tests that need no API.
3. `extract.py`, tested with a fake client, then one real run on the 10 samples.
4. `review.py`, then `export.py`.

**Tests that must pass:**
- The sample results match the table above.
- With a corrupt PDF added, the other 10 still reach review.
- Export with no approvals creates no file.
- An approval is cancelled when the data or flags change.
- Exporting twice doesn't repeat an invoice.
- `INV-1002` and `inv 1002` from different vendors are flagged as duplicates.
- A run stopped midway or by a rate limit can be run again, and every invoice reaches review.
- A retried invoice goes through every check before it can be approved.
