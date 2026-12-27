#!/bin/bash
# CPU used by the daemon, the window server and the capture service over an interval, from the
# difference in each process's accumulated CPU time. Also the complete frames the daemon was
# delivered per second, if try-image.sh is running it. That figure is rough: the count comes from
# the latest status line, which can be 10 s old.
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

frames() {
    pgrep -f 'holy-blocker-macd agent --try-image' >/dev/null || return 0
    grep -o '([0-9]* complete' "$LOG" | tail -n 1 | tr -dc '0-9'
}

NAMES=(daemon WindowServer replayd)
PATTERNS=('holy-blocker-macd agent' 'SkyLight.framework.*/WindowServer' '/usr/libexec/replayd')
before=()
for pattern in "${PATTERNS[@]}"; do before+=("$(cpu_seconds "$pattern")"); done
frames_before="$(frames)"
sleep "$SECONDS_TO_MEASURE"
for i in "${!NAMES[@]}"; do
    awk -v name="${NAMES[$i]}" -v a="${before[$i]}" -v b="$(cpu_seconds "${PATTERNS[$i]}")" \
        -v s="$SECONDS_TO_MEASURE" 'BEGIN { printf "%-13s %5.1f%% of one core\n", name, 100 * (b - a) / s }'
done
frames_after="$(frames)"
if [[ -n "$frames_before" && -n "$frames_after" ]]; then
    awk -v a="$frames_before" -v b="$frames_after" -v s="$SECONDS_TO_MEASURE" \
        'BEGIN { printf "frames        %5.1f per second\n", (b - a) / s }'
fi
