"""
NaviLink PC - Pictures for the Navigon: PNG decoding, covers, text drawn with Windows (GDI) or the
built-in font, the tiles that go over the wire, and the Painter of the text slots.
"""

import base64
import colorsys
import itertools
import struct
import unicodedata
import zlib

from .common import IS_WINDOWS


# --------------------------------------------------------------------------
# Pictures: reading a PNG file, and making the cover for the Navigon from it
# --------------------------------------------------------------------------
#
# WebNowPlaying hands the cover over as a PNG file. On Windows the system
# decodes it; everywhere else, and if that fails, the decoder below does
# (plain Python: fine for a cover, slow for very large pictures).

class PictureError(Exception):
    pass


MAX_PICTURE_BYTES = 32 * 1024 * 1024
MAX_PICTURE_PIXELS = 36 * 1000 * 1000


class Raster(object):
    """
    A decoded picture: 'height' lines of 'stride' bytes each in data; a
    pixel takes 'step' bytes, with red, green, blue (and, if a is not
    None, how solid it is) at the offsets r, g, b, a.
    """

    def __init__(self, width, height, data, stride, step, r, g, b, a=None):
        self.width, self.height = width, height
        self.data, self.stride, self.step = data, stride, step
        self.r, self.g, self.b, self.a = r, g, b, a


_PNG_START = b'\x89PNG\r\n\x1a\n'
_PNG_PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_png_masks = {}
_png_tables = {}


def _png_unfilter(kind, cur, prev, bpp):
    """undoes the filter of one line in place; cur: bytearray, prev: the line above"""
    n = len(cur)
    if kind == 0 or n == 0:
        return
    if kind == 1:                                   # each byte is the difference to the pixel on the left
        for c in range(min(bpp, n)):
            cur[c::bpp] = bytes(map((255).__and__, itertools.accumulate(cur[c::bpp])))
    elif kind == 2:                                 # ... to the pixel above: all bytes at once
        masks = _png_masks.get(n)
        if masks is None:
            masks = _png_masks[n] = (int.from_bytes(b'\x7f' * n, 'little'), int.from_bytes(b'\x80' * n, 'little'))
            if len(_png_masks) > 64:
                _png_masks.clear()
        a = int.from_bytes(cur, 'little')
        b = int.from_bytes(prev, 'little')
        cur[:] = (((a & masks[0]) + (b & masks[0])) ^ ((a ^ b) & masks[1])).to_bytes(n, 'little')
    elif kind == 3:                                 # ... to the mean of left and above
        for i in range(min(bpp, n)):
            cur[i] = (cur[i] + (prev[i] >> 1)) & 255
        for i in range(bpp, n):
            cur[i] = (cur[i] + ((cur[i - bpp] + prev[i]) >> 1)) & 255
    elif kind == 4:                                 # ... to whichever of left, above, above-left fits best
        for i in range(min(bpp, n)):
            cur[i] = (cur[i] + prev[i]) & 255
        for i in range(bpp, n):
            a = cur[i - bpp]
            b = prev[i]
            c = prev[i - bpp]
            pa = b - c
            pb = a - c
            pc = pa + pb
            if pa < 0:
                pa = -pa
            if pb < 0:
                pb = -pb
            if pc < 0:
                pc = -pc
            if pa <= pb and pa <= pc:
                cur[i] = (cur[i] + a) & 255
            elif pb <= pc:
                cur[i] = (cur[i] + b) & 255
            else:
                cur[i] = (cur[i] + c) & 255
    else:
        raise PictureError('unknown line filter %d' % kind)


def _png_samples(line, depth, count, scale):
    """one byte per value from a line with 'depth' bits per value"""
    if depth == 8:
        return bytes(line)
    if depth == 16:
        return bytes(line[0::2])                    # the upper byte of each value
    key = (depth, scale)
    table = _png_tables.get(key)
    if table is None:
        factor = 255 // ((1 << depth) - 1) if scale else 1
        table = _png_tables[key] = [
            bytes(((v >> shift) & ((1 << depth) - 1)) * factor for shift in range(8 - depth, -1, -depth))
            for v in range(256)]
    return b''.join(map(table.__getitem__, line))[:count]


def png_decode(data):
    """a PNG file as a Raster; raises PictureError"""
    if len(data) > MAX_PICTURE_BYTES:
        raise PictureError('the picture file is too large')
    if data[:8] != _PNG_START:
        raise PictureError('not a PNG picture')
    head = None
    palette = b''
    solid = None
    parts = []
    pos = 8
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, pos)
        if length > len(data) - pos - 12:
            raise PictureError('the picture file is cut off')
        body = data[pos + 8:pos + 8 + length]
        if kind in (b'IHDR', b'PLTE', b'IDAT') and \
                zlib.crc32(body, zlib.crc32(kind)) & 0xFFFFFFFF != struct.unpack_from('>I', data, pos + 8 + length)[0]:
            raise PictureError('the picture file is damaged')
        pos += 12 + length
        if kind == b'IHDR':
            if len(body) != 13 or head is not None:
                raise PictureError('bad picture header')
            head = struct.unpack('>IIBBBBB', body)
        elif kind == b'PLTE':
            palette = body
        elif kind == b'tRNS':
            solid = body
        elif kind == b'IDAT':
            parts.append(body)
        elif kind == b'IEND':
            break
    if head is None:
        raise PictureError('no picture header')
    width, height, depth, colour, packing, filtering, interlace = head
    if not (1 <= width <= 30000 and 1 <= height <= 30000) or width * height > MAX_PICTURE_PIXELS:
        raise PictureError('picture of %d x %d pixels' % (width, height))
    if colour not in _PNG_CHANNELS or depth not in _PNG_DEPTHS[colour] or packing or filtering or interlace > 1:
        raise PictureError('a kind of PNG that is not known (%d, %d, %d)' % (colour, depth, interlace))
    channels = _PNG_CHANNELS[colour]
    bits = channels * depth
    bpp = max(bits // 8, 1)
    if interlace:
        passes = [((width - x0 + dx - 1) // dx, (height - y0 + dy - 1) // dy, x0, y0, dx, dy)
                  for x0, y0, dx, dy in _PNG_PASSES]
        passes = [p for p in passes if p[0] > 0 and p[1] > 0]
    else:
        passes = [(width, height, 0, 0, 1, 1)]
    expected = sum(((pw * bits + 7) // 8 + 1) * ph for pw, ph, _, _, _, _ in passes)
    try:
        raw = zlib.decompressobj().decompress(b''.join(parts), expected)
    except zlib.error:
        raise PictureError('the picture data is damaged')
    if len(raw) < expected:
        raise PictureError('the picture data is cut off')

    scale = colour != 3                     # grey values are stretched to 0..255, palette numbers are not
    rows = [None] * height
    if interlace:
        rows = [bytearray(width * channels) for _ in range(height)]
    pos = 0
    for pw, ph, x0, y0, dx, dy in passes:
        size = (pw * bits + 7) // 8
        prev = bytes(size)
        for r in range(ph):
            cur = bytearray(raw[pos + 1:pos + 1 + size])
            _png_unfilter(raw[pos], cur, prev, bpp)
            pos += 1 + size
            prev = cur
            samples = _png_samples(cur, depth, pw * channels, scale)
            if interlace:
                row = rows[y0 + r * dy]
                for c in range(channels):
                    row[x0 * channels + c::dx * channels] = samples[c::channels]
            else:
                rows[r] = samples

    if colour == 3:
        # numbers of colours in a table: look them up
        count = len(palette) // 3
        tables = [bytes(palette[3 * i + c] if i < count else 0 for i in range(256)) for c in range(3)]
        step = 3
        if solid:
            tables.append(bytes(solid[i] if i < len(solid) else 255 for i in range(256)))
            step = 4
        out = []
        for row in rows:
            line = bytearray(width * step)
            row = bytes(row)
            for c in range(step):
                line[c::step] = row.translate(tables[c])
            out.append(bytes(line))
        return Raster(width, height, b''.join(out), width * step, step, 0, 1, 2, 3 if step == 4 else None)
    data = b''.join(bytes(row) for row in rows)
    if colour == 0:
        return Raster(width, height, data, width, 1, 0, 0, 0)
    if colour == 4:
        return Raster(width, height, data, width * 2, 2, 0, 0, 0, 1)
    if colour == 2:
        return Raster(width, height, data, width * 3, 3, 0, 1, 2)
    return Raster(width, height, data, width * 4, 4, 0, 1, 2, 3)


class GdiPlus(object):
    """Windows' own picture decoder (GDI+), used through ctypes"""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes

        class StartupInput(ctypes.Structure):
            _fields_ = [('GdiplusVersion', ctypes.c_uint32), ('DebugEventCallback', ctypes.c_void_p),
                        ('SuppressBackgroundThread', wintypes.BOOL), ('SuppressExternalCodecs', wintypes.BOOL)]

        class BitmapData(ctypes.Structure):
            _fields_ = [('Width', ctypes.c_uint), ('Height', ctypes.c_uint), ('Stride', ctypes.c_int),
                        ('PixelFormat', ctypes.c_int), ('Scan0', ctypes.c_void_p), ('Reserved', ctypes.c_size_t)]

        class Rect(ctypes.Structure):
            _fields_ = [('X', ctypes.c_int), ('Y', ctypes.c_int), ('Width', ctypes.c_int), ('Height', ctypes.c_int)]

        self.BitmapData, self.Rect = BitmapData, Rect
        g = ctypes.WinDLL('gdiplus')
        s = ctypes.WinDLL('shlwapi')
        g.GdiplusStartup.restype = ctypes.c_int
        g.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(StartupInput), ctypes.c_void_p]
        g.GdipCreateBitmapFromStream.restype = ctypes.c_int
        g.GdipCreateBitmapFromStream.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        g.GdipGetImageWidth.restype = ctypes.c_int
        g.GdipGetImageWidth.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        g.GdipGetImageHeight.restype = ctypes.c_int
        g.GdipGetImageHeight.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        g.GdipBitmapLockBits.restype = ctypes.c_int
        g.GdipBitmapLockBits.argtypes = [ctypes.c_void_p, ctypes.POINTER(Rect), ctypes.c_uint, ctypes.c_int,
                                         ctypes.POINTER(BitmapData)]
        g.GdipBitmapUnlockBits.restype = ctypes.c_int
        g.GdipBitmapUnlockBits.argtypes = [ctypes.c_void_p, ctypes.POINTER(BitmapData)]
        g.GdipDisposeImage.restype = ctypes.c_int
        g.GdipDisposeImage.argtypes = [ctypes.c_void_p]
        s.SHCreateMemStream.restype = ctypes.c_void_p
        s.SHCreateMemStream.argtypes = [ctypes.c_char_p, ctypes.c_uint]
        self.g, self.s = g, s
        self.release_type = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
        token = ctypes.c_size_t(0)
        status = g.GdiplusStartup(ctypes.byref(token), ctypes.byref(StartupInput(1, None, False, False)), None)
        if status != 0:
            raise OSError('GDI+ does not start (status %d)' % status)

    def decode(self, data):
        """a picture file (PNG, JPEG, ...) as a Raster; raises PictureError"""
        ct = self.ct
        if len(data) > MAX_PICTURE_BYTES:
            raise PictureError('the picture file is too large')
        stream = self.s.SHCreateMemStream(data, len(data))
        if not stream:
            raise PictureError('no memory for the picture')
        bitmap = ct.c_void_p()
        try:
            status = self.g.GdipCreateBitmapFromStream(stream, ct.byref(bitmap))
            if status != 0 or not bitmap.value:
                raise PictureError('Windows cannot read the picture (status %d)' % status)
            try:
                w, h = ct.c_uint(0), ct.c_uint(0)
                if self.g.GdipGetImageWidth(bitmap, ct.byref(w)) or self.g.GdipGetImageHeight(bitmap, ct.byref(h)):
                    raise PictureError('Windows cannot tell the size of the picture')
                width, height = int(w.value), int(h.value)
                if width < 1 or height < 1 or width * height > MAX_PICTURE_PIXELS:
                    raise PictureError('picture of %d x %d pixels' % (width, height))
                info = self.BitmapData()
                area = self.Rect(0, 0, width, height)
                # 32 bits per pixel: blue, green, red, how solid
                status = self.g.GdipBitmapLockBits(bitmap, ct.byref(area), 1, 0x26200A, ct.byref(info))
                if status != 0:
                    raise PictureError('Windows cannot hand out the pixels (status %d)' % status)
                try:
                    if info.Stride < width * 4 or not info.Scan0 or int(info.Height) != height:
                        raise PictureError('unexpected layout of the pixels')
                    raw = ct.string_at(info.Scan0, info.Stride * height)
                    stride = int(info.Stride)
                finally:
                    self.g.GdipBitmapUnlockBits(bitmap, ct.byref(info))
            finally:
                self.g.GdipDisposeImage(bitmap)
        finally:
            # the stream is a COM object: its third function gives it back
            table = ct.cast(ct.cast(stream, ct.POINTER(ct.c_void_p))[0], ct.POINTER(ct.c_void_p))
            self.release_type(table[2])(stream)
        return Raster(width, height, raw, stride, 4, 2, 1, 0, 3)


_BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)
IDLE_BACKGROUND = (0x14, 0x1A, 0x24)        # around the card when there is no cover


def background_from(pixels):
    """a dark colour that goes with a cover; pixels: (r, g, b) tuples, 0..255"""
    bins = [[0.0, 0.0, 0.0] for _ in range(12)]
    total = 0.0
    for r, g, b in pixels:
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        weight = s * v
        bucket = bins[min(int(h * 12.0), 11)]
        bucket[0] += weight
        bucket[1] += weight * h
        bucket[2] += weight * s
        total += weight
    if not pixels or total < 0.05 * len(pixels):
        return (0x1E, 0x21, 0x28)                   # a picture without colour: neutral
    best = max(bins, key=lambda bucket: bucket[0])
    hue = best[1] / best[0]
    sat = min(max(best[2] / best[0] * 0.9, 0.35), 0.72)
    r, g, b = colorsys.hsv_to_rgb(hue, sat, 0.25)
    return (int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5))


def cover_from(raster, size):
    """
    The cover as the Navigon wants it: (lines, background colour). lines:
    'size' byte strings of 'size' pixels, 2 bytes each (5 bits red, 6
    green, 5 blue; low byte first). The middle square of the picture is
    used; every pixel is the mean of 4 or 16 points of the picture.
    """
    w, h, step, stride, data = raster.width, raster.height, raster.step, raster.stride, raster.data
    side = min(w, h)
    x0, y0 = (w - side) // 2, (h - side) // 2
    k = 4 if side >= 2 * size else 2
    m = size * k
    xs = [x0 + ((2 * i + 1) * side) // (2 * m) for i in range(m)]
    ys = [y0 + ((2 * j + 1) * side) // (2 * m) for j in range(m)]
    index = []
    for x in xs:
        index += [x * step + raster.r, x * step + raster.g, x * step + raster.b]
    alpha_index = None
    if raster.a is not None:
        # only looked at if some of the picture is see-through (it is then shown on black)
        if stride == w * step:
            see_through = min(data[raster.a::step]) < 255
        else:
            see_through = any(min(data[y * stride + raster.a:y * stride + w * step:step]) < 255 for y in range(h))
        if see_through:
            alpha_index = [x * step + raster.a for x in xs]
    picked = {}

    def pick(y):
        got = picked.get(y)
        if got is None:
            row = data[y * stride:y * stride + w * step]
            got = bytes(map(row.__getitem__, index))
            if alpha_index:
                alpha = bytes(map(row.__getitem__, alpha_index))
                got = bytes((got[i] * alpha[i // 3] + 127) // 255 for i in range(len(got)))
            picked.clear()
            picked[y] = got
        return got

    kk = k * k
    lines = []
    sample = []
    for j in range(size):
        sums = list(map(sum, zip(*[pick(ys[j * k + p]) for p in range(k)])))
        chans = []
        for c in range(3):
            ch = sums[c::3]
            chans.append(list(map(sum, zip(*[ch[p::k] for p in range(k)]))))
        red, green, blue = chans
        line = bytearray()
        bayer = _BAYER[(j & 3) * 4:(j & 3) * 4 + 4]
        for i in range(size):
            d = bayer[i & 3] * 255 * kk + 127 * kk
            r5 = (red[i] * 496 + d) // (4080 * kk)
            g6 = (green[i] * 1008 + d) // (4080 * kk)
            b5 = (blue[i] * 496 + d) // (4080 * kk)
            v = (r5 << 11) | (g6 << 5) | b5
            line.append(v & 255)
            line.append(v >> 8)
        lines.append(bytes(line))
        if j % 3 == 1:
            sample += [(red[i] // kk, green[i] // kk, blue[i] // kk) for i in range(1, size, 3)]
    return lines, background_from(sample)


# --------------------------------------------------------------------------
# Text for the Navigon: title, artist and album as a small picture
# --------------------------------------------------------------------------
#
# The Navigon has no fonts for most of the world's scripts, so the PC
# draws the three lines and sends them as a picture: on Windows with the
# system's own text drawing (every script the PC can show, in the font
# named with --font), otherwise with the small set of letters built into
# this file (Latin letters only).
#
# A style is (height of the letters in pixels, bold or not). An engine
# offers width(text, style) and draw(width, height, items), where items is
# a list of (text, style, top, line height): each text is drawn on one
# line, cut with "..." if it is too wide. draw returns the picture as a
# list of byte strings, one per line, one byte per pixel (0..255).

class TextError(Exception):
    pass


class GdiText(object):
    """text drawing with Windows (GDI), four times larger than needed and then scaled down"""

    SCALE = 4

    def __init__(self, face='Segoe UI'):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        self.face = face

        class BitmapHeader(ctypes.Structure):
            _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
                        ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD),
                        ('biCompression', wintypes.DWORD), ('biSizeImage', wintypes.DWORD),
                        ('biXPelsPerMeter', wintypes.LONG), ('biYPelsPerMeter', wintypes.LONG),
                        ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD)]

        class Size(ctypes.Structure):
            _fields_ = [('cx', wintypes.LONG), ('cy', wintypes.LONG)]

        self.BitmapHeader, self.Size, self.RECT = BitmapHeader, Size, wintypes.RECT
        gdi = ctypes.WinDLL('gdi32')
        user = ctypes.WinDLL('user32')
        void = ctypes.c_void_p
        gdi.CreateCompatibleDC.restype = void
        gdi.CreateCompatibleDC.argtypes = [void]
        gdi.CreateDIBSection.restype = void
        gdi.CreateDIBSection.argtypes = [void, ctypes.POINTER(BitmapHeader), wintypes.UINT, ctypes.POINTER(void),
                                         void, wintypes.DWORD]
        gdi.SelectObject.restype = void
        gdi.SelectObject.argtypes = [void, void]
        gdi.CreateFontW.restype = void
        gdi.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
        gdi.SetTextColor.restype = wintypes.DWORD
        gdi.SetTextColor.argtypes = [void, wintypes.DWORD]
        gdi.SetBkMode.restype = ctypes.c_int
        gdi.SetBkMode.argtypes = [void, ctypes.c_int]
        gdi.GetTextExtentPoint32W.restype = wintypes.BOOL
        gdi.GetTextExtentPoint32W.argtypes = [void, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(Size)]
        gdi.GdiFlush.restype = wintypes.BOOL
        gdi.GdiFlush.argtypes = []
        gdi.DeleteObject.restype = wintypes.BOOL
        gdi.DeleteObject.argtypes = [void]
        gdi.DeleteDC.restype = wintypes.BOOL
        gdi.DeleteDC.argtypes = [void]
        user.DrawTextW.restype = ctypes.c_int
        user.DrawTextW.argtypes = [void, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT),
                                   wintypes.UINT]
        self.gdi, self.user = gdi, user
        # one try, so that a system without these functions is noticed at the start
        self.width('A', (15, False))

    def _font(self, style):
        height, bold = style
        # smooth edges (quality 4) at four times the size: evenly smooth after scaling down
        font = self.gdi.CreateFontW(-height * self.SCALE, 0, 0, 0, 700 if bold else 400, 0, 0, 0, 1, 0, 0, 4, 0,
                                    self.face)
        if not font:
            raise TextError('Windows gave no font')
        return font

    def width(self, text, style):
        ct = self.ct
        dc = self.gdi.CreateCompatibleDC(None)
        if not dc:
            raise TextError('Windows gave no drawing surface')
        try:
            font = self._font(style)
            old = self.gdi.SelectObject(dc, font)
            size = self.Size(0, 0)
            ok = self.gdi.GetTextExtentPoint32W(dc, text, len(text.encode('utf-16-le')) // 2, ct.byref(size))
            self.gdi.SelectObject(dc, old)
            self.gdi.DeleteObject(font)
            if not ok:
                raise TextError('Windows could not measure the text')
            return (int(size.cx) + self.SCALE - 1) // self.SCALE
        finally:
            self.gdi.DeleteDC(dc)

    def draw(self, width, height, items):
        ct = self.ct
        k = self.SCALE
        big_w, big_h = width * k, height * k
        dc = self.gdi.CreateCompatibleDC(None)
        if not dc:
            raise TextError('Windows gave no drawing surface')
        bitmap = None
        try:
            header = self.BitmapHeader(40, big_w, -big_h, 1, 32, 0, 0, 0, 0, 0, 0)     # top line first
            bits = ct.c_void_p()
            bitmap = self.gdi.CreateDIBSection(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
            if not bitmap or not bits.value:
                raise TextError('Windows gave no picture memory')
            ct.memset(bits.value, 0, big_w * big_h * 4)
            old_bitmap = self.gdi.SelectObject(dc, bitmap)
            self.gdi.SetBkMode(dc, 1)                   # nothing behind the letters
            self.gdi.SetTextColor(dc, 0x00FFFFFF)
            for text, style, top, line in items:
                if not text:
                    continue
                font = self._font(style)
                old_font = self.gdi.SelectObject(dc, font)
                box = self.RECT(0, top * k, big_w, (top + line) * k)
                # one line, centred in its height, "&" is a plain character, "..." when it is too wide
                self.user.DrawTextW(dc, text, -1, ct.byref(box), 0x20 | 0x04 | 0x800 | 0x8000)
                self.gdi.SelectObject(dc, old_font)
                self.gdi.DeleteObject(font)
            self.gdi.GdiFlush()
            raw = ct.string_at(bits.value, big_w * big_h * 4)
            self.gdi.SelectObject(dc, old_bitmap)
        finally:
            if bitmap:
                self.gdi.DeleteObject(bitmap)
            self.gdi.DeleteDC(dc)
        # the green part of every pixel; then each small pixel is the mean of k x k large ones
        grey = raw[1::4]
        kk = k * k
        rows = []
        for y in range(height):
            parts = []
            for j in range(k):
                line = grey[(y * k + j) * big_w:(y * k + j + 1) * big_w]
                parts += [line[p::k] for p in range(k)]
            rows.append(bytes((v + kk // 2) // kk for v in map(sum, zip(*parts))))
        return rows


class BuiltinText(object):
    """text drawing with the letters built into this file (Latin letters; other signs become '?')"""

    def __init__(self):
        raw = zlib.decompress(base64.b64decode(''.join(FONT_DATA.split())))
        if raw[:4] != b'NLF1':
            raise TextError('built-in letters damaged')
        self.fonts = {}
        pos = 5
        for _ in range(raw[4]):
            height, bold, ascent, descent, count = struct.unpack_from('<BBBBH', raw, pos)
            pos += 6
            glyphs = {}
            for _ in range(count):
                code, advance, left, top, w, h = struct.unpack_from('<HBbbBB', raw, pos)
                pos += 7
                size = ((w + 1) // 2) * h
                glyphs[code] = (advance, left, top, w, h, raw[pos:pos + size])
                pos += size
            self.fonts[(height, bool(bold))] = (ascent, descent, glyphs)

    def _font(self, style):
        height, bold = style
        # the nearest of the built-in sizes
        key = min(self.fonts, key=lambda f: (f[1] != bool(bold), abs(f[0] - height)))
        return self.fonts[key]

    @staticmethod
    def _glyph(glyphs, ch):
        g = glyphs.get(ord(ch))
        if g is not None:
            return g
        if unicodedata.combining(ch) or unicodedata.category(ch) in ('Cf', 'Mn', 'Me'):
            return None                 # an accent or an invisible sign on its own: left out
        # an accented letter that is not there: the plain letter; anything else: a question mark
        base = unicodedata.normalize('NFKD', ch)
        if base and base[0] != ch:
            g = glyphs.get(ord(base[0]))
        return g if g is not None else glyphs.get(ord('?'))

    def _run(self, text, style):
        _, _, glyphs = self._font(style)
        return [g for g in (self._glyph(glyphs, ch) for ch in text) if g is not None]

    def width(self, text, style):
        return sum(g[0] for g in self._run(text, style))

    def draw(self, width, height, items):
        canvas = [bytearray(width) for _ in range(height)]
        for text, style, top, line in items:
            if not text:
                continue
            ascent, descent, glyphs = self._font(style)
            run = self._run(text, style)
            if sum(g[0] for g in run) > width:
                dots = self._run('...', style)
                room = width - sum(g[0] for g in dots)
                kept = []
                for g in run:
                    if g[0] > room:
                        break
                    room -= g[0]
                    kept.append(g)
                run = kept + dots
            base = top + (line - ascent - descent + 1) // 2 + ascent
            x = 0
            for advance, left, gtop, w, h, data in run:
                stride = (w + 1) // 2
                for j in range(h):
                    y = base - gtop + j
                    if not 0 <= y < height:
                        continue
                    row = canvas[y]
                    for i in range(w):
                        b = data[j * stride + i // 2]
                        a = (b & 15) if i & 1 else (b >> 4)
                        px = x + left + i
                        if a and 0 <= px < width:
                            row[px] = max(row[px], a * 17)
                x += advance
        return [bytes(row) for row in canvas]


def clean_text(text, limit=160):
    """what a player reports, made fit for one line: no control characters, no runs of blanks"""
    if not isinstance(text, str):
        return ''
    out = []
    for ch in text:
        if ch in '\t\r\n\x0b\x0c' or unicodedata.category(ch) in ('Zs', 'Zl', 'Zp'):
            out.append(' ')
        elif unicodedata.category(ch) in ('Cc', 'Cs', 'Co', 'Cn'):
            continue
        else:
            out.append(ch)
    text = ' '.join(''.join(out).split())
    return text[:limit]


def split_title(engine, text, style, width):
    """a title that is too wide for one line, as two: (first line, rest); the rest may still be too wide"""
    words = text.split(' ')
    first = ''
    for i in range(len(words)):
        trial = ' '.join(words[:i + 1])
        if engine.width(trial, style) > width:
            break
        first = trial
    else:
        return text, ''
    if not first:
        # a single word wider than the line: cut inside it
        low, high = 1, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if engine.width(text[:mid], style) <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low], text[low:]
    return first, text[len(first):].strip()


TEXT_WHITE, TEXT_RED, TEXT_GREY = (0xFF, 0xFF, 0xFF), (0xFF, 0x4D, 0x4F), (0x9A, 0xA0, 0xA8)


def text_picture(engine, width, height, title, artist, album, plain=False):
    """
    The block of text for the Navigon. Returns (lines, colours, y2, y3):
    lines is a dict line number -> bytes (4 bits per pixel, left pixel in
    the upper half, empty bytes at the end left out); the colours belong
    to the lines 0..y2-1, y2..y3-1 and y3.. of the block. plain: the
    second line in grey instead of red (for notes like "Nothing is
    playing").
    """
    # the layout was drawn for a block 70 pixels high; other sizes scale with it
    def sc(v):
        return max((v * height + 35) // 70, 1)
    big, small = (sc(22), True), (sc(15), False)
    second = TEXT_GREY if plain else TEXT_RED
    if title and not album and engine.width(title, big) > width:
        # no album: the title may take two lines
        first, rest = split_title(engine, title, big, width)
        items = [(first, big, 0, sc(25)), (rest, big, sc(25), sc(25)), (artist, small, sc(51), height - sc(51))]
        colours, y2, y3 = (TEXT_WHITE, second, TEXT_GREY), sc(51), height
    else:
        items = [(title, big, 0, sc(26)), (artist, small, sc(29), sc(19)), (album, small, sc(51), height - sc(51))]
        colours, y2, y3 = (TEXT_WHITE, second, TEXT_GREY), sc(29), sc(51)
        if not artist and album:
            # nothing in the middle: the album moves up
            items[1], items[2] = (album, small, sc(29), sc(19)), ('', small, sc(51), height - sc(51))
            colours = (TEXT_WHITE, TEXT_GREY, TEXT_GREY)
    rows = engine.draw(width, height, items)
    if len(rows) != height or any(len(row) != width for row in rows):
        raise TextError('the text picture has the wrong size')
    lines = {}
    for y, row in enumerate(rows):
        if not any(row):
            continue
        if width & 1:
            row += b'\0'
        packed = bytes((((row[i] * 15 + 127) // 255) << 4) | ((row[i + 1] * 15 + 127) // 255)
                       for i in range(0, len(row), 2)).rstrip(b'\0')
        if packed:
            lines[y] = packed
    return lines, colours, y2, y3


# --------------------------------------------------------------------------
# From "what is playing" to what the Navigon shows
# --------------------------------------------------------------------------

class Tile(object):
    """a picture for the Navigon: the cover ('c') or the block of text ('t')"""

    def __init__(self, kind, key, rows, words, head=None):
        self.kind = kind            # 't', 'c'; since 1.3 also 'p1'..'p4' (text slots), 'a0'..'a7' (people)
        self.key = key              # tells one content from another
        self.rows = rows            # [(line number, bytes), ...]
        self.words = words          # what the line that announces it says after the number and the kind
        self.head = head or kind    # the kind as the announcing line says it


def hex_colour(rgb):
    return '%02x%02x%02x' % tuple(rgb)


def cover_tile(key, size, lines, background):
    return Tile('c', key, list(enumerate(lines)), '%d %d %d %s' % (size, size, len(lines), hex_colour(background)))


def no_cover_tile(key):
    return Tile('c', key, [], '0 0 0 ' + hex_colour(IDLE_BACKGROUND))


def text_tile(key, width, height, picture):
    lines, colours, y2, y3 = picture
    return Tile('t', key, sorted(lines.items()), '%d %d %d %s %s %s %d %d' % (
        width, height, len(lines), hex_colour(colours[0]), hex_colour(colours[1]), hex_colour(colours[2]), y2, y3))


def png_encode(width, height, rgb):
    """a PNG file from width * height * 3 bytes (red, green, blue), for the demo"""
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(body, zlib.crc32(kind)) & 0xFFFFFFFF)
    raw = b''.join(b'\0' + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))
    return (_PNG_START + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


# ---- text and pictures for the Navigon's modes ------------------------------

SLOT_SIZES = {1: (300, 26), 2: (152, 160), 3: (120, 100), 4: (156, 40), 5: (432, 180), 6: (150, 20),
              7: (426, 176), 8: (422, 60), 9: (432, 180), 10: (180, 144)}
# 7, 8: the Messages screen (4 x 44 lines), the banner (2.3.1); 9: the lyrics (2.4); 10: beside the Tarkov map (2.5)
MSG_ROW = 44                # lines per message in slot 7
MSG_FACES = 4               # pictures of the senders of the messages: a8 .. a11 (2.3.1)
SLOT_ROW = 20               # lines per name in slots 2 and 3
DC_MAX = 8                  # people shown in the Discord panel
MX_ROWS = 5                 # rows of the mixer (the first one is the PC's own volume)
AVATAR = 28                 # pictures of people: 28 x 28


def pack_text_rows(rows, width):
    """a picture with one byte per pixel as the Navigon wants it: {line: 4 bits per pixel}, empty lines left out"""
    lines = {}
    for y, row in enumerate(rows):
        if not any(row):
            continue
        row = bytes(row)
        if width & 1:
            row += b'\0'
        packed = bytes((((row[i] * 15 + 127) // 255) << 4) | ((row[i + 1] * 15 + 127) // 255)
                       for i in range(0, len(row), 2)).rstrip(b'\0')
        if packed:
            lines[y] = packed
    return lines


def slot_tile(slot, key, lines, c1=TEXT_WHITE, c2=TEXT_GREY, y2=None):
    w, h = SLOT_SIZES[slot]
    return Tile('p%d' % slot, key, sorted(lines.items()), '%d %d %d %d %s %s %d' % (
        slot, w, h, len(lines), hex_colour(c1), hex_colour(c2), h if y2 is None else y2), head='p')


def avatar_tile(k, key, lines, colour):
    if lines is None:
        return Tile('a%d' % k, key, [], '%d 0 0 0 %s' % (k, hex_colour(colour)), head='a')
    return Tile('a%d' % k, key, list(enumerate(lines)), '%d %d %d %d %s' % (
        k, AVATAR, AVATAR, AVATAR, hex_colour(colour)), head='a')


class Painter(object):
    """draws text with Windows if it can, else with the built-in letters (see Media.draw_text)"""

    def __init__(self, out, font='Segoe UI', plain=False):
        self.out = out
        self.font = font
        self.plain = plain
        self.engine = None

    def _engine(self):
        if self.engine is None:
            if IS_WINDOWS and not self.plain:
                try:
                    self.engine = GdiText(self.font)
                except Exception as e:
                    self.out.note('modes: Windows cannot be used for drawing text (%r)' % (e,))
            if self.engine is None:
                self.engine = BuiltinText()
        return self.engine

    def width(self, text, style):
        """how wide draw() would make it"""
        engine = self._engine()
        if isinstance(engine, BuiltinText) and style[0] < 19:
            style = (15, False)
        try:
            return engine.width(text, style)
        except Exception:
            return BuiltinText().width(text, (15, False) if style[0] < 19 else style)

    def draw(self, width, height, items):
        engine = self._engine()
        if isinstance(engine, BuiltinText):
            # the built-in letters come in two sizes only: small text gets the small ones
            items = [(t, (15, False) if st[0] < 19 else st, top, line) for t, st, top, line in items]
        try:
            rows = engine.draw(width, height, items)
        except Exception as e:
            if isinstance(engine, BuiltinText):
                raise
            self.out.note('modes: drawing text with Windows failed (%r); the built-in letters are used' % (e,))
            self.engine = BuiltinText()
            rows = self.engine.draw(width, height, items)
        if len(rows) != height or any(len(r) != width for r in rows):
            raise TextError('the text picture has the wrong size')
        return rows

    def stack(self, slot, names, size=14, bold=True):
        """names one under the other, SLOT_ROW lines each"""
        w, h = SLOT_SIZES[slot]
        items = [(clean_text(n, 80), (size, bold), i * SLOT_ROW, SLOT_ROW) for i, n in enumerate(names)]
        return pack_text_rows(self.draw(w, h, items), w)


def avatar_colour(user_id):
    colours = ((88, 101, 242), (116, 127, 141), (59, 165, 93), (250, 166, 26), (237, 66, 69), (235, 69, 158))
    try:
        return colours[(int(user_id) >> 22) % 6]
    except (TypeError, ValueError):
        return colours[0]


# The letters of BuiltinText (made by tools/gen_pcfont.py from the DejaVu
# Sans fonts): base64 of packed data, see that file for the layout.
FONT_DATA = '''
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
'''
