# DriveReport handoff

## 1.0.12 (2026-12-16)

- Source: Dropbox Penus/iWasCoding/DriveReport on Niveus. Station: pve1 (Debian 13, Proxmox VE 9), reached from Niveus
  directly as root@10.72.72.111 (or via pve3, 10.72.72.113).
- PDF engine: pve1's system WeasyPrint is Debian's 62.3. On 62.3 the bottom row of some full reports ran a few px past
  its card (Seagate N98N Temperature history line, WD Red error log, HGST error-log text). 1.0.12 adds a private venv
  at /opt/drivereport/venv with current WeasyPrint (70.x), built by /usr/lib/drivereport/drvenv-setup during package
  setup. Services and drivereport-ctl run through /usr/lib/drivereport/drpython, which falls back to /usr/bin/python3.
  pve1 has no python3-venv, so pip is bootstrapped inside the venv with get-pip.py (needs internet).
  Check: /usr/lib/drivereport/drpython -c 'import weasyprint; print(weasyprint.__version__)'
- Small 62.3 fallback: bottom-row cards have a bit more room below; lifetime line says "N over-temp (SCT)".
- Report names: YYYY-MM-DD_<model>_<last 4 of serial>.pdf; on a clash with another drive's report, _bay<X> is added.
- pve1 has a local drpush.py edit (--ignore-existing removed from the rclone copy). Package upgrades overwrite it;
  restore it from the dated backup after each upgrade.
- Backups of installed files before upgrades: /root/drivereport-backup-<oldversion>-<date-time>/ on pve1.
