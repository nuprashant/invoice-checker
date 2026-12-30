"""Check extracted invoices against the purchase orders. Plain rules, no AI.

Every flag is text: "<rule>: <reason>". A rule that can't run gives
"<rule>: could not check, <why>", so it never looks like a pass.
"""

import csv
import datetime as dt
import functools
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXTRACTED = ROOT / "extracted.json"
PURCHASE_ORDERS = ROOT / "purchase_orders.csv"

REQUIRED = {
    "vendor": "vendor",
    "invoice_number": "invoice number",
    "date": "date",
    "total": "total",
    "po_number": "PO number",
    "line_items": "line items",
}


class CannotCheck(Exception):
    """The rule lacks something it needs. The message says what."""


def could_not_check(rule_name, why):
    return f"{rule_name}: could not check, {why}"


def rule(name):
    """Turn a function returning reasons into one returning flags that never raises."""

    def wrap(check):
        @functools.wraps(check)
        def checked(*args, **kwargs):
            try:
                return [f"{name}: {reason}" for reason in check(*args, **kwargs)]
            except CannotCheck as e:
                return [could_not_check(name, e)]
            except Exception as e:
                return [could_not_check(name, f"{type(e).__name__}: {e}")]

        return checked

    return wrap


# Reading values


def text(value):
    """Text with extra spaces removed; "" if there is none."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(f"expected text, got {type(value).__name__}")
    return " ".join(value.split())


def amount(value):
    """A Decimal, or None if value isn't a plain number such as 1234.50."""
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", value.strip()):
        return Decimal(value.strip())
    return None


def po_key(value):
    return text(value).upper()


def number_keys(value):
    """The forms of an invoice number to compare; two numbers match if they share one.

    There are two forms because separators can matter to leading zeros:
    INV-2026-001 matches INV-2026-1, and INV-1 002 matches INV-1002.
    """
    value = unicodedata.normalize("NFKC", text(value)).casefold()

    def drop_zeros(s):
        return re.sub(r"(?<!\d)0+(?=\d)", "", s)

    def drop_punctuation(s):
        return "".join(c for c in s if c.isalnum())

    return {
        drop_zeros(drop_punctuation(value)),
        drop_punctuation(drop_zeros(value)),
    } - {""}


def read_total(inv):
    if inv.get("total") in (None, ""):
        raise CannotCheck("the total is empty")
    total = amount(inv["total"])
    if total is None:
        raise CannotCheck("the total isn't a plain number")
    return total


def read_line_items(inv):
    if not inv.get("line_items"):
        raise CannotCheck("there are no line items")
    return inv["line_items"]


def find_po(inv, pos):
    key = po_key(inv.get("po_number"))
    if not key:
        raise CannotCheck("the PO number is empty")
    if key not in pos:
        raise CannotCheck(f"{key} isn't in the PO list")
    return key, pos[key]


# Purchase orders


def load_pos(path="purchase_orders.csv"):
    """Return {PO number in capitals: {"vendor": text or None, "amount": Decimal or None}}.

    None marks a value that can't be trusted, from a bad or repeated row. Those rows
    are reported on stderr. A missing file or column raises, as nothing could be checked.
    """
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        absent = {"po_number", "vendor", "amount"} - set(reader.fieldnames or [])
        if absent:
            raise ValueError(f"{path} has no column {', '.join(sorted(absent))}")
        rows = [(reader.line_num, row) for row in reader]

    def report(line, problem):
        print(f"{path} line {line}: {problem}", file=sys.stderr)

    counts = Counter(po_key(row["po_number"]) for _, row in rows)
    pos = {}
    for line, row in rows:
        key = po_key(row["po_number"])
        vendor, value = text(row["vendor"]) or None, amount(row["amount"])
        if not key:
            report(line, "no PO number, row ignored")
            continue
        if counts[key] > 1:
            report(line, f"{key} is repeated, so none of its rows are used")
            vendor = value = None
        elif None in row:  # e.g. an unquoted 1,250.00 would be read as 1
            report(line, f"{key} has too many columns, so its values are not used")
            vendor = value = None
        else:
            if vendor is None:
                report(line, f"{key} has no vendor")
            if value is None:
                report(line, f"{key} has no plain-number amount")
        pos[key] = {"vendor": vendor, "amount": value}
    return pos


# Rules for one invoice


@rule("Missing field")
def check_missing(inv):
    def empty(value):
        return (
            value is None or value == [] or (isinstance(value, str) and not text(value))
        )

    return [f"{label} is empty" for f, label in REQUIRED.items() if empty(inv.get(f))]


@rule("Date")
def check_date(inv, today=None):
    value = text(inv.get("date"))
    if not value:
        raise CannotCheck("the date is empty")
    try:
        date = dt.date.fromisoformat(value)
    except ValueError:
        date = None
    if date is None or date.isoformat() != value:
        return [f"{value} isn't a valid YYYY-MM-DD date"]
    if date > (today or dt.date.today()):
        return [f"{value} is in the future"]
    return []


@rule("Amounts")
def check_amount_format(inv):
    reasons = []
    values = [("total", inv.get("total"))]
    values += [
        (f"line {n} amount", item.get("amount"))
        for n, item in enumerate(inv.get("line_items") or [], 1)
    ]
    for label, value in values:
        if value is None or value == "":
            reasons.append(f"{label} is empty")
        elif amount(value) is None:
            reasons.append(f"{label} {value!r} isn't a plain number")
    return reasons


@rule("Line items")
def check_line_items(inv):
    total = read_total(inv)
    amounts = [amount(item.get("amount")) for item in read_line_items(inv)]
    if None in amounts:
        raise CannotCheck("a line amount is empty or isn't a plain number")
    if sum(amounts) != total:
        return [f"they add up to {sum(amounts):.2f}, but the total is {total:.2f}"]
    return []


@rule("PO exists")
def check_po_match(inv, pos):
    key = po_key(inv.get("po_number"))
    if not key:
        return ["the invoice has no PO number"]
    if key not in pos:
        return [f"{key} isn't in the PO list"]
    return []


@rule("PO vendor")
def check_po_vendor(inv, pos):
    key, po = find_po(inv, pos)
    vendor = text(inv.get("vendor"))
    if not vendor:
        raise CannotCheck("the vendor is empty")
    if po["vendor"] is None:
        raise CannotCheck(f"the PO list has no usable vendor for {key}")
    if vendor.casefold() != text(po["vendor"]).casefold():
        return [f"invoice is from {vendor}, but {key} is for {po['vendor']}"]
    return []


@rule("PO amount")
def check_amount(inv, pos, tolerance=0):
    """tolerance is a fraction of the PO amount: 0.20 allows 20% either way."""
    allowed = Decimal(str(tolerance))  # through str, so 0.20 is exactly 0.20
    if not allowed.is_finite() or allowed < 0:
        raise CannotCheck(f"the tolerance {tolerance} isn't a fraction such as 0.20")
    key, po = find_po(inv, pos)
    total = read_total(inv)
    if po["amount"] is None:
        raise CannotCheck(f"the PO list has no usable amount for {key}")
    if abs(total - po["amount"]) > allowed * abs(po["amount"]):
        return [f"total is {total:.2f}, but {key} is for {po['amount']:.2f}"]
    return []


# Rules across all invoices. Each returns one list of flags per invoice, in order.


def find_repeats(rule_name, field, keys_of, invoices):
    label = REQUIRED[field]
    keys, users = [], defaultdict(set)
    for i, inv in enumerate(invoices):
        try:
            found = keys_of(inv.get(field))
        except Exception:  # one odd invoice must not stop the others
            found = set()
        keys.append(found)
        for key in found:
            users[key].add(i)

    flags = []
    for i, found in enumerate(keys):
        others = sorted(set().union(*(users[key] for key in found)) - {i})
        if not found:
            why = f"the {label} is empty or unreadable"
            flags.append([could_not_check(rule_name, why)])
        elif others:
            names = ", ".join(
                f"{invoices[j].get('invoice_number') or 'an invoice with no number'}"
                f" from {invoices[j].get('vendor') or 'an unknown vendor'}"
                for j in others
            )
            flags.append(
                [f"{rule_name}: {text(invoices[i][field])} is also used by {names}"]
            )
        else:
            flags.append([])
    return flags


def check_duplicates(invoices):
    return find_repeats("Duplicate number", "invoice_number", number_keys, invoices)


def check_po_reused(invoices):
    return find_repeats(
        "PO reused", "po_number", lambda v: {po_key(v)} - {""}, invoices
    )


# Running everything


def run_checks(entries, pos):
    """Return [{file, invoice_number, total, flags}], one per entry, in order."""
    results, checked = [], []
    for entry in entries:
        entry = entry if isinstance(entry, dict) else {}
        inv, reason = entry.get("invoice"), entry.get("needs_review")
        flags = [str(reason)] if reason else []
        result = {
            "file": entry.get("file") or "(no file name)",
            "invoice_number": None,
            "total": None,
            "flags": flags,
        }
        results.append(result)
        if not isinstance(inv, dict):
            if not reason:
                flags.append("could not check, there is no invoice data")
            continue
        result["invoice_number"] = inv.get("invoice_number")
        result["total"] = inv.get("total")
        flags += check_missing(inv)
        flags += check_date(inv)
        flags += check_amount_format(inv)
        flags += check_line_items(inv)
        flags += check_po_match(inv, pos)
        flags += check_po_vendor(inv, pos)
        flags += check_amount(inv, pos)
        checked.append((result, inv))

    invoices = [inv for _, inv in checked]
    for (result, _), reused, repeated in zip(
        checked, check_po_reused(invoices), check_duplicates(invoices), strict=True
    ):
        result["flags"] += reused + repeated
    return results


def main():
    try:
        entries = json.loads(EXTRACTED.read_text("utf-8"))
        if not isinstance(entries, list):
            raise ValueError(f"{EXTRACTED.name} isn't a list of invoices")
        pos = load_pos(PURCHASE_ORDERS)
    except FileNotFoundError as e:
        hint = " Run extract.py first." if e.filename == str(EXTRACTED) else ""
        sys.exit(f"Stopped: {e.filename} is missing.{hint}")
    except (OSError, ValueError, csv.Error) as e:
        sys.exit(f"Stopped: could not read the input: {e}")

    results = run_checks(entries, pos)
    for r in results:
        print(f"{r['file']}: {'no flags' if not r['flags'] else ''}".rstrip())
        for flag in r["flags"]:
            print(f"  - {flag}")
    flagged = sum(bool(r["flags"]) for r in results)
    print(f"\nChecked: {len(results)}\nFlagged: {flagged}")


if __name__ == "__main__":
    main()
