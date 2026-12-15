#!/usr/bin/env python3
"""
Draws the symbols, digits and labels of the screens and writes
them as C tables (src/np_assets.h). The program on the Navigon has no
fonts or drawing functions of its own for these: it only copies the
tables to the screen.

Every table is a picture with 4 bits per pixel (0 = nothing, 15 = full),
two pixels per byte, the left one in the upper half; each line starts on a
new byte. The colour is chosen by the program.

Needs Pillow and the DejaVu fonts. Run:  python3 gen_assets.py [preview.png]
"""
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont

REG = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
SS = 8                      # shapes are drawn this many times larger and scaled down

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'np_assets.h')

# the symbols, as drawn in the design (24 x 24 units each)
ICONS = {
    'prev': (30, ['M5 5h2.6v14H5z', 'M19.5 5v14L8.6 12z'], []),
    'pause': (30, ['M6.5 4.5h3.8v15H6.5z', 'M13.7 4.5h3.8v15h-3.8z'], []),
    'play': (30, ['M7.5 4.5v15l12-7.5z'], []),
    'next': (30, ['M4.5 5v14l10.9-7z', 'M16.4 5H19v14h-2.6z'], []),
    'vdn': (34, ['M2.5 9.5h3.6l4.9-4v13l-4.9-4H2.5z', 'M14.5 11h7v2h-7z'], []),
    'mute': (34, ['M2.5 9.5h3.6l4.9-4v13l-4.9-4H2.5z',
                  ('M15.2 8.8 18 11.6l2.8-2.8 1.4 1.4-2.8 2.8 2.8 2.8-1.4 1.4-2.8-2.8-2.8 2.8-1.4-1.4 '
                   '2.8-2.8-2.8-2.8z', (0, -1))], []),
    'vup': (34, ['M2.5 9.5h3.6l4.9-4v13l-4.9-4H2.5z',
                 'M14.5 11h2.5V8.5h2V11h2.5v2H19v2.5h-2V13h-2.5z'], []),
    'note': (66, ['M8.6 6.5h1.5v11h-1.5z', 'M17.6 4.5h1.5v11h-1.5z', 'M8.6 6.5l10.5-2v3l-10.5 2z'],
             [(7.5, 17.5, 2.6), (16.5, 15.5, 2.6)]),
}

TOKEN = re.compile(r'[MmLlHhVvZz]|-?\d*\.?\d+')


def path_points(d):
    """the corner points of a path made of straight lines"""
    toks = TOKEN.findall(d)
    pts = []
    x = y = 0.0
    cmd = None
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in 'Zz':
                continue
        if cmd in 'Mm':
            dx, dy = float(toks[i]), float(toks[i + 1])
            i += 2
            x, y = (dx, dy) if cmd == 'M' else (x + dx, y + dy)
            cmd = 'L' if cmd == 'M' else 'l'       # further pairs are lines
        elif cmd in 'Ll':
            dx, dy = float(toks[i]), float(toks[i + 1])
            i += 2
            x, y = (dx, dy) if cmd == 'L' else (x + dx, y + dy)
        elif cmd in 'Hh':
            v = float(toks[i])
            i += 1
            x = v if cmd == 'H' else x + v
        elif cmd in 'Vv':
            v = float(toks[i])
            i += 1
            y = v if cmd == 'V' else y + v
        else:
            raise ValueError('path command %r' % cmd)
        pts.append((x, y))
    return pts


def draw_icon(size, paths, circles):
    big = size * SS
    img = Image.new('L', (big, big), 0)
    d = ImageDraw.Draw(img)
    k = big / 24.0
    for p in paths:
        shift = (0, 0)
        if isinstance(p, tuple):
            p, shift = p
        pts = [((x + shift[0]) * k, (y + shift[1]) * k) for x, y in path_points(p)]
        d.polygon(pts, fill=255)
    for cx, cy, r in circles:
        d.ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k], fill=255)
    return img.resize((size, size), Image.BOX)


def baseline(font, box):
    asc, desc = font.getmetrics()
    return int(round((box - (asc + desc)) / 2.0 + asc))


def draw_text(text, font, box, width=None, base=None):
    """text in a line box of the given height, at its natural width"""
    if width is None:
        width = max(int(round(font.getlength(text))), 1)
    img = Image.new('L', (width, box), 0)
    ImageDraw.Draw(img).text((0, baseline(font, box) if base is None else base), text, font=font,
                             fill=255, anchor='ls')
    return img


def pack(img):
    """4 bits per pixel, lines byte aligned"""
    w, h = img.size
    px = img.load()
    out = bytearray()
    for y in range(h):
        for x in range(0, w, 2):
            a = (px[x, y] * 15 + 127) // 255
            b = (px[x + 1, y] * 15 + 127) // 255 if x + 1 < w else 0
            out.append((a << 4) | b)
    return bytes(out)


def c_bytes(name, data):
    lines = ['static const BYTE %s[%d] = {' % (name, len(data))]
    for i in range(0, len(data), 20):
        lines.append('    ' + ','.join('%d' % b for b in data[i:i + 20]) + ',')
    lines.append('};')
    return '\n'.join(lines)


# --------------------------------------------------------------------------
# NaviLink 1.3: the menu and the screens of the other modes
# --------------------------------------------------------------------------

class Pen(object):
    """draws on a picture of size x size pixels in units of a 24 x 24 grid, SS times larger"""

    def __init__(self, size):
        self.size = size
        self.k = size * SS / 24.0
        self.img = Image.new('L', (size * SS, size * SS), 0)
        self.d = ImageDraw.Draw(self.img)

    def p(self, x, y):
        return (x * self.k, y * self.k)

    def poly(self, pts, fill=255):
        self.d.polygon([self.p(x, y) for x, y in pts], fill=fill)

    def rect(self, x0, y0, x1, y1, r=0.0, fill=255):
        self.d.rounded_rectangle([self.p(x0, y0), self.p(x1, y1)], radius=r * self.k, fill=fill)

    def disc(self, cx, cy, r, fill=255):
        self.d.ellipse([self.p(cx - r, cy - r), self.p(cx + r, cy + r)], fill=fill)

    def ring(self, cx, cy, r, w, fill=255):
        self.d.ellipse([self.p(cx - r, cy - r), self.p(cx + r, cy + r)], outline=fill, width=max(int(w * self.k), 1))

    def arc(self, cx, cy, r, w, a0, a1, fill=255):
        """arc of a circle; angles in degrees, 0 = right, clockwise (as Pillow draws them)"""
        box = [self.p(cx - r, cy - r), self.p(cx + r, cy + r)]
        width = max(int(w * self.k), 1)
        if a1 > 360:
            self.d.arc(box, a0, 360, fill=fill, width=width)
            a0, a1 = 0, a1 - 360
        self.d.arc(box, a0, a1, fill=fill, width=width)

    def line(self, pts, w, fill=255, round_ends=True):
        pp = [self.p(x, y) for x, y in pts]
        self.d.line(pp, fill=fill, width=max(int(w * self.k), 1), joint='curve')
        if round_ends:
            for x, y in (pts[0], pts[-1]):
                self.disc(x, y, w / 2.0, fill)

    def done(self):
        return self.img.resize((self.size, self.size), Image.BOX)


def i_grid(size):
    g = Pen(size)
    for x in (3, 13):
        for y in (3, 13):
            g.rect(x, y, x + 8, y + 8, 2)
    return g.done()


def i_keypad(size):
    """the Buttons mode: six keys"""
    g = Pen(size)
    for x in (1.5, 9, 16.5):
        for y in (4.5, 13):
            g.rect(x, y, x + 6, y + 6.5, 1.6)
    return g.done()


def i_exit(size):
    """Close: a door frame and an arrow out of it"""
    g = Pen(size)
    g.line([(13, 4), (5, 4), (5, 20), (13, 20)], 2.2)
    g.line([(10, 12), (21, 12)], 2.2)
    g.line([(17.5, 8), (21.5, 12), (17.5, 16)], 2.2)
    return g.done()


def i_lock(size):
    g = Pen(size)
    g.arc(12, 9.5, 5.2, 2.3, 180, 360)
    g.line([(6.8, 9.5), (6.8, 11)], 2.3)
    g.line([(17.2, 9.5), (17.2, 11)], 2.3)
    g.rect(4, 10.5, 20, 21.5, 2.4)
    g.disc(12, 15.2, 1.8, fill=0)
    g.line([(12, 15.5), (12, 18)], 1.6, fill=0)
    return g.done()


def i_sleep(size):
    g = Pen(size)
    g.disc(11, 13, 8.5)
    g.disc(16, 8.5, 7.6, fill=0)
    return g.done()


def i_restart(size):
    g = Pen(size)
    g.arc(12, 12.5, 8, 2.4, 300, 590)
    g.poly([(14.2, 1.2), (20.6, 5.0), (14.4, 9.6)])
    return g.done()


def i_note(size):
    return draw_icon(size, *ICONS['note'][1:])


def i_headset(size):
    g = Pen(size)
    g.arc(12, 13, 8.5, 2.2, 180, 360)
    g.line([(3.5, 13), (3.5, 15)], 2.2)
    g.line([(20.5, 13), (20.5, 15)], 2.2)
    g.rect(2.2, 13, 7.6, 21, 2)
    g.rect(16.4, 13, 21.8, 21, 2)
    return g.done()


def i_sliders(size):
    g = Pen(size)
    for x, knob in ((5, 15), (12, 8), (19, 13)):
        g.line([(x, 3), (x, 21)], 2.0)
        g.disc(x, knob, 3.2, 0)
        g.ring(x, knob, 2.6, 2.0)
    return g.done()


def i_stopwatch(size):
    g = Pen(size)
    g.ring(12, 13.5, 8.2, 2.2)
    g.rect(9.5, 1.5, 14.5, 3.6, 0.8)
    g.line([(12, 3.5), (12, 5.2)], 2.0, round_ends=False)
    g.line([(12, 13.5), (15.2, 9.6)], 2.2)
    g.line([(19.2, 5.6), (20.6, 4.2)], 2.0)
    return g.done()


def i_clock(size):
    g = Pen(size)
    g.ring(12, 12, 9.5, 2.2)
    g.line([(12, 12), (12, 6.5)], 2.2)
    g.line([(12, 12), (16, 14.5)], 2.2)
    return g.done()


def i_power(size):
    g = Pen(size)
    g.arc(12, 13, 8.5, 2.4, 300, 600)       # open at the top
    g.d.rectangle([g.p(9.6, 0), g.p(14.4, 7)], fill=0)
    g.line([(12, 2.5), (12, 11.5)], 2.4)
    return g.done()


def i_chip(size):
    """2.0, the PC mode: a processor with its pins"""
    g = Pen(size)
    g.rect(5, 5, 19, 19, 2.2)
    g.rect(7.4, 7.4, 16.6, 16.6, 1.0, fill=0)
    g.rect(9.6, 9.6, 14.4, 14.4, 0.8)
    for t in (8.5, 12, 15.5):
        g.line([(t, 1.5), (t, 4.5)], 1.6)
        g.line([(t, 19.5), (t, 22.5)], 1.6)
        g.line([(1.5, t), (4.5, t)], 1.6)
        g.line([(19.5, t), (22.5, t)], 1.6)
    return g.done()


def i_gamepad(size):
    """2.3: game mode: a game pad"""
    g = Pen(size)
    g.poly([(5.2, 7.5), (18.8, 7.5), (21.6, 15.5), (20.6, 18.6), (18, 18.6), (15.6, 15.4), (8.4, 15.4),
            (6, 18.6), (3.4, 18.6), (2.4, 15.5)])
    g.rect(6.4, 10.3, 10.6, 11.9, 0, fill=0)
    g.rect(7.7, 9, 9.3, 13.2, 0, fill=0)
    g.disc(15.6, 10.2, 1.05, fill=0)
    g.disc(17.6, 12.4, 1.05, fill=0)
    return g.done()


def i_chat(size):
    """2.3: messages: a speech bubble with lines"""
    g = Pen(size)
    g.poly([(3, 5), (21, 5), (21, 16.5), (10.5, 16.5), (6, 20.5), (6.6, 16.5), (3, 16.5)])
    g.rect(6.3, 8.6, 17.7, 10.2, 0, fill=0)
    g.rect(6.3, 11.8, 14.2, 13.4, 0, fill=0)
    return g.done()


def i_rec(size):
    """2.4: OBS: a record button, a dot in a ring"""
    g = Pen(size)
    g.ring(12, 12, 9.6, 2.2)
    g.disc(12, 12, 4.6)
    return g.done()


def i_tasks(size):
    """2.6: Tasks: a window with a list of three rows"""
    g = Pen(size)
    g.rect(2.5, 3.5, 21.5, 20.5, 2.6)
    g.rect(4.6, 7.6, 19.4, 18.4, 1.0, fill=0)
    for y in (9.4, 12.6, 15.8):
        g.rect(6.4, y, 8.4, y + 1.7, 0.4)
        g.rect(10.0, y, 17.6, y + 1.7, 0.4)
    return g.done()


def i_gear(size):
    """2.2: settings: a wheel with eight teeth"""
    import math
    g = Pen(size)
    pts = []
    for i in range(16):
        a = math.pi * 2 * i / 16 - math.pi / 16
        r = 10.6 if i % 2 == 0 else 7.6
        for da in (-0.13, 0.13):
            pts.append((12 + r * math.cos(a + da), 12 + r * math.sin(a + da)))
    g.poly(pts)
    g.disc(12, 12, 3.4, fill=0)
    return g.done()


def _mic(g):
    g.rect(8.8, 2.5, 15.2, 14.5, 3.2)
    g.arc(12, 10.5, 6.6, 2.0, 0, 180)
    g.line([(12, 17.2), (12, 21)], 2.0)
    g.line([(8.5, 21.2), (15.5, 21.2)], 2.0)


def _slash(g, w=2.4):
    g.line([(3.6, 3.6), (20.4, 20.4)], w + 2.6, fill=0)
    g.line([(4.2, 4.2), (19.8, 19.8)], w)


def i_mic(size, off=False):
    g = Pen(size)
    _mic(g)
    if off:
        _slash(g)
    return g.done()


def _phones(g):
    g.arc(12, 13.5, 8.6, 2.2, 180, 360)
    g.line([(3.4, 13.5), (3.4, 15)], 2.2)
    g.line([(20.6, 13.5), (20.6, 15)], 2.2)
    g.rect(2.2, 13.5, 7.4, 21.5, 2)
    g.rect(16.6, 13.5, 21.8, 21.5, 2)


def i_phones(size, off=False):
    g = Pen(size)
    _phones(g)
    if off:
        _slash(g)
    return g.done()


def i_hangup(size):
    g = Pen(size)
    # a receiver lying on its back
    g.arc(12, 17, 10, 3.6, 200, 340)
    g.rect(1.5, 12.5, 7.5, 17.8, 2.2)
    g.rect(16.5, 12.5, 22.5, 17.8, 2.2)
    return g.done()


def i_speaker(size, off=False):
    g = Pen(size)
    g.poly([(2.5, 9.2), (6.4, 9.2), (11.4, 4.8), (11.4, 19.2), (6.4, 14.8), (2.5, 14.8)])
    if off:
        g.line([(15, 9), (21, 15)], 2.2)
        g.line([(21, 9), (15, 15)], 2.2)
    else:
        g.arc(12, 12, 4.4, 2.0, 300, 420)
        g.arc(12, 12, 8.6, 2.0, 305, 415)
    return g.done()


def i_arrow(size, right):
    g = Pen(size)
    if right:
        g.line([(9, 5), (16, 12), (9, 19)], 2.6)
    else:
        g.line([(15, 5), (8, 12), (15, 19)], 2.6)
    return g.done()


def i_reset(size):
    g = Pen(size)
    g.arc(12, 12.5, 7.6, 2.4, 200, 500)
    g.poly([(1.6, 6.4), (9.6, 7.6), (4.6, 13.4)])
    return g.done()


def i_skip(size):
    return draw_icon(size, *ICONS['next'][1:])


# weather: the pieces are drawn on one 24 x 24 grid


def _sun(g, cx, cy, r, rays=True, cut=None):
    g.disc(cx, cy, r)
    if rays:
        import math
        for i in range(8):
            a = math.pi * 2 * i / 8
            x0, y0 = cx + math.cos(a) * (r + 2.0), cy + math.sin(a) * (r + 2.0)
            x1, y1 = cx + math.cos(a) * (r + 4.2), cy + math.sin(a) * (r + 4.2)
            g.line([(x0, y0), (x1, y1)], 1.7)


def _moon(g, cx, cy, r):
    g.disc(cx, cy, r)
    g.disc(cx + r * 0.62, cy - r * 0.42, r * 0.86, fill=0)


def _cloud(g, x, y, s=1.0, fill=255, outline=0):
    """a cloud whose bottom line is at y, starting at x; s = size"""
    parts = [(x + 4.6 * s, y - 4.2 * s, 4.2 * s), (x + 10.4 * s, y - 7.4 * s, 5.8 * s), (x + 15.6 * s, y - 4.6 * s, 4.4 * s)]
    if outline:
        for cx, cy, r in parts:
            g.disc(cx, cy, r + outline, fill=0)
        g.rect(x + 4.6 * s - outline, y - 4.2 * s - outline, x + 15.6 * s + outline, y + outline, fill=0)
    for cx, cy, r in parts:
        g.disc(cx, cy, r, fill=fill)
    g.rect(x + 4.6 * s, y - 4.2 * s, x + 15.6 * s, y, fill=fill)


def w_icon(kind, size):
    g = Pen(size)
    if kind == 'sun':
        _sun(g, 12, 12, 5.2)
    elif kind == 'moon':
        _moon(g, 12, 12, 8)
    elif kind == 'sunc':
        _sun(g, 8.6, 8.6, 4.2)
        _cloud(g, 3.4, 21, 1.0, outline=1.6)
    elif kind == 'moonc':
        _moon(g, 9, 8.4, 6.0)
        _cloud(g, 3.4, 21, 1.0, outline=1.6)
    elif kind == 'cloud':
        _cloud(g, 1.8, 18.5, 1.15)
    elif kind == 'fog':
        _cloud(g, 2.6, 13.5, 1.0)
        g.line([(3, 16.8), (21, 16.8)], 1.8)
        g.line([(5, 20.6), (19, 20.6)], 1.8)
    elif kind == 'rain':
        _cloud(g, 2.0, 14.2, 1.1)
        for x in (7, 12, 17):
            g.line([(x + 1.2, 16.6), (x - 0.8, 21.6)], 1.9)
    elif kind == 'snow':
        _cloud(g, 2.0, 14.2, 1.1)
        for x, y in ((7, 18), (12, 21), (17, 18)):
            g.disc(x, y, 1.6)
    elif kind == 'storm':
        _cloud(g, 2.0, 14.2, 1.1)
        g.poly([(12.8, 13.2), (8.4, 19.0), (11.6, 19.0), (10.0, 23.6), (15.6, 16.8), (12.4, 16.8), (14.4, 13.2)])
    return g.done()


WEATHER = ('sun', 'moon', 'sunc', 'moonc', 'cloud', 'fog', 'rain', 'snow', 'storm')
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
          'November', 'December')


def table(out, preview, cname, cells, comment=None):
    for name, img in cells:
        if img.size[0] > 255 or img.size[1] > 255:
            raise SystemExit('picture too large: ' + name)
        out.append(c_bytes('np_m_' + name, pack(img)))
        preview.append((name, img))
    if comment:
        out.append('/* %s */' % comment)
    out.append('static const NP_IMG %s[%d] = {\n' % (cname, len(cells)) + '\n'.join(
        '    { %d, %d, np_m_%s },' % (img.size[0], img.size[1], name) for name, img in cells) + '\n};\n')


def single(out, preview, name, img):
    if img.size[0] > 255 or img.size[1] > 255:
        raise SystemExit('picture too large: ' + name)
    out.append(c_bytes('np_m_' + name, pack(img)))
    out.append('static const NP_IMG np_i_%s = { %d, %d, np_m_%s };\n' % (name, img.size[0], img.size[1], name))
    preview.append((name, img))


def digits(font, box, chars, prefix, base=None):
    if base is None:
        base = baseline(font, box)
    return [('%s%d' % (prefix, i), draw_text(ch, font, box, base=base)) for i, ch in enumerate(chars)]


def words(font, box, names, prefix):
    return [('%s%d' % (prefix, i), draw_text(w, font, box)) for i, w in enumerate(names)]


def modes_assets(out, preview):
    out.append('\n/* ---- NaviLink 1.3: menu, Discord, mixer, focus timer, clock ---- */\n')
    # the menu button and the menu tiles
    single(out, preview, 'grid', i_grid(18))
    table(out, preview, 'np_menu_icon', [('mi%d' % i, f(40)) for i, f in enumerate(
        (i_note, i_headset, i_sliders, i_stopwatch, i_clock, i_keypad, i_power, i_chip, i_gamepad, i_chat, i_rec,
         i_tasks))],
        'menu: music, Discord, mixer, focus, clock, buttons, power, PC (2.0), game, messages (2.3), OBS (2.4), '
        'tasks (2.6)')
    bold17 = ImageFont.truetype(BOLD, 17)
    table(out, preview, 'np_menu_word',
          words(bold17, 20, ('Music', 'Discord', 'Mixer', 'Focus', 'Clock', 'Buttons', 'Power', 'PC', 'Game',
                             'Messages', 'OBS', 'Tasks'), 'mw'))
    reg13 = ImageFont.truetype(REG, 13)
    table(out, preview, 'np_note', words(reg13, 16, (
        'PC not connected', 'Waiting for Discord', 'Waiting for the PC', 'No weather yet', 'Running', 'Paused',
        'Tap to switch', 'Exit NaviLink', 'Not in a voice channel', 'Needs NaviLink PC 1.3 or newer',
        'Mixer not available (see the PC)', 'No buttons yet: see the PC',
        'Needs NaviLink PC 1.5 or newer', 'Switched off on the PC', 'Sent to the PC'), 'nt'),
        'small notes, see NT_ in navilink.c')

    # Discord
    single(out, preview, 'mic', i_mic(26))
    single(out, preview, 'micoff', i_mic(26, True))
    single(out, preview, 'phones', i_phones(26))
    single(out, preview, 'phonesoff', i_phones(26, True))
    single(out, preview, 'hangup', i_hangup(26))
    single(out, preview, 'smicoff', i_mic(18, True))
    single(out, preview, 'sphonesoff', i_phones(18, True))
    single(out, preview, 'bigheadset', i_headset(56))
    bold15 = ImageFont.truetype(BOLD, 15)
    table(out, preview, 'np_dc_word', words(bold15, 18, ('Mute', 'Deafen', 'Leave', 'Muted', 'Deafened'), 'dw'))

    # mixer
    single(out, preview, 'spk', i_speaker(22))
    single(out, preview, 'spkoff', i_speaker(22, True))
    single(out, preview, 'left', i_arrow(20, False))
    single(out, preview, 'right', i_arrow(20, True))
    bold22 = ImageFont.truetype(BOLD, 22)
    single(out, preview, 'w_mixer', draw_text('Mixer', bold22, 26))
    sm = ImageFont.truetype(BOLD, 13)
    cells = digits(sm, 16, '0123456789/', 'sd')
    cells.append(('sd11', draw_text('%', sm, 16)))
    table(out, preview, 'np_sdig', cells, 'small digits: 0-9, 10 = slash, 11 = percent')

    # focus timer
    tf = ImageFont.truetype(BOLD, 46)
    table(out, preview, 'np_tdig', digits(tf, 52, '0123456789:', 'td'), 'timer: 0-9, 10 = colon')
    lab = ImageFont.truetype(BOLD, 13)
    table(out, preview, 'np_fc_word', words(lab, 16, ('FOCUS', 'SHORT BREAK', 'LONG BREAK', 'READY'), 'fw'))
    table(out, preview, 'np_fc_btn', words(bold15, 18, ('Start', 'Pause', 'Reset', 'Skip', '25 / 5', '50 / 10'), 'fb'))
    single(out, preview, 'reset', i_reset(24))
    single(out, preview, 'skip', i_skip(24))
    single(out, preview, 'play24', draw_icon(24, *ICONS['play'][1:]))
    single(out, preview, 'pause24', draw_icon(24, *ICONS['pause'][1:]))

    # clock and weather
    cf = ImageFont.truetype(REG, 86)
    table(out, preview, 'np_cdig', digits(cf, 92, '0123456789:', 'cd'), 'clock: 0-9, 10 = colon')
    reg19 = ImageFont.truetype(REG, 19)
    table(out, preview, 'np_wday', words(reg19, 24, [d + ',' for d in WEEKDAYS], 'wd'))
    table(out, preview, 'np_month', words(reg19, 24, MONTHS, 'mo'))
    table(out, preview, 'np_ddig', digits(reg19, 24, '0123456789', 'dd'), 'date: 0-9')
    wt = ImageFont.truetype(BOLD, 40)
    table(out, preview, 'np_wdig', digits(wt, 46, '0123456789°-', 'wt'), 'temperature: 0-9, 10 = degree, 11 = minus')
    table(out, preview, 'np_wico', [('wi%d' % i, w_icon(k, 60)) for i, k in enumerate(WEATHER)],
          'weather: ' + ', '.join(WEATHER))
    table(out, preview, 'np_hdig', digits(ImageFont.truetype(REG, 15), 18, '0123456789°-/', 'hd'),
          'high / low: 0-9, 10 = degree, 11 = minus, 12 = slash')
    table(out, preview, 'np_wico_s', [('ws%d' % i, w_icon(k, 30)) for i, k in enumerate(WEATHER)],
          'weather, small (forecast)')
    table(out, preview, 'np_wshort', words(ImageFont.truetype(BOLD, 13), 16, [d[:3].upper() for d in WEEKDAYS], 'wsh'))

    # 1.5: buttons and power
    out.append('\n/* ---- NaviLink 1.5: buttons, power ---- */\n')
    single(out, preview, 'w_buttons', draw_text('Buttons', bold22, 26))
    single(out, preview, 'w_power', draw_text('Power', bold22, 26))
    table(out, preview, 'np_pw_icon', [('pi%d' % i, f(30)) for i, f in enumerate(
        (i_lock, i_sleep, i_restart, i_power))], 'power: lock, sleep, restart, shut down')
    table(out, preview, 'np_pw_word', words(bold17, 20, ('Lock', 'Sleep', 'Restart', 'Shut down', 'Tap again'),
                                            'pw'))


# --------------------------------------------------------------------------
# NaviLink 1.6: the screens around the link (starting, waiting, closing ...)
# --------------------------------------------------------------------------

# the characters the Navigon can write itself: ASCII 32..126, then these
FONT_EXTRA = '\u00b7\u2026\u00b0\u2193\u2191\u2190\u2192'    # middle dot (95), ellipsis (96); 2.0: degree (97), arrows down (98), up (99); 2.2: left (100), right (101)


def font_set(font, box):
    """one picture per character, each as wide as the character advances"""
    base = baseline(font, box)
    chars = [chr(c) for c in range(32, 127)] + list(FONT_EXTRA)
    return [draw_text(ch, font, box, width=max(int(round(font.getlength(ch))), 1), base=base) for ch in chars]


class Canvas(object):
    """draws on a picture of w x h pixels in pixel units, SS times larger"""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.img = Image.new('L', (w * SS, h * SS), 0)
        self.d = ImageDraw.Draw(self.img)

    def p(self, x, y):
        return (x * SS, y * SS)

    def rect(self, x0, y0, x1, y1, r, width=None, fill=255):
        box = [self.p(x0, y0), self.p(x1, y1)]
        if width is None:
            self.d.rounded_rectangle(box, radius=r * SS, fill=fill)
        else:
            self.d.rounded_rectangle(box, radius=r * SS, outline=fill, width=int(width * SS))

    def line(self, pts, w, fill=255):
        self.d.line([self.p(x, y) for x, y in pts], fill=fill, width=int(w * SS))
        for x, y in (pts[0], pts[-1]):
            self.d.ellipse([self.p(x - w / 2.0, y - w / 2.0), self.p(x + w / 2.0, y + w / 2.0)], fill=fill)

    def done(self):
        return self.img.resize((self.w, self.h), Image.BOX)


def i_logo(size):
    """the NaviLink logo's symbol: a screen on a stand (white on the blue square)"""
    g = Pen(size)
    g.d.rounded_rectangle([g.p(3, 4.5), g.p(21, 16)], radius=2 * g.k, outline=255, width=int(2 * g.k))
    g.line([(12, 16), (12, 19.5)], 2)
    g.line([(8, 20), (16, 20)], 2)
    return g.done()


def i_plug(size):
    g = Pen(size)
    g.line([(9, 3), (9, 8)], 2.2)
    g.line([(15, 3), (15, 8)], 2.2)
    g.line([(6.5, 8), (17.5, 8)], 2.2)
    g.line([(6.5, 8), (6.5, 11.5)], 2.2)
    g.line([(17.5, 8), (17.5, 11.5)], 2.2)
    g.arc(12, 11.5, 5.5, 2.2, 0, 180)
    g.line([(12, 17), (12, 21)], 2.2)
    return g.done()


def i_check(size, w=3.0):
    g = Pen(size)
    g.line([(5, 12.5), (9.5, 17), (19, 7.5)], w)
    return g.done()


def i_cross(size, w=2.6):
    g = Pen(size)
    g.line([(6, 6), (18, 18)], w)
    g.line([(18, 6), (6, 18)], w)
    return g.done()


def p_navigon():
    """the Navigon, 58 x 44: its frame (the screen is a second picture)"""
    c = Canvas(58, 44)
    c.rect(1.5, 2.5, 56.5, 41.5, 3.5, width=1.5)
    return c.done()


def p_navigon_screen():
    c = Canvas(58, 44)
    c.rect(5.5, 6, 52.5, 36, 1)
    return c.done()


def p_pc():
    """the PC, 58 x 44: a monitor on a stand"""
    c = Canvas(58, 44)
    c.rect(2, 1.5, 56, 36.5, 2, width=1.5)
    c.line([(29, 37), (29, 42)], 1.5)
    c.line([(22, 42.5), (36, 42.5)], 1.5)
    return c.done()


def link_assets(out, preview):
    out.append('\n/* ---- NaviLink 1.6: the screens around the link ---- */\n')
    for name, font, box in (('np_fs', ImageFont.truetype(REG, 11), 14), ('np_fm', ImageFont.truetype(REG, 13), 16),
                            ('np_fb', ImageFont.truetype(BOLD, 15), 18), ('np_fh', ImageFont.truetype(BOLD, 21), 25)):
        table(out, preview, name, [('lkf%s%d' % (name[3:], i), img) for i, img in enumerate(font_set(font, box))],
              'characters 32..126, then 95 = middle dot, 96 = ellipsis, 97 = degree, 98 = down, 99 = up, 100 = left, 101 = right')
    single(out, preview, 'lk_title', draw_text('NaviLink', ImageFont.truetype(BOLD, 30), 34))
    single(out, preview, 'lk_logo', i_logo(19))
    single(out, preview, 'lk_logo_big', i_logo(40))
    single(out, preview, 'lk_logo_mid', i_logo(31))
    single(out, preview, 'lk_nav', p_navigon())
    single(out, preview, 'lk_navscr', p_navigon_screen())
    single(out, preview, 'lk_pc', p_pc())
    single(out, preview, 'lk_plug', i_plug(15))
    single(out, preview, 'lk_check', i_check(12))
    single(out, preview, 'lk_x', i_cross(15))
    single(out, preview, 'lk_xbold', i_cross(15, 3.4))
    single(out, preview, 'lk_usb', i_restart(16))
    single(out, preview, 'lk_clock', i_clock(16))
    single(out, preview, 'lk_focus', i_stopwatch(16))
    single(out, preview, 'lk_exit', i_exit(18))          # 2.1: the menu's Close bar
    single(out, preview, 'lk_gear', i_gear(18))          # 2.2: ... and its Settings


def main():
    out = []
    preview = []
    out.append('/*\n * Pictures of the now-playing screen: symbols, digits, labels.\n'
               ' * Written by tools/gen_assets.py - do not edit by hand.\n'
               ' *\n * 4 bits per pixel (0 = nothing, 15 = full), two pixels per byte, the left\n'
               ' * one in the upper half; every line starts on a new byte.\n */\n')
    out.append('typedef struct {\n    BYTE w, h;\n    const BYTE *m;\n} NP_IMG;\n')

    for name, (size, paths, circles) in ICONS.items():
        img = draw_icon(size, paths, circles)
        out.append(c_bytes('np_m_' + name, pack(img)))
        out.append('static const NP_IMG np_i_%s = { %d, %d, np_m_%s };\n' % (name, size, size, name))
        preview.append((name, img))

    # values in the three small tiles: 27 px bold in a line of 29, the percent sign at 15 px
    big = ImageFont.truetype(BOLD, 27)
    small = ImageFont.truetype(BOLD, 15)
    base = baseline(big, 29)
    cells = []
    for i, ch in enumerate('0123456789°-'):
        img = draw_text(ch, big, 29, base=base)
        cells.append(('val%d' % i, img))
    pct = draw_text('%', small, 29, width=int(round(small.getlength('%'))) + 1, base=base)
    cells.append(('val12', pct))
    for name, img in cells:
        out.append(c_bytes('np_m_' + name, pack(img)))
        preview.append((name, img))
    out.append('/* 0-9, 10 = degree sign, 11 = minus, 12 = small percent sign */')
    out.append('static const NP_IMG np_val[13] = {\n' + '\n'.join(
        '    { %d, %d, np_m_%s },' % (img.size[0], img.size[1], name) for name, img in cells) + '\n};\n')

    # the clock: 20 px in a line of 24
    clk = ImageFont.truetype(REG, 20)
    cells = []
    for i, ch in enumerate('0123456789:'):
        cells.append(('clk%d' % i, draw_text(ch, clk, 24)))
    for name, img in cells:
        out.append(c_bytes('np_m_' + name, pack(img)))
        preview.append((name, img))
    out.append('/* 0-9, 10 = colon */')
    out.append('static const NP_IMG np_clk[11] = {\n' + '\n'.join(
        '    { %d, %d, np_m_%s },' % (img.size[0], img.size[1], name) for name, img in cells) + '\n};\n')

    # labels: 13 px in a line of 15
    lab = ImageFont.truetype(REG, 13)
    cells = []
    for word in ('CPU', 'GPU', 'RAM'):
        cells.append(('lbl_' + word.lower(), draw_text(word, lab, 15)))
    for name, img in cells:
        out.append(c_bytes('np_m_' + name, pack(img)))
        preview.append((name, img))
    out.append('static const NP_IMG np_lbl[3] = {\n' + '\n'.join(
        '    { %d, %d, np_m_%s },' % (img.size[0], img.size[1], name) for name, img in cells) + '\n};\n')

    # the text shown when the PC program is too old to send track information:
    # a heading (26 lines) and two lines of small text (the 41 lines from line 29 on)
    f1 = ImageFont.truetype(BOLD, 22)
    f2 = ImageFont.truetype(REG, 15)
    head = Image.new('L', (240, 26), 0)
    ImageDraw.Draw(head).text((0, baseline(f1, 26)), 'No track info', font=f1, fill=255, anchor='ls')
    body = Image.new('L', (240, 41), 0)
    d = ImageDraw.Draw(body)
    d.text((0, baseline(f2, 19)), 'The program on the PC is', font=f2, fill=255, anchor='ls')
    d.text((0, 22 + baseline(f2, 19)), 'older than NaviLink 1.2.', font=f2, fill=255, anchor='ls')
    for name, img in (('oldpc1', head), ('oldpc2', body)):
        if img.getbbox() and img.getbbox()[2] >= 239:
            raise SystemExit('text too wide: ' + name)
        out.append(c_bytes('np_m_' + name, pack(img)))
        out.append('static const NP_IMG np_i_%s = { %d, %d, np_m_%s };\n' % (name, img.size[0], img.size[1], name))
        preview.append((name, img))

    modes_assets(out, preview)
    link_assets(out, preview)

    text = '\n'.join(out)
    with open(OUT, 'w') as f:
        f.write(text)
    total = sum(len(pack(img)) for _, img in preview)
    print('wrote %s: %d pictures, %d bytes of tables' % (os.path.normpath(OUT), len(preview), total))

    if len(sys.argv) > 1:
        w = max(img.size[0] for _, img in preview) + 20
        h = sum(img.size[1] + 6 for _, img in preview) + 10
        cols = 4
        colw = 250
        rows = []
        sheet = Image.new('RGB', (cols * colw, 3000), (0, 0, 0))
        x = y = 6
        rowh = 0
        for name, img in preview:
            if x + img.size[0] + 6 > sheet.size[0]:
                x = 6
                y += rowh + 6
                rowh = 0
            q = img.point(lambda v: ((v * 15 + 127) // 255) * 17)
            sheet.paste(Image.merge('RGB', (q, q, q)), (x, y))
            x += img.size[0] + 6
            rowh = max(rowh, img.size[1])
        sheet = sheet.crop((0, 0, sheet.size[0], y + rowh + 6))
        sheet.save(sys.argv[1])
        print('preview:', sys.argv[1], sheet.size)


if __name__ == '__main__':
    main()
