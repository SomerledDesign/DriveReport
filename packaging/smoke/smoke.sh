#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
# smoke.sh DISTRO  (runs inside the container; /pkg holds releases + fixture)
set -u
D=$1
step() { echo "### $*"; }
res() { echo "RESULT $1 $2"; }
case $D in
 debian|ubuntu|ubuntu2404)
   export DEBIAN_FRONTEND=noninteractive
   rm -f /etc/dpkg/dpkg.cfg.d/excludes /etc/dpkg/dpkg.cfg.d/docker 2>/dev/null
   apt-get update -qq >/dev/null
   apt-get install -y -qq man-db >/dev/null 2>&1
   step install; if apt-get install -y -q /pkg/drivereport_*_all.deb > /tmp/inst.log 2>&1; then res install OK; else tail -15 /tmp/inst.log; res install FAIL; fi
   UNINST="apt-get purge -y -q drivereport" ;;
 fedora)
   sed -i '/tsflags=nodocs/d' /etc/dnf/dnf.conf 2>/dev/null
   dnf install -y -q man-db >/dev/null 2>&1
   step install; if dnf install -y /pkg/drivereport-*.noarch.rpm > /tmp/inst.log 2>&1; then res install OK; else tail -15 /tmp/inst.log; res install FAIL; fi
   UNINST="dnf remove -y drivereport" ;;
 rocky)
   sed -i '/tsflags=nodocs/d' /etc/dnf/dnf.conf 2>/dev/null
   dnf install -y -q epel-release dnf-plugins-core man-db >/dev/null 2>&1; dnf config-manager --set-enabled crb >/dev/null 2>&1
   step install; if dnf install -y /pkg/drivereport-*.noarch.rpm > /tmp/inst.log 2>&1; then res install OK; else tail -15 /tmp/inst.log; res install FAIL; fi
   UNINST="dnf remove -y drivereport" ;;
 arch)
   sed -i 's/^NoExtract/#NoExtract/' /etc/pacman.conf
   pacman -Syu --noconfirm -q man-db >/dev/null 2>&1
   step install; if pacman -U --noconfirm /pkg/drivereport-*-any.pkg.tar.zst > /tmp/inst.log 2>&1; then res install OK; else tail -15 /tmp/inst.log; res install FAIL; fi
   UNINST="pacman -Rns --noconfirm drivereport" ;;
esac
grep -E "DriveReport installed|deny|error|Error" /tmp/inst.log | head -5
if [ -e /usr/bin/man.REAL ]; then rm -f /usr/bin/man; dpkg-divert --quiet --remove --rename /usr/bin/man; fi
step deps; python3 -c "import weasyprint,jinja2,qrcode;print('weasyprint',weasyprint.__version__,'jinja2',jinja2.__version__)" 2>&1; command -v smartctl hdparm lsblk udevadm
step man; if man -P cat drivereport 2>/dev/null | tr -s " \n" "  " | grep -q "safe to remove"; then res man OK; else res man FAIL; fi
man -P cat drivereport.conf 2>/dev/null | grep -c "Default:" | sed 's/^/conf keys documented: /'
step help; if drivereport-ctl --help | grep -q "rclone-token"; then res help OK; else res help FAIL; fi
drivereport-ctl --version
step render
if drivereport-ctl render /usr/lib/drivereport/tests/fixtures/wd-red-4tb-caution.json /tmp/out.pdf > /tmp/render.log 2>&1 && [ -s /tmp/out.pdf ]; then
  pages=host
  echo "pdf $(stat -c %s /tmp/out.pdf) bytes, $pages page(s)"; cp /tmp/out.pdf /pkg/out-$D.pdf
  res render PDF-WRITTEN
else tail -5 /tmp/render.log; res render FAIL; fi
ls /var/lib/drivereport >/dev/null 2>&1 && echo "state dir ok"
step uninstall; if $UNINST > /tmp/un.log 2>&1 && [ ! -e /usr/lib/drivereport/drivereport-ctl ]; then res uninstall OK; else tail -5 /tmp/un.log; res uninstall FAIL; fi
ls -d /var/lib/drivereport/reports /etc/drivereport.conf* 2>/dev/null | sed 's/^/left: /'
