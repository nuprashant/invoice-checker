# Invoice checker

This tool reads invoice PDFs, compares them with your list of purchase orders (POs), and shows you anything that doesn't match. You decide which invoices to approve, then download the approved ones as a spreadsheet file (CSV).

It works in three steps:

1. **Extract:** Claude, an AI service made by Anthropic, reads the text of each invoice and picks out the vendor, invoice number, date, total, PO number and line items.
2. **Check:** fixed rules, with no AI, compare those details with your PO list and flag problems.
3. **Review:** you look at every invoice on a web page, tick the ones you approve, and download them.

It doesn't pay, send or reject anything.

> **Before you rely on it:** it has been tested only on 10 made-up invoices, all with the same simple layout. It hasn't been tried on real ones. Claude can misread a value, and the rules can't always tell, so compare every invoice with its PDF, even when it has no flags.

## Setup

You do this once. The instructions are for a Mac. Type the commands into the Terminal app, pressing Return after each one.

**1. Install uv.** This is the program that runs the tool. Follow the [uv installation instructions](https://docs.astral.sh/uv/getting-started/installation/), then close Terminal and open it again.

**2. Go to the project folder.** Type `cd`, then a space, drag the `invoice-checker` folder from Finder into the Terminal window, and press Return. Do this each time you open a new Terminal window.

**3. Install what the tool needs.** This needs an internet connection.

```bash
uv sync --locked
```

**4. Add your Anthropic API key.** The key works like a password and lets the tool use Claude. Anthropic charges for this use. These commands make a private file for the key and open it:

```bash
mkdir -p ~/.config/clickahead
touch ~/.config/clickahead/anthropic.env
chmod 600 ~/.config/clickahead/anthropic.env
open -e ~/.config/clickahead/anthropic.env
```

Add this line, with your own key after the `=`, then save and close the file:

```
ANTHROPIC_API_KEY=your-key-here
```

Don't email the key or put it in the project folder.

**5. Add your files.** The project comes with made-up samples, which are useful for a first try. When you're ready to use your own:

- Remove the sample PDFs from the `invoices` folder and put yours there. File names must end in `.pdf`.
- Replace `purchase_orders.csv` with your own list, keeping that file name. It needs the columns `po_number`, `vendor` and `amount`, with one row per PO. Write amounts as plain numbers, such as `1250.00`, with no commas or currency signs.

Don't run `make_invoices.py` after that. It makes the samples again and overwrites `purchase_orders.csv`.

## How to run each step

### Step 1: Extract

```bash
uv run extract.py
```

This sends the text of every invoice in the `invoices` folder to Claude and saves the answers in a file called `extracted.json`.

It prints `ok`, or the reason for a problem, beside each invoice. It ends with how many worked, how many need review, and how much Claude was used, counted in "tokens".

- If one invoice can't be read, the others still continue.
- If the key is missing or refused, or the account has no credit, the whole run stops and the previous `extracted.json` is kept.
- Every run reads **all** the invoices in the folder again, and is charged again.

### Step 2: Check

```bash
uv run checks.py
```

This prints the flags for each invoice. It doesn't use Claude or save anything. It's optional, because the review page runs the same checks itself.

### Step 3: Review

```bash
uv run streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Type the whole line. The first setting stops other computers on your network from opening the page. The second stops Streamlit, the software that shows the page, from sending usage statistics to its makers.

The page should open in your browser. If it doesn't, copy the address shown in Terminal into your browser. Then:

1. Open each PDF yourself and compare it with its row. The page doesn't show the PDF. Flagged invoices are listed first.
2. Tick **Approve** for each invoice you accept. Nothing is ticked at the start.
3. To approve a flagged invoice, write a **Note** saying why. You can't download until you do, or untick it.
4. An invoice marked "Couldn't be read" can't be approved. Handle it by hand.
5. Click **Download approved CSV**. The file has only the invoices you ticked, with their flags and notes.

**Tick all clean rows** ticks every invoice with no flags at once. Use it only after you've compared those invoices with their PDFs.

**Download before you close or reload the page.** Your ticks and notes aren't saved. They're also cleared if the invoice data or PO list changes and the page reloads its data.

To stop the page, press Control+C in Terminal.

## What the rules check

A flag means "please look at this". It never rejects an invoice.

| Rule | It flags an invoice when |
|---|---|
| Missing field | The vendor, invoice number, date, total, PO number or line items are empty. |
| Date | The date isn't valid, or is in the future. |
| Amounts | The total or a line amount is empty or isn't a plain number. |
| Line items | The line amounts don't add up exactly to the total. |
| PO exists | The invoice has no PO number, or its PO number isn't in your list. |
| PO vendor | The vendor's name differs from the one on the PO. Capital letters and extra spaces don't matter, but "Acme" and "Acme Ltd" count as different. |
| PO amount | The total differs from the PO amount, higher or lower, even by one cent. |
| PO reused | Another invoice in the same batch has the same PO number. |
| Duplicate number | Another invoice in the same batch has the same invoice number, **even from a different vendor**. Capital letters, spaces, punctuation and leading zeros are ignored, so `INV-1002` and `inv 01002` match. Every invoice sharing the number is flagged. |

**"Could not check"** means a rule didn't have what it needed. For example, if a PO isn't in your list, there is no amount to compare. It counts as a flag, never as a pass.

If a PO number appears twice in your list, the tool uses the vendor and amount from neither row, and invoices for that PO say "could not check". Step 2 prints problems it finds in the PO list.

## What it can't do yet

- **Read scanned PDFs.** It reads only text stored in the PDF, not pictures of text. A scan with no text is marked "Couldn't be read".
- **Save decisions between visits.** Ticks and notes are lost when you close or reload the page. The CSV you download is the only record.
- **Remember earlier batches.** It compares only the invoices in the current batch, so it won't notice one you approved last month, or stop you downloading the same invoice twice.
- **Notice every misread value.** If a wrong value still fits the rules, nothing is flagged.
- **Handle part-payments.** A PO billed over several invoices will be flagged, because each total must equal the full PO amount.
- **Check currencies.** It compares numbers only, so 100 dollars and 100 euros look the same.
- **Show line items on the review page or in the CSV.** They are used only in the checks.
- **Correct a value, reject an invoice, or record who approved it.**

## Data handling

### What is sent to Claude

When you run Step 1, **the text of each invoice** is sent over the internet to Anthropic's Claude service. **The PDF file itself is not sent.**

This is *all* the text the tool finds in the PDF, not just the details it needs. If an invoice includes names, addresses or bank details as text, those are sent too. Short, fixed instructions telling Claude what to pick out go with it.

Steps 2 and 3 send nothing to Claude.

### What stays on the computer

With the commands in this README, the tool keeps these on your computer:

- the PDF files
- your PO list
- `extracted.json`, which holds the details Claude picked out
- the results of the checks, and your ticks and notes
- the CSV you download

Your API key is stored on your computer, outside the project folder. It is sent to Anthropic only to identify your account.

Two things would change this:

- **Putting the review page on a server.** `extracted.json` and the PO list are then stored on that server too, and what you see and type on the page passes through it. `deploy/DEPLOY.md` has the technical steps, including HTTPS and a password.
- **Sharing the project through Git**, a tool developers use to share code. `extracted.json` is set to be left out, but **the `invoices` folder and `purchase_orders.csv` are not**. Ask your developer to exclude them before you add real files.

### A person approves every row before export

Only ticked invoices go into the CSV. Every invoice starts unticked, and neither Claude nor the rules can tick one. A person must tick it, either one by one or with **Tick all clean rows**, which never ticks a flagged invoice. The tool can't confirm that the person looked at the PDF first.

### Anthropic's terms

Checked on 2026-12-30. Terms change, so read the current pages before using real invoices.

**Is the invoice text used to train AI models?** No, according to Anthropic's commercial terms: "Anthropic may not train models on Customer Content from Services." Source: [Commercial Terms of Service](https://www.anthropic.com/legal/commercial-terms)

**How long does Anthropic keep the invoice text?** Its policy for API users is to delete it automatically within 30 days. It can be kept longer in some cases, such as when the law requires it, or for up to 2 years if it is flagged as breaking Anthropic's usage policy. Source: [How long do you store my organization's data?](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)

Don't use real invoices until you've read these terms and are comfortable with them.
