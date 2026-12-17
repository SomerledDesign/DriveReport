# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
# DriveReport - Somerled.Design/DriveReport
#   make install PREFIX=/usr DESTDIR=      install (FHS layout; units and udev rule under PREFIX/lib)
#   make uninstall PREFIX=/usr DESTDIR=    remove program files (keeps /etc/drivereport.conf and reports)
#   make packages                          .deb .rpm .pkg.tar.zst + tarball into releases/ (needs nfpm)
#   make tarball                           releases/drivereport-VERSION.tar.gz
#   make test                              simulated tests (no hardware)
#   make lint                              mandoc/lintian checks
PREFIX     ?= /usr
SYSCONFDIR ?= /etc
DESTDIR    ?=
VERSION    := $(shell cat VERSION)
LIBDIR      = $(PREFIX)/lib/drivereport
UNITDIR    ?= $(PREFIX)/lib/systemd/system
UDEVDIR    ?= $(PREFIX)/lib/udev/rules.d
MANDIR      = $(PREFIX)/share/man
DOCDIR      = $(PREFIX)/share/doc/drivereport
STAGE       = .stage

PROGS   = drivereport-coordinator drivereport-trigger drivereport-ctl drpush.py drsetup.py drive_report.py pkg-setup drpython drvenv-setup
DATA    = drconf.py code128.py report.html.j2

.PHONY: all install uninstall man stage packages tarball test lint clean
all: man

man:
	@mkdir -p .man
	for m in man/*.[58]; do sed 's/@VERSION@/$(VERSION)/g' $$m | gzip -9n > .man/$$(basename $$m).gz; done

install: man
	install -d $(DESTDIR)$(LIBDIR)/fonts $(DESTDIR)$(LIBDIR)/tests/fixtures $(DESTDIR)$(PREFIX)/bin \
	  $(DESTDIR)$(UNITDIR) $(DESTDIR)$(UDEVDIR) $(DESTDIR)$(MANDIR)/man5 $(DESTDIR)$(MANDIR)/man8 $(DESTDIR)$(DOCDIR) $(DESTDIR)$(SYSCONFDIR)
	for f in $(PROGS); do install -m 0755 src/$$f $(DESTDIR)$(LIBDIR)/; done
	for f in $(DATA); do install -m 0644 src/$$f $(DESTDIR)$(LIBDIR)/; done
	install -m 0644 src/fonts/*.ttf $(DESTDIR)$(LIBDIR)/fonts/
	install -m 0755 tests/run-sim.sh $(DESTDIR)$(LIBDIR)/tests/
	install -m 0755 tests/layout-guard.py $(DESTDIR)$(LIBDIR)/tests/
	install -m 0644 tests/fixtures/*.json $(DESTDIR)$(LIBDIR)/tests/fixtures/
	ln -sf ../lib/drivereport/drivereport-ctl $(DESTDIR)$(PREFIX)/bin/drivereport-ctl
	install -m 0644 systemd/drivereport.service systemd/drivereport-push.service systemd/drivereport-push.timer $(DESTDIR)$(UNITDIR)/
	install -m 0644 udev/90-drivereport.rules $(DESTDIR)$(UDEVDIR)/
	install -m 0644 .man/drivereport.conf.5.gz $(DESTDIR)$(MANDIR)/man5/
	install -m 0644 .man/drivereport.8.gz .man/drivereport-ctl.8.gz $(DESTDIR)$(MANDIR)/man8/
	install -m 0644 VERSION $(DESTDIR)$(LIBDIR)/VERSION
	install -m 0644 README.md $(DESTDIR)$(DOCDIR)/
	[ -e $(DESTDIR)$(SYSCONFDIR)/drivereport.conf ] || install -m 0644 conf/drivereport.conf $(DESTDIR)$(SYSCONFDIR)/drivereport.conf
	sed -i 's/@VERSION@/$(VERSION)/' $(DESTDIR)$(LIBDIR)/drivereport-ctl
	if [ "$(PREFIX)" != "/usr" ]; then \
	  grep -rlI '/usr/lib/drivereport' $(DESTDIR)$(LIBDIR) $(DESTDIR)$(UNITDIR)/drivereport* $(DESTDIR)$(UDEVDIR)/90-drivereport.rules | \
	  xargs sed -i 's|/usr/lib/drivereport|$(LIBDIR)|g'; fi
	@[ -n "$(DESTDIR)" ] || echo "Installed. Now run: $(LIBDIR)/pkg-setup postinst   then: drivereport-ctl setup"

uninstall:
	rm -rf $(DESTDIR)$(LIBDIR) $(DESTDIR)$(DOCDIR)
	rm -f $(DESTDIR)$(PREFIX)/bin/drivereport-ctl $(DESTDIR)$(UNITDIR)/drivereport.service $(DESTDIR)$(UNITDIR)/drivereport-push.service \
	  $(DESTDIR)$(UNITDIR)/drivereport-push.timer $(DESTDIR)$(UDEVDIR)/90-drivereport.rules \
	  $(DESTDIR)$(MANDIR)/man5/drivereport.conf.5.gz $(DESTDIR)$(MANDIR)/man8/drivereport.8.gz $(DESTDIR)$(MANDIR)/man8/drivereport-ctl.8.gz

stage:
	rm -rf $(STAGE)
	$(MAKE) install DESTDIR=$(CURDIR)/$(STAGE) PREFIX=/usr
	install -d $(STAGE)/deb $(STAGE)/arch
	install -m 0644 packaging/debian/copyright $(STAGE)/deb/copyright
	gzip -9n < packaging/debian/changelog > $(STAGE)/deb/changelog.gz
	install -m 0644 LICENSE $(STAGE)/arch/LICENSE

packages: stage tarball
	mkdir -p releases
	for p in deb rpm archlinux; do VERSION=$(VERSION) nfpm package -f packaging/nfpm.yaml -p $$p -t releases/; done

tarball:
	mkdir -p releases
	git archive --format=tar.gz --prefix=drivereport-$(VERSION)/ -o releases/drivereport-$(VERSION).tar.gz HEAD 2>/dev/null || \
	  tar --exclude=./releases --exclude=./.stage --exclude=./.man --exclude=./.git --transform 's|^\.|drivereport-$(VERSION)|' -czf releases/drivereport-$(VERSION).tar.gz .

test: stage
	$(STAGE)/usr/lib/drivereport/tests/run-sim.sh

lint: man
	for m in man/*.[58]; do mandoc -Tlint -W warning $$m || true; done
	for d in releases/*.deb; do lintian --info $$d || true; done

clean:
	rm -rf $(STAGE) .man
