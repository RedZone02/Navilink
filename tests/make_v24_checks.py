"""2.4: makes v24_checks.txt - the OBS screen, the menu with eleven modes, the PC's graphs"""
import os
import random
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink.hub import History  # noqa: E402
from navilink import main as n  # noqa: E402
from make_face_checks import pictures  # noqa: E402


class Out(object):
    def note(self, *a):
        pass
    event = state = note


class Music(object):
    summary = {'player': {'title': 'Night Drive', 'artist': 'Example Artist', 'album': ''}}

    def timeline(self):
        return (6.2, 200.0, 1000.0, False)      # paused at 6.2 s: the third line is sung


ly = n.Lyrics(Out(), Music(), n.demo_fetch)
ly.cache[('Night Drive', 'Example Artist', '')] = n.demo_fetch('', '', '', 0)
ly.step(1000.0)
lyric_pictures = '\n'.join(pictures(list(ly.tiles(n.Painter(Out(), plain=True)).values())))
lyric_line = ly.lines(1000.0)['U']

h = History()
random.seed(3)
for i in range(150):
    g = 1 if 60 < i < 130 else 0
    h.add({'ct': 44 + g * 22 + random.uniform(-2, 2), 'cl': 12 + g * 55 + random.uniform(-6, 6), 'gt': 50 + g * 15,
           'gl': 20 + g * 60, 'crpm': 900 + g * 600, 'grpm': 1000 + g * 400 if i > 20 else None}, i * 10.0)
lines = '''# 2.4 (made by make_v24_checks.py)
#connected 1
#tick 100
# OBS: waiting, not open, recording; a tap on a scene, a short and a long press on the stream
#view 11
#tick 100
#shot chk/obs_wait.ppm
V 0 0 0 0 0 -1 -1 0
#tick 100
#shot chk/obs_closed.ppm
V 2 1 767 0 0 1 0 4|Game|Just chatting|Be right back|Starting soon
#tick 100
#shot chk/obs_rec.ppm
#down 160 230
#up 160 230
#expect C ob 3 1
#tx
#down 240 120
#up 240 120
#tx
#down 240 120
#tick 900
#up 240 120
#expect C ob 1
#tx
#down 400 120
#up 400 120
#expect C ob 2
#tx
# the menu: eleven modes, OBS on page 2; the settings screen 6 x 2
#menu
#tick 100
#menupage 1
#tick 100
#shot chk/menu_p2.ppm
#down 230 254
#up 230 254
#tick 100
#down 280 150
#up 280 150
#tick 100
#shot chk/setup11.ppm
#down 423 36
#up 423 36
#tick 100
# the PC screen: a tap on CPU opens its graph; Fans, 10 minutes; back
#restart
#tick 100
G 34 48 3300 28 61 62 24 52 53 80 7 40 1200 80 0 0 0 1180 1000 1 1 0 0
#tick 100
#view 8
#tick 100
#down 60 100
#up 60 100
#tick 100
#screen 22
#expect C gr 0 30
#tx
%s
#tick 100
#shot chk/graph_cpu.ppm
#down 60 230
#up 60 230
#down 360 40
#up 360 40
#expect C gr 2 10
#tx
%s
#tick 100
#shot chk/graph_fans.ppm
#down 30 40
#up 30 40
#tick 100
#screen 8
# the music screen: a tap on the cover opens the words of the song; the small cover goes back
#view 1
#tick 100
#down 80 80
#up 80 80
#tick 100
#screen 23
%s
%s
#tick 100
#shot chk/lyrics.ppm
#down 340 244
#expect K
#up 340 244
#tx
#down 30 30
#up 30 30
#tick 100
#screen 1
''' % (h.line(0, 30), h.line(2, 10), lyric_line, lyric_pictures)
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'v24_checks.txt'), 'w').write(lines)
