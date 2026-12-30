"""The review page: tick the invoices to approve, then download them as a CSV.

Start it with: uv run streamlit run app.py
Nothing is saved between visits. No AI and no API calls here.
"""

import csv
import io
import json

import pandas as pd
import streamlit as st

import checks

CLEAN = "Clean"
FLAGGED = "⚠️ Flagged"
UNREADABLE = "⚠️ Couldn't be read"

# A row is a dict with these keys, which are also the column headings.
COLUMNS = [
    "Approve",
    "Status",
    "File",
    "Vendor",
    "Invoice number",
    "Date",
    "Total",
    "PO number",
    "Flags",
    "Note",
]
EDITABLE = ["Approve", "Note"]
CSV_COLUMNS = [c for c in COLUMNS if c not in ("Approve", "Status")]


class LoadError(Exception):
    """The input can't be used. The message is shown on the page."""


def load_entries(path):
    try:
        entries = json.loads(path.read_text("utf-8"))
    except FileNotFoundError as e:
        raise LoadError(
            f"{path.name} is missing. Run `uv run extract.py` to read the invoices,"
            " then reload this page."
        ) from e
    except (OSError, ValueError) as e:
        raise LoadError(
            f"{path.name} couldn't be read. Run `uv run extract.py` to make it again,"
            " then reload this page."
        ) from e
    if not isinstance(entries, list):
        raise LoadError(
            f"{path.name} isn't a list of invoices. Run `uv run extract.py` to make it"
            " again, then reload this page."
        )
    return entries


def load_purchase_orders(path):
    try:
        return checks.load_pos(path)
    except FileNotFoundError as e:
        raise LoadError(
            f"{path.name} is missing. Put the purchase order list in the project"
            " folder, then reload this page."
        ) from e
    except (OSError, ValueError, csv.Error) as e:
        raise LoadError(
            f"{path.name} couldn't be read. It must be a CSV file with the columns"
            " po_number, vendor and amount."
        ) from e


def show(value):
    return "" if value is None else str(value)


def build_rows(entries, pos):
    """One unticked row per entry, flagged ones first."""
    rows = []
    for entry, result in zip(entries, checks.run_checks(entries, pos), strict=True):
        inv = entry.get("invoice") if isinstance(entry, dict) else None
        if not isinstance(inv, dict):
            status, inv = UNREADABLE, {}
        else:
            status = FLAGGED if result["flags"] else CLEAN
        rows.append(
            {
                "Approve": False,
                "Status": status,
                "File": show(result["file"]),
                "Vendor": show(inv.get("vendor")),
                "Invoice number": show(inv.get("invoice_number")),
                "Date": show(inv.get("date")),
                "Total": show(inv.get("total")),  # stays text, so it stays exact
                "PO number": show(inv.get("po_number")),
                "Flags": "; ".join(result["flags"]),
                "Note": "",
            }
        )
    return sorted(rows, key=lambda row: row["Status"] == CLEAN)


def apply_edits(rows, edited_rows):
    """Rows with the table's edits, {row position: {column: value}}, applied."""
    rows = [dict(row) for row in rows]
    for position, changes in edited_rows.items():
        row = rows[int(position)]
        if "Approve" in changes:
            row["Approve"] = changes["Approve"] is True
        if "Note" in changes:
            row["Note"] = show(changes["Note"])
    return rows


def tick_clean(rows):
    """Tick every clean row. Other rows and all notes stay as they are."""
    return [row | {"Approve": True} if row["Status"] == CLEAN else row for row in rows]


def problem(row):
    """Why this ticked row can't be approved yet, or None."""
    if not row["Approve"]:
        return None
    if row["Status"] == UNREADABLE:
        return f"{row['File']} couldn't be read, so it can't be approved. Untick it."
    if row["Status"] != CLEAN and not row["Note"].strip():
        name = f"{row['File']} ({row['Invoice number'] or 'no invoice number'})"
        return f"{name} is flagged. Add a note saying why you approve it, or untick it."
    return None


def find_problems(rows):
    return [found for row in rows if (found := problem(row))]


def approved_rows(rows):
    return [row for row in rows if row["Approve"] and not problem(row)]


def count_rows(rows):
    return {
        "Total": len(rows),
        "Flagged": sum(row["Status"] != CLEAN for row in rows),
        "Approved": len(approved_rows(rows)),
    }


def can_download(rows):
    return bool(approved_rows(rows)) and not find_problems(rows)


def harmless(value):
    """Put ' before text that a spreadsheet would run as a formula."""
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def make_csv(rows):
    """The approved rows as CSV bytes. The BOM makes Excel read accents correctly."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for row in approved_rows(rows):
        # A plain number such as -50.00 can't be a formula, so it is left exact.
        writer.writerow(
            row[c]
            if c == "Total" and checks.amount(row[c]) is not None
            else harmless(row[c])
            for c in CSV_COLUMNS
        )
    return out.getvalue().encode("utf-8-sig")


# The page


def editor_key():
    return f"table_{st.session_state.version}"


def current_rows():
    """The rows as the person now sees them, with their ticks and notes."""
    edits = st.session_state.get(editor_key(), {}).get("edited_rows", {})
    return apply_edits(st.session_state.rows, edits)


def start_table(rows):
    """Show rows in a new table. The new key drops edits made in the old one."""
    st.session_state.rows = rows
    st.session_state.version = st.session_state.get("version", 0) + 1


def on_tick_clean():
    start_table(tick_clean(current_rows()))


def main():
    st.set_page_config(page_title="Invoice review", layout="wide")
    st.title("Invoice review")

    try:
        entries = load_entries(checks.EXTRACTED)
        pos = load_purchase_orders(checks.PURCHASE_ORDERS)
    except LoadError as e:
        st.error(str(e))
        return

    # An approval only counts for the data the person saw.
    loaded = build_rows(entries, pos)
    if st.session_state.get("loaded") != loaded:
        if "loaded" in st.session_state:
            st.warning("The invoice data changed, so all ticks and notes were cleared.")
        st.session_state.loaded = loaded
        start_table(loaded)

    if not loaded:
        st.info("There are no invoices to review.")
        return

    st.caption(
        "Compare each invoice with its PDF, even when it has no flags: the checks can't"
        " tell if a value was misread. Ticks and notes are lost when you close or"
        " reload this page."
    )
    counts = st.container()  # filled in below, once the table's edits are known
    st.button("Tick all clean rows", on_click=on_tick_clean)
    st.data_editor(
        pd.DataFrame(st.session_state.rows, columns=COLUMNS),
        key=editor_key(),
        disabled=[c for c in COLUMNS if c not in EDITABLE],
        column_config={
            "Approve": st.column_config.CheckboxColumn(),
            "Flags": st.column_config.TextColumn(width="large"),
            "Note": st.column_config.TextColumn(width="medium"),
        },
        num_rows="fixed",
        hide_index=True,
        width="stretch",
    )

    rows = current_rows()
    for column, (label, number) in zip(counts.columns(3), count_rows(rows).items()):
        column.metric(label, number)
    for message in find_problems(rows):
        st.error(message)
    st.download_button(
        "Download approved CSV",
        data=make_csv(rows),
        file_name="approved_invoices.csv",
        mime="text/csv",
        disabled=not can_download(rows),
        on_click="ignore",
    )


if __name__ == "__main__":
    main()
