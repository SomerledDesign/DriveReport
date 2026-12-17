# DriveReport — Somerled.Design/DriveReport

Automatic drive-report station for a USB drive dock (built for the SABRENT EC-CH2B two-bay USB-C dock;
any dock works once its USB ID is set).
Slide disk(s) in → one-page PDF health report per disk → disks spun down and detached →
the station pushes the PDF to the destination you picked in `drivereport-ctl setup` (folder, share, SSH, any rclone cloud, or email)
and optionally sends a "Drive report ready — safe to remove" notice (Home Assistant, ntfy and/or a short email or text message).

## Sample reports

Two sample reports made with DriveReport 1.0.10 from sample SMART data. The serial numbers are made up for the samples.

<p align="center">
<a href="docs/images/DriveReport-1.0.10-sample-healthy-DEMO0001.pdf"><img src="docs/images/DriveReport-1.0.10-sample-healthy-DEMO0001.png" width="420" alt="Sample DriveReport 1.0.10 report for a healthy Samsung SSD 870 EVO 2TB with demo serial DEMO0001: PASS"></a>
&nbsp;&nbsp;
<a href="docs/images/DriveReport-1.0.10-sample-warning-DEMO0002.pdf"><img src="docs/images/DriveReport-1.0.10-sample-warning-DEMO0002.png" width="420" alt="Sample DriveReport 1.0.10 report for a WD Red 4TB with reallocated sectors, demo serial DEMO0002: WARN"></a>
</p>

Healthy SSD, PASS: [PDF](docs/images/DriveReport-1.0.10-sample-healthy-DEMO0001.pdf) · WD Red with reallocated sectors, WARN: [PDF](docs/images/DriveReport-1.0.10-sample-warning-DEMO0002.pdf)

## Install

| Distro | Package | Command |
|---|---|---|
| Debian 13 / Proxmox VE 9 / Ubuntu 25.04+ | `drivereport_1.0.12-1_all.deb` | `apt install ./drivereport_1.0.12-1_all.deb` |
| Fedora | `drivereport-1.0.12-1.noarch.rpm` | `dnf install ./drivereport-1.0.12-1.noarch.rpm` |
| RHEL / Rocky / Alma 9 | same .rpm | enable EPEL and CRB first (python3-weasyprint and python3-qrcode come from EPEL), then `dnf install ./drivereport-*.rpm` |
| openSUSE | same .rpm | `zypper install ./drivereport-*.rpm` (dependency names follow Fedora; untested) |
| Arch Linux | `drivereport-1.0.12-1-any.pkg.tar.zst` | `pacman -U drivereport-1.0.12-1-any.pkg.tar.zst`, or `makepkg -si` with `packaging/arch/PKGBUILD` |
| anything else with systemd | `drivereport-1.0.12.tar.gz` | `make install PREFIX=/usr` then `/usr/lib/drivereport/pkg-setup postinst` |

Needs WeasyPrint 62 or newer, Jinja2, python qrcode, smartmontools, hdparm, util-linux, systemd and udev
(the packages pull them in). rclone is optional (recommended) for cloud delivery.
Debian 12 / Proxmox VE 8 (WeasyPrint 57) and Ubuntu 24.04 (WeasyPrint 61, the report spills onto a second page) are too old. **Alpine is not supported** (no systemd).

Installing never starts a scan and never touches a disk. It creates `/var/lib/drivereport`, enables the 15-minute
delivery retry timer, reloads udev, and, if `DENY_SERIALS` is empty, records this machine's own (non-USB) disks in
`/var/lib/drivereport/deny-local.auto` so they can never be processed. Then run `drivereport-ctl setup`.

Removing keeps `/etc/drivereport.conf`; `apt purge` removes the configuration and secrets too.
Reports in `/var/lib/drivereport/reports` are never removed.

Man pages: `man drivereport`, `man drivereport-ctl`, `man drivereport.conf`.

## PDF engine (WeasyPrint)

DriveReport needs WeasyPrint 62 or newer. Debian 13 / Proxmox VE 9 ship WeasyPrint 62.3, which lays out a few
full reports slightly differently from current WeasyPrint, so the bottom row can run a few px past its card.
From 1.0.12 the package therefore keeps a private Python environment for DriveReport only, in
`/opt/drivereport/venv`, with a current WeasyPrint (68 or newer) plus Jinja2 and qrcode.

- `/usr/lib/drivereport/drvenv-setup` creates or updates it during install and upgrade. It never installs into or
  changes the system Python. If the venv cannot be built (for example offline), an existing working venv is kept,
  otherwise DriveReport uses the system WeasyPrint. Set `DRIVEREPORT_NO_VENV=1` before installing to skip it.
  On Debian without `python3-venv`, pip is bootstrapped inside the venv from https://bootstrap.pypa.io/get-pip.py.
- The services and `drivereport-ctl` start Python through `/usr/lib/drivereport/drpython`, which uses the venv when
  it works and `/usr/bin/python3` otherwise. `DRIVEREPORT_PYTHON=/path/to/python` overrides both.
- Check which engine is in use: `/usr/lib/drivereport/drpython -c 'import weasyprint; print(weasyprint.__version__)'`.
- `apt purge` removes `/opt/drivereport/venv`.

## Report file names

Reports are named `YYYY-MM-DD_<model>_<last 4 of serial>.pdf`. If another drive's report from the same day already
has that name (same model and same last 4), the bay is added (`..._bayC.pdf`), then the device name, then the full
serial, so one drive's report never overwrites another's. A same-day rescan of the same drive still replaces its
own report.

## Building
`make packages` (needs [nFPM](https://nfpm.goreleaser.com)) builds the .deb, .rpm, Arch package and source tarball
into `releases/` from one description, `packaging/nfpm.yaml`. `make lint` runs mandoc and lintian.
Layout: `src/` programs, `conf/` default config, `systemd/`, `udev/`, `man/`, `tests/`, `packaging/`.

## How it works
1. **udev** (`/usr/lib/udev/rules.d/90-drivereport.rules`, or the `/etc/udev/rules.d` copy generated from `DOCK_USB_IDS`) matches only whole SCSI
   disks whose USB parent has the dock's VID:PID, and runs `drivereport-trigger`, which just drops
   `/run/drivereport/queue/<sdX>` and runs `systemctl --no-block start drivereport.service`.
2. **drivereport.service** (`drivereport-coordinator`, one instance) re-checks every device
   (behind USB, dock VID:PID, optional `DOCK_USB_PATHS`, not in `DENY_SERIALS`, nothing mounted, no holders).
3. **Settle window**: the first disk opens a `BATCH_WINDOW` (45 s) wait; it closes early once `BAYS` (2) disks are present.
4. **Batch**: per disk: settle → `blockdev --setro` → one direct read to spin up → `smartctl -x --json -d sat`
   (falls back to auto) → `hdparm -I` (DevSleep) → `lsblk` → PDF (variant B). If a disk drops off (shared bay power),
   it waits up to `REAPPEAR_WAIT` for it to come back by serial and retries (`RETRIES`).
5. **End of batch, all disks together**: `sync`, `hdparm -y`, `echo 1 > /sys/block/sdX/device/delete`.
   Only then are PDFs moved to `/var/lib/drivereport/reports/` and `/var/lib/drivereport/last.json` written,
   so a PDF in reports/ means "safe to remove".
6. A disk that shows up while a batch runs is logged as a mid-batch hot-insert, queued, and re-read from scratch
   after a settle once the batch finishes. (Impossible on a full 2-bay dock; matters for bigger docks — set `BAYS`.)

Reports: `/var/lib/drivereport/reports/YYYY-MM-DD_<model>_<last4>.pdf` (raw JSON in `raw/`).
Logs: `journalctl -u drivereport -u drivereport-push` and `/var/log/drivereport.log`.

7. **Delivery** (after step 5, never before and never blocking it): one marker per PDF goes into
   `/var/lib/drivereport/outbox/` and `drivereport-push.service` is started with `--no-block`. `drpush.py` copies each
   PDF to `DEST_TYPE`/`DEST_TARGET` **without overwriting** (local/share: temp file + hard link; smb: ls then put;
   ssh: `rsync --ignore-existing`; rclone: `rclone copy --ignore-existing`; email: one message per PDF).
   Failures stay in the outbox with an attempt count and error and are retried on the next batch and every 15 min by
   `drivereport-push.timer`. Delivered items are listed in `/var/lib/drivereport/pushed.log`. PDFs always stay in reports/ too.

## Choosing where reports go (ask once)
```
drivereport-ctl setup          # interactive; re-run any time, current answers are the defaults
drivereport-ctl setup --dest-type rclone --dest-target dropbox:Reports/Drives --notify-type none
drivereport-ctl setup --dest-type ssh --dest-target me@nas:/srv/drive-reports --notify-type ntfy --ntfy-topic my-secret-topic
drivereport-ctl setup --dest-type local --notify-type none     # reports stay on this host only
```
Setup writes `DEST_TYPE`, `DEST_TARGET`, `NOTIFY_TYPE` (and friends) to `/etc/drivereport.conf` (backed up as
`.bak-<date>` first) and delivers one `DriveReport-test_<date>_<time>.pdf` (a SAMPLE report) so you can see it arrive.
`--no-test` skips that. Other commands: `drivereport-ctl push` (flush the outbox now), `test-push`, `status`.

Secrets never go in drivereport.conf: SMB credentials, the HA token and an ntfy token live in files under
`/etc/drivereport/` (mode 600, asked for without echo); rclone tokens live in `RCLONE_CONFIG` (mode 600).

### Cloud via rclone on a headless host (e.g. Dropbox)
Cloud sign-in needs a browser, so do it on any computer that has rclone and pipe the result straight in —
the token is never shown on screen or written to disk on that computer:
```
rclone authorize "dropbox" | ssh root@<this-host> drivereport-ctl rclone-token dropbox dropbox
```
`rclone-token REMOTE TYPE` pulls the token JSON out of the authorize output, writes `[REMOTE] type=TYPE token=…` into
rclone.conf (backup first, mode 600), tests it with `rclone lsd` and prints only OK/failed. Then run `setup` with
`--dest-type rclone --dest-target REMOTE:folder`.

### Home Assistant alerts
DriveReport calls HA's REST API with its own long-lived token, kept in `/etc/drivereport/ha_token` (root, mode 600).
To create a dedicated token without the UI, run `tools/ha-longlived-token.py` on any machine that already has an HA
token (it uses HA's websocket `auth/long_lived_access_token` call and prints nothing but the new token) and pipe it
straight to the station:
```
HA_TOKEN=<existing token> tools/ha-longlived-token.py 10.0.0.5 8123 "DriveReport station" \
  | ssh root@station 'umask 077; cat > /etc/drivereport/ha_token'
drivereport-ctl setup --non-interactive --notify-type ha --ha-url http://10.0.0.5:8123 --no-test
```
With `HA_NOTIFY_SERVICE` empty, alerts go to the first `notify.mobile_app_*` service if one exists (the Companion app
on a phone), otherwise to an HA persistent notification. Revoke the token any time from your HA profile (Security tab).

### Text-message alerts (email notifier)
`NOTIFY_TYPE` takes a list, e.g. `"ha email"`. The `email` notifier sends one plain line under 140 characters with no
attachment (`DriveReport: WDC WD40EFRX 4TB done, safe to remove (bay B)`) to `NOTIFY_EMAIL_TO`, which can be a carrier's
email-to-text address, through `/usr/sbin/sendmail -f NOTIFY_EMAIL_FROM`. The host's MTA (Postfix on Proxmox) must relay
for that sender, e.g. through Gmail with an app password. Test with `drivereport-ctl test-notify`.
```
drivereport-ctl setup --non-interactive --notify-type "ha email" --notify-email-to 5551234567@txt.example \
  --notify-email-from station@gmail.com --no-test
```

## First time the dock is plugged in
1. `lsusb` — note the new line's ID (e.g. `174c:55aa ASMedia`; the defaults cover that and `152d:0562 JMicron`). If it differs, set `DOCK_USB_IDS` in
   `/etc/drivereport.conf` and run `drivereport-ctl install-rule`.
2. Optional: lock to the port: `udevadm info -a /dev/sdX | grep KERNELS` → set `DOCK_USB_PATHS` (e.g. `2-1`).
3. Check a dock disk is accepted and an internal one rejected:
   `drivereport-ctl check /dev/sdX`.
4. Bays: one bridge with LUN 0/1 → A/B; otherwise ordered by USB port. Override with `BAY_MAP`.

## Tests (no hardware touched)
`/usr/lib/drivereport/tests/run-sim.sh` — simulated single, pair, mid-batch insert, bay reset, 4-bay batches, plus delivery:
push to a folder, no-overwrite, rclone (local test remote), destination down → outbox → retry, and non-interactive setup.

## License
DriveReport is free software under the GNU General Public License, version 3 or (at your option) any later
version (SPDX: GPL-3.0-or-later); see LICENSE. Copyright (C) 2026 Somerled.Design.
The bundled Inter and IBM Plex Mono fonts are under the SIL Open Font License 1.1.
