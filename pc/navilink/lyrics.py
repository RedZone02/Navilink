"""NaviLink: the words of the song playing, in time, for the Navigon's lyrics screen.

The words come from LRCLIB (lrclib.net: free, no account), once a song. The PC draws the five
lines around the one being sung as a picture (slot 9: any language), a little before their
time, so that the picture is on the Navigon when the line starts.

The line "U st pos dur playing": st 0 nothing playing, 1 looking, 2 none found, 3 in time,
4 found but not in time (the first lines are shown), 5 LRCLIB not reachable, 6 switched off (settings).
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import STOP, VERSION
from .pictures import SLOT_SIZES, pack_text_rows, slot_tile
from .messages import _put, _text

LRCLIB = 'https://lrclib.net/api/'
AGENT = 'NaviLink %s (PC companion for a Navigon; https://github.com/RedZone02)' % VERSION
LEAD = 0.5              # seconds: a line's picture is made this much before its time
ROWS = ((0, 32, 17, False), (32, 34, 19, False), (66, 48, 26, True), (114, 34, 19, False), (148, 32, 17, False))
#        top, height, size, bold: the two lines before, the one sung, the two after (180 lines in all)

_STAMP = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')


LAST_WIDTH = 284        # the fifth line: the Navigon's keys are to the right of it


def split_line(text):
    """a long line in two, at the space nearest its middle"""
    mid = len(text) // 2
    spaces = [i for i, c in enumerate(text) if c == ' ']
    if not spaces:
        return text[:mid], text[mid:]
    cut = min(spaces, key=lambda i: abs(i - mid))
    return text[:cut], text[cut + 1:]


def parse_lrc(text):
    """"[01:02.50] words" lines -> [(seconds, words)], in time order; lines without a time are left out"""
    out = []
    for line in (text or '').splitlines():
        stamps = _STAMP.findall(line)
        words = _STAMP.sub('', line).strip()
        for m, s in stamps:
            out.append((int(m) * 60 + float(s), words))
    out.sort(key=lambda x: x[0])
    return out


def lrclib_fetch(title, artist, album, duration, opener=urllib.request.urlopen):
    """{'synced': [(t, words)], 'plain': [words]} or None (not found); raises OSError when not reachable"""
    def get(path, params):
        url = LRCLIB + path + '?' + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={'User-Agent': AGENT})
        try:
            with opener(req, timeout=10) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise OSError('LRCLIB answered %s' % e.code)

    def found(item):
        if not item or item.get('instrumental'):
            return None
        synced = parse_lrc(item.get('syncedLyrics') or '')
        plain = [l.strip() for l in (item.get('plainLyrics') or '').splitlines() if l.strip()]
        return {'synced': synced, 'plain': plain} if synced or plain else None

    params = {'track_name': title, 'artist_name': artist}
    if album:
        params['album_name'] = album
    if duration:
        params['duration'] = int(round(duration))
    got = found(get('get', params))
    if got is not None and got['synced']:
        return got
    # not that one exactly: the closest in length, with words in time first
    hits = get('search', {'track_name': title, 'artist_name': artist}) or []
    best = None
    for item in hits if isinstance(hits, list) else []:
        f = found(item)
        if f is None:
            continue
        off = abs(float(item.get('duration') or 0) - duration) if duration else 0
        if duration and off > 8:
            continue
        rank = (0 if f['synced'] else 1, off)
        if best is None or rank < best[0]:
            best = (rank, f)
    if best is not None:
        return best[1]
    return got


DEMO_WORDS = (
    'the radio low, the city asleep', 'no one to call, nowhere to be', 'we keep the windows down tonight',
    'and chase the lights across the bay', 'until the morning finds us', 'a hundred streets we never named',
    'the engine hums the only song', 'we ever learned by heart', '(made-up words for the demo)')


def demo_fetch(title, artist, album, duration):
    """for --demo: made-up words, a line every 2.5 seconds"""
    return {'synced': [(1.0 + i * 2.5, w) for i, w in enumerate(DEMO_WORDS)], 'plain': list(DEMO_WORDS)}


class Lyrics(object):
    """follows the music; lines() and tiles() for the Navigon"""

    def __init__(self, out, music, fetch=lrclib_fetch, enabled=True):
        self.out = out
        self.enabled = enabled
        self.music = music
        self.fetch = fetch
        self.changed = None             # set by Panels: the line sung has changed
        self.lock = threading.Lock()
        self.song = None                # (title, artist, album)
        self.words = None               # {'synced', 'plain'} of self.song
        self.st = 0
        self.cache = {}
        self.index = None
        self.drawn = None
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.run, name='lyrics', daemon=True)
        self.thread.start()

    def stop(self):
        pass

    def player(self):
        try:
            return (self.music.summary or {}).get('player')
        except Exception:
            return None

    def timeline(self):
        tl = getattr(self.music, 'timeline', None)
        try:
            return tl() if tl is not None else None
        except Exception:
            return None

    def position(self, now=None):
        """(seconds into the song, its length, playing) or None"""
        tl = self.timeline()
        if tl is None:
            return None
        pos, dur, at, playing = tl
        now = time.time() if now is None else now
        if playing:
            pos += max(0.0, now - at)
        if dur:
            pos = min(pos, dur)
        return max(0.0, pos), dur, playing

    def run(self):
        while not STOP.wait(0.1):
            try:
                self.step()
            except Exception as e:
                self.out.note('lyrics: %r' % (e,))
                time.sleep(2.0)

    def step(self, now=None):
        p = self.player()
        song = None if p is None else (p.get('title') or '', p.get('artist') or '', p.get('album') or '')
        if song != self.song:
            with self.lock:
                self.song, self.words, self.index = song, None, None
                self.st = 6 if not self.enabled else 0 if song is None else 1
            if song is not None and self.enabled:
                self._look(song)
            self._poke()
        index = self.current(now)
        if index != self.index:
            self.index = index
            self._poke()

    def _poke(self):
        if self.changed is not None:
            self.changed.set()

    def _look(self, song):
        if song in self.cache:
            self._found(song, self.cache[song], 'cache')
            return
        pos = self.position()
        dur = pos[1] if pos else 0

        def go():
            try:
                got = self.fetch(song[0], song[1], song[2], dur)
            except OSError as e:
                with self.lock:
                    if self.song == song:
                        self.st = 5
                self.out.note('lyrics: LRCLIB not reachable (%s)' % e)
                self._poke()
                return
            self.cache[song] = got
            self._found(song, got, 'LRCLIB')

        threading.Thread(target=go, name='lyrics fetch', daemon=True).start()

    def _found(self, song, got, where):
        with self.lock:
            if self.song != song:
                return
            self.words = got
            self.st = 2 if got is None else 3 if got['synced'] else 4
        self.out.note('lyrics: %s - %s: %s (%s)' % (song[1], song[0], {2: 'none found', 3: 'in time',
                                                                       4: 'not in time'}[self.st], where))
        self._poke()

    def current(self, now=None):
        """the index of the line being sung (LEAD early), -1 before the first, None without words in time"""
        with self.lock:
            words = self.words
        if not words or not words['synced']:
            return None
        pos = self.position(now)
        if pos is None:
            return -1
        t = pos[0] + LEAD
        i = -1
        for k, (start, _) in enumerate(words['synced']):
            if start <= t:
                i = k
            else:
                break
        return i

    # ---- for the Navigon
    def lines(self, now=None):
        pos = self.position(now)
        with self.lock:
            st = self.st
        if pos is None:
            return {'U': 'U %d 0 0 0' % st}
        return {'U': 'U %d %d %d %d' % (st, int(pos[0]), int(pos[1] or 0), 1 if pos[2] else 0)}

    def five(self, now=None):
        """the five lines to show: two before, the one sung, two after"""
        with self.lock:
            words, st = self.words, self.st
        if not words:
            return None
        if st == 4 or not words['synced']:
            return (words['plain'] + [''] * 5)[:5]
        i = self.current(now)
        if i is None:
            return None
        texts = [w for _, w in words['synced']]
        out = []
        for k in range(i - 2, i + 3):
            out.append((texts[k] or '♪') if 0 <= k < len(texts) else '')
        return out

    def tiles(self, painter, now=None):
        """{'p9': the picture} when the lines have changed"""
        five = self.five(now)
        if five is None:
            return {}
        key = ('lyrics', self.song, tuple(five))
        if key == self.drawn:
            return {}
        self.drawn = key
        w, h = SLOT_SIZES[9]
        canvas = [bytearray(w) for _ in range(h)]
        for k, (text, (top, height, size, bold)) in enumerate(zip(five, ROWS)):
            if not text:
                continue
            room = w - 4 if k < 4 else LAST_WIDTH           # the last one stops before the Navigon's keys
            fits = [z for z in (size, size - 3, size - 6) if painter.width(text, (z, bold)) <= room]
            if fits or k != 2:
                rows, _ = _text(painter, text, (fits[0] if fits else size - 6, bold), room, height)
                if rows is not None:
                    _put(canvas, rows, 2, top)
                continue
            # the line sung, too long even smaller: on two lines
            half = height // 2
            for j, part in enumerate(split_line(text)):
                rows, _ = _text(painter, part, (half - 4, bold), room, half)
                if rows is not None:
                    _put(canvas, rows, 2, top + j * half)
        return {'p9': slot_tile(9, key, pack_text_rows(canvas, w))}
