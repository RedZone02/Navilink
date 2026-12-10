#!/usr/bin/env python3
"""
Script lines for ./screens with the Buttons, Power and mixer-output screens
of 1.5, drawn by the PC program itself (pc/navilink: ButtonPanel,
ButtonPainter, Panels), so that the pictures are exactly what it sends.
  python3 mkbuttons.py OUT.txt BUTTONS-FILE
"""
import base64
import os
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink import main as nl   # noqa: E402


class Quiet(object):
    def __getattr__(self, name):
        return lambda *a, **k: None


_id = [500]


def picture(tile):
    _id[0] += 1
    pid = _id[0]
    out = ['I %d %s %s' % (pid, tile.head, tile.words)]
    crc = 0
    for y, data in tile.rows:
        out.append('R %d %d %s' % (pid, y, base64.b64encode(data).decode()))
        crc = zlib.crc32(bytes((y & 255, y >> 8)) + data, crc) & 0xFFFFFFFF
    out.append('Q %d %d %08x' % (pid, len(tile.rows), crc))
    return out


def main():
    target, path = sys.argv[1], sys.argv[2]
    out = Quiet()
    mixer = nl.Mixer(out, nl.DemoMixerBackend)
    buttons = nl.ButtonPanel(out, path, mixer, runner=lambda b: None)
    panels = nl.Panels(out, None, mixer, None, None, plain=True, buttons=buttons,
                       power=nl.Power(out, nl.power_mask('lock, sleep, restart, shutdown')))
    lines = []
    panels.update()
    lines.append(panels.lines['B'])
    lines += picture(panels.tiles['p5'])
    lines.append(panels.lines['P'])
    mixer.output = 'Headphones (USB Audio)'
    panels.update_output(mixer.output)
    lines += picture(panels.tiles['p6'])
    # page 2
    buttons.set_page(1)
    panels.update()
    page2 = [panels.lines['B']] + picture(panels.tiles['p5'])
    with open(target, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    with open(target + '.page2', 'w') as f:
        f.write('\n'.join(page2) + '\n')
    print('buttons: %d, pages %d' % (len(buttons.buttons), buttons.pages))


main()
