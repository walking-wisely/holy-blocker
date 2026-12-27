#!/bin/bash
# Run the image path alone on this Mac, to see what it blocks. Nothing is installed: no proxy, CA,
# launchd job or root. The development app is built if it is missing, started, and stopped by
# Ctrl-C here or by `scripts/try-image.sh stop` from anywhere.
#
#   scripts/try-image.sh [--rebuild]
#   scripts/try-image.sh stop
#   scripts/try-image.sh show    window with the frame of the latest block, which the daemon keeps
#                                in memory and writes nowhere; on macOS 15+ a screenshot or a
#                                recorder can reportedly still save the window. Scanning pauses
#                                while it is open: it closes on losing focus, and after 60 s
#
# The app is signed with HOLY_BLOCKER_SIGNING_IDENTITY, or "Holy Blocker Dev" where the keychain
# has it. Without either it is signed ad-hoc, and macOS asks for Screen Recording after every build.
set -euo pipefail

cd "$(dirname "$0")/.."

# One place for every worktree, so that the app macOS holds a grant for is the app that runs.
# Resolved, because a process is listed by the real path of its executable.
mkdir -p "$HOME/Applications" "$HOME/Library/Logs/HolyBlockerDaemonDev"
OUTPUT="$(cd "$HOME/Applications" && pwd -P)"
APP="$OUTPUT/HolyBlockerDaemonDev.app"
AGENT="$APP/Contents/MacOS/holy-blocker-macd agent --try-image"
# The whole command line and nothing else, so that stopping cannot reach another process that
# merely mentions this one.
PATTERN="^$(printf '%s' "$AGENT" | sed 's/[][\.*^$+?(){}|]/\\&/g')\$"
# A checkout from before the app moved still builds it under .build/try; only one may run.
ANY_PATTERN="^/(Users|Volumes)/.*/(Applications|\.build/try)/HolyBlockerDaemonDev\.app/Contents/MacOS/holy-blocker-macd agent --try-image\$"
LOG="$HOME/Library/Logs/HolyBlockerDaemonDev/try-image.log"
BUILT_FROM="$HOME/Library/Logs/HolyBlockerDaemonDev/built-from"

stop() {
    pkill -f "$ANY_PATTERN" || true
}

if [[ "${1:-}" == "stop" ]]; then
    stop
    exit 0
fi

if [[ "${1:-}" == "show" ]]; then
    # An agent built without this would be killed by the signal.
    if ! pgrep -f "$PATTERN" >/dev/null || ! grep -qx 'show: ready' "$LOG"; then
        echo "try-image.sh: no running agent that can show; restart with: $0 --rebuild" >&2
        exit 1
    fi
    pkill -USR1 -f "$PATTERN"
    exit 0
fi

if pgrep -f "$ANY_PATTERN" >/dev/null; then
    echo "try-image.sh: already running; stop it with: $0 stop" >&2
    exit 1
fi

if [[ "${1:-}" == "--rebuild" || ! -x "$APP/Contents/MacOS/holy-blocker-macd" ]]; then
    if [[ -z "${HOLY_BLOCKER_SIGNING_IDENTITY:-}" ]] &&
        security find-identity -v -p codesigning | grep -q '"Holy Blocker Dev"'; then
        export HOLY_BLOCKER_SIGNING_IDENTITY="Holy Blocker Dev"
    fi
    HOLY_BLOCKER_BUNDLE_FLAVOR=development HOLY_BLOCKER_ALLOW_NO_BLOCKLIST=1 \
        OUTPUT="$OUTPUT" ./scripts/bundle.sh
    echo "$(pwd -P) at $(git rev-parse --short HEAD)" >"$BUILT_FROM"
fi
[[ -d "$APP/Contents/Resources/image-model.mlmodelc" ]] || {
    echo "try-image.sh: the app holds no model; build it with machine-learning/bench/export.py," >&2
    echo "then run: $0 --rebuild" >&2
    exit 1
}

# Started through LaunchServices so that the Screen Recording grant is the app's and not the
# terminal's. The log holds timings, scores, counts, verdicts and application identifiers.
: >"$LOG"
ENVIRONMENT=()
for name in HOLY_BLOCKER_IMAGE_THRESHOLD HOLY_BLOCKER_IMAGE_SEXY_THRESHOLD; do
    [[ -n "${!name:-}" ]] && ENVIRONMENT+=(--env "$name=${!name}")
done
TAIL=
finish() {
    stop
    [[ -z "$TAIL" ]] || kill "$TAIL" 2>/dev/null || true
}
trap finish EXIT
trap 'exit 130' INT TERM HUP
open -n -g "$APP" --stdout "$LOG" --stderr "$LOG" ${ENVIRONMENT[@]+"${ENVIRONMENT[@]}"} \
    --args agent --try-image

# Every checkout shares the one app, so say whose build is running.
echo "built from: $(cat "$BUILT_FROM" 2>/dev/null || echo unknown)"
echo "log: $LOG"
echo "stop: Ctrl-C here, or $PWD/scripts/try-image.sh stop"
tail -n +1 -f "$LOG" &
TAIL=$!
sleep 3
while pgrep -f "$PATTERN" >/dev/null; do sleep 1; done
sleep 1
# The agent says so when it was asked to stop, or lacked the grant. Anything else is a death.
if grep -qE '^(agent stopping|screen recording is not granted)' "$LOG"; then
    echo "try-image.sh: the agent has exited; nothing is being scanned"
else
    echo "try-image.sh: THE AGENT DIED; nothing is being scanned (log: $LOG)" >&2
    exit 1
fi
