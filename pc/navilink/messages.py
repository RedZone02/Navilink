"""
NaviLink PC - 2.3: Discord messages for the Navigon: its Messages screen, and a banner over any
screen when one comes. Discord sends them as notifications (discord.py); here they become the
lines "E" (one for each of the last four), and "O" (the two switches: banners, banners in games).

  E <number> <banner> <minutes ago> who|where|text      banner: 1 = show it as a banner (once)
  O <banners on> <banners in games>

The Navigon keeps the numbers it has seen, so a line sent again (now and then, or after a new
connection) shows no banner again; and a message older than 15 seconds never asks for one.
"""

import time

from .common import settings_write
from .gamemode import ascii_text
from .pictures import MSG_ROW, SLOT_SIZES, clean_text, pack_text_rows, slot_tile

SHOWN = 4               # the Messages screen shows this many
BANNER_AGE = 15.0       # seconds: a message older than this is no banner any more


def on_off(text, default=True):
    t = (text or '').strip().lower()
    if t in ('on', 'yes', '1', 'true'):
        return True
    if t in ('off', 'no', '0', 'false'):
        return False
    return default


def e_line(m, banner, now):
    minutes = max(0, int((now - m['when']) // 60))
    return 'E %d %d %d %s|%s|%s' % (m['id'], 1 if banner else 0, minutes, ascii_text(m['who'], 24) or '?',
                                    ascii_text(m['where'], 40), ascii_text(m['body'], 120))


# ---- 2.3.1: names and messages as pictures drawn on the PC (any language), slots 7 and 8 -------------

FAINT = 0.62            # the channel's name: fainter, so that it looks grey beside the name


def _put(canvas, rows, x0, y0, scale=1.0):
    """rows (one byte a pixel) into the canvas at x0, y0; the brighter pixel stays"""
    h, w = len(canvas), len(canvas[0])
    for j, row in enumerate(rows):
        y = y0 + j
        if not 0 <= y < h:
            continue
        line = canvas[y]
        for i, v in enumerate(row):
            if v and 0 <= x0 + i < w:
                v = int(v * scale)
                if v > line[x0 + i]:
                    line[x0 + i] = v


def _text(painter, text, style, width, height):
    """one line of text, at most width wide (Windows ends it with ... when it is longer): (rows, width used)"""
    if not text or width < 8:
        return None, 0
    used = min(width, painter.width(text, style) + 2)
    return painter.draw(used, height, [(text, style, 0, height)]), used


def _initial(name):
    for ch in clean_text(name, 40):
        if not ch.isspace():
            return ch.upper()
    return '?'


def draw_message(painter, canvas, m, x, y, line1, line2, top_width, body_width, sizes):
    """the first letter (in the round picture), name and place, the text"""
    big, name, place, body = sizes
    letter = _initial(m['who'])
    rows, used = _text(painter, letter, (big, True), 40, line1 + line2)
    if rows is not None:
        _put(canvas, rows, x + max(0, 16 - used // 2), y)
    nx = x + 38
    rows, used = _text(painter, clean_text(m['who'], 60), (name, True), top_width, line1)
    if rows is not None:
        _put(canvas, rows, nx, y)
    rest = top_width - used - 8
    rows, _ = _text(painter, clean_text(m['where'], 80), (place, False), rest, line1)
    if rows is not None:
        _put(canvas, rows, nx + used + 8, y, FAINT)
    rows, _ = _text(painter, clean_text(m['body'], 200), (body, False), body_width, line2)
    if rows is not None:
        _put(canvas, rows, nx, y + line1)


def messages_tile(painter, recent):
    """slot 7: the four messages of the Messages screen, MSG_ROW lines each; the time is the Navigon's"""
    w, h = SLOT_SIZES[7]
    canvas = [bytearray(w) for _ in range(h)]
    shown = recent[:SHOWN]
    for i, m in enumerate(shown):
        draw_message(painter, canvas, m, 0, i * MSG_ROW, 22, 22, w - 38 - 64, w - 38, (17, 15, 13, 15))
    key = ('msgs',) + tuple((m['id'], m['who'], m['where'], m['body']) for m in shown)
    return slot_tile(7, key, pack_text_rows(canvas, w))


def banner_tile(painter, m):
    """slot 8: the newest message, for the banner (\"tap: read\" is the Navigon's, at the top right)"""
    w, h = SLOT_SIZES[8]
    canvas = [bytearray(w) for _ in range(h)]
    draw_message(painter, canvas, m, 0, 0, 28, 32, w - 46 - 78, w - 46, (21, 17, 13, 17))
    return slot_tile(8, ('banner', m['id'], m['who'], m['where'], m['body']), pack_text_rows(canvas, w))


class MessageBoard(object):
    def __init__(self, out, settings=None, settings_path=None):
        settings = settings or {}
        self.out = out
        self.path = settings_path
        self.banners = on_off(settings.get('message_banners'), True)
        self.in_games = on_off(settings.get('banners_in_games'), True)

    def lines(self, recent, game_on, now=None):
        now = time.time() if now is None else now
        out = {'O': 'O %d %d' % (self.banners, self.in_games)}
        for i in range(SHOWN):
            if i < len(recent):
                m = recent[i]
                banner = self.banners and (self.in_games or not game_on) and now - m['when'] < BANNER_AGE
                out['E%d' % i] = e_line(m, banner, now)
        return out

    def tiles(self, painter, recent):
        """2.3.1: the pictures of the messages (slots 7 and 8), or {} when there is nothing new to draw"""
        key = tuple((m['id'], m['who'], m['where'], m['body']) for m in recent[:SHOWN])
        if not recent or key == getattr(self, '_drawn', None):
            return {}
        self._drawn = key
        return {'p7': messages_tile(painter, recent), 'p8': banner_tile(painter, recent[0])}

    def command(self, words):
        """from the Navigon: ['mb', 0/1] banners, ['mg', 0/1] banners in games"""
        if len(words) != 2 or words[0] not in ('mb', 'mg') or words[1] not in ('0', '1'):
            return False
        value = words[1] == '1'
        key = 'message_banners' if words[0] == 'mb' else 'banners_in_games'
        if words[0] == 'mb':
            self.banners = value
        else:
            self.in_games = value
        self.out.event('Messages: %s %s (on the Navigon).' % (
            'banners' if words[0] == 'mb' else 'banners while a game runs', 'on' if value else 'off'))
        try:
            settings_write({key: 'on' if value else 'off'}, self.path)
        except OSError as e:
            self.out.note('messages: the setting cannot be saved (%s)' % e)
        return True
