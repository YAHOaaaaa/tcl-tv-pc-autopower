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
AGENT_VER=17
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

# The dashboard: the standalone page on the Kindle itself (kdash, needs no PC) when it is installed,
# else the PC's /dash.
KD=/mnt/us/kdash
dash_url() {
	if [ -f "$KD/index.html" ]; then echo "file://$KD/index.html"; else echo "$KR_URL/dash"; fi
}
# Once per boot, show the dashboard (KR_OPEN_DASH=0 turns it off).
open_dash() {
	[ "${KR_OPEN_DASH:-1}" = 1 ] || return 0
	[ -f "$TMP/dash_opened" ] && return 0
	: > "$TMP/dash_opened"
	# A running browser ignores a new "view": go Home first (the browser unloads when paused).
	lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home 2>/dev/null
	sleep 3
	lipc-set-prop com.lab126.appmgrd start "app://com.lab126.browser?view=$(dash_url)" 2>/dev/null
	log "opened $(dash_url)"
}

# Standalone dashboard data: every 5 minutes fetch the iCal feeds listed in $DIR/ical_urls (one URL a
# line) into $KD/cal<N>.ics and write $KD/status.txt for the page. Once a day the clock is checked
# against the Date header of an HTTP answer (the unregistered Kindle no longer syncs its time).
sync_clock() {
	set -- $(curl -s -I -m 20 http://www.google.com/ | grep -i '^date:' | tr -d '\r')
	[ $# -ge 6 ] || return 1
	case "$4" in
		Jan) m=01 ;; Feb) m=02 ;; Mar) m=03 ;; Apr) m=04 ;; May) m=05 ;; Jun) m=06 ;;
		Jul) m=07 ;; Aug) m=08 ;; Sep) m=09 ;; Oct) m=10 ;; Nov) m=11 ;; Dec) m=12 ;; *) return 1 ;;
	esac
	new="$5-$m-$3 $6"
	t=$(date -u -d "$new" +%s 2>/dev/null) || return 1
	diff=$((t - $(date +%s)))
	[ "$diff" -lt 0 ] && diff=$((0 - diff))
	if [ "$diff" -gt 30 ]; then
		date -u -s "$new" > /dev/null 2>&1 && log "clock set to $new UTC (was off by ${diff}s)"
	fi
	return 0
}
cal_loop() {
	fetched=""; clock_at=0
	sleep 5
	while :; do
		if [ -d "$KD" ]; then
			notify_page tick 1  # frees a read left behind by a page that was reloaded
			gen_books cal
			now=$(date +%s)
			if [ $((now - clock_at)) -ge 86400 ] || [ "$now" -lt "$clock_at" ]; then sync_clock && clock_at=$(date +%s); fi
			i=0; ok=1
			if [ -f "$DIR/ical_urls" ]; then
				while read -r u; do
					[ -n "$u" ] || continue
					if curl -s -f -L -m 90 -o "$KD/.cal.tmp" "$u" && grep -q 'BEGIN:VCALENDAR' "$KD/.cal.tmp"; then
						mv -f "$KD/.cal.tmp" "$KD/cal$i.ics"
					else
						ok=0
					fi
					i=$((i + 1))
				done < "$DIR/ical_urls"
			fi
			rm -f "$KD/.cal.tmp"
			j=$i
			while [ -f "$KD/cal$j.ics" ]; do rm -f "$KD/cal$j.ics"; j=$((j + 1)); done
			[ "$ok" = 1 ] && [ "$i" -gt 0 ] && fetched=$(date +%s)
			. "$DIR/config"
			{
				echo "n=$i"
				echo "ok=$ok"
				echo "checked=$(date +%s)"
				echo "fetched=$fetched"
				echo "batt=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)"
				echo "pc=${KR_URL:-${KR_URLS%% *}}"
			} > "$KD/.status.tmp"
			mv -f "$KD/.status.tmp" "$KD/status.txt"
		fi
		sleep 300
	done
}

# Commands from the dashboard page, with no PC and no network. A web page cannot run anything, but it
# can read files: it reads an "argument" file in $KC/arg (the read changes the file's access time),
# then reads the named pipe $KC/run. Opening the pipe wakes cmd_loop at once, which runs the arguments
# that were just read:  settings = the Kindle's settings,  open-<uuid> = open that book in the reader.
KC=/tmp/kdash
REF=/etc/prettyversion.txt  # an old file: a copy made with cp -p starts with an old access time
arg_reset() { cp -p "$REF" "$1" 2>/dev/null && chmod 644 "$1"; }
cmd_setup() {
	# A page may be waiting on the old notify pipe: let it go before the pipe is replaced.
	[ -p "$KC/notify" ] && timeout -t 1 sh -c "echo restart > $KC/notify" 2>/dev/null
	rm -rf "$KC"
	mkdir -p "$KC/arg" && chmod 755 "$KC" "$KC/arg"
	mkfifo "$KC/run" && chmod 644 "$KC/run"
	mkfifo "$KC/notify" && chmod 644 "$KC/notify"
	arg_reset "$KC/arg/settings"
}

# The other direction, agent -> page: the page keeps a read open on the named pipe $KC/notify, and
# whatever is written there reaches it at once. Used for the Home button while the dashboard page is
# already in front: nothing reloads then, but the app manager still announces the browser twice in a
# row, and the page is told to go back to the clock ("home").
notify_page() { [ -p "$KC/notify" ] && timeout -t "${2:-3}" sh -c "echo $1 > $KC/notify" 2>/dev/null; }
notify_loop() {
	while :; do
		last="\"$(lipc-get-prop com.lab126.appmgrd activeApp 2>/dev/null)\""
		lipc-wait-event -m com.lab126.appmgrd appActivating 2>/dev/null | while read -r name phase app rest; do
			[ "$phase" = 1 ] || continue
			[ "$app" = '"com.lab126.browser"' ] && [ "$last" = "$app" ] && notify_page home
			last=$app
		done
		sleep 5
	done
}

# The Home icon of the top bar. Its handler lives in the system's search_bar.js and starts the
# Kindle's own Home; one call there is replaced so that it opens the dashboard directly (no flash of
# the real Home). The new code checks the same things as home_watch: with no dashboard installed, or
# with the file kdash/STOP, it does what the original did. Only the exact file of firmware 5.6.1.1 is
# touched, the result must match the checksum of the patched file checked beforehand, and the
# original is kept in $DIR/backup.  home_icon off  puts the original back.
PILLOW_JS=/usr/share/webkit-1.0/pillow/javascripts/search_bar.js
PILLOW_ORIG_MD5=1d3208beb9ce5b7ec591071cadb7bc75
PILLOW_PATCH_MD5=9caa007a99f922ed4f13c1f79c4de3d7
md5of() { set -- $(md5sum "$1" 2>/dev/null); echo "$1"; }
home_icon() {
	cur=$(md5of "$PILLOW_JS"); bk="$DIR/backup/search_bar.js.orig"
	if [ "$1" = on ]; then
		[ "$cur" = "$PILLOW_PATCH_MD5" ] && return 0
		if [ "$cur" != "$PILLOW_ORIG_MD5" ]; then log "home icon: unknown search_bar.js ($cur), not touched"; return 1; fi
		mkdir -p "$DIR/backup"
		[ "$(md5of "$bk")" = "$PILLOW_ORIG_MD5" ] || cp -f "$PILLOW_JS" "$bk"
		if [ "$(md5of "$bk")" != "$PILLOW_ORIG_MD5" ]; then log "home icon: backup failed, not touched"; return 1; fi
		sed 's#nativeBridge.setLipcProperty(S,"start",aU+"/?context=0");#if(nativeBridge.checkFileFlag("/mnt/us/kdash/index.html")\&\&!nativeBridge.checkFileFlag("/mnt/us/kdash/STOP")){nativeBridge.setLipcProperty(S,"start","app://com.lab126.browser?view=file:///mnt/us/kdash/index.html");}else{nativeBridge.setLipcProperty(S,"start",aU+"/?context=0");}#' "$bk" > "$TMP/search_bar.js"
		if [ "$(md5of "$TMP/search_bar.js")" != "$PILLOW_PATCH_MD5" ]; then log "home icon: patched file differs, not installed"; return 1; fi
		src="$TMP/search_bar.js"
	else
		[ "$cur" = "$PILLOW_ORIG_MD5" ] && return 0
		[ "$cur" = "$PILLOW_PATCH_MD5" ] || return 0  # not ours
		if [ "$(md5of "$bk")" != "$PILLOW_ORIG_MD5" ]; then log "home icon: no good backup, not touched"; return 1; fi
		src="$bk"
	fi
	mntroot rw > /dev/null 2>&1
	cp -f "$src" "$PILLOW_JS.kdnew" && chmod 644 "$PILLOW_JS.kdnew" && mv -f "$PILLOW_JS.kdnew" "$PILLOW_JS"
	sync
	mntroot ro > /dev/null 2>&1
	log "home icon: $1 -> $(md5of "$PILLOW_JS")"
	# Make the bar load its script again.
	lipc-set-prop com.lab126.pillow interrogatePillow '{"pillowId":"search_bar","function":"window.location.reload();"}' 2>/dev/null
	return 0
}
open_book() {
	case "$1" in '' | *[!0-9a-fA-F-]*) return 0 ;; esac
	loc=$(sqlite3 /var/local/cc.db "select p_location from Entries where p_uuid='$1' limit 1;" 2>/dev/null)
	if [ -z "$loc" ] || [ ! -f "$loc" ]; then log "open: $1 not found"; return 0; fi
	# The reader takes the path URL-encoded (every byte but "/").
	enc=$(printf '%s' "$loc" | hexdump -v -e '/1 "%02X "' | sed -e 's/\([0-9A-F][0-9A-F]\) /%\1/g' -e 's|%2F|/|g')
	lipc-set-prop com.lab126.appmgrd start "app://com.lab126.booklet.reader$enc" 2>/dev/null
}
cmd_loop() {
	base=$(stat -c %X "$KC/arg/settings" 2>/dev/null)
	while :; do
		[ -p "$KC/run" ] || { sleep 5; continue; }
		echo ok > "$KC/run" 2>/dev/null || { sleep 2; continue; }  # blocks until the page opens the pipe
		now=$(date +%s)
		for f in "$KC"/arg/*; do
			at=$(stat -c %X "$f" 2>/dev/null)
			[ -n "$at" ] && [ "$at" != "$base" ] || continue
			arg_reset "$f"
			[ $((now - at)) -le 15 ] || continue  # read long ago and never sent
			n=${f##*/}
			case "$n" in
				settings) lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.settings 2>/dev/null ;;
				open-*) open_book "${n#open-}" ;;
			esac
		done
		usleep 300000  # let the page close the pipe before it is offered again
	done
}

# The page's bookshelf: every book on this Kindle (from its content catalog), newest read first, as
# $KD/books.txt:  uuid <TAB> title <TAB> percent read <TAB> cover <TAB> credits (JSON).
# $1 keeps the temporary files of the two callers apart.
gen_books() {
	[ -d "$KD" ] && [ -d "$KC/arg" ] || return 0
	T=$(printf '\t')
	sqlite3 -separator "$T" /var/local/cc.db "select p_uuid, p_location, ifnull(nullif(replace(p_titles_0_nominal, '$T', ' '), ''), '-'), ifnull(nullif(p_percentFinished, ''), '-'), ifnull(nullif(p_thumbnail, ''), '-'), ifnull(nullif(replace(j_credits, '$T', ' '), ''), '-') from Entries where p_type = 'Entry:Item' and p_location like '/mnt/us/documents/%' and p_location not like '/mnt/us/documents/dictionaries/%' and p_location not like '%.run_hotfix' order by p_lastAccess desc, p_titles_0_nominal;" > "$TMP/books.raw.$1" 2>/dev/null || return 0
	: > "$KD/.books.$1.tmp"
	while IFS="$T" read -r uuid loc title pct thumb credits; do
		[ -n "$uuid" ] && [ -f "$loc" ] || continue
		cover="-"
		case "$loc" in
			/mnt/us/documents/pc-books/*)
				id=$(awk -F'|' -v n="${loc##*/}" '$4 == n { print $1; exit }' "$KD/pc-books.idx" 2>/dev/null)
				[ -n "$id" ] && [ -f "$KD/covers/$id.png" ] && cover="covers/$id.png" ;;
		esac
		[ "$cover" = "-" ] && [ -f "$thumb" ] && cover="file://$thumb"
		[ "$title" = "-" ] && title=${loc##*/}
		echo "$uuid$T$title$T$pct$T$cover$T$credits" >> "$KD/.books.$1.tmp"
		[ -f "$KC/arg/open-$uuid" ] || arg_reset "$KC/arg/open-$uuid"
	done < "$TMP/books.raw.$1"
	mv -f "$KD/.books.$1.tmp" "$KD/books.txt"
}

# Home button -> dashboard. The Kindle's own Home is never shown in normal use: the moment it starts
# coming to the front (the app manager announces that with an appActivating event), the dashboard is
# opened instead. Exceptions, so that the device can always be recovered:
#   - the file $KD/STOP exists (put it there over USB) or the dashboard is not installed;
#   - the PC's "home" command allowed it for a while ($TMP/allow_home holds until when); that ends as
#     soon as the user goes somewhere else (Settings, a book) and comes back to Home.
# The loop sleeps in lipc-wait-event, so it costs nothing while nothing happens.
home_watch() {
	left=0; burst=3; ev=""
	while :; do
		a=$(lipc-get-prop com.lab126.appmgrd activeApp 2>/dev/null)
		# $ev names the app that is coming to the front right now: do not wait until it is there.
		case "$ev" in *com.lab126.booklet.home*) a=com.lab126.booklet.home ;; esac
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
		if [ "$a" = com.lab126.booklet.home ] && [ -z "$until" ] && [ ! -f "$KD/STOP" ]; then
			ok=$(cat "$TMP/last_ok" 2>/dev/null)
			if [ -f "$KD/index.html" ] || { [ -n "$ok" ] && [ $((now - ok)) -lt 90 ]; } 2>/dev/null; then
				. "$DIR/config"
				[ -n "$KR_URL" ] || KR_URL=${KR_URLS%% *}
				lipc-set-prop com.lab126.appmgrd start "app://com.lab126.browser?view=$(dash_url)" 2>/dev/null
				# Wait until the browser is in front before looking again.
				k=0
				while [ "$k" -lt 30 ] && [ "$(lipc-get-prop com.lab126.appmgrd activeApp 2>/dev/null)" != com.lab126.browser ]; do
					usleep 500000; k=$((k + 1))
				done
			fi
		fi
		# Sleep until some app comes to the front (at most 20 s). An event can slip by while this
		# loop is busy, so after each one look a few more times at short intervals.
		ev=""
		if [ "$burst" -gt 0 ]; then
			burst=$((burst - 1)); usleep 400000
		else
			w0=$(date +%s)
			ev=$(lipc-wait-event -s 20 com.lab126.appmgrd appActivating 2>/dev/null)
			if [ $(($(date +%s) - w0)) -lt 19 ]; then
				burst=5
				[ -n "$ev" ] || usleep 400000  # came back early with nothing: an error, do not spin
			fi
		fi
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
	if [ -d "$KD" ]; then
		# For the standalone bookshelf: which file is which book, and the small covers the PC makes.
		cp -f "$TMP/books.idx" "$KD/pc-books.idx"
		mkdir -p "$KD/covers"
		while IFS='|' read -r id size mtime name; do
			[ -n "$id" ] || continue
			[ -f "$KD/covers/$id.png" ] && continue
			if get "$url/shelf/cover/$id.png" "$KD/covers/.part" 60 && [ -s "$KD/covers/.part" ]; then
				mv -f "$KD/covers/.part" "$KD/covers/$id.png"; changed=2
			else
				rm -f "$KD/covers/.part"
			fi
		done < "$TMP/books.idx"
	fi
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
	if [ "$changed" != 0 ]; then
		[ "$changed" = 1 ] && sleep 20  # let the catalog take the new files in
		gen_books sync
	fi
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
[ -f "$TMP/cmd.pid" ] && kill "$(cat "$TMP/cmd.pid")" 2>/dev/null
[ -f "$TMP/notify.pid" ] && kill "$(cat "$TMP/notify.pid")" 2>/dev/null
killall lipc-wait-event 2>/dev/null  # listeners left by the loops just stopped
cmd_setup
cmd_loop &
echo $! > "$TMP/cmd.pid"
notify_loop &
echo $! > "$TMP/notify.pid"
# The Home icon opens the dashboard directly (KR_HOME_ICON=0, or no dashboard: the original icon).
if [ "${KR_HOME_ICON:-1}" = 1 ] && [ "${KR_HOME_DASH:-1}" = 1 ] && [ -f "$KD/index.html" ]; then home_icon on; else home_icon off; fi
[ -f "$TMP/cal.pid" ] && kill "$(cat "$TMP/cal.pid")" 2>/dev/null
cal_loop &
echo $! > "$TMP/cal.pid"
# The dashboard no longer waits for the PC.
(sleep 20; open_dash) &
# Keep the device awake (like ~ds) so it stays reachable over Wi-Fi.
lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null
FAIL=0
while :; do
	[ "$POSTM" = none ] && pick_post
	BATT=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)
	if get "$KR_URL/kr/poll?agent=$ID&v=$AGENT_VER&get=$GETM&post=$POSTM&batt=$BATT" "$TMP/cmds" 40; then
		FAIL=0
		date +%s > "$TMP/last_ok"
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
