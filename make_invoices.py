import csv
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path("invoices")
OUT.mkdir(exist_ok=True)
VENDORS = ["Acme Supplies", "Northwind Parts", "Globex Office"]

pos, invoices = [], []
for i in range(10):
    po, amount = f"PO-{5001 + i}", round(250 + i * 87.5, 2)
    pos.append({"po_number": po, "vendor": VENDORS[i % 3], "amount": amount})
    invoices.append({"number": f"INV-{1001 + i}", "vendor": VENDORS[i % 3],
                     "date": f"2026-12-{i + 1:02d}", "po": po, "lines": [("Service fee", amount)]})

# three planted errors
invoices[3]["po"] = "PO-9999"                                         # invoice 04: PO not on the list
invoices[6]["lines"] = [("Service fee", round(pos[6]["amount"] * 1.15, 2))]  # invoice 07: total 15% over
invoices[8]["number"] = invoices[1]["number"]                         # invoice 09: same number as 02

with open("purchase_orders.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["po_number", "vendor", "amount"])
    w.writeheader()
    w.writerows(pos)

for n, inv in enumerate(invoices, 1):
    total = sum(a for _, a in inv["lines"])
    c = canvas.Canvas(str(OUT / f"invoice_{n:02d}.pdf"), pagesize=A4)
    y = 800
    lines = [inv["vendor"], f"Invoice number: {inv['number']}", f"Date: {inv['date']}",
             f"PO number: {inv['po']}", ""] + [f"{d}    {a:.2f}" for d, a in inv["lines"]] + ["", f"Total: {total:.2f}"]
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.save()
