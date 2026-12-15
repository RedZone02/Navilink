#!/bin/sh
# builds ./screens and draws every screen into shots/
set -e
cd "$(dirname "$0")"
gcc -m32 -fshort-wchar -DNL_MOCK -I. -O1 -g -Wall -Wextra -Wshadow -Wconversion -Wno-sign-conversion \
    -Wno-unused-parameter -o screens screens.c mockwin.c
mkdir -p shots mockfs
python3 mkscript.py demo.txt
cat >> demo.txt <<'X'
#tick 100
#view 4
#down 340 110
#up 340 110
#tick 63000
#menu
#shot shots/menu.ppm
#view 2
#shot shots/discord.ppm
#view 3
#shot shots/mixer.ppm
#view 4
#shot shots/focus.ppm
#view 5
#shot shots/clock.ppm
#view 1
#shot shots/music.ppm
X
./screens demo.txt mockfs
python3 - <<'X'
from PIL import Image
names = ['menu', 'discord', 'mixer', 'focus', 'clock', 'music']
sheet = Image.new('RGB', (480 * 2 + 30, 272 * 3 + 40), (60, 60, 60))
for i, n in enumerate(names):
    im = Image.open('shots/%s.ppm' % n)
    im.save('shots/%s.png' % n)
    sheet.paste(im, (10 + (i % 2) * 490, 10 + (i // 2) * 282))
sheet.save('shots/sheet.png')
X
