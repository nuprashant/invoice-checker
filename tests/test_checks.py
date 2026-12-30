"""Each rule passes on good data and flags bad data. No files needed, no API."""

import datetime as dt
import json
from decimal import Decimal

import pytest

import checks

POS = {
    "PO-1": {"vendor": "Acme", "amount": Decimal("100.00")},
    "PO-2": {"vendor": "Acme", "amount": None},  # a bad row in the PO file
}


def invoice(**changes):
    return {
        "vendor": "Acme",
        "invoice_number": "INV-1",
        "date": "2026-12-01",
        "total": "100.00",
        "po_number": "PO-1",
        "line_items": [
            {"description": "Fee", "amount": "99.90"},
            {"description": "Post", "amount": "0.10"},
        ],
    } | changes


def assert_flag(flags, *parts):
    assert len(flags) == 1
    for part in parts:
        assert part in flags[0]


# One invoice


def test_missing_pass():
    assert checks.check_missing(invoice()) == []


@pytest.mark.parametrize("field", checks.REQUIRED)
@pytest.mark.parametrize("empty", [None, "", "  ", []])
def test_missing_fail(field, empty):
    flags = checks.check_missing(invoice(**{field: empty}))
    assert flags == [f"Missing field: {checks.REQUIRED[field]} is empty"]


def test_date_pass():
    assert checks.check_date(invoice(), today=dt.date(2026, 12, 1)) == []


@pytest.mark.parametrize(
    "date, expected",
    [
        ("2026-12-02", "future"),
        ("2026-02-30", "valid"),
        ("01/12/2026", "valid"),
        (None, "could not check"),
    ],
)
def test_date_fail(date, expected):
    flags = checks.check_date(invoice(date=date), today=dt.date(2026, 12, 1))
    assert_flag(flags, "Date:", expected)


def test_amount_format_pass():
    assert checks.check_amount_format(invoice()) == []


@pytest.mark.parametrize("bad", ["1.234,50", "1,234.50", "$5", "NaN", "", None, 1.5])
def test_amount_format_fail(bad):
    assert_flag(checks.check_amount_format(invoice(total=bad)), "Amounts: total")
    items = [{"description": "Fee", "amount": bad}]
    flags = checks.check_amount_format(invoice(line_items=items))
    assert_flag(flags, "Amounts: line 1")


def test_line_items_pass():
    assert checks.check_line_items(invoice()) == []


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"total": "100.01"}, "add up to 100.00"),
        ({"total": "abc"}, "could not check"),
        ({"line_items": []}, "could not check"),
        ({"line_items": [{"amount": None}]}, "could not check"),
        ({"line_items": ["odd"]}, "could not check"),
    ],
)
def test_line_items_fail(changes, expected):
    assert_flag(checks.check_line_items(invoice(**changes)), "Line items:", expected)


def test_po_match_pass():
    assert checks.check_po_match(invoice(), POS) == []
    assert checks.check_po_match(invoice(po_number=" po-1 "), POS) == []


@pytest.mark.parametrize("po", ["PO-9", None, ""])
def test_po_match_fail(po):
    flags = checks.check_po_match(invoice(po_number=po), POS)
    assert_flag(flags, "PO exists:")
    assert "could not check" not in flags[0]


def test_po_vendor_pass():
    assert checks.check_po_vendor(invoice(vendor="ACME "), POS) == []


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"vendor": "Globex"}, "from Globex"),
        ({"vendor": None}, "could not check"),
        ({"po_number": "PO-9"}, "could not check"),
    ],
)
def test_po_vendor_fail(changes, expected):
    assert_flag(checks.check_po_vendor(invoice(**changes), POS), "PO vendor:", expected)


def test_amount_pass():
    assert checks.check_amount(invoice(total="100"), POS) == []


@pytest.mark.parametrize("total", ["100.01", "99.99"])
def test_amount_fail(total):
    assert_flag(checks.check_amount(invoice(total=total), POS), "PO amount: total is")


@pytest.mark.parametrize("tolerance", [0.20, "0.20", Decimal("0.20")])
def test_amount_tolerance(tolerance):
    for total in ("80", "120.00"):
        assert checks.check_amount(invoice(total=total), POS, tolerance) == []
    for total in ("79.99", "120.01"):
        flags = checks.check_amount(invoice(total=total), POS, tolerance)
        assert_flag(flags, "PO amount: total is")


@pytest.mark.parametrize(
    "changes, tolerance",
    [
        ({"total": None}, 0),
        ({"total": "1.234,50"}, 0),
        ({"total": 100.0}, 0),
        ({"po_number": None}, 0),
        ({"po_number": "PO-9"}, 0),
        ({"po_number": "PO-2"}, 0),
        ({}, "lots"),
        ({}, float("inf")),
        ({}, -1),
    ],
)
def test_amount_could_not_check(changes, tolerance):
    flags = checks.check_amount(invoice(**changes), POS, tolerance)
    assert_flag(flags, "PO amount: could not check")


# All invoices


def test_duplicates_pass():
    numbers = ["INV-1002", "INV-1003", "INV-10020", "INV-2"]
    invoices = [invoice(invoice_number=n) for n in numbers]
    assert checks.check_duplicates(invoices) == [[], [], [], []]


@pytest.mark.parametrize(
    "a, b",
    [
        ("INV-1002", "INV-1002"),
        ("INV-1002", "inv 1002"),
        ("INV-1002", "INV-01002"),
        ("INV-1002", "INV.1 002"),
        ("INV-2026-001", "INV-2026-1"),
        ("INV-2026-001", "INV2026001"),
        ("0042", "42"),
    ],
)
def test_duplicates_fail_whatever_the_vendor(a, b):
    flags = checks.check_duplicates(
        [
            invoice(invoice_number=a, vendor="Acme"),
            invoice(invoice_number="INV-7"),
            invoice(invoice_number=b, vendor="Globex"),
        ]
    )
    assert_flag(flags[0], "Duplicate number:", "from Globex")
    assert flags[1] == []
    assert_flag(flags[2], "Duplicate number:", "from Acme")


def test_missing_numbers_are_not_duplicates():
    numbers = [None, None, "", "", "--", "--", 5, 5]
    for flags in checks.check_duplicates([invoice(invoice_number=n) for n in numbers]):
        assert_flag(flags, "Duplicate number: could not check")


def test_po_reused_pass():
    invoices = [invoice(), invoice(po_number="PO-2")]
    assert checks.check_po_reused(invoices) == [[], []]


def test_po_reused_fail():
    invoices = [invoice(), invoice(po_number="po-1"), invoice(po_number=None)]
    first, second, missing = checks.check_po_reused(invoices)
    assert_flag(first, "PO reused: PO-1 is also used by")
    assert_flag(second, "PO reused: po-1 is also used by")
    assert_flag(missing, "PO reused: could not check")


# load_pos


def test_load_pos(tmp_path):
    path = tmp_path / "pos.csv"
    path.write_text("po_number,vendor,amount\npo-1,Acme,100.10\n")
    pos = checks.load_pos(path)
    assert pos == {"PO-1": {"vendor": "Acme", "amount": Decimal("100.10")}}


def test_load_pos_does_not_trust_bad_rows(tmp_path, capsys):
    path = tmp_path / "pos.csv"
    path.write_text(
        "po_number,vendor,amount\n"
        "PO-1,Acme,100\n"
        "PO-2,Acme,abc\n"
        "PO-3,Acme,5\n"
        "po-3,Acme,6\n"
        "PO-4,Acme,1,250.00\n"
        ",Acme,7\n"
    )
    pos = checks.load_pos(path)
    assert pos == {
        "PO-1": {"vendor": "Acme", "amount": Decimal("100")},
        "PO-2": {"vendor": "Acme", "amount": None},
        "PO-3": {"vendor": None, "amount": None},
        "PO-4": {"vendor": None, "amount": None},
    }
    reported = capsys.readouterr().err
    for line in (3, 4, 5, 6, 7):
        assert f"line {line}:" in reported
    for po in ("PO-2", "PO-3", "PO-4"):
        flags = checks.check_amount(invoice(po_number=po), pos)
        assert_flag(flags, "could not check")


def test_load_pos_stops_on_wrong_columns(tmp_path):
    path = tmp_path / "pos.csv"
    path.write_text("po,vendor,amount\nPO-1,Acme,100\n")
    with pytest.raises(ValueError, match="po_number"):
        checks.load_pos(path)


# run_checks and the command


def entry(file, inv, reason=None):
    return {"file": file, "invoice": inv, "needs_review": reason}


def test_run_checks():
    results = checks.run_checks(
        [
            entry("a.pdf", invoice()),
            entry("b.pdf", None, "no text in the PDF"),
            entry("c.pdf", None),
            entry("d.pdf", {}),
            entry("e.pdf", ["odd"]),
            "odd",
        ],
        POS,
    )
    a, b, c, d, e, f = results
    assert a == {
        "file": "a.pdf",
        "invoice_number": "INV-1",
        "total": "100.00",
        "flags": [],
    }
    assert b == {
        "file": "b.pdf",
        "invoice_number": None,
        "total": None,
        "flags": ["no text in the PDF"],
    }
    assert sum("Missing field" in flag for flag in d["flags"]) == 6
    for result in (c, e, f):
        assert_flag(result["flags"], "could not check")


def test_run_checks_applies_every_rule():
    bad = invoice(
        vendor="Globex", date="2999-01-01", total="50", line_items=[{"amount": "x"}]
    )
    unknown = invoice(vendor=None, po_number="PO-9", invoice_number="INV-2")
    results = checks.run_checks(
        [entry(f, i) for f, i in (("a", bad), ("b", invoice()), ("c", unknown))], POS
    )
    rules = {flag.split(":")[0] for r in results for flag in r["flags"]}
    assert rules == {
        "Missing field",
        "Date",
        "Amounts",
        "Line items",
        "PO exists",
        "PO vendor",
        "PO amount",
        "PO reused",
        "Duplicate number",
    }


def test_main_prints_each_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(checks, "EXTRACTED", tmp_path / "extracted.json")
    monkeypatch.setattr(checks, "PURCHASE_ORDERS", tmp_path / "pos.csv")
    with pytest.raises(SystemExit, match="Run extract.py first"):
        checks.main()

    (tmp_path / "pos.csv").write_text("po_number,vendor,amount\nPO-1,Acme,100\n")
    entries = [entry("a.pdf", invoice()), entry("b.pdf", None, "a scan")]
    (tmp_path / "extracted.json").write_text(json.dumps(entries))
    checks.main()
    out = capsys.readouterr().out
    assert "a.pdf: no flags\nb.pdf:\n  - a scan\n" in out
    assert "Flagged: 1" in out
