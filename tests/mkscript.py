#!/usr/bin/env python3
"""Writes test scripts for ./screens with text slots drawn by Pillow (like the PC would)."""
import base64
import sys
import zlib

from PIL import Image, ImageDraw, ImageFont

REG = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
_id = [100]


def nid():
    _id[0] += 1
    return _id[0]


def picture(head, rows):
    """I line, R lines and the Q line of one picture"""
    pid = nid()
    out = ['I %d %s' % (pid, head % len(rows) if '%d' in head else head)]
    crc = 0
    for y, data in rows:
        out.append('R %d %d %s' % (pid, y, base64.b64encode(data).decode()))
        crc = zlib.crc32(bytes((y & 255, y >> 8)) + data, crc) & 0xFFFFFFFF
    out.append('Q %d %d %08x' % (pid, len(rows), crc))
    return out


def text_rows(w, h, items):
    img = Image.new('L', (w * 4, h * 4), 0)
    d = ImageDraw.Draw(img)
    for text, top, line, size, bold in items:
        font = ImageFont.truetype(BOLD if bold else REG, size * 4)
        asc, desc = font.getmetrics()
        base = top * 4 + (line * 4 - (asc + desc)) // 2 + asc
        d.text((0, base), text, font=font, fill=255, anchor='ls')
    img = img.resize((w, h), Image.BOX)
    px = img.load()
    rows = []
    for y in range(h):
        vals = [(px[x, y] * 15 + 127) // 255 for x in range(w)] + [0]
        packed = bytes((vals[i] << 4) | vals[i + 1] for i in range(0, w, 2)).rstrip(b'\0')
        if packed:
            rows.append((y, packed))
    return rows


def slot(n, w, h, items, c1='ffffff', c2='9aa0a8', y2=None):
    rows = text_rows(w, h, items)
    return picture('p %d %d %d %d %s %s %d' % (n, w, h, len(rows), c1, c2, h if y2 is None else y2), rows)


def stack(n, w, names, size=14, bold=False):
    items = [(t, i * 20, 20, size, bold) for i, t in enumerate(names)]
    return slot(n, w, 20 * {2: 8, 3: 5}[n], items)


def avatar(k, colour, letter):
    img = Image.new('RGB', (28, 28), colour)
    d = ImageDraw.Draw(img)
    d.ellipse([4, 2, 24, 22], fill=tuple(min(255, c + 60) for c in colour))
    font = ImageFont.truetype(BOLD, 14)
    d.text((14, 13), letter, font=font, fill=(255, 255, 255), anchor='mm')
    rows = []
    for y in range(28):
        b = bytearray()
        for x in range(28):
            r, g, bb = img.getpixel((x, y))
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (bb >> 3)
            b += bytes((v & 255, v >> 8))
        rows.append((y, bytes(b)))
    return picture('a %d 28 28 28 000000' % k, rows)


def demo():
    L = []
    # Discord
    L += slot(1, 300, 26, [('General  ·  Midnight Club', 0, 26, 17, True)])
    names = ['Robert', 'Andrei', 'Maria Popescu', 'cloudyfield', 'Ioana', 'Vlad the Mixer']
    L += stack(2, 152, names, 14, True)
    cols = [(88, 101, 242), (235, 69, 158), (59, 196, 110), (250, 166, 26), (114, 137, 218), (237, 66, 69)]
    for i, n in enumerate(names):
        L += avatar(i, cols[i], n[0].upper())
    L.append('D 2 0 0 6 6 8 16')
    # mixer
    L += stack(3, 120, ['Speakers', 'Spotify', 'Vivaldi', 'Discord', 'Counter-Strike 2'], 14, True)
    L.append('X 7 0 2 5 64 0 80 0 45 0 100 1 72 0')
    # weather
    L += slot(4, 156, 40, [('Partly cloudy', 0, 20, 15, True), ('Bucharest', 20, 20, 13, False)], y2=20)
    L.append('W 2 9 12 3 6 11 4 0 14 2 7 8 -1')
    L.append('T 2026 11 18 2 14 5 30')
    # now playing: a cover and the text block of 1.2
    rows = []
    for y in range(132):
        b = bytearray()
        for x in range(132):
            r, g, bb = 40 + x, 20 + y // 2, 90 + (x + y) // 3
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (bb >> 3)
            b += bytes((v & 255, v >> 8))
        rows.append((y, bytes(b)))
    L += picture('c 132 132 132 1a1430', rows)
    trows = text_rows(240, 70, [('Tender Sugar', 0, 26, 22, True), ('Akira Yamaoka', 29, 19, 15, False),
                                ('Silent Hill 4', 51, 19, 15, False)])
    L += picture('t 240 70 %d ffffff ff4d4f 9aa0a8 29 51' % len(trows), trows)
    L.append('S ct=54 gt=61 cl=12 gl=30 rm=41 tm=1405 pl=1 cn=3 np=1')
    return L


if __name__ == '__main__':
    out = sys.argv[1]
    lines = demo()
    lines += [l for l in sys.argv[2:]]
    open(out, 'w').write('\n'.join(lines) + '\n')
