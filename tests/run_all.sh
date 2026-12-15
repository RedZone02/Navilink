#!/bin/sh
# every test of NaviLink 1.4 that runs on Linux
set -e
cd "$(dirname "$0")"
./shots.sh > /dev/null && echo "screens: drawn into shots/"
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -Wall -Wextra -Wno-sign-conversion -Wno-unused-parameter \
    -o screens screens.c mockwin.c
rm -rf chk && mkdir chk && ./screens device_checks.txt chk | tail -1 | sed 's/^/device checks: /'
# 1.5: buttons, power and the sound output, with pictures drawn by the PC program itself
python3 mkbuttons.py bscript.txt btest.txt > /dev/null
{ cat bscript.txt buttons_checks_1.txt bscript.txt.page2 buttons_checks_2.txt; } > bchk.txt
./screens bchk.txt chk | tail -1 | sed 's/^/buttons and power: /'
# 1.6: the screen around the link, in every state
./screens link_checks.txt chk | tail -1 | sed 's/^/link screens: /'
./screens hub_checks.txt chk | tail -1 | sed "s/^/PC hub screen: /"
./screens menu_checks.txt chk | tail -1 | sed "s/^/menu and its pages: /"
./screens setup_checks.txt chk | tail -1 | sed "s/^/menu settings: /"
./screens game_checks.txt chk | tail -1 | sed "s/^/game mode and messages: /"
python3 make_face_checks.py && ./screens face_checks.txt chk | tail -1 | sed "s/^/pictures of the senders: /"
python3 make_v24_checks.py && ./screens v24_checks.txt chk | tail -1 | sed "s/^/OBS, menu of eleven, graphs: /"
python3 make_v25_checks.py && ./screens v25_checks.txt chk | tail -1 | sed "s/^/Tarkov map: /"
python3 make_v26_checks.py && ./screens v26_checks.txt chk | tail -1 | sed "s/^/Tasks: /"
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
    -fno-omit-frame-pointer -Wall -Wno-unused-parameter -Wno-unused-function -o fuzz fuzz.c mockwin.c
mkdir -p fuzzfs
for s in $(seq 1 ${FUZZ_SEEDS:-40}); do ./fuzz $s 2500 fuzzfs > fuzzfs/out.txt 2>&1 || { cat fuzzfs/out.txt; exit 1; }; done
echo "fuzz: ${FUZZ_SEEDS:-40} seeds clean"
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
    -Wall -Wno-unused-parameter -Wno-unused-function -o unplug unplug.c mockwin.c
for s in quiet unplug; do
    rm -rf up_$s && mkdir up_$s && ./unplug up_$s $s > up_$s/out.txt 2>&1 || { cat up_$s/out.txt; exit 1; }
done
echo "unplugging: ok"
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
    -Wall -Wno-unused-parameter -Wno-unused-function -o serialno serialno.c mockwin.c
rm -rf sn && mkdir sn && ./serialno sn | tail -1 | sed 's/^/USB serial number: /'
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -Wall -Wno-unused-parameter -Wno-unused-function -pthread \
    -o guardsim guardsim.c mockwin.c
rm -rf gs && mkdir gs && ./guardsim ${GUARD_RUNS:-4} gs | tail -1 | sed 's/^/guard against the menu program: /'
python3 test_modes.py 2>&1 | tail -1 | sed 's/^/PC tests: /'
python3 test_wire.py 2>&1 | tail -1 | sed 's/^/what the PC sends: /'
./e2e.sh | tail -1 | sed 's/^/end to end: /'
./speedtest.sh | tail -1 | sed "s/^/cable speed test: /"
# the tray app: needs tkinter, pystray, pillow and a virtual display (xvfb-run, stalonetray)
TP=${TRAY_PYTHON:-python3}
if $TP -c "import importlib.util as u, sys; sys.exit(not all(u.find_spec(m) for m in ('tkinter', 'pystray', 'PIL')))" 2>/dev/null && command -v xvfb-run >/dev/null; then
    rm -rf trayout && mkdir trayout
    xvfb-run -a -s "-screen 0 1280x800x24" sh -c 'stalonetray >/dev/null 2>&1 & sleep 1;
        NAVILINK_WANT_ICON=1 PYSTRAY_BACKEND=xorg '"$TP"' test_tray.py trayout' | tail -1 | sed 's/^/tray app: /'
    rm -rf setupout && mkdir setupout
    xvfb-run -a -s "-screen 0 1280x800x24" $TP test_setup.py setupout 2>&1 | tail -1 | sed 's/^/installer: /'
else
    echo "tray app and installer: not tested here (tkinter, pystray, pillow or xvfb-run missing)"
fi
# 2.5: NaviLink.exe (the program Windows starts) made again from its source gives the same file
if command -v x86_64-w64-mingw32-gcc >/dev/null; then
    cp ../installer/launcher/NaviLink.exe /tmp/navilink_launcher_shipped.exe
    sh ../installer/launcher/build.sh >/dev/null && cmp -s ../installer/launcher/NaviLink.exe /tmp/navilink_launcher_shipped.exe \
        && echo "NaviLink.exe: the same when made again" || echo "NaviLink.exe: FAILED (not the same when made again)"
fi
# the installer, NaviLink-Setup.exe (needs makensis: apt install nsis)
if command -v makensis >/dev/null; then
    sh ../installer/build.sh "$PWD/NaviLink-Setup-test.exe" >/dev/null && echo "NaviLink-Setup.exe: made" || echo "NaviLink-Setup.exe: FAILED"
else
    echo "NaviLink-Setup.exe: not made here (makensis missing)"
fi
