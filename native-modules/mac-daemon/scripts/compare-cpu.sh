#!/bin/bash
# Compare the CPU use of builds while a feed scrolls over the screen. Each run rebuilds one
# checkout's trial app, starts it, shows the feed from its beginning and measures, so that every
# build sees the same pixels at the same moment. The order of the builds is reversed every round.
# The feed covers the screen: leave the Mac alone until the end; Escape closes it and fails the run.
# A trial app that is already running is stopped, and none is left running.
#
#   scripts/compare-cpu.sh <mac-daemon directory> <mac-daemon directory> [...]
#
# RUNS (3), SECONDS_PER_RUN (60) and WARMUP (20) change the schedule. MODEL_DIR is passed to the
# builds; the other scripts here are the ones next to this file.
set -euo pipefail
# Each background job gets a process group, so that a build can be stopped with all its children.
set -m

RUNS="${RUNS:-3}"
SECONDS_PER_RUN="${SECONDS_PER_RUN:-60}"
WARMUP="${WARMUP:-20}"
# A build is included in this.
READY_TIMEOUT=900
LOG="$HOME/Library/Logs/HolyBlockerDaemonDev/try-image.log"
AGENT='/HolyBlockerDaemonDev\.app/Contents/MacOS/holy-blocker-macd agent --try-image$'

die() {
    echo "compare-cpu.sh: $*" >&2
    exit 1
}

SCRIPTS="$(cd "$(dirname "$0")" && pwd -P)"
(($# >= 2)) || die "give two or more mac-daemon directories"
DIRS=()
for dir in "$@"; do
    [[ -x "$dir/scripts/try-image.sh" ]] || die "no scripts/try-image.sh in $dir"
    DIRS+=("$(cd "$dir" && pwd -P)")
done
if [[ -n "${MODEL_DIR:-}" ]]; then
    MODEL_DIR="$(cd "$MODEL_DIR" && pwd -P)"
    export MODEL_DIR
fi

WORK="$(mktemp -d -t compare-cpu)"
RESULTS="$WORK/results"
APP_JOB=
FEED=

stop_feed() {
    [[ -z "$FEED" ]] || kill "$FEED" 2>/dev/null || true
    [[ -z "$FEED" ]] || wait "$FEED" 2>/dev/null || true
    FEED=
}

# Its own exit trap stops the app it opened.
stop_app() {
    [[ -z "$APP_JOB" ]] && return 0
    kill -TERM -- "-$APP_JOB" 2>/dev/null || true
    wait "$APP_JOB" 2>/dev/null || true
    APP_JOB=
}

finish() {
    stop_feed
    stop_app
    echo "build output and app logs: $WORK"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP

swiftc -O -o "$WORK/feed" "$SCRIPTS/motion-window.swift"
# A sleeping display is not scanned.
caffeinate -dimu -w $$ &

wait_until_ready() {
    local started=$SECONDS
    until grep -q 'image: on' "$LOG" 2>/dev/null && grep -q 'total passes' "$LOG"; do
        kill -0 "$APP_JOB" 2>/dev/null || die "try-image.sh exited before it was ready: $1"
        ! grep -qE 'image: off|screen recording is not granted' "$LOG" 2>/dev/null ||
            die "the app is not scanning images: $1"
        ((SECONDS - started < READY_TIMEOUT)) || die "not ready after $READY_TIMEOUT s: $1"
        sleep 1
    done
}

measure() {
    local build="$1" round="$2" dir="${DIRS[$1]}"
    local output="$WORK/build$build-run$round"
    echo "== run $round of $RUNS, build $build: $dir"
    "$SCRIPTS/try-image.sh" stop
    while pgrep -f "$AGENT" >/dev/null; do sleep 1; done
    # try-image.sh empties it only after building, and an earlier run's lines would read as ready.
    mkdir -p "$(dirname "$LOG")"
    : >"$LOG"
    "$dir/scripts/try-image.sh" --rebuild >"$output.build" 2>&1 </dev/null &
    APP_JOB=$!
    wait_until_ready "$output.build"

    "$WORK/feed" feed $((WARMUP + SECONDS_PER_RUN + 60)) &
    FEED=$!
    sleep "$WARMUP"
    "$SCRIPTS/measure-cpu.sh" "$SECONDS_PER_RUN" | tee "$output.cpu"
    kill -0 "$FEED" 2>/dev/null || die "the feed closed during the measurement"
    kill -0 "$APP_JOB" 2>/dev/null && pgrep -f "$AGENT" >/dev/null ||
        die "the app died during the measurement: $output.build"
    stop_feed
    cp "$LOG" "$output.log"
    if grep -q '^hiding:' "$output.log"; then
        echo "WARNING: something was blocked, so this run is not comparable: $output.log"
    fi
    awk -v build="$build" '{ print build, $1, $2 + 0 }' "$output.cpu" >>"$RESULTS"
    stop_app
}

for ((round = 1; round <= RUNS; round++)); do
    for ((i = 0; i < ${#DIRS[@]}; i++)); do
        measure $((round % 2 ? i : ${#DIRS[@]} - 1 - i)) "$round"
    done
done

echo
echo "means of $RUNS runs of $SECONDS_PER_RUN s (CPU in % of one core, the rest per second)"
for i in "${!DIRS[@]}"; do
    revision="$(git -C "${DIRS[$i]}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    [[ -z "$(git -C "${DIRS[$i]}" status --porcelain 2>/dev/null)" ]] || revision+=" + changes"
    echo "build $i: ${DIRS[$i]} at $revision"
    awk -v build="$i" '$1 == build {
        if (!($2 in sum)) order[++n] = $2
        sum[$2] += $3; count[$2]++
    } END { for (i = 1; i <= n; i++) printf "  %-13s %6.1f\n", order[i], sum[order[i]] / count[order[i]] }' \
        "$RESULTS"
done
