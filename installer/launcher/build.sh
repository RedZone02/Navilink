#!/bin/sh
# NaviLink.exe, the program Windows starts (see launcher.c); needs mingw-w64 (x86_64)
set -e
cd "$(dirname "$0")"
x86_64-w64-mingw32-windres launcher.rc -O coff -o launcher.res
x86_64-w64-mingw32-gcc -municode -mwindows -O2 -s -Wall -Wextra -Wl,--no-insert-timestamp -o NaviLink.exe launcher.c launcher.res -lshell32
echo "NaviLink.exe: $(wc -c < NaviLink.exe) bytes"
