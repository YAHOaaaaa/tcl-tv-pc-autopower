#!/bin/sh
# Kindle remote agent (kindle-calendar). Runs as root from /var/local/kremote, started at boot by
# the upstart job kremote.conf. Long-polls the PC for commands:
#   <id> shot [delay_ms]      upload the framebuffer
#   <id> ev <device> <n>      fetch n touch-event segments and write them to <device>
#   <id> sh                   fetch a shell script, run it, upload its output
#   <id> rec [seconds]        record all input devices until shortly after the first event
#   <id> update               fetch a new version of this script and restart it
#   <id> home [minutes]       open the Kindle's own Home (library) and let it stay for a while
#   <id> books                sync the PC's bookshelf now
# While running, the Home button shows the dashboard instead of the library (KR_HOME_DASH=0 turns it off),
# and every 10 minutes the PC's bookshelf is copied to documents/pc-books (KR_BOOKS=0 turns it off).
AGENT_VER=13
DIR=/var/local/kremote
TMP=/tmp/kremote
# config: KR_URLS="http://<pc>:<port> ..." (tried in turn until one answers), KR_URL = the first one
. "$DIR/config"
[ -n "$KR_URLS" ] || KR_URLS="$KR_URL"
[ -n "$KR_URL" ] || KR_URL=${KR_URLS%% *}
mkdir -p "$TMP"
LOG="$TMP/agent.log"
ID=$(cut -c1-8 /proc/sys/kernel/random/boot_id 2>/dev/null)

log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$LOG"; }

# Move to the next server in KR_URLS (wrapping around) after a failed poll.
next_url() {
	found=0; first=""; nxt=""
	for u in $KR_URLS; do
		[ -z "$first" ] && first=$u
		[ "$found" = 1 ] && [ -z "$nxt" ] && nxt=$u
		[ "$u" = "$KR_URL" ] && found=1
	done
	[ "${nxt:-$first}" = "$KR_URL" ] && return 0
	KR_URL=${nxt:-$first}
	POSTM=none
	log "switching to $KR_URL"
}

get_curl() { curl -s -f -m "${3:-60}" -o "$2" "$1"; }
get_wget() { wget -q -T "${3:-60}" -O "$2" "$1"; }
post_curl() { curl -s -f -m 120 -H 'Expect:' -H 'Content-Type: application/octet-stream' --data-binary "@$2" -o /dev/null "$1"; }
post_wget() { wget -q -T 120 -O /dev/null --header='Content-Type: application/octet-stream' --post-file="$2" "$1"; }
# Plain HTTP/1.0 over nc, for when neither curl nor wget can POST.
post_nc() {
	hp=${1#http://}; host=${hp%%/*}; path=/${hp#*/}; port=${host##*:}; host=${host%%:*}
	[ "$port" = "$host" ] && port=80
	len=$(wc -c < "$2")
	{ printf 'POST %s HTTP/1.0\r\nHost: %s\r\nContent-Type: application/octet-stream\r\nContent-Length: %s\r\n\r\n' "$path" "$host" $len; cat "$2"; } |
		nc "$host" "$port" > "$TMP/nc.out" 2>/dev/null
	head -n 1 "$TMP/nc.out" | grep -q ' 200 '
}
post_none() { return 1; }

# BusyBox 1.17 ash has no "command -v": use which.
have() { [ -n "$(which "$1" 2>/dev/null)" ]; }
GETM=wget
have curl && GETM=curl
get() { get_$GETM "$@"; }
pick_post() {
	echo "probe v$AGENT_VER" > "$TMP/probe"
	POSTM=none
	for m in curl nc wget; do
		have $m || continue
		if post_$m "$KR_URL/kr/out?id=0" "$TMP/probe"; then POSTM=$m; break; fi
		log "post via $m failed"
	done
	log "get=$GETM post=$POSTM"
}
post() { post_$POSTM "$@"; }
POSTM=none

reply() { post "$KR_URL/kr/out?id=$1" "$TMP/out" || log "reply $1 failed"; }

shot() {
	if [ -n "$2" ] && [ "$2" -gt 0 ] 2>/dev/null; then usleep $(($2 * 1000)); fi
	FB=/sys/class/graphics/fb0
	MODE=$(head -n 1 $FB/modes 2>/dev/null)
	W=${MODE#*:}; W=${W%%x*}; H=${MODE#*x}; H=${H%%[!0-9]*}
	BPP=$(cat $FB/bits_per_pixel 2>/dev/null); [ -n "$BPP" ] || BPP=8
	STRIDE=$(cat $FB/stride 2>/dev/null)
	[ -n "$STRIDE" ] || STRIDE=$(($(cut -d, -f1 $FB/virtual_size) * BPP / 8))
	case "$W" in '' | *[!0-9]*) W=758 ;; esac
	case "$H" in '' | *[!0-9]*) H=1024 ;; esac
	# The framebuffer holds several screens (virtual_size 768x6144 on a PW1): start at the shown one.
	YOFF=$(cut -d, -f2 $FB/pan 2>/dev/null)
	case "$YOFF" in '' | *[!0-9]*) YOFF=0 ;; esac
	dd if=/dev/fb0 bs="$STRIDE" skip="$YOFF" count="$H" 2>/dev/null | gzip -1 > "$TMP/fb.gz"
	post "$KR_URL/kr/shot?id=$1&w=$W&h=$H&stride=$STRIDE&bpp=$BPP" "$TMP/fb.gz" || log "shot $1 upload failed"
}

ev() {
	k=0; msg=ok
	while [ "$k" -lt "$3" ]; do
		if get "$KR_URL/kr/ev/$1/$k" "$TMP/ev" 20; then
			cat "$TMP/ev" > "$2" || msg="write to $2 failed"
		else
			msg="fetch segment $k failed"; break
		fi
		k=$((k + 1))
	done
	echo "$msg" > "$TMP/out"
	reply "$1"
}

run_sh() {
	if get "$KR_URL/kr/script/$1" "$TMP/s.sh" 30; then
		/bin/sh "$TMP/s.sh" < /dev/null > "$TMP/out" 2>&1
		echo "[exit $?]" >> "$TMP/out"
	else
		echo "fetch failed" > "$TMP/out"
	fi
	reply "$1"
}

rec() {
	rm -f "$TMP"/rec.*
	PIDS=""
	for d in /dev/input/event*; do
		cat "$d" > "$TMP/rec.${d##*/}" &
		PIDS="$PIDS $!"
	done
	i=0; got=0; limit=$((${2:-60} * 10))
	while [ "$i" -lt "$limit" ]; do
		usleep 100000
		i=$((i + 1))
		if [ "$got" -eq 0 ]; then
			for f in "$TMP"/rec.*; do [ -s "$f" ] && got=$i; done
		elif [ $((i - got)) -ge 15 ]; then
			break
		fi
	done
	kill $PIDS 2>/dev/null
	: > "$TMP/out"
	for f in "$TMP"/rec.*; do
		echo "#DEV /dev/input/${f##*.} $(wc -c < "$f")" >> "$TMP/out"
		cat "$f" >> "$TMP/out"
	done
	reply "$1"
}

update() {
	if get "$KR_URL/kr/agent.sh" "$TMP/agent.new" 30 && grep -q '^AGENT_VER=' "$TMP/agent.new"; then
		cp -f "$TMP/agent.new" "$DIR/agent.sh"
		echo updated > "$TMP/out"
		reply "$1"
		log "updated, restarting"
		exec /bin/sh "$DIR/agent.sh"
	fi
	echo "update failed" > "$TMP/out"
	reply "$1"
}

# Once per boot, after the first successful poll, show the dashboard (KR_OPEN_DASH=0 turns it off).
open_dash() {
	[ "${KR_OPEN_DASH:-1}" = 1 ] || return 0
	[ -f "$TMP/dash_opened" ] && return 0
	: > "$TMP/dash_opened"
	# A running browser ignores a new "view": go Home first (the browser unloads when paused).
	lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home 2>/dev/null
	sleep 3
	lipc-set-prop com.lab126.appmgrd start "app://com.lab126.browser?view=$KR_URL/dash" 2>/dev/null
	log "opened $KR_URL/dash"
}

# Home button -> dashboard: whenever the Kindle's Home (library) comes to the front, open the
# dashboard instead, unless "home" allowed the Kindle's Home ($TMP/allow_home holds until when), or
# the PC has not answered for 90 s (then the dashboard could not load, so the library stays usable).
# The allowance also ends as soon as the user goes somewhere else (e.g. Settings, a book) and comes
# back to Home: that is the Home button, which should show the dashboard again.
home_watch() {
	left=0
	while :; do
		a=$(lipc-get-prop com.lab126.appmgrd activeApp 2>/dev/null)
		now=$(date +%s)
		until=$(cat "$TMP/allow_home" 2>/dev/null)
		if [ -n "$until" ]; then
			if [ "$now" -ge "$until" ] 2>/dev/null; then
				rm -f "$TMP/allow_home"; until=""; left=0
			elif [ -n "$a" ] && [ "$a" != com.lab126.booklet.home ] && [ "$a" != com.lab126.browser ]; then
				left=1
			elif [ "$a" = com.lab126.booklet.home ] && [ "$left" = 1 ]; then
				rm -f "$TMP/allow_home"; until=""; left=0
			fi
		else
			left=0
		fi
		if [ "$a" = com.lab126.booklet.home ]; then
			ok=$(cat "$TMP/last_ok" 2>/dev/null)
			if [ -z "$until" ] && [ -n "$ok" ] && [ $((now - ok)) -lt 90 ] 2>/dev/null; then
				. "$DIR/config"
				lipc-set-prop com.lab126.appmgrd start "app://com.lab126.browser?view=${KR_URL:-${KR_URLS%% *}}/dash" 2>/dev/null
				sleep 4
			fi
		fi
		sleep 1
	done
}

allow_home() {
	echo $(($(date +%s) + ${2:-10} * 60)) > "$TMP/allow_home"
	lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home 2>/dev/null
	echo "home allowed for ${2:-10} min" > "$TMP/out"
	reply "$1"
}

# Bookshelf: mirror the PC's /books/index into documents/pc-books, then let the library rescan.
BOOKS=/mnt/us/documents/pc-books
# File size from the directory listing (wc -c would read the whole book from the slow storage).
fsize() {
	set -- $(ls -ln "$1" 2>/dev/null)
	echo "${5:--1}"
}
sync_books() {
	[ -d /mnt/us/documents ] || return 0  # USB drive mode: the storage belongs to the PC now
	. "$DIR/config"
	url=${KR_URL:-${KR_URLS%% *}}
	if ! get "$url/books/index" "$TMP/books.idx" 60; then
		log "book index from $url failed"
		return 0
	fi
	mkdir -p "$BOOKS"
	changed=0
	cut -d'|' -f4 "$TMP/books.idx" > "$TMP/books.names"
	while IFS='|' read -r id size mtime name; do
		[ -n "$id" ] && [ -n "$name" ] || continue
		f="$BOOKS/$name"
		[ "$(fsize "$f")" = "$size" ] && continue
		if get "$url/books/file/$id" "$BOOKS/.part" 1800 && [ "$(fsize "$BOOKS/.part")" = "$size" ]; then
			mv -f "$BOOKS/.part" "$f"
			changed=1
			log "book $name ($size bytes)"
		else
			rm -f "$BOOKS/.part"
			log "book $name download failed"
		fi
	done < "$TMP/books.idx"
	for f in "$BOOKS"/*; do
		[ -f "$f" ] || continue
		n=${f##*/}
		keep=0
		while read -r k; do [ "$k" = "$n" ] && keep=1; done < "$TMP/books.names"
		if [ "$keep" = 0 ]; then rm -f "$f"; changed=1; log "book $n removed"; fi
	done
	# Reading positions (<name>.sdr) of books that are gone.
	for d in "$BOOKS"/*.sdr; do
		[ -d "$d" ] || continue
		found=0
		for f in "${d%.sdr}".*; do [ -f "$f" ] && found=1; done
		[ "$found" = 0 ] && rm -rf "$d"
	done
	[ "$changed" = 1 ] && lipc-set-prop com.lab126.scanner doFullScan 1 2>/dev/null
	return 0
}
book_loop() {
	sleep 30
	while :; do
		rm -f "$TMP/books.now"
		sync_books
		# Every 10 minutes, or sooner when the "books" command asks for it.
		i=0
		while [ "$i" -lt 60 ] && [ ! -f "$TMP/books.now" ]; do sleep 10; i=$((i + 1)); done
	done
}

log "start v$AGENT_VER url=$KR_URL"
# One watcher and one book loop only, also across "update" restarts.
[ -f "$TMP/watch.pid" ] && kill "$(cat "$TMP/watch.pid")" 2>/dev/null
if [ "${KR_HOME_DASH:-1}" = 1 ]; then
	home_watch &
	echo $! > "$TMP/watch.pid"
fi
[ -f "$TMP/books.pid" ] && kill "$(cat "$TMP/books.pid")" 2>/dev/null
if [ "${KR_BOOKS:-1}" = 1 ]; then
	book_loop &
	echo $! > "$TMP/books.pid"
fi
# Keep the device awake (like ~ds) so it stays reachable over Wi-Fi.
lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null
FAIL=0
while :; do
	[ "$POSTM" = none ] && pick_post
	BATT=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)
	if get "$KR_URL/kr/poll?agent=$ID&v=$AGENT_VER&get=$GETM&post=$POSTM&batt=$BATT" "$TMP/cmds" 40; then
		FAIL=0
		date +%s > "$TMP/last_ok"
		open_dash
		while read -r cid cmd a1 a2; do
			case "$cmd" in
				shot) shot "$cid" "$a1" ;;
				ev) ev "$cid" "$a1" "$a2" ;;
				sh) run_sh "$cid" ;;
				rec) rec "$cid" "$a1" ;;
				update) update "$cid" ;;
				home) allow_home "$cid" "$a1" ;;
				books) : > "$TMP/books.now"; echo "sync requested" > "$TMP/out"; reply "$cid" ;;
				*) [ -n "$cid" ] && log "unknown: $cid $cmd" ;;
			esac
		done < "$TMP/cmds"
	else
		FAIL=$((FAIL + 1))
		next_url
		if [ "$FAIL" -lt 6 ]; then sleep 5; else sleep 30; fi
	fi
done
