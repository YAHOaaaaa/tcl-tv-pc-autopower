#!/bin/sh
# Installs the Kindle remote agent and starts it now and at every boot.
# Run on a jailbroken Kindle by typing ";log runme" in the search bar (the jailbreak's dispatch).
SRC=/mnt/us/kremote
DST=/var/local/kremote
LOG=$SRC/install.log
eips 1 1 "kremote: installing...                   "
{
	echo "== $(date) install (uid $(id -u))"
	mkdir -p "$DST" && cp -f "$SRC/agent.sh" "$SRC/config" "$DST/" && chmod 755 "$DST/agent.sh"
	# iCal addresses for the standalone dashboard: kept off the USB-visible storage.
	if [ -f "$SRC/ical_urls" ]; then tr -d '\r' < "$SRC/ical_urls" > "$DST/ical_urls" && rm -f "$SRC/ical_urls"; fi
	mntroot rw
	cp -f "$SRC/kremote.conf" /etc/upstart/kremote.conf && chmod 644 /etc/upstart/kremote.conf
	mntroot ro
	stop kremote 2>/dev/null
	start kremote
	status kremote
	echo "--- diag"
	cat /etc/prettyversion.txt 2>/dev/null
	uname -a
	for c in curl wget nc gzip usleep lipc-set-prop eips mntroot; do echo "$c: $(which $c)"; done
	cat /proc/bus/input/devices
	ls -l /dev/input
	for f in modes virtual_size bits_per_pixel stride; do echo "fb0 $f: $(cat /sys/class/graphics/fb0/$f 2>&1)"; done
	ifconfig wlan0 2>&1 | head -n 3
} >> "$LOG" 2>&1
if status kremote 2>/dev/null | grep -q running; then
	eips 1 1 "kremote: OK (running)                    "
else
	eips 1 1 "kremote: FAILED - see kremote/install.log"
fi
