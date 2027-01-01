#!/bin/sh
# SPDX-License-Identifier: MIT
# Guest sound without a sound device, for QEMU: coreaudiod plays to sfpcmcap's pseudo-terminal
# (COREAUDIOD_SPEAKER_DEVICE, the server's own stand-in hook) and the samples end in a WAVE file.
# Nothing can be heard.
#   qemu-sysaudio-capture [-o new.wav]                      the check: two AudioQueue clients, 440 Hz
#       on the left and 997 Hz on the right, mixed by the server; the captured samples are measured
#   qemu-sysaudio-capture -o new.wav [-t seconds] -- command...   any client, captured, not judged
# It refuses a machine with a sound driver, needs the server's name to be free (no other
# coreaudiod), runs its own server and ends it. The stored volume is put back.
# SFQC_FAULTS allows that many faults per channel (default 0;
# see sfpcmcap.c); what was measured is printed all the same. SFQC_PATH and SFQC_ROOT are for the
# host test alone.
PATH=${SFQC_PATH:-/bin:/sbin:/usr/bin:/usr/sbin}; export PATH
root=${SFQC_ROOT:-}
prefs=$root/Library/Preferences/org.siliconforest.audio.plist
work=$root/tmp/sfqc.$$
length=3; faults=${SFQC_FAULTS:-0}; verdict=SFQC_PASS
out=; limit=60; server=; sink=; client=; left=; saved=
usage() { echo 'usage: qemu-sysaudio-capture [-o new.wav] [-t 1..300] [-- command...]' >&2; exit 2; }
while getopts o:t: opt; do
    case $opt in o) out=$OPTARG;; t) limit=$OPTARG;; *) usage;; esac
done
shift $((OPTIND - 1))
case $limit in ''|*[!0-9]*|????*) usage;; esac
[ "$limit" -ge 1 ] && [ "$limit" -le 300 ] || usage
[ $# = 0 ] || [ -n "$out" ] || usage

alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }
# reap SECONDS PID: waits for it, killing what outlasts the bound; its status
reap() {
    n=0
    while alive "$2" && [ "$n" -lt "$1" ]; do sleep 1; n=$((n + 1)); done
    if alive "$2"; then kill -9 "$2" 2>/dev/null; printf 'SFQC_KILLED pid=%s after=%s\n' "$2" "$1"; fi
    wait "$2" 2>/dev/null
}
end_left() { [ -n "$left" ] && { kill "$left" 2>/dev/null; reap 5 "$left"; left=; }; }
end_client() { [ -n "$client" ] && { kill "$client" 2>/dev/null; reap 5 "$client"; client=; }; }
end_sink() { s=$sink; sink=; [ -n "$s" ] && { kill "$s" 2>/dev/null; reap 10 "$s"; }; }
end_server() { s=$server; server=; [ -n "$s" ] && { kill "$s" 2>/dev/null; reap 10 "$s"; }; }
finish() {
    rc=$?
    trap - EXIT; trap '' INT TERM
    end_client; end_left; end_sink; end_server
    # the server writes its settings when they change, so they are put back once it is gone
    if [ "$saved" = file ]; then cp -p "$work/prefs" "$prefs"; elif [ "$saved" = none ]; then rm -f "$prefs"; fi
    [ -r "$work/server.log" ] && tail -n 20 "$work/server.log" | sed 's/^/SFQC_LOG /'
    rm -rf "$work"
    if [ "$rc" = 0 ]; then printf '%s\n' "$verdict"; else printf 'SFQC_FAILED rc=%s\n' "$rc"; fi
    printf 'SFQC_END\n'
    exit "$rc"
}
fail() { printf 'SFQC_FAIL %s\n' "$1"; exit 1; }
# waitlog SECONDS FILE TEXT PID: until the text is in the file, as long as the process lives
waitlog() {
    n=0
    while ! grep -qF "$3" "$2" 2>/dev/null; do
        alive "$4" && [ "$n" -lt "$1" ] || return 1
        sleep 1; n=$((n + 1))
    done
}
# only the stand-in may be there: any other device could be a real one
only_standin() {
    sftone -l > "$work/devices" 2>&1 & client=$!
    reap 30 "$client"; client=
    sed 's/^/SFQC_OUT /' "$work/devices"
    grep -q '^sftone: 1 device$' "$work/devices" && grep -q 'SFAudio:speakers .*(default output)' "$work/devices"
}

printf '\nSFQC_BEGIN\n'
trap finish EXIT
trap 'exit 130' INT TERM
for node in sfaudio sfspeaker; do
    [ ! -e "$root/dev/$node" ] || fail "/dev/$node exists: this machine may have real sound"
done
for name in kern.sf_sound.state kern.sf_speaker.state; do
    [ -z "$(sysctl -n "$name" 2>/dev/null)" ] || fail "$name exists: this machine has a sound driver"
done
umask 077
mkdir -p "$root/tmp" "$root/Library/Preferences"
mkdir "$work" || fail "cannot make $work"
wav=${out:-$work/capture.wav}

sfpcmcap capture -o "$wav" -s 60 -t 600 > "$work/sink.log" 2>&1 & sink=$!
waitlog 15 "$work/sink.log" 'sfpcmcap: node ' "$sink" || { cat "$work/sink.log"; fail 'no capture node'; }
node=$(sed -n 's/^sfpcmcap: node //p' "$work/sink.log")
if [ -e "$prefs" ]; then
    cp -p "$prefs" "$work/prefs" || fail 'cannot save the sound settings'
    saved=file
else
    saved=none
fi
COREAUDIOD_SPEAKER_DEVICE=$node coreaudiod > "$work/server.log" 2>&1 & server=$!
waitlog 30 "$work/server.log" 'coreaudiod: serving ' "$server" || fail 'the server does not serve (is another one running?)'
waitlog 10 "$work/server.log" "Speakers (SFAudio:speakers) on $node " "$server" || fail 'the server does not take the node'
only_standin || fail 'the stand-in is not the only output device'

if [ $# -gt 0 ]; then
    verdict=SFQC_CAPTURED   # the samples are not judged, so this is no pass
    "$@" & client=$!
    reap "$limit" "$client"; rc=$?; client=
    printf 'SFQC_CLIENT rc=%s\n' "$rc"
    [ "$rc" = 0 ] || fail 'the client failed'
else
    sfvolume set 100 > "$work/volume" 2>&1 & client=$!
    reap 30 "$client" || fail 'the level cannot be set'
    client=
    grep -q 'volume 100 muted 0' "$work/volume" || { cat "$work/volume"; fail 'the level is not full'; }
    sftone -r 48000 -f 440 -s "$length" -d 20 -c l -n left > "$work/left" 2>&1 & left=$!
    sftone -r 48000 -f 997 -s "$length" -d 20 -c r -n right > "$work/right" 2>&1 & client=$!
    reap "$limit" "$left"; rcl=$?; left=
    reap "$limit" "$client"; rcr=$?; client=
    cat "$work/left" "$work/right" | sed 's/^/SFQC_OUT /'
    [ "$rcl" = 0 ] && [ "$rcr" = 0 ] || fail 'a tone did not play to its end'
fi
alive "$server" || fail 'the server died'
only_standin || fail 'another output device appeared'
sleep 1
end_sink; rc=$?
sed 's/^/SFQC_OUT /' "$work/sink.log"
[ "$rc" = 0 ] || fail "the capture failed ($rc)"
if [ $# = 0 ]; then
    sfpcmcap verify -l 440 -r 997 -s "$length" -d 20 -g "$faults" "$wav" > "$work/verify" 2>&1; rc=$?
    sed 's/^/SFQC_OUT /' "$work/verify"
    [ "$rc" = 0 ] || fail 'the captured samples are not the tones'
fi
exit 0
