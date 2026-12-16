#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""drive_report.py - render a one-page drive health report (PDF) from smartctl -x --json output.

Usage:
  smartctl -x --json /dev/sdX > drive.json
  python3 drive_report.py drive.json -o report.pdf [--host station] [--bay A] [--mask-serial] [--sample]

Needs: python3-jinja2, python3-weasyprint (Debian/PVE packages). Fonts are loaded from ./fonts.
Somerled.Design drive report.
"""
import html
import code128

HEADER_BC_EXTRA_IN = 1.0   # header barcode: 1 in wider than 0.29 mm modules would give, right-aligned above the wordmark
MANY_ROWS = 18   # 18+ SMART attribute rows: compact the top section so the report stays on one page
import argparse, json, math, os, re, sys, datetime
from zoneinfo import ZoneInfo
from jinja2 import Environment, BaseLoader
from weasyprint import HTML

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")

def app_version():
    """Packaged version: the VERSION file installed beside this script (source tree: one level up). Empty if absent."""
    for p in (os.path.join(HERE, "VERSION"), os.path.join(HERE, "..", "VERSION")):
        try:
            v = open(p, encoding="utf-8").read().strip()
            if v: return v
        except OSError:
            pass
    return ""

# Friendlier attribute names (CrystalDiskInfo style). ssd/hdd variants where vendors differ.
NAMES = {
 1:"Read Error Rate", 2:"Throughput Performance", 3:"Spin-Up Time", 4:"Start/Stop Count",
 5:"Reallocated Sector Count", 7:"Seek Error Rate", 8:"Seek Time Performance", 9:"Power-on Hours",
 10:"Spin Retry Count", 11:"Recalibration Retries", 12:"Power-on Count", 170:"Available Reserved Space",
 171:"Program Fail Count", 172:"Erase Fail Count", 173:"Wear Leveling Count", 174:"Unexpected Power Loss Count",
 177:"Wear Leveling Count", 179:"Used Reserved Block Count (Total)", 180:"Unused Reserved Block Count (Total)",
 181:"Program Fail Count (Total)", 182:"Erase Fail Count (Total)", 183:"Runtime Bad Block (Total)",
 184:"End-to-End Error", 187:"Uncorrectable Error Count", 188:"Command Timeout", 189:"High Fly Writes",
 190:"Airflow Temperature", 191:"G-Sense Error Rate", 192:"Power-off Retract Count", 193:"Load/Unload Cycle Count",
 194:"Temperature", 195:"ECC Error Rate", 196:"Reallocation Event Count", 197:"Current Pending Sector Count",
 198:"Uncorrectable Sector Count", 199:"CRC Error Count", 200:"Write Error Rate", 202:"Percent Lifetime Remaining",
 231:"Life Left", 232:"Endurance Remaining", 233:"Media Wearout Indicator", 235:"POR Recovery Count",
 240:"Head Flying Hours", 241:"Total LBAs Written", 242:"Total LBAs Read", 252:"Vendor Specific",
}
HDD_NAMES = {199:"UltraDMA CRC Error Count", 200:"Multi-Zone Error Rate"}
CRITICAL = {5, 197, 198}          # raw > 0 => Caution (CrystalDiskInfo rule)
SSD_SOFT = {187, 184, 181, 182, 183, 179}  # raw > 0 => Caution on SSDs
WEAR_IDS = [177, 202, 231, 233, 173, 232]   # normalised value = life remaining
RATED_TBW = {  # known endurance ratings, TB written (manufacturer spec)
 "Samsung SSD 870 EVO 250GB":150, "Samsung SSD 870 EVO 500GB":300, "Samsung SSD 870 EVO 1TB":600,
 "Samsung SSD 870 EVO 2TB":1200, "Samsung SSD 870 EVO 4TB":2400,
 "Samsung SSD 860 EVO 250GB":150, "Samsung SSD 860 EVO 500GB":300, "Samsung SSD 860 EVO 1TB":600, "Samsung SSD 860 EVO 2TB":1200,
}
COL = {"good":"#17A34A", "caution":"#E08A00", "bad":"#DC2626", "info":"#94A3B8"}

def g(d, *path, default=None):
    for p in path:
        if isinstance(d, dict) and p in d: d = d[p]
        elif isinstance(d, list) and isinstance(p, int) and p < len(d): d = d[p]
        else: return default
    return d

def fmt_int(n): return "{:,}".format(int(n)) if n is not None else "—"

def human_cap(b):
    if not b: return "—"
    for unit, div in (("TB", 1e12), ("GB", 1e9)):
        if b >= div: v = b/div; return ("%.2f" % v).rstrip("0").rstrip(".") + " " + unit
    return "%d MB" % (b/1e6)

def sata_mode(s):
    m = re.search(r"([\d.]+)\s*Gb/s", s or "")
    return {"1.5":"SATA/150","3.0":"SATA/300","6.0":"SATA/600"}.get(m.group(1), s) if m else "—"

def ata_standard(s):
    if not s: return "—"
    m = re.match(r"(ATA8-ACS|ACS-\d|ATA/ATAPI-\d)", s)
    r = re.search(r"revision\s+(\w+)", s, re.I)
    if m and r: return "%s  |  %s Revision %s" % (m.group(1), m.group(1), r.group(1))
    return m.group(1) if m else s

def mask(s):
    if not s: return "—"
    return s[:4] + "•" * 8

def dev_stats(d):
    out = {}
    for p in g(d, "ata_device_statistics", "pages", default=[]) or []:
        for row in p.get("table", []):
            out[row["name"]] = row.get("value")
    return out

def build(d, host, bay, mask_serial, sample):
    now = datetime.datetime.now(ZoneInfo("America/Detroit"))
    attrs = g(d, "ata_smart_attributes", "table", default=[]) or []
    by_id = {a["id"]: a for a in attrs}
    rot = d.get("rotation_rate")
    is_ssd = rot == 0
    stats = dev_stats(d)
    lbs = d.get("logical_block_size", 512)

    # --- attribute rows + per-attribute status
    rows, worst_level = [], "good"
    flags = []  # (level, text)
    for a in attrs:
        raw = g(a, "raw", "value", default=0) or 0
        lvl = "good"
        if (a.get("thresh", 0) and a.get("value", 255) <= a["thresh"]) or a.get("when_failed"):
            lvl = "bad"
        elif a["id"] in CRITICAL and raw > 0:
            lvl = "caution"
        elif is_ssd and a["id"] in SSD_SOFT and raw > 0:
            lvl = "caution"
        name = (HDD_NAMES.get(a["id"]) if not is_ssd else None) or NAMES.get(a["id"]) or a["name"].replace("_", " ")
        rows.append({"lvl": lvl, "id": "%02X" % a["id"], "name": name, "cur": a.get("value"), "worst": a.get("worst"),
                     "thr": a.get("thresh"), "rawhex": "%X" % raw, "rawdec": fmt_int(raw)})
        if lvl != "good": flags.append((lvl, name, raw))

    # --- health
    wear = None
    for wid in WEAR_IDS:
        if wid in by_id: wear = by_id[wid]["value"]; break
    if wear is None and stats.get("Percentage Used Endurance Indicator") is not None:
        wear = max(0, 100 - stats["Percentage Used Endurance Indicator"])
    if wear is not None: wear = min(int(wear), 100)
    status = "good"
    if g(d, "smart_status", "passed") is False or any(f[0] == "bad" for f in flags): status = "bad"
    elif flags or (wear is not None and wear <= 10): status = "caution"
    unreadable = bool(g(d, "_drive_station", "unreadable"))
    kern = g(d, "_drive_station", "kernel", default={}) or {}
    kmed, kio = int(kern.get("medium") or 0), int(kern.get("io") or 0)
    pend0 = g(by_id.get(197, {}), "raw", "value", default=0) or 0
    unc0 = g(by_id.get(198, {}), "raw", "value", default=0) or 0
    if unreadable or kmed or pend0 > 0 or unc0 > 0: status = "bad"   # pending/uncorrectable sectors = unreadable data now            # SMART can say PASSED while the surface is already failing
    elif kio and status == "good": status = "caution"
    label = {"good":"Pass", "caution":"Warn", "bad":"Fail"}[status]

    # --- totals
    writes_b = reads_b = None
    if 241 in by_id: writes_b = by_id[241]["raw"]["value"] * lbs
    elif stats.get("Logical Sectors Written"): writes_b = stats["Logical Sectors Written"] * lbs
    if 242 in by_id: reads_b = by_id[242]["raw"]["value"] * lbs
    elif stats.get("Logical Sectors Read"): reads_b = stats["Logical Sectors Read"] * lbs
    gib = lambda b: None if b is None else b / 1024**3   # CrystalDiskInfo's "GB" is GiB
    poh = g(d, "power_on_time", "hours")
    temp = g(d, "temperature", "current")
    tmax = g(d, "temperature", "lifetime_max") or stats.get("Highest Temperature")
    tspec = stats.get("Specified Maximum Operating Temperature")
    tlvl = "good" if temp is None or temp < 50 else ("caution" if temp < 60 else "bad")

    feats = []
    if g(d, "smart_support", "available"): feats.append("S.M.A.R.T.")
    logs = {r["address"] for r in g(d, "ata_log_directory", "table", default=[]) or []}
    if 16 in logs: feats.append("NCQ")
    if g(d, "trim", "supported"): feats.append("TRIM")
    feats += g(d, "_drive_station", "features_extra", default=[]) or []
    if g(d, "ata_log_directory", "gp_dir_version"): feats.append("GPL")

    cur_mode, max_mode = sata_mode(g(d, "interface_speed", "current", "string")), sata_mode(g(d, "interface_speed", "max", "string"))
    dtype = g(d, "device", "type", default="")
    iface = ("USB (Serial ATA)" if dtype in ("sat", "usbjmicron", "usbasm1352r", "usbprolific", "usbsunplus", "usbcypress") else
             "NVMe" if dtype == "nvme" else "Serial ATA")

    sn = (d.get("serial_number") or "").strip()
    # SERIAL_DISPLAY=full: Code 128 barcode in the header plus the serial as text in the Serial number tile
    serial_bc = (code128.svg_fixed(sn, extra_in=HEADER_BC_EXTRA_IN) if not mask_serial and sn and all(32 <= ord(ch) <= 126 for ch in sn) else "")
    facts = [  # laid out 3 per row: narrow | wide | narrow
      ("Serial number", sn if serial_bc else (mask(d.get("serial_number")) if mask_serial else d.get("serial_number", "—")), True),
      ("Interface", iface, False),
      ("Transfer mode", "%s  |  %s" % (cur_mode, max_mode), True),
      ("Rotation rate", "SSD" if is_ssd else ("%s RPM" % fmt_int(rot) if rot else "—"), False),
      ("Standard", ata_standard(g(d, "ata_version", "string")), False),
      ("Temperature", "%s °C" % temp if temp is not None else "—", True),   # v1 shows Form factor here
      ("Power-on count", fmt_int(d.get("power_cycle_count")) + " cycles", True),
      ("Power-on hours", fmt_int(poh) + " h", True),
      ("Host writes", (fmt_int(gib(writes_b)) + " GB") if writes_b else "—", True),
      ("Host reads", (fmt_int(gib(reads_b)) + " GB") if reads_b else "—", True),
    ]
    poh_sub = ""
    if poh:
        days = poh / 24
        poh_sub = "%s days · %.1f years" % (fmt_int(days), days / 365.25)

    # --- wear / endurance
    rated = RATED_TBW.get(d.get("model_name", ""))
    tbw_used = writes_b / 1e12 if writes_b else None
    endurance = None
    if rated and tbw_used is not None:
        endurance = {"rated": rated, "used": tbw_used, "pct": min(100, tbw_used / rated * 100)}

    # --- self-test log
    st = []
    for t in (g(d, "ata_smart_self_test_log", "standard", "table", default=[]) or [])[:3]:
        ok = g(t, "status", "passed", default=None)
        st.append({"type": g(t, "type", "string", default="?").replace(" offline", ""),
                   "status": g(t, "status", "string", default="?").replace("Completed without error", "Passed"),
                   "lvl": "good" if ok else ("bad" if ok is False else "info"), "hours": fmt_int(t.get("lifetime_hours"))})
    # --- error log
    errlog = g(d, "ata_smart_error_log", "extended") or g(d, "ata_smart_error_log", "summary") or {}
    err_count = errlog.get("count", 0) or 0
    errs = []
    for e in (errlog.get("table") or [])[:2]:
        desc = (e.get("error_description") or "").replace("Error: ", "")
        desc = re.sub(r"\s*=\s*(0x[0-9a-fA-F]+)\s*=\s*\d+$", lambda m: " " + m.group(1).upper().replace("0X", "0x"), desc)
        errs.append({"hours": fmt_int(e.get("lifetime_hours")), "desc": desc})
    last_err_age = None
    if errlog.get("table") and poh: last_err_age = poh - errlog["table"][0].get("lifetime_hours", poh)

    # --- device statistics (curated)
    pick = [("Lifetime Power-On Resets", "Power-on resets", ""), ("Number of Read Commands", "Read commands", ""),
            ("Number of Write Commands", "Write commands", ""), ("Number of Reported Uncorrectable Errors", "Reported uncorrectable", ""),
            ("Number of Interface CRC Errors", "Interface CRC errors", ""), ("Number of Hardware Resets", "Hardware resets", ""),
            ("Head Flying Hours", "Head flying hours", " h"), ("Head Load Events", "Head load events", ""),
            ("Read Recovery Attempts", "Read recovery attempts", ""), ("Percentage Used Endurance Indicator", "Endurance used", " %"),
            ("Highest Temperature", "Highest temperature", " °C")]
    ds = [{"k": label_, "v": fmt_int(stats[k]) + unit} for k, label_, unit in pick if k in stats][:6]

    # --- verdict (plain English)
    V = []
    realloc = g(by_id.get(5, {}), "raw", "value", default=0) or 0
    pending = g(by_id.get(197, {}), "raw", "value", default=0) or 0
    unc = g(by_id.get(198, {}), "raw", "value", default=0) or 0
    if status == "good":
        head = "Healthy drive. Safe to put into service."
    elif status == "caution":
        head = "Usable, but watch it. Not for data you can't afford to lose."
    else:
        head = "Failing. Copy anything you need off it, then retire it."
    if realloc or pending or unc:
        V.append("%s reallocated, %s pending and %s uncorrectable sectors: the surface has started to develop bad spots. Re-test in a month; a rising count means retire it." % (fmt_int(realloc), fmt_int(pending), fmt_int(unc)))
    else:
        V.append("No reallocated, pending or uncorrectable sectors.")
    if is_ssd and wear is not None:
        s = "%d%% of rated life remaining" % wear
        if endurance: s += "; %.1f TB written of %s TB rated (%.1f%%)" % (endurance["used"], fmt_int(endurance["rated"]), endurance["pct"])
        V.append(s + ".")
    if poh: V.append("%s power-on hours, about %.1f years of running time." % (fmt_int(poh), poh / 24 / 365.25))
    if err_count:
        s = "%d error%s in the drive's error log" % (err_count, "" if err_count == 1 else "s")
        if last_err_age is not None: s += ", the latest %s hours ago" % fmt_int(last_err_age)
        V.append(s + ".")
    crc = g(by_id.get(199, {}), "raw", "value", default=0) or 0
    if crc == 0: V.append("Zero CRC errors, so cabling and connectors have been clean.")
    if cur_mode != max_mode and "USB" in iface:
        V.append("Linked at <span style='white-space:nowrap'>%s</span> here; that is the USB bridge, not the drive. It runs at <span style='white-space:nowrap'>%s</span> on a native SATA port." % (cur_mode, max_mode))
    if st and st[0]["lvl"] == "good": V.append("Last self-test (%s) passed." % st[0]["type"].lower())
    if kmed and not unreadable:
        head = "Failing: read errors during the test. Copy anything you need off it, then retire it."
    if kio and status == "caution" and not flags:
        head = "Usable, but watch it: I/O errors during the test. Re-test it in the other bay."
    if unreadable:
        head = "Did not respond. Treat it as failed."
        err = html.escape(str(g(d, "_drive_station", "error", default="")))
        V = ["The drive did not answer a basic read or a SMART query through the dock: <i>%s</i>." % err,
             "No SMART data could be collected, so there are no attributes, self-tests or error log to show.",
             "Usually a dead or dying drive, sometimes a bad seat in the bay. Re-seat it or try the other bay; if it fails again, retire it."]

    if kmed:
        secs = kern.get("sectors") or []
        V.insert(0, "The kernel logged %d unrecoverable read (medium) error%s on this drive during the test%s. SMART has not counted these yet, but the surface is failing." % (
            kmed, "" if kmed == 1 else "s", (" at sector " + ", ".join(fmt_int(x) for x in secs[:3])) if secs else ""))
    if kio:
        V.insert(1 if kmed else 0, "%d other I/O error%s logged during the test (%s). These come from the drive or the dock connection." % (
            kio, "" if kio == 1 else "s", html.escape((kern.get("samples") or ["?"])[-1].split(":")[-1].strip()[:80])))
    return {
      "sample": sample, "status": status, "label": label, "col": COL, "is_ssd": is_ssd,
      "model": d.get("model_name", "Unknown drive"), "family": d.get("model_family", ""),
      "tags": [human_cap(g(d, "user_capacity", "bytes")), "SATA SSD" if is_ssd else "SATA HDD",
               "FW " + d.get("firmware_version", "?"), g(d, "sata_version", "string", default=""),
               (g(d, "form_factor", "name", default="") or "").replace(" inches", "-inch")],
      "wear": wear, "temp": temp, "tmax": tmax, "tspec": tspec, "tlvl": tlvl,
      "facts": facts, "feats": feats, "poh_sub": poh_sub, "rows": rows, "flags": flags,
      "many": len(rows) >= MANY_ROWS,
      "endurance": endurance, "writes_tb": tbw_used,
      "realloc": realloc, "pending": pending, "unc": unc, "reallocev": g(by_id.get(196, {}), "raw", "value", default=None),
      "st": st, "err_count": err_count, "errs": errs, "ds": ds,
      "head": head, "verdict": V,
      "serial_bc": serial_bc,
      "smart_passed": g(d, "smart_status", "passed"), "unreadable": unreadable, "kmed": kmed, "kio": kio,
      "date": now.strftime("%a %-d %b %Y · %-I:%M %p") + " ET", "host": host, "bay": bay,
      "smartctl": ".".join(str(x) for x in g(d, "smartctl", "version", default=[])),
      "devname": g(d, "device", "name", default=""), "fonts": FONTS,
      "ring": ring_svg(wear if is_ssd and wear is not None else None, status, label),
    }

def ring_svg(pct, status, label, variant="A"):
    """Health ring. A/B: big pie with a thick rim, light-gray track, open centre for the digits."""
    c = COL[status]
    if variant == "v1":
        r, sw, size, track, fs = 45, 11, 118, "#EEF1F6", 38
    else:
        r, sw, size, track, fs = 50, 20, 172, ("#E2E6EC" if variant == "A" else "#E5E8EE"), 40
    circ = 2 * math.pi * r
    frac = (pct / 100.0) if pct is not None else 1.0
    dash = "%.2f %.2f" % (circ * frac, circ)
    if pct is None:   # HDDs have no wear metric: show a status glyph
        glyph = {"good": "<path d='M52 71 L64 83 L89 57' fill='none' stroke='%s' stroke-width='9' stroke-linecap='round' stroke-linejoin='round'/>",
                 "caution": "<path d='M70 48 L70 76' stroke='%s' stroke-width='10' stroke-linecap='round'/><circle cx='70' cy='93' r='6' fill='COLOR'/>",
                 "bad": "<path d='M55 55 L85 85 M85 55 L55 85' stroke='%s' stroke-width='9' stroke-linecap='round'/>"}[status]
        center = glyph.replace("COLOR", c) % c
    else:
        big = "%d<tspan font-size='%d' dy='-%d' dx='1'>%%</tspan>" % (pct, fs * 0.4, fs * 0.37)
        y = 80 if variant != "B" else 76
        center = ("<text x='70' y='%d' text-anchor='middle' font-family='InterD' font-weight='700' font-size='%d' fill='#0B1220' letter-spacing='-1'>%s</text>" % (y, fs, big))
        if variant == "B":
            center += "<text x='70' y='93' text-anchor='middle' font-family='Inter' font-weight='600' font-size='7' letter-spacing='1.6' fill='#94A3B8'>HEALTH</text>"
    return ("<svg xmlns='http://www.w3.org/2000/svg' width='%d' height='%d' viewBox='0 0 140 140'>"
            "<circle cx='70' cy='70' r='%d' fill='none' stroke='%s' stroke-width='%d'/>"
            "<circle cx='70' cy='70' r='%d' fill='none' stroke='%s' stroke-width='%d' stroke-linecap='round' "
            "stroke-dasharray='%s' transform='rotate(-90 70 70)'/>%s</svg>") % (size, size, r, track, sw, r, c, sw, dash, center)

QR_URL = "https://somerled.design/DriveReport"

def qr_svg(url=QR_URL, size_in=0.38, border=0):
    """Tiny inline QR (python3-qrcode). Low error correction keeps modules as large as possible.
    border=0: the quiet zone comes from the white space around it in the footer and page margin."""
    import qrcode
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=border, box_size=1)
    q.add_data(url); q.make(fit=True)
    m = q.get_matrix()          # includes the quiet-zone border
    n = len(m)
    rects = "".join("<rect x='%d' y='%d' width='1' height='1'/>" % (x, y)
                    for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return ("<svg xmlns='http://www.w3.org/2000/svg' width='%.3fin' height='%.3fin' viewBox='0 0 %d %d' shape-rendering='crispEdges'>"
            "<rect width='%d' height='%d' fill='#fff'/><g fill='#0B1220'>%s</g></svg>") % (size_in, size_in, n, n, n, n, rects), q.version, n

TEMPLATE = open(os.path.join(HERE, "report.html.j2"), encoding="utf-8").read()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json"); ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--host", default=os.uname().nodename); ap.add_argument("--bay", default="—")
    ap.add_argument("--mask-serial", action="store_true"); ap.add_argument("--sample", action="store_true")
    ap.add_argument("--html", help="also write the HTML here")
    ap.add_argument("--variant", default="B", choices=["v1", "A", "B"], help="design variant")
    a = ap.parse_args()
    d = json.load(open(a.json))
    ctx = build(d, a.host, a.bay, a.mask_serial, a.sample)
    ctx["variant"] = a.variant
    ctx["version"] = app_version()
    ctx["qr"], qv, qn = qr_svg() if a.variant == "B" else ("", 0, 0)
    ctx["ring"] = ring_svg(ctx["wear"] if ctx["is_ssd"] and ctx["wear"] is not None else None, ctx["status"], ctx["label"], a.variant)
    ctx["tint"] = {"good": "#EFF8F2", "caution": "#FFF6E6", "bad": "#FDEEEE"}[ctx["status"]]
    tmax_scale = ctx["tspec"] or 70
    ctx["tscale"] = tmax_scale
    ctx["tpct"] = max(2, min(100, (ctx["temp"] or 0) / tmax_scale * 100))
    ctx["tmaxpct"] = min(100, (ctx["tmax"] or 0) / tmax_scale * 100) if ctx["tmax"] else None
    tpl = Environment(loader=BaseLoader(), autoescape=False).from_string(TEMPLATE)
    for density in range(0, 5):          # tighten spacing step by step until it fits on one page
        html = tpl.render(density=density, **ctx)
        doc = HTML(string=html, base_url=HERE).render()
        if len(doc.pages) == 1: break
    if a.html: open(a.html, "w").write(html)
    doc.write_pdf(a.out)
    ctx["status"] += " density=%d pages=%d" % (density, len(doc.pages))
    print("wrote", a.out, "status", ctx["status"])

if __name__ == "__main__":
    main()
