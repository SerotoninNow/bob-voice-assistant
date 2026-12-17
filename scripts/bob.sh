#!/usr/bin/env bash
# Start B.O.B. hands-free in a Konsole window. Used by the "B.O.B." menu entry
# (scripts/install-launcher.sh); also fine to run by hand.
# Only one copy runs at a time: two would share the mic and both answer.
cd "$(dirname "$(readlink -f "$0")")/.." || exit 1
LOCK="${XDG_RUNTIME_DIR:-/tmp}/bob-voice-assistant.lock"

if [ "$1" != "--inside" ]; then
    if ! flock -n "$LOCK" true; then
        notify-send -i audio-input-microphone "B.O.B." "Already running." 2>/dev/null
        exit 0
    fi
    exec konsole --hide-menubar -p tabtitle="B.O.B." -e "$0" --inside
fi

exec 9>"$LOCK"
flock -n 9 || { echo "B.O.B. is already running."; sleep 3; exit 0; }
uv run python -m assistant.handsfree
status=$?
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
    echo
    read -rp "B.O.B. stopped with an error (exit $status). Press Enter to close."
fi
