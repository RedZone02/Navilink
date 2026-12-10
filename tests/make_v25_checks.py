"""2.5: makes v25_checks.txt - the Tarkov map: the MAP button of the Game screen, the map, its buttons"""
import os
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink import main as n  # noqa: E402
from make_face_checks import pictures  # noqa: E402


class Out(object):
    def note(self, *a):
        pass
    event = state = note


folder = tempfile.mkdtemp()
t = n.DemoTarkov(Out(), os.path.join(folder, 'settings.txt'), folder, clock=lambda: 1000.0)
painter = n.Painter(Out(), plain=True)
t.step(1000.0)                                   # Customs loads: no screenshot yet
waiting = t.lines(1000.0)['J']
waiting_z = t.lines(1000.0)['Z']
waiting_pics = pictures(list(t.tiles(painter).values()))
t.step(1016.0)                                   # the first screenshot
shown = t.lines(1016.0)['J']
shown_z = t.lines(1016.0)['Z']
shown_f = t.lines(1016.0)['F']
shown_pics = pictures(list(t.tiles(painter).values()))
t.command(2)                                     # the next one done (as the Navigon's button asks)
t.on_shot({'x': 66.0, 'y': 1.0, 'z': -57.0, 'yaw': 30.0}, 1031.0)
done = t.lines(1031.0)['J']
moved = None
done_pics = pictures(list(t.tiles(painter).values()))

lines = ['# 2.5: the Tarkov map (made by make_v25_checks.py)', '#connected 1', '#tick 100',
         'G 34 48 3300 28 61 62 24 52 53 80 7 40 1200 80 1 144 0 1180 1000 1 1 0 0',
         'N cpu|gpu|board|disk|EscapeFromTarkov',
         '#view 9', '#tick 100', '#shot chk/game_nomap.ppm',
         '# the PC says a map is coming: MAP on the Game screen; it opens by itself',
         'J 1 0 4 -1 0 0 1||', '#tick 100', '#shot chk/game_map_button.ppm',
         waiting, waiting_z, '#tick 100', '#screen 24'] + waiting_pics + [
         '#tick 100', '#shot chk/tmap_waiting.ppm',
         '# the first screenshot: your place, the route; zoom in, the next objective done'] + [shown, shown_z, shown_f] + shown_pics + [
         '#tick 100', '#shot chk/tmap_route.ppm',
         '#down 244 248', '#up 244 248', '#expect C tk 1', '#tx',
         '#down 312 238', '#up 312 238', '#expect C tk 2', '#tx', done] + done_pics + [
         '#tick 100', '#shot chk/tmap_done.ppm',
         '#down 378 238', '#up 378 238', '#expect C tk 3', '#tx',
         '# the extract chosen on the Navigon: the list, then the second scav one',
         '#down 438 238', '#up 438 238', '#tick 100', '#shot chk/tmap_extracts.ppm',
         '#down 390 108', '#up 390 108', '#expect C tk 4 5', '#tx', '#tick 100', '#screen 24',
         '# the map, when the game\'s log gives the wrong one: Map, then the fifth in the list',
         '#down 230 30', '#up 230 30', '#tick 100', '#shot chk/tmap_maps.ppm',
         '#down 240 108', '#up 240 108', '#expect C tk 5 4', '#tx', '#tick 100', '#screen 24',
         '# back to the Game screen, and to the map with its button',
         '#down 40 30', '#up 40 30', '#tick 100', '#screen 9', '#down 360 40', '#up 360 40', '#tick 100',
         '#screen 24', '#shot chk/tmap_again.ppm']
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'v25_checks.txt'), 'w').write('\n'.join(lines) + '\n')
