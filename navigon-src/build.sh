#!/bin/sh
# Builds navilink.exe for Windows CE (ARM) with the cegcc toolchain.
# Toolchain used: arm-mingw32ce-gcc 9.3.0 from
#   https://github.com/brain-hackers/cegcc-build/releases (2022-10-26)
# No C runtime is linked; the program imports only basic coredll functions.
set -e
cd "$(dirname "$0")"
arm-mingw32ce-gcc -Os -Wall -Wextra -Wshadow -Wconversion -Wno-sign-conversion \
    -nostartfiles -nostdlib -e WinMainCRTStartup \
    -o navilink.exe navilink.c -lcoredll -lgcc
arm-mingw32ce-strip navilink.exe
