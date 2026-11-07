"""Renders docs/architecture.png (portfolio diagram) with Pillow.   python make_architecture.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent / "architecture.png"
W, H = 2700, 2210
FD = "C:/Windows/Fonts/"
F = lambda n, s: ImageFont.truetype(FD + n, s)
f_title, f_h, f_b, f_s, f_xs = F("arialbd.ttf", 58), F("arialbd.ttf", 34), F("arial.ttf", 27), F("arial.ttf", 24), F("arial.ttf", 22)
f_hb = F("arialbd.ttf", 27)
f_nm = F("arialbd.ttf", 24)

BG, INK, MUTED, LINE = (247, 248, 250), (22, 28, 45), (95, 105, 125), (200, 206, 218)
C = {  # fill, accent
    "in": ((233, 240, 255), (52, 99, 222)),
    "wf": ((255, 255, 255), (22, 28, 45)),
    "w01": ((236, 246, 241), (22, 140, 96)),
    "w02": ((255, 244, 229), (214, 120, 20)),
    "w03": ((244, 238, 255), (112, 70, 214)),
    "out": ((255, 236, 236), (214, 62, 62)),
    "rule": ((232, 246, 250), (14, 138, 166)),
    "state": ((255, 247, 224), (186, 130, 0)),
    "ops": ((240, 242, 247), (80, 90, 112)),
}

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)


def wrap(text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + [cur]


def panel(x, y, w, h, key, title, sub=None):
    fill, acc = C[key]
    d.rounded_rectangle((x, y, x + w, y + h), 26, fill=fill, outline=acc, width=4)
    d.rounded_rectangle((x, y, x + w, y + 86 if sub else y + 74), 26, fill=acc)
    d.rectangle((x, y + 40, x + w, y + (86 if sub else 74)), fill=acc)
    d.text((x + 24, y + 14), title, font=f_h, fill="white")
    if sub:
        d.text((x + 24, y + 54), sub, font=f_xs, fill=(235, 235, 245))
    return acc


def items(x, y, w, rows, acc, gap=12, font=f_b, pad=14):
    """rows: list of str | (bold, rest). Returns y after the last row."""
    for r in rows:
        bold, rest = (r if isinstance(r, tuple) else (None, r))
        lines = []
        if bold:
            lines += [(l, f_hb) for l in wrap(bold, f_hb, w - 2 * pad - 8)]
        lines += [(l, font) for l in wrap(rest, font, w - 2 * pad - 8)] if rest else []
        hgt = sum(font.size + 8 if f is font else f_hb.size + 8 for _, f in lines) + 2 * pad - 8
        d.rounded_rectangle((x, y, x + w, y + hgt), 14, fill="white", outline=LINE, width=2)
        d.rectangle((x, y + 8, x + 8, y + hgt - 8), fill=acc)
        ty = y + pad
        for l, f in lines:
            d.text((x + pad + 14, ty), l, font=f, fill=INK if f is f_hb else (50, 58, 78))
            ty += f.size + 8
        y += hgt + gap
    return y


def arrow(x1, y1, x2, y2, col=INK, wd=5, dash=False):
    if dash:
        n = int(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 // 22)
        for i in range(n):
            if i % 2 == 0:
                a, b = i / n, (i + 1) / n
                d.line((x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b), fill=col, width=wd)
    else:
        d.line((x1, y1, x2, y2), fill=col, width=wd)
    import math
    ang = math.atan2(y2 - y1, x2 - x1)
    for s in (-0.45, 0.45):
        d.line((x2, y2, x2 - 26 * math.cos(ang + s), y2 - 26 * math.sin(ang + s)), fill=col, width=wd)


# ---------------------------------------------------------------- header
d.text((60, 36), "Finance Document Intake: n8n architecture", font=f_title, fill=INK)
d.text((62, 108), "E-mail (incl. ZIP) to classified, de-duplicated records in a downstream API. Never guesses, never fails silently, never duplicates.",
       font=f_b, fill=MUTED)
d.text((62, 146), "n8n 2.x  |  Data Tables  |  Gemini (structured output)  |  Slack  |  automated harness with a mock API", font=f_s, fill=MUTED)

# ---------------------------------------------------------------- pipeline row
TOP, PH = 215, 1130
# inputs
a = panel(40, TOP, 380, PH, "in", "Inputs")
y = items(60, TOP + 100, 340, [
    ("Gmail mailbox", "IMAP, unread messages only; processed mail is marked read"),
    ("Attachments", "PDF, DOCX, CSV, JPEG scans, ZIP"),
    ("Staff web form", "Managers add an allowed sender in 10 seconds, no n8n access needed"),
    ("Unknown senders", "Ignored for safety; a Slack alert has a pre-filled link to the form"),
], a)

# 01
a = panel(470, TOP, 380, PH, "w01", "01  Intake", "IMAP trigger")
y = items(490, TOP + 106, 340, [
    ("Normalize", "Message-ID, sender, subject, date, attachments"),
    ("One run per e-mail", "A failure in one message cannot affect another"),
    ("Entry points", "IMAP in production; a webhook entry (01b) feeds the same pipeline for tests"),
], a)

# 02
a = panel(900, TOP, 640, PH, "w02", "02  Process Message", "message level")
y = items(920, TOP + 106, 600, [
    ("1  Message-ID dedup", "Finished messages are never processed twice; a crashed run is picked up again"),
    ("2  Sender allowlist", "Senders table, edited by staff; unknown sender gives an exception and Slack alert"),
    ("3  Claim message", "Status row: processing, done, done_with_exceptions"),
    ("4  Fan-out attachments", "One item per file; type and size checked against Settings"),
    ("5  ZIP handling", "Single-level extraction only. Nested, empty, oversized or corrupt archives are rejected with a reason"),
    ("6  Final status", "Counts exceptions of the message and closes the claim"),
], a)

# 03
a = panel(1590, TOP, 760, PH, "w03", "03  Process File", "file level, runs once per file")
y = items(1610, TOP + 106, 720, [
    ("1  SHA-256 + file dedup", "Same bytes already delivered: skipped, no second record"),
    ("2  Text extraction", "PDF text, DOCX XML, CSV headers; JPEG scans go straight to vision"),
    ("3  Tier 1: deterministic rules", "File-name patterns, subject aliases, CSV header signatures, content fingerprints, customer account numbers (all editable tables)"),
    ("4  Tier 2: LLM fallback", "Only when Tier 1 is not confident. Strict JSON schema, known customers only, confidence threshold; anything below becomes an exception, never a guess"),
    ("5  Push to downstream API", "Idempotency-Key = file hash. Response classified: 2xx done | 409 already done | 429 and 5xx retry with backoff and Retry-After | 400, 401, 403 stop and alert"),
    ("6  Finalize", "One sink writes audit rows, exception rows and the delivered-file row, then notifies Slack"),
], a)

# outputs
a = panel(2400, TOP, 260, PH, "out", "Outputs")
y = items(2418, TOP + 100, 224, [
    ("Downstream API", "records created exactly once"),
    ("Slack", "processed, duplicate skipped, unknown sender, exceptions in plain language, daily summary"),
    ("Audit trail", "every step logged per execution"),
], a, font=f_s)

# arrows between panels
my = TOP + PH // 2
for x1, x2 in ((420, 470), (850, 900), (1540, 1590), (2350, 2400)):
    arrow(x1 + 2, my, x2 - 2, my, INK, 6)

# ---------------------------------------------------------------- data tables band
DY = TOP + PH + 50
d.text((46, DY - 6), "n8n Data Tables", font=f_h, fill=INK)
a1 = panel(40, DY + 50, 1280, 250, "rule", "Business rules (staff edit these, no workflow changes)")
names = [("customers", "accounts, name hints"), ("senders", "allowed e-mail addresses"),
         ("classification_rules", "regex by field, priority"), ("settings", "thresholds, limits, Slack, model")]
for i, (n, t) in enumerate(names):
    x = 60 + i * 305
    d.rounded_rectangle((x, DY + 150, x + 285, DY + 280), 14, fill="white", outline=LINE, width=2)
    d.text((x + 16, DY + 166), n, font=f_nm, fill=INK)
    for k, l in enumerate(wrap(t, f_s, 250)):
        d.text((x + 16, DY + 204 + 30 * k), l, font=f_s, fill=MUTED)
a2 = panel(1370, DY + 50, 1290, 250, "state", "Operational state (idempotency and audit)")
names = [("processed_messages", "level 1 idempotency"), ("processed_files", "level 2: SHA-256"),
         ("audit_logs", "who/what/when per step"), ("exceptions", "open items for people")]
for i, (n, t) in enumerate(names):
    x = 1390 + i * 315
    d.rounded_rectangle((x, DY + 150, x + 295, DY + 280), 14, fill="white", outline=LINE, width=2)
    d.text((x + 16, DY + 166), n, font=f_nm, fill=INK)
    for k, l in enumerate(wrap(t, f_s, 260)):
        d.text((x + 16, DY + 204 + 30 * k), l, font=f_s, fill=MUTED)
arrow(1220, TOP + PH, 1220, DY + 48, (14, 138, 166), 4, dash=True)
arrow(1960, TOP + PH, 1960, DY + 48, (186, 130, 0), 4, dash=True)

# ---------------------------------------------------------------- bottom band
BY = DY + 340
panel(40, BY, 840, 380, "ops", "04  Global error handler + 05  daily metrics")
items(60, BY + 90, 800, [
    ("Any unexpected failure", "writes a structured exception row and posts a readable Slack alert (workflow, step, what to do)"),
    ("Every morning", "Slack summary of the last 24 h: delivered, rules vs AI, duplicates, unknown senders, open exceptions"),
], C["ops"][1], font=f_s, gap=8, pad=10)
panel(920, BY, 900, 380, "ops", "Three levels of idempotency")
items(940, BY + 90, 860, [
    ("Message-ID", "replayed or re-read e-mails are skipped"),
    ("File SHA-256", "the same attachment arriving twice is delivered once"),
    ("Idempotency-Key at the API", "a retry or a crash after the call returns 409, treated as already done"),
], C["ops"][1], font=f_s, gap=8, pad=10)
panel(1860, BY, 800, 380, "ops", "Test harness: 18 scenarios, all passing")
items(1880, BY + 90, 760, [
    ("Mock API", "forces 400, 401, 403, 409, 429 and 500 on demand"),
    ("Scenarios", "ZIP fan-out, nested and corrupt ZIP, duplicates, replay, unknown sender, JPEG via AI, unrelated PDF"),
], C["ops"][1], font=f_s, gap=8, pad=10)

d.text((60, H - 50), "Synthetic data only. Customers, amounts and accounts are fictional.", font=f_xs, fill=MUTED)
img.save(OUT)
print(OUT, img.size)
