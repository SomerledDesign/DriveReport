#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
cd "$(dirname "$0")"; mkdir -p pkg
cp ../../releases/* pkg/ 2>/dev/null
declare -A IMG=([debian]=docker.io/library/debian:trixie [ubuntu]=docker.io/library/ubuntu:25.10 [ubuntu2404]=docker.io/library/ubuntu:24.04 [fedora]=registry.fedoraproject.org/fedora:latest [rocky]=docker.io/rockylinux/rockylinux:9 [arch]=docker.io/library/archlinux:latest)
for d in debian ubuntu ubuntu2404 fedora rocky arch; do
  ( sudo podman run --rm --network=host -v $PWD/pkg:/pkg:Z -v $PWD/smoke.sh:/smoke.sh:ro,Z ${IMG[$d]} bash /smoke.sh $d > log-$d.txt 2>&1; echo DONE >> log-$d.txt ) &
done
wait
