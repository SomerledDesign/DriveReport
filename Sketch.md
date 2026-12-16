# DriveReport — Sketch

Somerled.Design/DriveReport: slide a disk into a USB dock, get a one-page PDF health report, disk spun down and
detached, report delivered where you chose. Home: the project's development folder.

## Goals
- Hands-off: insert → report → safe to remove. No keyboard, no mounting, nothing written to the tested disk.
- Never touch the host's own disks (dock VID:PID whitelist + DENY_SERIALS + deny-local.auto + mount/holder checks).
- Two-bay aware: settle window (BATCH_WINDOW 45 s) closes early at BAYS; mid-batch inserts queued.
- One-page report, design variant B (ring, facts grid, Somerled.Design/DriveReport footer + QR).
- Universal delivery, asked once: local / share / smb / ssh / rclone / email; ha or ntfy notice; no overwrite; retry outbox.
- Ships as real packages: .deb (lintian-clean), .rpm, Arch, tarball + Makefile; man pages drivereport(8),
  drivereport-ctl(8), drivereport.conf(5).

## Status (2026-12-14)
- [x] Report generator and template (WeasyPrint >= 62)
- [x] Coordinator, trigger, udev rule, systemd units, simulations 1–11
- [x] Delivery (drpush), setup wizard (drsetup), rclone token helper
- [x] Packaging: nFPM for deb/rpm/arch, PKGBUILD, Makefile, man pages
- [x] The station host runs the .deb (2026-12-14)
- [x] Dropbox sign-in done; the station pushes to a Dropbox folder via rclone (test PDF 2026-12-14 21:48)
- [x] The station alerts via Home Assistant: own long-lived token "DriveReport station" (10 years) in /etc/drivereport/ha_token; NOTIFY_TYPE=ha; currently persistent notifications, auto-switches to notify.mobile_app_* once the Companion app is registered
- [x] Desktop pull LaunchAgent retired 2026-12-14 (plist in ~/Library/LaunchAgents/disabled/, script left in ~/.local/bin)
- [x] 1.0.2: default dock ID covers the ASMedia 174c:55aa bridge; unreadable drives get a FAIL report + alert; PASS/WARN/FAIL verdicts; kernel I/O errors during the job downgrade the verdict; time-boxed commands and DISK_TIMEOUT (first real dock run 2026-12-14: bay B SMART clean, bay A unreadable; dock linked at USB 2.0 480M)
- [x] 1.0.1: notifier list + email/SMS notifier (the station runs 1.0.1-1; NOTIFY_EMAIL_TO/FROM stored, email not enabled yet)
- [ ] Gmail relay on the station (sender account app password) -> NOTIFY_TYPE="ha email" -> one test text
- [ ] First live dock test (JB-115): lsusb ID, --check, bay mapping, -d sat, bay reset, real spin-down/detach

## Decisions
- Single coordinator service; udev only queues.
- PDFs reach reports/ only after eject: a PDF there means safe to remove. Delivery starts after that, never blocks it.
- Secrets in /etc/drivereport/ (600) or rclone.conf (600), never in drivereport.conf or logs.
- No git remote; never push, tag or release without the owner's OK.

## Later
- Optional read-only long self-test.
- Label printer output.
