"""The errors planted by make_invoices.py are found in the real extracted.json."""

import json

import pytest

import checks

pytestmark = pytest.mark.skipif(
    not checks.EXTRACTED.exists(),
    reason="extracted.json is missing (it isn't committed); run extract.py to make it",
)


@pytest.fixture
def flags():
    entries = json.loads(checks.EXTRACTED.read_text("utf-8"))
    results = checks.run_checks(entries, checks.load_pos(checks.PURCHASE_ORDERS))
    return {r["file"]: r["flags"] for r in results}


def test_unknown_po(flags):
    exists, *rest = flags["invoice_04.pdf"]
    assert exists == "PO exists: PO-9999 isn't in the PO list"
    # With no PO to compare to, these two can't run, and must say so.
    assert [flag.split(",")[0] for flag in rest] == [
        "PO vendor: could not check",
        "PO amount: could not check",
    ]


def test_wrong_amount(flags):
    assert flags["invoice_07.pdf"] == [
        "PO amount: total is 891.25, but PO-5007 is for 775.00"
    ]


def test_duplicate_number(flags):
    assert flags["invoice_02.pdf"] == [
        "Duplicate number: INV-1002 is also used by INV-1002 from Globex Office"
    ]
    assert flags["invoice_09.pdf"] == [
        "Duplicate number: INV-1002 is also used by INV-1002 from Northwind Parts"
    ]


def test_the_other_six_have_no_flags(flags):
    clean = {file for file, found in flags.items() if not found}
    assert clean == {f"invoice_{n:02d}.pdf" for n in (1, 3, 5, 6, 8, 10)}
    assert len(flags) == 10
