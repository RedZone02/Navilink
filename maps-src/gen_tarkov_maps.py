#!/usr/bin/env python3
"""
Makes the Tarkov map pictures NaviLink ships (2.5), from:

  - the SVG maps of https://github.com/the-hideout/tarkov-dev-svg-maps
    (by Shebuka and others, CC BY-NC-SA 4.0), and
  - the map data of https://github.com/the-hideout/tarkov-dev
    (src/data/maps.json, MIT): where each map lies in the game's
    coordinates, and the height of its floors.

    python3 gen_tarkov_maps.py <tarkov-dev-svg-maps folder> <tarkov-dev maps.json> <out folder>

Needs rsvg-convert and Pillow. For each map it writes <key>.png (the
ground level, with the groups that belong to it) and <key>-<Layer>.png
for every other floor that has a drawing (see-through around it), as
pictures with 32 colours at most, and tarkov_maps.json with what the PC
needs to put a position on them. Windows cannot draw SVG files, so the
pictures are made here, once, and not on the PC.
"""

import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from PIL import Image

LONG_SIDE = 2048            # pixels of the longer side of every map picture
COLOURS = 32
SVG_NS = 'http://www.w3.org/2000/svg'
ALIASES = {'night-factory': 'factory', 'ground-zero-21': 'ground-zero', 'the-lab-dark': 'the-lab'}
SKIP = {'transits', 'openworld'}

ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')


def tag(el):
    return el.tag.split('}')[-1]


def project(x, z, rotation, transform):
    import math
    r = math.radians(rotation)
    rx = x * math.cos(r) - z * math.sin(r)
    ry = x * math.sin(r) + z * math.cos(r)
    sx, mx, sy, my = transform
    return sx * rx + mx, -sy * ry + my


def project_box(bounds, rotation, transform):
    (x1, z1), (x2, z2) = bounds[0][:2], bounds[1][:2]
    a = project(min(x1, x2), max(z1, z2), rotation, transform)
    b = project(max(x1, x2), min(z1, z2), rotation, transform)
    return min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])


def render(svg_path, keep, out_png, width, height, background):
    """the SVG with only the groups in keep (and everything that is not a group), as a picture"""
    tree = ET.parse(svg_path)
    root = tree.getroot()
    for child in list(root):
        if tag(child) == 'g' and child.get('id') and child.get('id') not in keep:
            root.remove(child)
    with tempfile.TemporaryDirectory() as tmp:
        svg = os.path.join(tmp, 'map.svg')
        png = os.path.join(tmp, 'map.png')
        tree.write(svg, encoding='utf-8', xml_declaration=True)
        args = ['rsvg-convert', '-w', str(width), '-h', str(height), '-o', png, svg]
        if background:
            args[1:1] = ['-b', background]
        subprocess.check_call(args)
        im = Image.open(png).convert('RGBA')
    if background:
        im = im.convert('RGB').quantize(COLOURS, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    else:
        # see-through around the floor: the colours with a fixed palette slot for "nothing"
        alpha = im.getchannel('A').point(lambda a: 255 if a >= 128 else 0)
        rgb = im.convert('RGB').quantize(COLOURS - 1, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        pal = rgb.getpalette()[:3 * (COLOURS - 1)]
        idx = rgb.point(lambda i: i + 1)
        idx.paste(0, mask=alpha.point(lambda a: 255 - a))
        idx = idx.convert('P')
        idx.putpalette([0, 0, 0] + pal)
        idx.info['transparency'] = 0
        im = idx
    im.save(out_png, optimize=True)
    return os.path.getsize(out_png)


def main(svg_dir, maps_json, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    data = json.load(open(maps_json, encoding='utf-8'))
    result = {'source': 'tarkov.dev (maps.json, MIT) and tarkov-dev-svg-maps (CC BY-NC-SA 4.0)',
              'aliases': ALIASES, 'maps': {}}
    total = 0
    for entry in data:
        key = entry['normalizedName']
        if key in SKIP:
            continue
        mp = next((m for m in entry['maps'] if m.get('projection') == 'interactive'), None)
        if mp is None:
            continue
        info = {'transform': mp['transform'], 'rotation': mp.get('coordinateRotation', 180),
                'bounds': mp['bounds'], 'author': mp.get('author') or '', 'image': None, 'base': None,
                'layers': []}
        svg_name = os.path.basename(mp['svgPath']) if mp.get('svgPath') else None
        svg_path = os.path.join(svg_dir, svg_name) if svg_name else None
        groups = []
        if svg_path and os.path.isfile(svg_path):
            root = ET.parse(svg_path).getroot()
            vb = [float(v) for v in root.get('viewBox').replace(',', ' ').split()]
            groups = [(c.get('id'), c.get('data-keep-with-group')) for c in root if tag(c) == 'g' and c.get('id')]
            bx, by, bw, bh = project_box(mp.get('svgBounds') or mp['bounds'], info['rotation'], info['transform'])
            # the picture is fitted into that box keeping its shape, in the middle (as a browser does)
            aspect = vb[2] / vb[3]
            if bw / bh > aspect:
                w = bh * aspect
                bx, bw = bx + (bw - w) / 2, w
            else:
                h = bw / aspect
                by, bh = by + (bh - h) / 2, h
            if aspect >= 1:
                width, height = LONG_SIDE, max(1, int(round(LONG_SIDE / aspect)))
            else:
                width, height = max(1, int(round(LONG_SIDE * aspect))), LONG_SIDE
            base = mp.get('svgLayer') or groups[0][0]
            keep = {base} | {g for g, with_ in groups if with_ == base}
            name = '%s.png' % key
            total += render(svg_path, keep, os.path.join(out_dir, name), width, height, '#0b0f14')
            info.update({'image': name, 'base': base, 'box': [bx, by, bw, bh], 'size': [width, height]})
        for layer in mp.get('layers') or []:
            item = {'name': layer['name'], 'extents': layer.get('extents') or [], 'image': None}
            g = layer.get('svgLayer')
            if g and info['image'] and any(g == gid for gid, _ in groups):
                name = '%s-%s.png' % (key, g)
                total += render(svg_path, {g} | {x for x, with_ in groups if with_ == g},
                                os.path.join(out_dir, name), info['size'][0], info['size'][1], None)
                item['image'] = name
            info['layers'].append(item)
        result['maps'][key] = info
        print('%-18s %s, %d floors' % (key, info['image'] or 'no picture', len(info['layers'])))
    with open(os.path.join(out_dir, 'tarkov_maps.json'), 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=1, sort_keys=True)
    print('pictures: %d KB' % (total // 1024))


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
