#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""drpush - deliver DriveReport PDFs to the configured destination (Somerled.Design/DriveReport).

The coordinator drops one marker per published PDF into STATE_DIR/outbox/ (only after the disk has
been spun down and detached) and starts drivereport-push.service without waiting. This program then:
  * copies each PDF to DEST_TYPE/DEST_TARGET without ever overwriting (existing name = already delivered),
  * keeps failed items in the outbox with an attempt count (retried on the next run and by
    drivereport-push.timer every 15 minutes),
  * sends one notification per run for what was delivered (NOTIFY_TYPE none | ha | ntfy).

  drpush.py --flush            deliver everything in the outbox
  drpush.py --test             render a SAMPLE test PDF and deliver it directly (used by setup)
  drpush.py --status           show the outbox
"""
import argparse, email.message, fcntl, glob, json, logging, os, re, shutil, subprocess, sys, tempfile, time
import urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drconf import load_conf, CONF_PATH

log = logging.getLogger("drivereport.push")

def setup_log(dictConf):
    log.setLevel(logging.INFO)
    if log.handlers: return
    hStream = logging.StreamHandler(sys.stderr); hStream.setFormatter(logging.Formatter("%(levelname)s push: %(message)s")); log.addHandler(hStream)
    try:
        hFile = logging.FileHandler(dictConf["LOG_FILE"]); hFile.setFormatter(logging.Formatter("%(asctime)s %(levelname)s push: %(message)s")); log.addHandler(hFile)
    except OSError:
        pass

def run(listCmd, iTimeout=600, strInput=None):
    return subprocess.run(listCmd, capture_output=True, text=True, timeout=iTimeout, input=strInput)

def tail(strText, iMax=300):
    strText = (strText or "").strip().replace("\n", " | ")
    return strText[-iMax:]

# ------------------------------------------------------------------ destinations
def deliver_dir(strFile, strDir, bMustBeShare=False):
    if not strDir: return True, "kept in reports/ (local only)"
    if bMustBeShare:
        p = run(["findmnt", "-n", "-o", "FSTYPE", "-T", strDir], 30)
        strFs = p.stdout.strip()
        if strFs not in ("cifs", "smb3", "nfs", "nfs4"):
            return False, "%s is not on a mounted SMB/NFS share (fstype %r)" % (strDir, strFs or "?")
    os.makedirs(strDir, exist_ok=True)
    strName = os.path.basename(strFile)
    strFinal = os.path.join(strDir, strName)
    if os.path.exists(strFinal):
        return True, "already at destination (kept existing, not overwritten)"
    strPart = os.path.join(strDir, "." + strName + ".part")
    shutil.copyfile(strFile, strPart)
    try:
        os.link(strPart, strFinal)          # fails if the name exists: no overwrite, even in a race
        os.unlink(strPart)
    except FileExistsError:
        os.unlink(strPart); return True, "already at destination (kept existing, not overwritten)"
    except OSError:                         # filesystems without hard links (some SMB mounts)
        if os.path.exists(strFinal):
            os.unlink(strPart); return True, "already at destination (kept existing, not overwritten)"
        os.rename(strPart, strFinal)
    return True, "copied to %s" % strFinal

def deliver_smb(strFile, strTarget, dictConf):
    m = re.match(r"^//([^/]+)/([^/]+)(/.*)?$", strTarget)
    if not m: return False, "DEST_TARGET for smb must look like //server/share/folder"
    strShare = "//%s/%s" % (m.group(1), m.group(2)); strSub = (m.group(3) or "/").strip("/")
    listBase = ["smbclient", strShare, "-A", dictConf["SMB_CREDENTIALS"]]
    strName = os.path.basename(strFile)
    strCd = 'cd "%s"; ' % strSub if strSub else ""
    p = run(listBase + ["-c", strCd + 'ls "%s"' % strName], 120)
    if p.returncode == 0 and strName in p.stdout:
        return True, "already at destination (kept existing, not overwritten)"
    p = run(listBase + ["-c", strCd + 'put "%s" "%s"' % (strFile, strName)], int(dictConf["PUSH_TIMEOUT"]))
    if p.returncode != 0 or "NT_STATUS" in p.stdout + p.stderr:
        return False, "smbclient: " + tail(p.stdout + p.stderr)
    return True, "uploaded to %s/%s" % (strTarget.rstrip("/"), strName)

def deliver_ssh(strFile, strTarget, dictConf):
    m = re.match(r"^([^:]+):(.+)$", strTarget)
    if not m: return False, "DEST_TARGET for ssh must look like user@host:/path"
    strHost, strDir = m.group(1), m.group(2).rstrip("/")
    listSsh = ["ssh"] + dictConf["SSH_OPTS"].split()
    p = run(listSsh + [strHost, "mkdir -p '%s'" % strDir.replace("'", "")], 60)
    if p.returncode != 0: return False, "ssh: " + tail(p.stderr)
    p = run(["rsync", "-t", "--ignore-existing", "--chmod=F644", "-e", " ".join(listSsh), strFile, "%s:%s/" % (strHost, strDir)],
            int(dictConf["PUSH_TIMEOUT"]))
    if p.returncode != 0: return False, "rsync: " + tail(p.stderr)
    return True, "rsynced to %s (existing names never overwritten)" % strTarget

def deliver_rclone(strFile, strTarget, dictConf):
    if ":" not in strTarget: return False, "DEST_TARGET for rclone must look like remote:path"
    p = run(["rclone", "copy", "--config", dictConf["RCLONE_CONFIG"], "--ignore-existing", "--retries", "3",
             "--low-level-retries", "5", "--contimeout", "30s", "--timeout", "5m", "--stats", "0",
             strFile, strTarget], int(dictConf["PUSH_TIMEOUT"]))
    if p.returncode != 0: return False, "rclone: " + tail(p.stderr)
    return True, "copied to %s (rclone --ignore-existing)" % strTarget

def mail_sender(dictConf, bNotify=False):
    """Envelope + From address: NOTIFY_EMAIL_FROM for alerts (falls back to MAIL_FROM), MAIL_FROM for reports."""
    if bNotify and dictConf.get("NOTIFY_EMAIL_FROM"): return dictConf["NOTIFY_EMAIL_FROM"]
    return dictConf.get("MAIL_FROM") or dictConf.get("NOTIFY_EMAIL_FROM") or "drivereport@%s" % dictConf["HOST"]

def send_mail(msg, strFrom):
    """Hand a message to msmtp or sendmail with an explicit envelope sender (-f)."""
    strSendmail = os.environ.get("DRIVEREPORT_SENDMAIL", "/usr/sbin/sendmail")
    for listCmd in (["msmtp", "-t", "-f", strFrom], [strSendmail, "-t", "-oi", "-f", strFrom]):
        if (listCmd[0] == "msmtp" and "DRIVEREPORT_SENDMAIL" not in os.environ and shutil.which("msmtp")) or (listCmd[0] != "msmtp" and os.path.exists(listCmd[0])):
            p = subprocess.run(listCmd, input=msg.as_bytes(), capture_output=True, timeout=120)
            if p.returncode == 0: return True, os.path.basename(listCmd[0])
            return False, "%s: %s" % (listCmd[0], tail(p.stderr.decode(errors="replace")))
    return False, "no msmtp or sendmail found"

def human_size(iBytes):
    if not iBytes: return ""
    for strU, iDiv in (("TB", 10**12), ("GB", 10**9)):
        if iBytes >= iDiv * 0.95:
            f = iBytes / iDiv
            return ("%d%s" % (round(f), strU)) if abs(f - round(f)) < 0.06 else ("%.1f%s" % (f, strU))
    return "%dMB" % (iBytes // 10**6)

def deliver_email(strFile, strTarget, dictConf, dictMeta):
    msg = email.message.EmailMessage()
    msg["To"] = strTarget
    strFrom = mail_sender(dictConf)
    msg["From"] = strFrom
    msg["Subject"] = "DriveReport %s: %s" % (verdict(dictMeta) if dictMeta.get("status") in VERDICT else "report", dictMeta.get("model", os.path.basename(strFile)))
    msg.set_content("Drive report attached.\n\n%s\n\nSomerled.Design/DriveReport" % os.path.basename(strFile))
    msg.add_attachment(open(strFile, "rb").read(), maintype="application", subtype="pdf", filename=os.path.basename(strFile))
    bOk, strHow = send_mail(msg, strFrom)
    return (True, "emailed to %s via %s" % (strTarget, strHow)) if bOk else (False, strHow)

def deliver(strFile, dictConf, dictMeta=None):
    strType, strTarget = dictConf["DEST_TYPE"], dictConf["DEST_TARGET"]
    try:
        if strType == "local": return deliver_dir(strFile, strTarget)
        if strType == "share": return deliver_dir(strFile, strTarget, bMustBeShare=True)
        if strType == "smb": return deliver_smb(strFile, strTarget, dictConf)
        if strType == "ssh": return deliver_ssh(strFile, strTarget, dictConf)
        if strType == "rclone": return deliver_rclone(strFile, strTarget, dictConf)
        if strType == "email": return deliver_email(strFile, strTarget, dictConf, dictMeta or {})
        return False, "unknown DEST_TYPE %r" % strType
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, "%s: %s" % (type(e).__name__, e)

# ------------------------------------------------------------------ notifications
def read_secret(strPath):
    try:
        with open(strPath) as fh: return fh.read().strip()
    except OSError:
        return ""

def notify(dictConf, strTitle, strBody, strShort=None):
    """Send to every notifier in NOTIFY_TYPE (space-separated list, e.g. "ha email"). Returns (all_ok, summary)."""
    listTypes = [s for s in dictConf["NOTIFY_TYPE"].replace(",", " ").split() if s != "none"]
    if not listTypes: return True, "notifications off"
    listRes = [notify_one(dictConf, s, strTitle, strBody, strShort) for s in listTypes]
    return all(b for b, _ in listRes), "; ".join(m for _, m in listRes)

def notify_one(dictConf, strType, strTitle, strBody, strShort=None):
    try:
        if strType == "email":
            strTo = dictConf.get("NOTIFY_EMAIL_TO", "")
            if not strTo: return False, "email: NOTIFY_EMAIL_TO not set"
            strText = (strShort or strBody.replace("\n", " "))[:140]
            msg = email.message.EmailMessage()
            msg["To"] = strTo
            strFrom = mail_sender(dictConf, bNotify=True)
            msg["From"] = strFrom
            msg.set_content(strText)
            bOk, strHow = send_mail(msg, strFrom)
            return (True, "email to %s via %s (%d chars)" % (strTo, strHow, len(strText))) if bOk else (False, "email: " + strHow)
        if strType == "ntfy":
            if not dictConf["NTFY_TOPIC"]: return False, "NTFY_TOPIC not set"
            req = urllib.request.Request(dictConf["NTFY_URL"].rstrip("/") + "/" + dictConf["NTFY_TOPIC"], data=strBody.encode(), method="POST")
            req.add_header("Title", strTitle.encode("ascii", "replace").decode()); req.add_header("Tags", "floppy_disk")
            strTok = read_secret(dictConf["NTFY_TOKEN_FILE"])
            if strTok: req.add_header("Authorization", "Bearer " + strTok)
            with urllib.request.urlopen(req, timeout=20) as r: return True, "ntfy HTTP %d" % r.status
        if strType == "ha":
            strTok = read_secret(dictConf["HA_TOKEN_FILE"])
            if not strTok: return False, "HA token file missing (%s)" % dictConf["HA_TOKEN_FILE"]
            strBase = dictConf["HA_URL"].rstrip("/")
            strSvc = dictConf["HA_NOTIFY_SERVICE"]
            if not strSvc:
                strSvc = "persistent_notification/create"
                req = urllib.request.Request(strBase + "/api/services", headers={"Authorization": "Bearer " + strTok})
                with urllib.request.urlopen(req, timeout=20) as r:
                    for d in json.load(r):
                        if d.get("domain") == "notify":
                            listM = sorted(s for s in d.get("services", {}) if s.startswith("mobile_app_"))
                            if listM: strSvc = "notify/" + listM[0]
            req = urllib.request.Request(strBase + "/api/services/" + strSvc, data=json.dumps({"title": strTitle, "message": strBody}).encode(),
                                         headers={"Authorization": "Bearer " + strTok, "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r: return True, "HA %s HTTP %d" % (strSvc, r.status)
        return False, "unknown notifier %r" % strType
    except (urllib.error.URLError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        return False, "%s %s: %s" % (strType, type(e).__name__, str(e)[:200])

VERDICT = {"good": "PASS", "caution": "WARN", "bad": "FAIL"}
def verdict(d): return VERDICT.get(d.get("status") or "", (d.get("status") or "?").upper())
def worst(listD):
    for v in ("FAIL", "WARN"):
        if any(verdict(d) == v for d in listD): return v
    return "PASS"

# ------------------------------------------------------------------ outbox
class Outbox:
    def __init__(self, dictConf):
        self.dictConf = dictConf
        self.strReports = os.path.join(dictConf["STATE_DIR"], "reports")
        self.strOutbox = os.path.join(dictConf["STATE_DIR"], "outbox")
        os.makedirs(self.strOutbox, exist_ok=True)

    def markers(self):
        return sorted(glob.glob(os.path.join(self.strOutbox, "*.json")))

    def flush(self):
        os.makedirs(self.dictConf["RUN_DIR"], exist_ok=True)
        fhLock = open(os.path.join(self.dictConf["RUN_DIR"], "push.lock"), "w")
        try:
            fcntl.flock(fhLock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.info("another push run is active; leaving the outbox to it"); return 0
        listDelivered, iFailed, setTried = [], 0, set()
        while True:
            listTodo = [m for m in self.markers() if m not in setTried]
            if not listTodo: break
            for strMarker in listTodo:
                setTried.add(strMarker)
                try: dictMeta = json.load(open(strMarker))
                except (OSError, ValueError): dictMeta = {"pdf": os.path.basename(strMarker)[:-5]}
                strPdf = os.path.join(self.strReports, dictMeta["pdf"])
                if not os.path.exists(strPdf):
                    log.warning("%s: PDF no longer in reports/, dropping from outbox", dictMeta["pdf"]); os.unlink(strMarker); continue
                bOk, strMsg = deliver(strPdf, self.dictConf, dictMeta)
                if bOk:
                    log.info("%s: delivered via %s: %s", dictMeta["pdf"], self.dictConf["DEST_TYPE"], strMsg)
                    os.unlink(strMarker); listDelivered.append(dictMeta)
                    with open(os.path.join(self.dictConf["STATE_DIR"], "pushed.log"), "a") as fh:
                        fh.write("%s %s %s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), dictMeta["pdf"], self.dictConf["DEST_TYPE"], strMsg))
                else:
                    dictMeta["attempts"] = int(dictMeta.get("attempts", 0)) + 1
                    dictMeta["last_error"] = strMsg; dictMeta["last_try"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    strTmp = strMarker + ".tmp"; json.dump(dictMeta, open(strTmp, "w"), indent=1); os.replace(strTmp, strMarker)
                    log.warning("%s: delivery failed (attempt %d), kept in outbox for retry: %s", dictMeta["pdf"], dictMeta["attempts"], strMsg)
                    iFailed += 1
        if listDelivered:
            bSafe = all(d.get("ejected", True) for d in listDelivered)
            strWorst = worst(listDelivered)
            strTitle = "DriveReport: " + strWorst
            strHead = ("Drive report ready \u2014 safe to remove" if bSafe else "Drive report ready (disk not ejected)")
            listLines = ["Bay %s: %s \u2014 %s%s" % (d.get("bay", "?"), verdict(d), d.get("model", d["pdf"]),
                         " (did not respond)" if d.get("unreadable") else "") for d in listDelivered]
            strBody = strHead + "\n" + "\n".join(listLines)
            log.info("notify text: %s | %s", strTitle, strBody.replace("\n", " | "))
            bOk, strMsg = notify(self.dictConf, strTitle, strBody, self.sms_text(listDelivered, bSafe))
            (log.info if bOk else log.warning)("notify: %s", strMsg)
        log.info("push run done: %d delivered, %d failed, %d waiting in outbox", len(listDelivered), iFailed, len(self.markers()))
        return 1 if iFailed else 0

    def disk_label(self, d):
        """Short "<model> <size>" for SMS, size from the raw smartctl JSON when available."""
        strModel = d.get("model") or d["pdf"]
        try:
            j = json.load(open(os.path.join(self.dictConf["STATE_DIR"], "raw", d["pdf"][:-4] + ".json")))
            strSize = human_size((j.get("user_capacity") or {}).get("bytes", 0))
        except (OSError, ValueError):
            strSize = ""
        if strSize and strSize not in strModel.replace(" ", ""): strModel += " " + strSize
        return strModel

    def sms_text(self, listDelivered, bSafe):
        strState = "safe to remove" if bSafe else "NOT ejected"
        if len(listDelivered) == 1:
            d = listDelivered[0]
            strText = "DriveReport %s: %s, %s (bay %s)" % (verdict(d), self.disk_label(d), strState, d.get("bay", "?"))
        else:
            strText = "DriveReport %s: %d disks, %s: " % (worst(listDelivered), len(listDelivered), strState) + "; ".join(
                "%s %s %s" % (d.get("bay", "?"), verdict(d), self.disk_label(d)) for d in listDelivered)
        return strText if len(strText) <= 140 else strText[:139] + "\u2026"

    def status(self):
        listM = self.markers()
        print("destination: %s %s" % (self.dictConf["DEST_TYPE"], self.dictConf["DEST_TARGET"] or "(reports/ only)"))
        print("outbox: %d item(s)" % len(listM))
        for strMarker in listM:
            d = json.load(open(strMarker))
            print("  %s  attempts=%s  %s" % (d.get("pdf"), d.get("attempts", 0), d.get("last_error", "")))

def make_test_pdf(dictConf):
    strDir = tempfile.mkdtemp(prefix="drivereport-test.")
    strPdf = os.path.join(strDir, "DriveReport-test_%s.pdf" % time.strftime("%Y-%m-%d_%H%M%S"))
    strFixture = os.path.join(dictConf["APP_DIR"], "tests", "fixtures", "samsung-870evo-2tb.json")
    p = run([sys.executable, os.path.join(dictConf["APP_DIR"], "drive_report.py"), strFixture, "-o", strPdf,
             "--host", dictConf["HOST"], "--bay", "A", "--mask-serial", "--sample", "--variant", "B"], 300)
    if p.returncode != 0 or not os.path.exists(strPdf):
        raise RuntimeError("could not render the test PDF: " + tail(p.stderr))
    return strPdf

def main():
    ap = argparse.ArgumentParser(description="Deliver DriveReport PDFs")
    ap.add_argument("--conf", default=CONF_PATH)
    ap.add_argument("--set", action="append", default=[], help="override a config value KEY=VALUE")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--flush", action="store_true"); g.add_argument("--test", action="store_true"); g.add_argument("--status", action="store_true")
    g.add_argument("--test-notify", nargs="?", const="DriveReport test: alerts working. No disk processed.", metavar="TEXT",
                   help="send one test alert to every configured notifier")
    a = ap.parse_args()
    dictConf = load_conf(a.conf, a.set)
    setup_log(dictConf)
    if a.status: Outbox(dictConf).status(); return 0
    if a.test_notify is not None:
        bOk, strMsg = notify(dictConf, "DriveReport test", a.test_notify, a.test_notify[:140])
        print("TEST NOTIFY %s: %s" % ("OK" if bOk else "FAILED", strMsg)); log.info("test notification %s: %s", "ok" if bOk else "FAILED", strMsg)
        return 0 if bOk else 1
    if a.test:
        strPdf = make_test_pdf(dictConf)
        bOk, strMsg = deliver(strPdf, dictConf, {"model": "SAMPLE test report", "status": "test"})
        shutil.rmtree(os.path.dirname(strPdf), ignore_errors=True)
        print("TEST %s: %s -> %s %s" % ("OK" if bOk else "FAILED", os.path.basename(strPdf), dictConf["DEST_TYPE"], strMsg))
        log.info("test delivery %s: %s", "ok" if bOk else "FAILED", strMsg)
        return 0 if bOk else 1
    return Outbox(dictConf).flush()

if __name__ == "__main__":
    sys.exit(main())
