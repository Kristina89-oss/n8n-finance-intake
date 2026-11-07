"""Synthetic finance back-office documents + scenario manifest for the n8n intake demo.

All customers, amounts and accounts are fictional. Output is deterministic (seeded).

    python gen_docs.py [out_dir]

Writes <out_dir>/files/* and <out_dir>/manifest.json (one entry per test email).
"""
import csv
import io
import json
import random
import sys
import zipfile
from pathlib import Path

from docx import Document
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "out"
FILES = OUT / "files"
rnd = random.Random(42)

CUSTOMERS = {
    "NWG": {"name": "Northwind Grocers", "account": "NWG-00417"},
    "BPR": {"name": "Bluepeak Retail", "account": "BPR-20881"},
    "HCO": {"name": "Harbor & Co", "account": "HCO-30155"},
    "SUN": {"name": "Sunrise Markets", "account": "SUN-77302"},
}
DEDUCTION_HEADER = ["Deduction ID", "Invoice No", "Reason Code", "Deduction Amount", "Currency", "Posting Date"]


def lines(n, prefix="INV"):
    return [(f"{prefix}-{rnd.randint(100000, 999999)}", round(rnd.uniform(120, 4800), 2)) for _ in range(n)]


def remittance_pdf(path, cust, ref, date, n=6):
    c = CUSTOMERS[cust]
    rows = lines(n)
    total = round(sum(a for _, a in rows), 2)
    st = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(path), pagesize=A4)
    data = [["Invoice", "Paid amount (USD)"]] + [[i, f"{a:,.2f}"] for i, a in rows] + [["TOTAL", f"{total:,.2f}"]]
    t = Table(data, colWidths=[200, 150])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
    doc.build([
        Paragraph(f"{c['name']} - REMITTANCE ADVICE", st["Title"]),
        Paragraph(f"Remittance No: {ref}", st["Normal"]),
        Paragraph(f"Payment date: {date}", st["Normal"]),
        Paragraph(f"Vendor Account: {c['account']}", st["Normal"]),
        Spacer(1, 12), t,
    ])
    return total


def deduction_csv_bytes(cust, ref, date, n=8):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(DEDUCTION_HEADER)
    for k, (inv, amt) in enumerate(lines(n), 1):
        w.writerow([f"{ref}-{k:02d}", inv, rnd.choice(["DMG", "SHT", "PRC", "PRM"]),
                    f"{amt * 0.08:.2f}", "USD", date])
    return buf.getvalue().encode()


def statement_docx(path, cust, month, n=7):
    c = CUSTOMERS[cust]
    d = Document()
    d.add_heading(f"{c['name']} - STATEMENT OF ACCOUNT", 1)
    d.add_paragraph(f"Statement period: {month}")
    d.add_paragraph(f"Vendor Account: {c['account']}")
    tb = d.add_table(rows=1, cols=3)
    tb.style = "Table Grid"
    for cell, h in zip(tb.rows[0].cells, ["Document", "Type", "Amount (USD)"]):
        cell.text = h
    bal = 0.0
    for doc_no, amt in lines(n, "DOC"):
        row = tb.add_row().cells
        kind = rnd.choice(["Invoice", "Credit", "Payment"])
        row[0].text, row[1].text, row[2].text = doc_no, kind, f"{amt:,.2f}"
        bal += -amt if kind != "Invoice" else amt
    d.add_paragraph(f"Closing balance: {bal:,.2f} USD")
    d.save(str(path))


def scan_jpg(path, cust, ref, date):
    """Photo-like scan of a remittance advice: no text layer, slight rotation and noise."""
    c = CUSTOMERS[cust]
    img = Image.new("RGB", (900, 1150), (250, 249, 245))
    dr = ImageDraw.Draw(img)
    f_big, f = ImageFont.load_default(size=34), ImageFont.load_default(size=24)
    dr.text((60, 60), f"{c['name'].upper()}", font=f_big, fill=(20, 20, 20))
    dr.text((60, 110), "PAYMENT ADVICE", font=f_big, fill=(20, 20, 20))
    dr.text((60, 190), f"Advice No: {ref}", font=f, fill=(30, 30, 30))
    dr.text((60, 230), f"Date: {date}", font=f, fill=(30, 30, 30))
    dr.text((60, 270), f"Supplier account: {c['account']}", font=f, fill=(30, 30, 30))
    y = 360
    for inv, amt in lines(5):
        dr.text((60, y), inv, font=f, fill=(30, 30, 30))
        dr.text((520, y), f"USD {amt:,.2f}", font=f, fill=(30, 30, 30))
        y += 50
    img = img.rotate(1.6, expand=True, fillcolor=(235, 235, 232)).filter(ImageFilter.GaussianBlur(0.8))
    img.save(path, "JPEG", quality=70)


def unknown_pdf(path):
    st = getSampleStyleSheet()
    SimpleDocTemplate(str(path), pagesize=A4).build([
        Paragraph("Team offsite - meeting notes", st["Title"]),
        Paragraph("Agenda: venue shortlist, catering, travel budget. Action items: book rooms by Friday.", st["Normal"]),
    ])


def write(name, data):
    p = FILES / name
    p.write_bytes(data)
    return name


def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return buf.getvalue()


def main():
    FILES.mkdir(parents=True, exist_ok=True)
    scenarios = []

    def add(sid, title, subject, attachments, expect, sender="allowed", body="Please find the attached.", action=None):
        scenarios.append({"id": sid, "title": title, "sender_role": sender, "subject": subject, "body": body,
                          "attachments": attachments, "action": action, "expect": expect})

    # --- Tier 1 happy paths (rules) ---
    remittance_pdf(FILES / "NWG_Remittance_2026-11-03.pdf", "NWG", "RM-NWG-0001", "2026-11-03")
    add("S01", "Remittance PDF, filename pattern + content fingerprint", "Remittance advice 03 Nov",
        ["NWG_Remittance_2026-11-03.pdf"],
        {"docs": [{"type": "remittance", "customer": "NWG", "route": "rules", "api": "created"}]})

    write("BPR-deductions-2026-11-03.csv", deduction_csv_bytes("BPR", "DED-BPR-0001", "2026-11-03"))
    add("S02", "Deduction CSV, header signature", "Deductions report",
        ["BPR-deductions-2026-11-03.csv"],
        {"docs": [{"type": "deduction_report", "customer": "BPR", "route": "rules", "api": "created"}]})

    statement_docx(FILES / "Statement_HarborCo_2026-10.docx", "HCO", "October 2026")
    add("S03", "Statement DOCX, filename pattern", "October statement",
        ["Statement_HarborCo_2026-10.docx"],
        {"docs": [{"type": "statement", "customer": "HCO", "route": "rules", "api": "created"}]})

    scan_jpg(FILES / "scan_0042.jpg", "SUN", "PA-SUN-0042", "2026-11-03")
    add("S04", "Scanned JPEG, no rule matches -> LLM vision fallback", "scan",
        ["scan_0042.jpg"],
        {"docs": [{"type": "remittance", "customer": "SUN", "route": "llm", "api": "created"}]})

    # --- Subject alias rule (generic filename) ---
    remittance_pdf(FILES / "document.pdf", "NWG", "RM-NWG-0002", "2026-11-04")
    add("S05", "Generic filename, matched by subject alias", "Remit adv - Northwind", ["document.pdf"],
        {"docs": [{"type": "remittance", "customer": "NWG", "route": "rules", "api": "created"}]})

    # --- ZIP handling ---
    remittance_pdf(FILES / "_z1.pdf", "NWG", "RM-NWG-0003", "2026-11-04")
    statement_docx(FILES / "_z3.docx", "HCO", "November 2026")
    zip_ok = make_zip({
        "NWG_Remittance_2026-11-04.pdf": (FILES / "_z1.pdf").read_bytes(),
        "BPR-deductions-2026-11-04.csv": deduction_csv_bytes("BPR", "DED-BPR-0002", "2026-11-04"),
        "Statement_HarborCo_2026-11.docx": (FILES / "_z3.docx").read_bytes(),
    })
    write("batch_2026-11-04.zip", zip_ok)
    add("S06", "Single-level ZIP with 3 documents (fan-out)", "Daily batch", ["batch_2026-11-04.zip"],
        {"docs": [{"type": "remittance", "customer": "NWG", "route": "rules", "api": "created"},
                  {"type": "deduction_report", "customer": "BPR", "route": "rules", "api": "created"},
                  {"type": "statement", "customer": "HCO", "route": "rules", "api": "created"}]})

    write("nested.zip", make_zip({"inner.zip": zip_ok}))
    add("S07", "Nested ZIP -> reject whole archive", "Archive", ["nested.zip"],
        {"docs": [], "exception": "nested_archive"})

    write("corrupt.zip", zip_ok[: len(zip_ok) // 2])
    add("S08", "Corrupted ZIP -> exception", "Archive 2", ["corrupt.zip"],
        {"docs": [], "exception": "invalid_archive"})

    # --- Dedup / idempotency ---
    add("S09", "Same file as S01 in a new email -> duplicate by SHA-256", "Remittance advice (resent copy)",
        ["NWG_Remittance_2026-11-03.pdf"], {"docs": [{"route": "skip_duplicate_hash"}]})
    add("S10", "Replay of S01 (mark message unread again) -> skipped by message id", "(replay of S01)",
        [], {"docs": [], "skipped": "message_already_processed"}, action={"replay": "S01"})

    # --- Sender / format guards ---
    remittance_pdf(FILES / "NWG_Remittance_2026-11-05.pdf", "NWG", "RM-NWG-0004", "2026-11-05")
    add("S11", "Sender not on allowlist -> ignored, audit row + Slack alert", "Remittance advice",
        ["NWG_Remittance_2026-11-05.pdf"], {"docs": [], "skipped": "sender_not_allowed", "exception": "sender_not_allowed"}, sender="blocked")

    write("payload.dat", bytes(rnd.getrandbits(8) for _ in range(2048)))
    add("S12", "Unsupported extension -> reject attachment", "data", ["payload.dat"],
        {"docs": [], "exception": "unsupported_format"})

    unknown_pdf(FILES / "meeting_notes.pdf")
    add("S13", "Unrelated PDF -> LLM low confidence -> exception, no guess", "notes", ["meeting_notes.pdf"],
        {"docs": [], "exception": "low_confidence"})

    # --- Mock API failure paths (behaviour keyed by the reference number) ---
    for sid, tag, expect_api, title in [
        ("S14", "RATE429", "created_after_retry", "API returns 429 twice, then OK -> backoff + retry"),
        ("S15", "ERR500", "created_after_retry", "API returns 500 twice, then OK -> retry"),
        ("S16", "BAD400", "exception_no_retry", "API returns 400 -> exception, no retry"),
        ("S17", "AUTH401", "exception_alert", "API returns 401 -> stop + Slack alert"),
    ]:
        fn = f"NWG_Remittance_{tag}.pdf"
        remittance_pdf(FILES / fn, "NWG", f"RM-{tag}-0001", "2026-11-05")
        add(sid, title, f"Remittance {tag}", [fn],
            {"docs": [{"type": "remittance", "customer": "NWG", "route": "rules", "api": expect_api}]})

    add("S18", "Duplicate create at the API (409) -> treated as already done, not an error",
        "Remittance advice 03 Nov (API duplicate)", ["NWG_Remittance_2026-11-03.pdf"],
        {"docs": [{"type": "remittance", "customer": "NWG", "route": "rules", "api": "created"}]},
        body="Forces the 409 path when the hash table is cleared before this run.",
        action={"clear_hash_table_first": True})

    for f in FILES.glob("_z*"):
        f.unlink()
    (OUT / "manifest.json").write_text(json.dumps({"customers": CUSTOMERS, "scenarios": scenarios}, indent=2))
    print(f"{len(scenarios)} scenarios, {len(list(FILES.iterdir()))} files -> {OUT}")


if __name__ == "__main__":
    main()
