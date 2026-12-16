#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
# rpm %preun ($1=0 erase, 1 upgrade) and Arch pre_remove (not called on upgrade)
[ "${1:-0}" = "1" ] && exit 0
if command -v systemctl >/dev/null 2>&1; then
  systemctl disable --now drivereport-push.timer >/dev/null 2>&1 || true
  systemctl stop drivereport-push.service drivereport.service >/dev/null 2>&1 || true
fi
exit 0
