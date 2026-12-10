#!/bin/sh
# Makes NaviLink-Setup.exe (Windows) with NSIS, on Linux or Windows:
#   sh installer/build.sh [OUT.exe]        (needs makensis: apt install nsis)
# Everything goes inside: the pc folder's program, the README and the
# Navigon program. Run from the NaviLink folder (the one with README.txt).
set -e
TOP=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$TOP/NaviLink-Setup.exe}
VERSION=$(cat "$TOP/pc/navilink/common.py" | sed -n "s/^VERSION = '\(.*\)'/\1/p" | head -1)
[ -n "$VERSION" ] || { echo 'no VERSION found in pc/navilink/common.py'; exit 1; }
VIVERSION=$(echo "$VERSION.0.0.0" | cut -d. -f1-4)
makensis -V2 -DVERSION="$VERSION" -DVIVERSION="$VIVERSION" -DTOP="$TOP" -DOUT="$OUT" "$TOP/installer/navilink.nsi"
echo "NaviLink-Setup.exe $VERSION: $OUT"
