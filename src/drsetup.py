#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""drsetup - ask-once destination setup for DriveReport (Somerled.Design/DriveReport).

Interactive:      drivereport-ctl setup
Non-interactive:  drivereport-ctl setup --dest-type rclone --dest-target dropbox:Drive-Reports --notify-type none
Store an rclone OAuth token from stdin (never printed):
                  rclone authorize "dropbox" | ssh root@station drivereport-ctl rclone-token dropbox dropbox
Re-running is safe: current answers are offered as defaults; the config is backed up before every change.
"""
import argparse, configparser, getpass, json, os, re, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drconf import load_conf, write_values, backup_file, CONF_PATH

LIST_DEST = [
    ("local",  "Local folder only (reports stay in /var/lib/drivereport/reports; optional extra folder)"),
    ("share",  "Network share mounted on this host (SMB/NFS mount point)"),
    ("smb",    "SMB share via smbclient (no mount needed)"),
    ("ssh",    "Another computer over SSH (rsync)"),
    ("rclone", "Cloud folder via rclone (Dropbox, Google Drive, OneDrive, S3, ...)"),
    ("email",  "Email each PDF as an attachment (msmtp/sendmail)"),
]
LIST_NOTIFY = [("none", "No notifications"), ("ha", "Home Assistant"), ("ntfy", "ntfy push (ntfy.sh or self-hosted)"),
               ("email", "Short email / text message (e.g. a carrier email-to-text address)")]

def ask(strPrompt, strDefault=""):
    strAns = input("%s%s: " % (strPrompt, " [%s]" % strDefault if strDefault else "")).strip()
    return strAns or strDefault

def choose(strTitle, listChoices, strCurrent):
    print("\n" + strTitle)
    for iIdx, (strKey, strText) in enumerate(listChoices, 1):
        print("  %d) %s%s" % (iIdx, strText, "   <- current" if strKey == strCurrent else ""))
    listKeys = [k for k, _ in listChoices]
    iDefault = listKeys.index(strCurrent) + 1 if strCurrent in listKeys else 1
    while True:
        strAns = ask("Choose 1-%d" % len(listChoices), str(iDefault))
        if strAns.isdigit() and 1 <= int(strAns) <= len(listChoices): return listKeys[int(strAns) - 1]
        if strAns in listKeys: return strAns
        print("  please enter a number from the list")

def save_secret(strPath, strValue):
    os.makedirs(os.path.dirname(strPath), mode=0o700, exist_ok=True)
    if os.path.exists(strPath): backup_file(strPath)
    iFd = os.open(strPath + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(iFd, "w") as fh: fh.write(strValue.strip() + "\n")
    os.replace(strPath + ".tmp", strPath); os.chmod(strPath, 0o600)

def rclone_remotes(strConf):
    try:
        p = subprocess.run(["rclone", "listremotes", "--config", strConf], capture_output=True, text=True, timeout=30)
        return [r.rstrip(":") for r in p.stdout.split()]
    except (OSError, subprocess.TimeoutExpired):
        return None

def interactive(dictConf):
    dictNew = {}
    print("DriveReport setup — where should reports go?  (Reports always stay on this host too.)")
    strType = choose("Destination:", LIST_DEST, dictConf["DEST_TYPE"])
    strCurT = dictConf["DEST_TARGET"] if dictConf["DEST_TYPE"] == strType else ""
    if strType == "local":
        strTarget = ask("Extra local folder to copy into (blank = none)", strCurT)
    elif strType == "share":
        print("  Mount the share first (fstab or systemd automount), e.g.\n"
              "  //nas/reports /mnt/reports cifs credentials=/etc/drivereport/smb.cred,uid=0,_netdev 0 0")
        strTarget = ask("Folder on the mounted share", strCurT or "/mnt/reports")
    elif strType == "smb":
        strTarget = ask("Share and folder (//server/share/folder)", strCurT)
        strCred = ask("smbclient credentials file (username=/password= lines)", dictConf["SMB_CREDENTIALS"])
        dictNew["SMB_CREDENTIALS"] = strCred
        if not os.path.exists(strCred) and ask("Create it now? (y/n)", "y").lower().startswith("y"):
            strUser = ask("SMB username"); strPw = getpass.getpass("SMB password (not shown): ")
            save_secret(strCred, "username=%s\npassword=%s" % (strUser, strPw)); strPw = None
    elif strType == "ssh":
        strTarget = ask("user@host:/folder (key-based SSH from this host must already work)", strCurT)
    elif strType == "rclone":
        strConfR = dictConf["RCLONE_CONFIG"]
        listR = rclone_remotes(strConfR)
        if listR is None:
            print("  rclone is not installed:  apt install rclone"); sys.exit(2)
        print("  rclone remotes: %s" % (", ".join(listR) or "(none yet)"))
        if not listR or ask("Create a new remote with 'rclone config'? (y/n)", "n" if listR else "y").lower().startswith("y"):
            print("  (Cloud sign-ins need a browser. On a headless host choose 'n' for auto config and run\n"
                  "   rclone authorize \"<type>\" on a computer with a browser, or use drivereport-ctl rclone-token.)")
            subprocess.call(["rclone", "config", "--config", strConfR])
            if os.path.exists(strConfR): os.chmod(strConfR, 0o600)
            listR = rclone_remotes(strConfR) or []
        strRemote = ask("Remote name", strCurT.split(":", 1)[0] if ":" in strCurT else (listR[0] if listR else ""))
        strPath = ask("Folder inside %s:" % strRemote, strCurT.split(":", 1)[1] if ":" in strCurT else "Drive-Reports")
        strTarget = "%s:%s" % (strRemote, strPath)
    else:
        strTarget = ask("Send reports to (email address)", strCurT)
        dictNew["MAIL_FROM"] = ask("From address", dictConf["MAIL_FROM"] or "drivereport@%s" % dictConf["HOST"])
    dictNew.update(DEST_TYPE=strType, DEST_TARGET=strTarget)

    print("\nNotify when a report is ready? Pick one or more, separated by spaces:")
    for strKey, strText in LIST_NOTIFY: print("  %-6s %s" % (strKey, strText))
    while True:
        listN = ask("Notifiers", dictConf["NOTIFY_TYPE"] or "none").replace(",", " ").split()
        if listN and all(s in dict(LIST_NOTIFY) for s in listN): break
        print("  please use only: " + " ".join(k for k, _ in LIST_NOTIFY))
    listN = [s for s in listN if s != "none"] or ["none"]
    dictNew["NOTIFY_TYPE"] = " ".join(listN)
    if "email" in listN:
        dictNew["NOTIFY_EMAIL_TO"] = ask("Send alerts to (email or email-to-text address)", dictConf["NOTIFY_EMAIL_TO"])
        dictNew["NOTIFY_EMAIL_FROM"] = ask("Send alerts from", dictConf["NOTIFY_EMAIL_FROM"] or dictConf["MAIL_FROM"] or "drivereport@%s" % dictConf["HOST"])
    for strN in listN:
      if strN == "ntfy":
          dictNew["NTFY_URL"] = ask("ntfy server", dictConf["NTFY_URL"])
          dictNew["NTFY_TOPIC"] = ask("ntfy topic (pick something hard to guess)", dictConf["NTFY_TOPIC"])
          if ask("Does the topic need an access token? (y/n)", "n").lower().startswith("y"):
              save_secret(dictConf["NTFY_TOKEN_FILE"], getpass.getpass("ntfy token (not shown): "))
      elif strN == "ha":
          dictNew["HA_URL"] = ask("Home Assistant URL", dictConf["HA_URL"])
          if not os.path.exists(dictConf["HA_TOKEN_FILE"]) or ask("Replace the stored HA token? (y/n)", "n").lower().startswith("y"):
              save_secret(dictConf["HA_TOKEN_FILE"], getpass.getpass("HA long-lived access token (not shown): "))
          dictNew["HA_NOTIFY_SERVICE"] = ask("Notify service (blank = auto: phone app, else HA notification)", dictConf["HA_NOTIFY_SERVICE"])
    return dictNew

def store_rclone_token(strConf, strRemote, strType):
    """Read rclone authorize output on stdin, extract the token JSON, write it into rclone.conf (600). Prints no secrets."""
    strIn = sys.stdin.read()
    objToken = None
    for m in re.finditer(r"\{[^{}]*\}", strIn):
        try: objCand = json.loads(m.group(0))
        except ValueError: continue
        if "access_token" in objCand: objToken = objCand; break
    strIn = None
    if not objToken:
        print("rclone-token: no token found on stdin (nothing written)"); return 1
    cp = configparser.ConfigParser(interpolation=None)
    if os.path.exists(strConf):
        cp.read(strConf); backup_file(strConf)
        os.chmod(strConf, 0o600)
    if not cp.has_section(strRemote): cp.add_section(strRemote)
    cp.set(strRemote, "type", strType)
    cp.set(strRemote, "token", json.dumps(objToken, separators=(",", ":")))
    objToken = None
    os.makedirs(os.path.dirname(strConf), mode=0o700, exist_ok=True)
    iFd = os.open(strConf + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(iFd, "w") as fh: cp.write(fh)
    os.replace(strConf + ".tmp", strConf); os.chmod(strConf, 0o600)
    for strBak in [f for f in os.listdir(os.path.dirname(strConf)) if f.startswith(os.path.basename(strConf) + ".bak-")]:
        os.chmod(os.path.join(os.path.dirname(strConf), strBak), 0o600)
    p = subprocess.run(["rclone", "lsd", "--config", strConf, "--max-depth", "1", strRemote + ":"], capture_output=True, text=True, timeout=120)
    if p.returncode == 0:
        print("rclone-token: remote '%s' saved (rclone.conf mode 600) and reachable: %d top-level folder(s)" % (strRemote, len(p.stdout.splitlines())))
        return 0
    print("rclone-token: remote '%s' saved but the test listing failed (exit %d)" % (strRemote, p.returncode)); return 1

def main():
    ap = argparse.ArgumentParser(description="DriveReport ask-once setup")
    ap.add_argument("--conf", default=CONF_PATH)
    ap.add_argument("--dest-type", choices=[k for k, _ in LIST_DEST]); ap.add_argument("--dest-target")
    ap.add_argument("--notify-type", help="one or more of: none ha ntfy email (quote a list: \"ha email\")")
    ap.add_argument("--notify-email-to"); ap.add_argument("--notify-email-from")
    ap.add_argument("--ntfy-url"); ap.add_argument("--ntfy-topic"); ap.add_argument("--ha-url"); ap.add_argument("--ha-notify-service")
    ap.add_argument("--smb-credentials"); ap.add_argument("--mail-from"); ap.add_argument("--rclone-config")
    ap.add_argument("--no-test", action="store_true", help="skip the test PDF")
    ap.add_argument("--non-interactive", action="store_true", help="never ask; use only the flags given")
    ap.add_argument("--rclone-token", nargs=2, metavar=("REMOTE", "TYPE"), help="store an rclone token read from stdin")
    a = ap.parse_args()
    dictConf = load_conf(a.conf)
    if a.rclone_token:
        return store_rclone_token(a.rclone_config or dictConf["RCLONE_CONFIG"], a.rclone_token[0], a.rclone_token[1])
    if a.notify_type is not None:
        listN = a.notify_type.replace(",", " ").split()
        listBad = [s for s in listN if s not in dict(LIST_NOTIFY)]
        if listBad or not listN:
            print("setup: --notify-type takes: none ha ntfy email (got %r)" % a.notify_type); return 2
        a.notify_type = " ".join([s for s in listN if s != "none"] or ["none"])
        if "email" in listN and not (a.notify_email_to or dictConf.get("NOTIFY_EMAIL_TO")):
            print("setup: --notify-type email needs --notify-email-to"); return 2
    dictFlags = {"NOTIFY_EMAIL_TO": a.notify_email_to, "NOTIFY_EMAIL_FROM": a.notify_email_from,
                 "DEST_TYPE": a.dest_type, "DEST_TARGET": a.dest_target, "NOTIFY_TYPE": a.notify_type, "NTFY_URL": a.ntfy_url,
                 "NTFY_TOPIC": a.ntfy_topic, "HA_URL": a.ha_url, "HA_NOTIFY_SERVICE": a.ha_notify_service,
                 "SMB_CREDENTIALS": a.smb_credentials, "MAIL_FROM": a.mail_from, "RCLONE_CONFIG": a.rclone_config}
    dictFlags = {k: v for k, v in dictFlags.items() if v is not None}
    if dictFlags or a.non_interactive:
        if not dictFlags:
            print("setup: --non-interactive needs at least one setting flag"); return 2
        if "DEST_TYPE" in dictFlags and dictFlags["DEST_TYPE"] != "local" and not dictFlags.get("DEST_TARGET"):
            print("setup: --dest-target is required for --dest-type %s" % dictFlags["DEST_TYPE"]); return 2
        dictNew = dictFlags
    else:
        if not sys.stdin.isatty():
            print("setup: no flags given and no terminal; use flags (see --help)"); return 2
        dictNew = interactive(dictConf)
    strBak = write_values(a.conf, dictNew)
    print("saved to %s%s" % (a.conf, " (backup: %s)" % strBak if strBak else ""))
    for k in ("DEST_TYPE", "DEST_TARGET", "NOTIFY_TYPE"):
        print("  %s=%s" % (k, load_conf(a.conf)[k]))
    if a.no_test: return 0
    print("sending a test PDF ...")
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "drpush.py"), "--conf", a.conf, "--test"],
                       capture_output=True, text=True)
    print(p.stdout.strip() or p.stderr.strip()[-400:])
    return p.returncode

if __name__ == "__main__":
    sys.exit(main())
