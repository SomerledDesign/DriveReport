#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
# Simulated batch tests: fake devices from fixtures, no hardware touched (every disk action is SIMULATED).
set -u
APP=$(cd "$(dirname "$0")/.." && pwd)
if [ ! -e "$APP/drivereport-coordinator" ]; then
  echo "run the installed copy (/usr/lib/drivereport/tests/run-sim.sh) or, from the source tree: make test" >&2; exit 2
fi
T=$(mktemp -d /tmp/drivereport-sim.XXXX)
FX=$APP/tests/fixtures
mk() { # name fixture serial lun work [drop_once]
  printf '{"fixture":"%s","id_serial":"%s","usbdev":"2-1","lun":%s,"work_secs":%s,"drop_once":%s}\n' "$FX/$2" "$3" "$4" "$5" "${6:-false}" > "$T/fake/$1.json"; }
q() { printf '%s fake\n' "$(date +%s.%N)" > "$T/run/queue/$1"; }
# Fail the whole run if the coordinator crashes (an uncaught exception prints "Traceback") or exits non-zero,
# even when its output is piped through grep. Each coordinator run appends problems to $T/coord-failures.
FAILS=0
coord() { local rc
  python3 $APP/drivereport-coordinator --simulate "$T/fake" --set APP_DIR="$APP" --set STATE_DIR="$T/state" --set RUN_DIR="$T/run" \
  --set LOG_FILE="$T/sim.log" --set BATCH_WINDOW=8 --set SETTLE=1 --set IDLE_EXIT=3 --set REAPPEAR_WAIT=5 "$@" 2>&1 | tee "$T/coord.out"
  rc=${PIPESTATUS[0]}
  if [ "$rc" != 0 ]; then echo "coordinator exit status $rc" >> "$T/coord-failures"; fi
  if grep -q 'Traceback' "$T/coord.out" "$T/sim.log" 2>/dev/null; then echo "coordinator traceback" >> "$T/coord-failures"; grep -h -A12 Traceback "$T/coord.out" | tail -3 | sed 's/^/    /'; fi
}
reset() { rm -rf "$T/fake" "$T/run" "$T/state"; mkdir -p "$T/fake" "$T/run/queue" "$T/state"; }
summary() { python3 -c "import json;d=json.load(open('$T/state/last.json'));print('  last.json:',[(b['dev'],b['bay'],b.get('status'),b.get('ejected')) for b in d['batch']],'warnings:',len(d['warnings']))"; ls "$T/state/reports" | sed 's/^/  report: /'; }

echo "=== 1. single disk: window runs out, one drive processed"
reset; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 2; q sdx
coord | grep -E 'arrived|window|joined|rendered|SIMULATED blockdev --flushbufs|batch done|hot-inserted'; summary

echo "=== 2. two disks within the window: one batch, window closes early at BAYS=2"
reset; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 2; mk sdy wd-red-4tb-caution.json SIM-HDD-0002 1 2; q sdx
( sleep 3; q sdy ) & coord | grep -E 'arrived|window|joined|filled|rendered|SIMULATED blockdev --flushbufs|batch done'; wait; summary

echo "=== 3. second disk slid in after the window: queued, warned, re-read after the batch"
reset; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 6; mk sdy wd-red-4tb-caution.json SIM-HDD-0002 1 2; q sdx
( sleep 11; q sdy ) & coord | grep -E 'arrived|window|hot-inserted|queued during|rendered|batch done'; wait; summary

echo "=== 4. bay reset: disk drops off once during collection and is retried"
reset; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 1 true; q sdx
coord | grep -E 'attempt|came back|rendered|batch done'; summary

echo "=== 5. BAYS=4 dock: three disks, window runs out, all three in one batch"
reset; mk sdm samsung-870evo-2tb.json SIM-A 0 1; mk sdn wd-red-4tb-caution.json SIM-B 1 1; mk sdo samsung-870evo-2tb.json SIM-C 2 1
q sdm; ( sleep 2; q sdn; sleep 2; q sdo ) & coord --set BAYS=4 | grep -E 'arrived|joined|window|batch done'; wait; summary

echo "=== 6. BAYS=4 with all four filled: window closes early"
reset; for i in 0 1 2 3; do mk sdq$i samsung-870evo-2tb.json SIM-Q$i $i 1; done
q sdq0; ( sleep 1; q sdq1; q sdq2; sleep 1; q sdq3 ) & coord --set BAYS=4 | grep -E 'filled|window closed|batch done'; wait

# ---------------------------------------------------------------- delivery (push) tests
waitpush() { sleep 1; for i in $(seq 1 60); do pgrep -f "drpush.py.*$T" >/dev/null || return 0; sleep 0.5; done; echo "  push still running after 30s"; }
pushlog() { grep -E ' push: ' "$T/sim.log" | sed 's/^[0-9-]* [0-9:,]* /  /'; }
outbox() { n=$(ls "$T/state/outbox" 2>/dev/null | wc -l); echo "  outbox items: $n"; }
P=(--set DEST_TYPE=local --set NOTIFY_TYPE=none)

echo "=== 7. push to a local folder: PDF lands in DEST_TARGET after the eject, outbox emptied"
reset; rm -rf "$T/dest"; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 1; q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest" --set NOTIFY_TYPE=none | grep -E 'SIMULATED blockdev --flushbufs|spun down|queued for delivery|batch done'; waitpush
pushlog; outbox; ls "$T/dest" | sed 's/^/  dest: /'

echo "=== 8. no-overwrite: same report name delivered again must leave the existing file alone"
F=$(ls "$T/dest" | head -1); echo "SENTINEL-existing-file" > "$T/dest/$F"
reset; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 1; q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest" --set NOTIFY_TYPE=none >/dev/null; waitpush
pushlog; grep -q SENTINEL "$T/dest/$F" && echo "  existing file untouched: YES" || echo "  existing file untouched: NO (OVERWRITTEN)"

echo "=== 9. push through rclone (local-type test remote, test rclone.conf mode 600)"
if command -v rclone >/dev/null; then
  printf '[simlocal]\ntype = local\n' > "$T/rclone.conf"; chmod 600 "$T/rclone.conf"
  reset; rm -rf "$T/rdest"; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 1; mk sdy wd-red-4tb-caution.json SIM-HDD-0002 1 1; q sdx; q sdy; : > "$T/sim.log"
  RC=(--set DEST_TYPE=rclone --set DEST_TARGET="simlocal:$T/rdest" --set RCLONE_CONFIG="$T/rclone.conf" --set NOTIFY_TYPE=none)
  coord "${RC[@]}" | grep -E 'queued for delivery|batch done'; waitpush
  pushlog; outbox; ls "$T/rdest" | sed 's/^/  rclone dest: /'
  F=$(ls "$T/rdest" | head -1); echo "SENTINEL" > "$T/rdest/$F"
  reset; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 1; q sdx; : > "$T/sim.log"
  coord "${RC[@]}" >/dev/null; waitpush
  grep -q SENTINEL "$T/rdest/$F" && echo "  rclone --ignore-existing kept the existing file: YES" || echo "  rclone overwrote: NO"
else
  echo "  rclone not installed; skipped"
fi

echo "=== 10. destination down: item stays in the outbox, eject not delayed, retry delivers it"
reset; rm -rf "$T/dest2"; mkdir -p "$T/notashare"; mk sdx wd-red-4tb-caution.json SIM-HDD-0002 0 1; q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=share --set DEST_TARGET="$T/notashare" --set NOTIFY_TYPE=none | grep -E 'spun down|queued for delivery|batch done'; waitpush
pushlog; outbox
python3 -c "import json,glob;[print('  marker: attempts=%s error=%s'%(d['attempts'],d['last_error'][:70])) for d in [json.load(open(f)) for f in glob.glob('$T/state/outbox/*.json')]]"
echo "  -- retry (what drivereport-push.timer does), destination back:"
: > "$T/sim.log"
python3 $APP/drpush.py --flush --set STATE_DIR="$T/state" --set RUN_DIR="$T/run" --set LOG_FILE="$T/sim.log" --set APP_DIR="$APP" \
  --set DEST_TYPE=local --set DEST_TARGET="$T/dest2" --set NOTIFY_TYPE=none 2>/dev/null; echo "  drpush exit: $?"
pushlog; outbox; ls "$T/dest2" | sed 's/^/  dest2: /'

echo "=== 11. setup --non-interactive on a scratch config + test PDF to a folder"
cp /etc/drivereport.conf "$T/test.conf" 2>/dev/null || printf 'HOST="sim"\n' > "$T/test.conf"
printf 'STATE_DIR="%s"\nLOG_FILE="%s"\nAPP_DIR="%s"\n' "$T/state" "$T/sim.log" "$APP" >> "$T/test.conf"
python3 $APP/drsetup.py --conf "$T/test.conf" --dest-type local --dest-target "$T/setupdest" --notify-type none 2>&1 | sed 's/^/  /'
ls "$T/setupdest" | sed 's/^/  setupdest: /'; ls "$T"/test.conf.bak-* >/dev/null 2>&1 && echo "  config backup made: YES"

echo "=== 12. email notifier (fake sendmail): short SMS-sized text, -f sender; email destination uses -f too"
cat > "$T/fake-sendmail" <<'FS'
#!/bin/sh
n=$(ls "$(dirname "$0")"/mail.* 2>/dev/null | wc -l)
{ echo "ARGS: $*"; cat; } > "$(dirname "$0")/mail.$n"
FS
chmod +x "$T/fake-sendmail"; rm -f "$T"/mail.*
export DRIVEREPORT_SENDMAIL="$T/fake-sendmail"
reset; rm -rf "$T/dest3"; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 0 1; q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=email --set DEST_TARGET=reports@example.com --set MAIL_FROM=station@example.com \
  --set NOTIFY_TYPE=email --set NOTIFY_EMAIL_TO=5550001234@sms.example --set NOTIFY_EMAIL_FROM=station@example.com >/dev/null
waitpush; pushlog
for m in "$T"/mail.*; do
  to=$(sed -n 's/^To: //p' "$m" | head -1); args=$(sed -n 's/^ARGS: //p' "$m")
  if grep -q '^Content-Type: multipart' "$m"; then
    echo "  report mail to $to, args [$args], PDF attached: $(grep -c 'filename=.*pdf' "$m")"
  else
    body=$(awk 'f{print} /^$/{f=1}' "$m" | tr -d '\n')
    echo "  alert mail to $to, args [$args], $(printf %s "$body" | wc -c) chars: $body"
  fi
done
echo "  -- test-notify:"
rm -f "$T"/mail.*
python3 $APP/drpush.py --test-notify --set STATE_DIR="$T/state" --set RUN_DIR="$T/run" --set LOG_FILE="$T/sim.log" \
  --set NOTIFY_TYPE="email" --set NOTIFY_EMAIL_TO=5550001234@sms.example --set NOTIFY_EMAIL_FROM=station@example.com 2>/dev/null | sed 's/^/  /'
awk 'f{print} /^$/{f=1}' "$T"/mail.0 | sed 's/^/  sent text: /'
echo "=== 13. bad drive that cannot be read + good drive: both get a PDF, FAIL in the alert, both ejected"
rm -f "$T"/mail.*
reset; rm -rf "$T/dest4"; mk sdx samsung-870evo-2tb.json SIM-SSD-0001 1 1
printf '{"fixture":"%s","id_serial":"SIM-DEAD-0009","usbdev":"2-1","lun":0,"work_secs":1,"unreadable":true,"spin_down_fails":true,"model":"ST1000LM035","klog":["sd 6:0:0:0: [@DEV@] tag#0 Sense Key : Illegal Request [current]","sd 6:0:0:0: [@DEV@] tag#0 Add. Sense: Invalid field in cdb","I/O error, dev @DEV@, sector 0 op 0x0:(READ) flags 0x80700 phys_seg 1 prio class 2"]}\n' "$FX/samsung-870evo-2tb.json" > "$T/fake/sdy.json"
q sdx; q sdy; : > "$T/sim.log"
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest4" --set NOTIFY_TYPE=email --set NOTIFY_EMAIL_TO=5550001234@sms.example \
  --set NOTIFY_EMAIL_FROM=station@example.com --set RETRIES=2 | grep -E 'attempt|giving up|rendered|detached|batch done'; waitpush
summary; pushlog | grep -E 'notify'
awk 'f{print} /^$/{f=1}' "$T"/mail.0 | sed 's/^/  sent text: /'
for f in "$T"/dest4/*ST1000LM035*.pdf; do pdftotext "$f" - 2>/dev/null | grep -E -m3 'FAIL|Fail|Did not respond' | sed 's/^/  pdf: /'; done

echo "=== 14. drive stops answering mid-command: time-boxed, retries stop at DISK_TIMEOUT, batch still finishes"
reset; printf '{"fixture":"%s","id_serial":"SIM-HANG-0010","usbdev":"2-1","lun":0,"work_secs":1,"hang":2}\n' "$FX/samsung-870evo-2tb.json" > "$T/fake/sdz.json"
q sdz; : > "$T/sim.log"; s0=$(date +%s)
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest5" --set NOTIFY_TYPE=none --set DISK_TIMEOUT=3 --set REAPPEAR_WAIT=2 | grep -E 'attempt|DISK_TIMEOUT|rendered|detached|batch done'
echo "  coordinator finished in $(( $(date +%s) - s0 ))s"; summary
echo "=== 15. SMART PASSED but the kernel logged a medium error during the job: verdict FAIL, FAIL in the alert"
rm -f "$T"/mail.*
reset; rm -rf "$T/dest6"
printf '{"fixture":"%s","id_serial":"SIM-MED-0011","usbdev":"2-1","lun":1,"work_secs":1,"klog":["sd 6:0:0:1: [@DEV@] tag#5 Sense Key : Medium Error [current]","sd 6:0:0:1: [@DEV@] tag#5 Add. Sense: Unrecovered read error","critical medium error, dev @DEV@, sector 1953524768 op 0x0:(READ) flags 0x80700 phys_seg 1 prio class 2"]}\n' "$FX/samsung-870evo-2tb.json" > "$T/fake/sdx.json"
q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest6" --set NOTIFY_TYPE=email --set NOTIFY_EMAIL_TO=5550001234@sms.example \
  --set NOTIFY_EMAIL_FROM=station@example.com | grep -E 'kernel logged|rendered|batch done'; waitpush
summary; pushlog | grep -E 'notify text'
awk 'f{print} /^$/{f=1}' "$T"/mail.0 | tr -d '\n' | sed 's/^/  sent text: /'; echo
for f in "$T"/dest6/*.pdf; do pdftotext "$f" - 2>/dev/null | grep -E -m2 'Failing|medium' | sed 's/^/  pdf: /'; done

echo "=== 16. SMART clean, only bridge/transport I/O errors during the job: verdict WARN"
reset; rm -rf "$T/dest7"
printf '{"fixture":"%s","id_serial":"SIM-IO-0012","usbdev":"2-1","lun":0,"work_secs":1,"klog":["sd 6:0:0:0: [@DEV@] Unaligned partial completion (resid=12, sector_sz=512)","I/O error, dev @DEV@, sector 64 op 0x0:(READ) flags 0x0 phys_seg 1 prio class 2"]}\n' "$FX/samsung-870evo-2tb.json" > "$T/fake/sdx.json"
q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest7" --set NOTIFY_TYPE=none | grep -E 'kernel logged|rendered|batch done'; waitpush
summary; pushlog | grep -E 'notify text'
echo "=== 17. empty bay LUN (no medium): ignored, no report"
reset; printf '{"fixture":"%s","id_serial":"SIM-EMPTY-0013","usbdev":"2-1","lun":0,"empty":true}\n' "$FX/samsung-870evo-2tb.json" > "$T/fake/sdx.json"
q sdx; coord | grep -E 'ignoring|rendered|batch done'; ls "$T/state/reports" 2>/dev/null | wc -l | sed 's/^/  reports: /'
echo "=== 18. SMART 197 pending / 198 uncorrectable above 0: verdict FAIL, FAIL in the alert"
reset; rm -rf "$T/dest8"; mk sdx wd-red-4tb-caution.json SIM-HDD-0002 0 1; q sdx; : > "$T/sim.log"
coord --set DEST_TYPE=local --set DEST_TARGET="$T/dest8" --set NOTIFY_TYPE=none | grep -E 'rendered|batch done'; waitpush
summary; pushlog | grep -E 'notify text'
echo "=== 19. HGST HUS724040ALA640 (4 TB, 3.5-inch, 7200 rpm, 24-char serial) with SERIAL_DISPLAY=full: serial only as the header barcode, no serial text"
reset; mk sdx hgst-hus724040ala640.json SIM-HGST-0019 0 1; q sdx; : > "$T/sim.log"
coord --set SERIAL_DISPLAY=full --set NOTIFY_TYPE=none | grep -E 'rendered|batch done'
f=$(ls "$T"/state/reports/*.pdf | head -1); pdftotext -layout "$f" - 2>/dev/null | grep -oE '4 TB|3\.5-inch|7,200 RPM|Barcode in header' | sort -u | sed 's/^/  pdf: /'
pdftotext "$f" - 2>/dev/null | grep -c SIMHGST0123456789ABCDEFG | sed 's/^/  full serial text occurrences: /'
echo "=== 20. same drive with SERIAL_DISPLAY=masked: masked serial, no full serial in the PDF"
reset; mk sdx hgst-hus724040ala640.json SIM-HGST-0019 0 1; q sdx
coord --set SERIAL_DISPLAY=masked --set NOTIFY_TYPE=none >/dev/null
f=$(ls "$T"/state/reports/*.pdf | head -1); pdftotext "$f" - 2>/dev/null | grep -c SIMHGST0123456789ABCDEFG | sed 's/^/  full serial occurrences: /'
echo "=== 21. real HC550 data (22 attributes, 6 device-statistics rows): one page, every row inside its card, nothing over the footer"
python3 $APP/drive_report.py $FX/wd-hc550-wuh721816ale6l4.json -o "$T/hc550.pdf" --bay A --host sim --html "$T/hc550.html" | sed 's/.*status/  status/'
python3 $APP/tests/layout-guard.py $APP "$T/hc550.html"
for fx in hgst-hus724040ala640 samsung-870evo-2tb wd-red-4tb-caution; do python3 $APP/drive_report.py $FX/$fx.json -o "$T/g.pdf" --bay A --host sim --html "$T/g.html" >/dev/null; python3 $APP/tests/layout-guard.py $APP "$T/g.html" | sed "s/^/  $fx:/"; done
if [ -s "$T/coord-failures" ]; then echo "FAIL: coordinator problems:"; sort "$T/coord-failures" | uniq -c; FAILS=1; fi
if [ "$FAILS" = 0 ]; then echo "PASS: no coordinator crashes"; fi
unset DRIVEREPORT_SENDMAIL
rm -rf "$T"
exit $FAILS
