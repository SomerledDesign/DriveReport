#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
# rpm %postun and Arch post_remove. Config is kept by the package manager (.rpmsave/.pacsave); reports are never removed.
command -v systemctl >/dev/null 2>&1 && systemctl daemon-reload >/dev/null 2>&1 || true
udevadm control --reload >/dev/null 2>&1 || true
exit 0
