#!/bin/bash
# CPU used by the daemon, the window server and the capture service over an interval, from the
# difference in each process's accumulated CPU time. Also, if try-image.sh is running the daemon,
# the complete frames it was delivered, the model passes and the scans per second. Those are rough:
# the counts come from the latest status lines, which can be 10 s old.
#
#   scripts/measure-cpu.sh [seconds]
set -euo pipefail
cd "$(dirname "$0")/.."
SECONDS_TO_MEASURE="${1:-60}"
LOG="$HOME/Library/Logs/HolyBlockerDaemonDev/try-image.log"

cpu_seconds() {
    ps -axo time=,command= | awk -v pattern="$1" '$0 ~ pattern {
        n = split($1, part, ":"); total = 0
        for (i = 1; i <= n; i++) total = total * 60 + part[i]
        sum += total
    } END { printf "%.2f", sum }'
}

# The last number in the latest match of $1 in the log, then the one before it if there are two.
latest() {
    pgrep -f 'holy-blocker-macd agent --try-image' >/dev/null || return 0
    { grep -o "$1" "$LOG" || true; } | tail -n 1 | { grep -oE '[0-9]+' || true; } | tr '\n' ' '
}

frames() { latest '([0-9]* complete'; }
work() { latest 'total passes [0-9]* in [0-9]* scans'; }

NAMES=(daemon WindowServer replayd)
PATTERNS=('holy-blocker-macd agent' 'SkyLight.framework.*/WindowServer' '/usr/libexec/replayd')
before=()
for pattern in "${PATTERNS[@]}"; do before+=("$(cpu_seconds "$pattern")"); done
frames_before="$(frames)"
read -r passes_before scans_before <<<"$(work)"
sleep "$SECONDS_TO_MEASURE"
for i in "${!NAMES[@]}"; do
    awk -v name="${NAMES[$i]}" -v a="${before[$i]}" -v b="$(cpu_seconds "${PATTERNS[$i]}")" \
        -v s="$SECONDS_TO_MEASURE" 'BEGIN { printf "%-13s %5.1f%% of one core\n", name, 100 * (b - a) / s }'
done
frames_after="$(frames)"
read -r passes_after scans_after <<<"$(work)"
if [[ -n "$frames_before" && -n "$frames_after" ]]; then
    awk -v a="$frames_before" -v b="$frames_after" -v s="$SECONDS_TO_MEASURE" \
        'BEGIN { printf "frames        %5.1f per second\n", (b - a) / s }'
fi
if [[ -n "${scans_before:-}" && -n "${scans_after:-}" ]]; then
    awk -v p="$((passes_after - passes_before))" -v n="$((scans_after - scans_before))" \
        -v s="$SECONDS_TO_MEASURE" \
        'BEGIN { printf "passes        %5.1f per second\nscans         %5.1f per second\n", p / s, n / s }'
fi
