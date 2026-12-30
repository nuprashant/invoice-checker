"""The review page's logic, plus the page itself run without a server. No API."""

import csv
import io
import json
from decimal import Decimal

import pytest
from streamlit.testing.v1 import AppTest

import app
import checks

POS = {
    "PO-1": {"vendor": "Acme", "amount": Decimal("100.10")},
    "PO-2": {"vendor": "Acme", "amount": Decimal("100.10")},
}


def entry(file, reason=None, **changes):
    invoice = {
        "vendor": "Acme",
        "invoice_number": "INV-1",
        "date": "2026-12-01",
        "total": "100.10",
        "po_number": "PO-1",
        "line_items": [{"description": "Fee", "amount": "100.10"}],
    } | changes
    return {
        "file": file,
        "invoice": None if reason else invoice,
        "needs_review": reason,
    }


ENTRIES = [
    entry("clean.pdf"),
    entry("flagged.pdf", invoice_number="INV-2", po_number="PO-9"),
    entry("scan.pdf", reason="no text in the PDF"),
    entry("clean2.pdf", invoice_number="INV-3", po_number="PO-2"),
]


@pytest.fixture
def rows():
    return app.build_rows(ENTRIES, POS)


def edit(rows, file, **changes):
    position = [row["File"] for row in rows].index(file)
    return app.apply_edits(rows, {position: changes})


def read_csv(rows):
    text = app.make_csv(rows).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text, newline="")))


# Loading


def test_missing_files_give_a_plain_message(tmp_path):
    with pytest.raises(app.LoadError, match="extracted.json is missing.*extract.py"):
        app.load_entries(tmp_path / "extracted.json")
    with pytest.raises(app.LoadError, match="pos.csv is missing"):
        app.load_purchase_orders(tmp_path / "pos.csv")


@pytest.mark.parametrize("content", [b"{", b"", b"\xff", b'{"a": 1}'])
def test_bad_extracted_gives_a_plain_message(tmp_path, content):
    path = tmp_path / "extracted.json"
    path.write_bytes(content)
    with pytest.raises(app.LoadError, match="extracted.json"):
        app.load_entries(path)


def test_wrong_po_columns_give_a_plain_message(tmp_path):
    path = tmp_path / "pos.csv"
    path.write_text("po,vendor\nPO-1,Acme\n")
    with pytest.raises(app.LoadError, match="po_number, vendor and amount"):
        app.load_purchase_orders(path)


# Rows


def test_rows_start_unticked_with_flagged_first(rows):
    assert [(row["File"], row["Status"]) for row in rows] == [
        ("flagged.pdf", app.FLAGGED),
        ("scan.pdf", app.UNREADABLE),
        ("clean.pdf", app.CLEAN),
        ("clean2.pdf", app.CLEAN),
    ]
    assert not any(row["Approve"] for row in rows)
    assert all(list(row) == app.COLUMNS for row in rows)
    assert "⚠️" in app.FLAGGED and "⚠️" in app.UNREADABLE
    assert "PO-9 isn't in the PO list" in rows[0]["Flags"]
    assert rows[1]["Flags"] == "no text in the PDF"
    assert rows[2]["Total"] == "100.10"


def test_odd_entries_do_not_crash():
    rows = app.build_rows(["odd", {}, {"invoice": ["odd"]}], POS)
    assert [row["Status"] for row in rows] == [app.UNREADABLE] * 3


def test_only_approve_and_note_can_change(rows):
    edited = edit(rows, "clean.pdf", Approve=True, Note="ok", Total="1", Status="x")
    assert edited[2] == rows[2] | {"Approve": True, "Note": "ok"}
    assert rows[2]["Approve"] is False  # the original is untouched
    cleared = edit(edited, "clean.pdf", Approve=None, Note=None)
    assert cleared[2] == rows[2]


def test_tick_clean_never_ticks_flagged_and_keeps_edits(rows):
    rows = edit(rows, "flagged.pdf", Note="asked them")
    ticked = app.tick_clean(rows)
    assert [row["Approve"] for row in ticked] == [False, False, True, True]
    assert ticked[0]["Note"] == "asked them"


# Approving


@pytest.mark.parametrize("note", ["", "  ", None])
def test_flagged_row_needs_a_note(rows, note):
    rows = edit(app.tick_clean(rows), "flagged.pdf", Approve=True, Note=note)
    (message,) = app.find_problems(rows)
    assert "flagged.pdf" in message and "INV-2" in message and "note" in message
    assert not app.can_download(rows)
    assert app.count_rows(rows) == {"Total": 4, "Flagged": 2, "Approved": 2}

    rows = edit(rows, "flagged.pdf", Note="PO is on its way")
    assert app.find_problems(rows) == []
    assert app.can_download(rows)
    assert app.count_rows(rows)["Approved"] == 3


def test_unreadable_row_cannot_be_approved_even_with_a_note(rows):
    rows = edit(app.tick_clean(rows), "scan.pdf", Approve=True, Note="looks fine")
    (message,) = app.find_problems(rows)
    assert "scan.pdf" in message and "can't be approved" in message
    assert not app.can_download(rows)
    assert "scan.pdf" not in [row["File"] for row in read_csv(rows)]


def test_nothing_ticked_disables_download(rows):
    assert not app.can_download(rows)
    assert not app.can_download([])
    assert app.can_download(app.tick_clean(rows))


# CSV


def test_csv_has_only_ticked_rows_with_flags_and_notes(rows):
    rows = edit(rows, "flagged.pdf", Approve=True, Note='Café said "ok",\nby phone')
    (row,) = read_csv(rows)
    assert row == {
        "File": "flagged.pdf",
        "Vendor": "Acme",
        "Invoice number": "INV-2",
        "Date": "2026-12-01",
        "Total": "100.10",
        "PO number": "PO-9",
        "Flags": rows[0]["Flags"],
        "Note": 'Café said "ok",\nby phone',
    }


@pytest.mark.parametrize("start", ["=", "+", "-", "@", " =", "\t=", "\r="])
def test_formulas_are_harmless_in_every_text_column(rows, start):
    bad = start + "1+1"
    text_columns = [c for c in app.CSV_COLUMNS if c != "Total"]
    row = rows[2] | {"Approve": True} | dict.fromkeys(text_columns, bad)
    (written,) = read_csv([row])
    assert all(written[c] == "'" + bad for c in text_columns)


@pytest.mark.parametrize(
    "total, expected",
    [
        ("12345678901234567890.10", "12345678901234567890.10"),
        ("0.10", "0.10"),
        ("-50.00", "-50.00"),  # a credit note: a number, not a formula
        ("-1+1", "'-1+1"),
        ("=1+1", "'=1+1"),
    ],
)
def test_totals_stay_exact(rows, total, expected):
    (written,) = read_csv([rows[2] | {"Approve": True, "Total": total}])
    assert written["Total"] == expected


# The page, run in this process without a server


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "EXTRACTED", tmp_path / "extracted.json")
    monkeypatch.setattr(checks, "PURCHASE_ORDERS", tmp_path / "pos.csv")
    checks.EXTRACTED.write_text(json.dumps(ENTRIES))
    checks.PURCHASE_ORDERS.write_text(
        "po_number,vendor,amount\nPO-1,Acme,100.10\nPO-2,Acme,100.10\n"
    )
    return AppTest.from_file(app.__file__, default_timeout=30)


def metrics(page):
    return {m.label: m.value for m in page.metric}


@pytest.mark.parametrize("name", ["EXTRACTED", "PURCHASE_ORDERS"])
def test_page_shows_a_message_when_a_file_is_missing(page, name):
    getattr(checks, name).unlink()
    page.run()
    assert not page.exception
    assert "is missing" in page.error[0].value


def test_page_ticks_clean_rows_and_resets_when_data_changes(page):
    page.run()
    assert not page.exception
    assert metrics(page) == {"Total": "4", "Flagged": "2", "Approved": "0"}

    page.button[0].click().run()
    assert not page.exception
    assert metrics(page)["Approved"] == "2"

    checks.EXTRACTED.write_text(json.dumps(ENTRIES[:2]))
    page.run()
    assert not page.exception
    assert metrics(page) == {"Total": "2", "Flagged": "1", "Approved": "0"}
    assert "changed" in page.warning[0].value
