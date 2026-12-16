#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""drconf - shared config helpers for DriveReport (Somerled.Design/DriveReport)."""
import os, re, shutil, time

CONF_PATH = "/etc/drivereport.conf"

# Defaults for the delivery / notification keys (the coordinator keeps its own defaults for the rest).
DEFAULTS = {
    "STATE_DIR": "/var/lib/drivereport",
    "RUN_DIR": "/run/drivereport",
    "LOG_FILE": "/var/log/drivereport.log",
    "APP_DIR": "/usr/lib/drivereport",
    "HOST": os.uname().nodename,
    "DEST_TYPE": "local",            # local | share | smb | ssh | rclone | email
    "DEST_TARGET": "",               # see README; empty with local = reports stay in STATE_DIR/reports only
    "RCLONE_CONFIG": "/root/.config/rclone/rclone.conf",
    "SMB_CREDENTIALS": "/etc/drivereport/smb.cred",
    "SSH_OPTS": "-o BatchMode=yes -o ConnectTimeout=15",
    "MAIL_FROM": "",
    "NOTIFY_TYPE": "none",           # space-separated list of: ha ntfy email (none = off)
    "NOTIFY_EMAIL_TO": "",           # email notifier: recipient, e.g. an email-to-text gateway address
    "NOTIFY_EMAIL_FROM": "",         # email notifier: sender (-f and From); empty = MAIL_FROM or drivereport@HOST
    "NTFY_URL": "https://ntfy.sh",
    "NTFY_TOPIC": "",
    "NTFY_TOKEN_FILE": "/etc/drivereport/ntfy_token",
    "HA_URL": "http://homeassistant.local:8123",
    "HA_TOKEN_FILE": "/etc/drivereport/ha_token",
    "HA_NOTIFY_SERVICE": "",         # e.g. notify/mobile_app_phone; empty = auto (mobile_app_* else persistent_notification/create)
    "PUSH_TIMEOUT": "600",
}

def load_conf(strPath=CONF_PATH, dictOverrides=None):
    dictConf = dict(DEFAULTS)
    if os.path.exists(strPath):
        for strLine in open(strPath):
            strLine = strLine.strip()
            if not strLine or strLine.startswith("#") or "=" not in strLine: continue
            strKey, strVal = strLine.split("=", 1)
            strVal = strVal.strip()
            if strVal.startswith('"'):
                iEnd = strVal.find('"', 1)
                strVal = strVal[1:iEnd] if iEnd > 0 else strVal[1:]
            else:
                strVal = re.sub(r"\s+#.*$", "", strVal)
            dictConf[strKey.strip()] = strVal
    for strKv in (dictOverrides or []):
        strKey, strVal = strKv.split("=", 1)
        dictConf[strKey] = strVal
    if not dictConf.get("HOST"): dictConf["HOST"] = os.uname().nodename
    return dictConf

def backup_file(strPath):
    """Copy strPath to strPath.bak-YYYY-MM-DD-HHMMSS (never overwrites an existing backup)."""
    if not os.path.exists(strPath): return None
    strBak = "%s.bak-%s" % (strPath, time.strftime("%Y-%m-%d-%H%M%S"))
    iN = 1
    while os.path.exists(strBak):
        iN += 1; strBak = "%s.bak-%s-%d" % (strPath, time.strftime("%Y-%m-%d-%H%M%S"), iN)
    shutil.copy2(strPath, strBak)
    return strBak

def write_values(strPath, dictValues):
    """Set KEY="value" lines in the config (replace in place or append). Backs the file up first."""
    for strKey, strVal in dictValues.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", strKey): raise ValueError("bad key %r" % strKey)
        if '"' in strVal or "\n" in strVal: raise ValueError("value for %s may not contain quotes or newlines" % strKey)
    listLines = open(strPath).read().splitlines() if os.path.exists(strPath) else []
    strBak = backup_file(strPath)
    setDone = set()
    for iIdx, strLine in enumerate(listLines):
        m = re.match(r"^([A-Z][A-Z0-9_]*)=", strLine)
        if m and m.group(1) in dictValues:
            listLines[iIdx] = '%s="%s"' % (m.group(1), dictValues[m.group(1)]); setDone.add(m.group(1))
    listMissing = [k for k in dictValues if k not in setDone]
    if listMissing:
        listLines.append("")
        listLines.append("# --- written by drivereport-ctl setup %s ---" % time.strftime("%Y-%m-%d %H:%M"))
        for strKey in listMissing: listLines.append('%s="%s"' % (strKey, dictValues[strKey]))
    strTmp = strPath + ".tmp"
    with open(strTmp, "w") as fh: fh.write("\n".join(listLines) + "\n")
    os.chmod(strTmp, 0o644); os.replace(strTmp, strPath)
    return strBak
