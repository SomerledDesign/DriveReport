#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
# rpm %post and Arch post_install/post_upgrade
/usr/lib/drivereport/pkg-setup postinst || true
if command -v systemctl >/dev/null 2>&1; then
  systemctl daemon-reload >/dev/null 2>&1 || true
  systemctl enable drivereport-push.timer >/dev/null 2>&1 || true
  [ -d /run/systemd/system ] && systemctl restart drivereport-push.timer >/dev/null 2>&1 || true
fi
exit 0
