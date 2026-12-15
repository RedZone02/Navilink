#!/bin/sh
# the cable speed test (1.10) against the Navigon program, simulated on a pseudo terminal
# (the numbers say nothing here: only that it measures and the Navigon confirms the pictures)
set -e
cd "$(dirname "$0")"
D=$(mktemp -d)
mkdir "$D/fs"
printf '#waitfor tm=\n#wait 6000\n' > "$D/script.txt"
./devsim "$D/link.txt" "$D/fs" < "$D/script.txt" > "$D/dev.out" 2>&1 &
DEV=$!
i=0; while [ ! -s "$D/link.txt" ] && [ $i -lt 30 ]; do sleep 0.1; i=$((i+1)); done
PYTHONPATH=../pc timeout 40 python3 -m navilink --speedtest 1 --port "$(cat "$D/link.txt")" --no-log > "$D/pc.out" 2>&1 || {
    echo "FAILED"; cat "$D/pc.out"; exit 1; }
wait $DEV || { echo "device side FAILED"; tail -5 "$D/dev.out"; exit 1; }
n=$(grep -c 'batches of' "$D/pc.out")
grep -q 'Best: ' "$D/pc.out" && [ "$n" = 3 ] && ! grep -q 'sent again' "$D/pc.out" || { echo "FAILED"; cat "$D/pc.out"; exit 1; }
echo ok
