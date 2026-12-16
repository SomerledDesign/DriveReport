#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""Layout guard: fails if the report is not one page, if any text spills out of its card,
or if anything above the footer reaches into the footer. Usage: layout-guard.py APP_DIR report.html"""
import sys
from weasyprint import HTML, __version__ as WPV
from weasyprint.formatting_structure import boxes as B

app, html = sys.argv[1], sys.argv[2]
doc = HTML(filename=html, base_url=app).render()
errs = []
if len(doc.pages) != 1:
    errs.append("%d pages" % len(doc.pages))

def walk(box, anc):
    yield box, anc
    for ch in getattr(box, "children", []) or []:
        yield from walk(ch, anc + [box])

def cls(b):
    el = getattr(b, "element", None)
    return (el.get("class") or "") if el is not None else ""

page = doc.pages[0]._page_box
footer = None
for b, anc in walk(page, []):
    if getattr(b, "element_tag", None) == "footer" and isinstance(b, B.BlockBox):
        footer = b; break
ftop = footer.position_y if footer else None
for b, anc in walk(page, []):
    if not isinstance(b, B.TextBox) or not b.text.strip():
        continue
    bottom = b.position_y + b.height
    infooter = footer is not None and any(a is footer for a in anc)
    if ftop is not None and not infooter and bottom > ftop + 0.5:
        errs.append("text %r reaches into the footer (bottom %.1fpx > footer top %.1fpx)" % (b.text[:30], bottom, ftop))
    cards = [a for a in anc if "card" in cls(a).split()]
    if cards:
        c = cards[-1]; cb = c.position_y + c.margin_height() - c.margin_bottom
        if bottom > cb + 0.5:
            errs.append("text %r spills out of its card (bottom %.1fpx > card bottom %.1fpx)" % (b.text[:30], bottom, cb))
# footer: no footer text may sit under the QR code
qr = None
if footer is not None:
    for b, anc in walk(footer, []):
        if "qr" in cls(b).split():
            qr = b; break
if qr is not None:
    qx0, qy0 = qr.position_x, qr.position_y
    for b, anc in walk(qr, []):
        if hasattr(b, "width") and b is not qr and b.width:
            qx0 = min(qx0, b.position_x)
    qx1 = max(b.position_x + b.width for b, a in walk(qr, []) if hasattr(b, "width") and b.width)
    qy1 = max(b.position_y + b.height for b, a in walk(qr, []) if hasattr(b, "height") and b.height)
    for b, anc in walk(footer, []):
        if isinstance(b, B.TextBox) and b.text.strip() and not any(a is qr for a in anc):
            if b.position_x < qx1 - 0.5 and b.position_x + b.width > qx0 + 0.5 and b.position_y < qy1 and b.position_y + b.height > qy0:
                errs.append("footer text %r sits under the QR code" % b.text[:30])
if errs:
    print("  layout guard FAILED (weasyprint %s):" % WPV); [print("   -", e) for e in errs[:8]]; sys.exit(1)
print("  layout guard ok (weasyprint %s): 1 page, all card text inside its card, nothing reaches the footer" % WPV)
