#!/bin/sh
# end-to-end: the Navigon program (simulated on a pseudo terminal) with the real PC program in demo mode
set -e
cd "$(dirname "$0")"
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -Wall -Wextra -Wno-sign-conversion -Wno-unused-parameter \
    -o devsim devsim.c mockwin.c
rm -rf e2e/fs e2e/*.ppm e2e/buttons.txt
mkdir -p e2e/fs
./devsim e2e/link.txt e2e/fs < "${1:-e2e/script.txt}" > e2e/dev.out 2>&1 &
DEV=$!
sleep 0.5
PYTHONPATH=../pc timeout 130 python3 -m navilink --demo --port "$(cat e2e/link.txt)" --plain-text --no-log \
    --max-seconds 100 --settings e2e/settings.txt --buttons e2e/buttons.txt > e2e/pc.out 2>&1 &
PC=$!
wait $DEV || { echo "device side FAILED"; cat e2e/dev.out; kill $PC 2>/dev/null; exit 1; }
kill $PC 2>/dev/null || true
# what the PC did with the taps of 1.5
for said in 'Demo: a button would run calc.exe' 'Demo: the PC would now lock' 'Sound output: Headphones' \
           'Fan boost: CPU fan at full speed for 30 s.' 'Fan boost: CPU fan back to automatic (stopped on the Navigon)' \
           'Menu of the Navigon: Music, Discord, Messages, Mixer, Focus timer, Clock, Buttons, Power, PC, Game, OBS.'; do
    grep -q "$said" e2e/pc.out || { echo "PC side FAILED: \"$said\" missing"; cat e2e/pc.out; exit 1; }
done
cat e2e/dev.out
