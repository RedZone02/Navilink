"""
NaviLink PC - The USB protocol: the lines between the PC and the Navigon (Link), and sending
pictures in checked batches (PictureSender).
"""

import base64
import random
import time
import zlib

from .pictures import MSG_FACES
from .common import IS_WINDOWS, LINK_REQUESTS, MODE_NAMES, STOP, menu_line, menu_parse

KEY_NAMES = {
    'prev': 'previous track',
    'play': 'play / pause',
    'next': 'next track',
    'vdn': 'volume down',
    'mute': 'mute',
    'vup': 'volume up',
}


# --------------------------------------------------------------------------
# Protocol
# --------------------------------------------------------------------------

def _field(value, low, high):
    if value is None:
        return None
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None
    return max(low, min(high, v))


def build_line(stats, now=None, media=None):
    """
    The line sent to the Navigon once per second. media: (player, what it
    can do) as Media.state() gives them; with it the line also says that
    this program sends cover and text ("np=1").
    """
    if now is None:
        now = time.localtime()
    parts = ['S']
    for key, value, low, high in (('ct', stats.ct, 0, 150), ('gt', stats.gt, 0, 150),
                                  ('cl', stats.cl, 0, 100), ('gl', stats.gl, 0, 100),
                                  ('rm', stats.rm, 0, 100)):
        v = _field(value, low, high)
        if v is not None:
            parts.append('%s=%d' % (key, v))
    parts.append('tm=%02d%02d' % (now.tm_hour, now.tm_min))
    if media is not None:
        parts.append('pl=%d cn=%d np=1' % (media[0] & 3, media[1] & 3))
    return (' '.join(parts) + '\n').encode('ascii')


class LineReader(object):
    """collects bytes from the Navigon into lines"""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        lines = []
        for b in bytearray(data):
            if b == 10:
                lines.append(self.buf.decode('ascii', 'replace').strip())
                self.buf = bytearray()
            elif b == 13:
                pass
            elif len(self.buf) < 600:
                self.buf.append(b)
        return [l for l in lines if l]


def picture_name(kind):
    return {'c': 'cover', 't': 'text', 'p': 'text of a mode', 'a': 'picture of a person', 'm': 'map'}[kind[0]]


class PictureSender(object):
    """
    Sends cover and text to the Navigon: a few lines, then the question
    "how far are you?", and on only when the Navigon has answered. So the
    PC never sends faster than the Navigon reads, and lines that got lost
    are noticed (the picture is then sent again in smaller pieces).
    """

    BATCH = 1500            # bytes before the Navigon is asked (four lines of a cover)
    WAIT = 1.5              # seconds to wait for its answer
    TRIES = 3

    def __init__(self, out):
        self.out = out
        self.enabled = False            # the Navigon wants pictures
        self.next_id = random.randint(1, 9999)
        self.kinds = ['t', 'c'] + ['p%d' % i for i in range(1, 11)] + ['a%d' % i for i in range(8 + MSG_FACES)] + ['m']
        self.order = list(self.kinds)   # which pictures go first (those of the screen shown)
        self.wanted = dict.fromkeys(self.kinds)
        self.shown = dict.fromkeys(self.kinds)      # key of the picture the Navigon has confirmed
        self.shown_id = dict.fromkeys(self.kinds, 0)
        self.given_up = {}              # kind -> (key, when)
        self.job = None
        self.pause_until = 0.0
        self.count = 0                  # pictures that arrived
        self.retries = 0

    @property
    def busy(self):
        return self.job is not None

    def hello(self, words):
        """the Navigon's hello line says whether it wants pictures and which ones it shows"""
        if words.get('np') != 1:
            self.enabled = False
            self.job = None
            return
        self.enabled = True
        for kind in self.kinds:
            word = {'t': 'ti', 'c': 'ci'}.get(kind, kind)
            if self.shown[kind] is not None and words.get(word) != self.shown_id[kind] and \
                    not (self.job is not None and self.job['tile'].kind == kind):
                self.shown[kind] = None         # it has lost the picture: send it again

    def want(self, kind, tile):
        self.wanted[kind] = tile

    def answer(self, pic_id, count, flag, now):
        job = self.job
        if job is None or pic_id != job['id'] or not job['waiting']:
            return
        job['waiting'] = False
        if flag == 2:
            kind = job['tile'].kind
            self.shown[kind] = job['tile'].key
            self.shown_id[kind] = job['id']
            self.count += 1
            self.job = None
        elif flag != 1 or count != job['count']:
            self._again(now, 'the Navigon has %d of %d lines' % (count, job['count']))

    def _again(self, now, why):
        job = self.job
        self.job = None
        self.retries += 1
        kind = job['tile'].kind
        what = picture_name(kind)
        if job['attempt'] >= self.TRIES:
            self.given_up[kind] = (job['tile'].key, now)
            self.out.note('pictures: the %s did not get through (%s); left out for now' % (what, why))
            return
        self.out.note('pictures: %s; sending the %s again in smaller pieces' % (why, what))
        self.pause_until = now + 0.2
        self._start(job['tile'], job['attempt'] + 1, max(job['batch'] // 2, 200))

    def _start(self, tile, attempt=1, batch=None):
        pic_id = self.next_id
        self.next_id = self.next_id % 9999 + 1
        self.job = {'tile': tile, 'id': pic_id, 'pos': 0, 'count': 0, 'crc': 0, 'waiting': False, 'since': 0.0,
                    'asked': 0, 'attempt': attempt, 'batch': batch or self.BATCH, 'begun': False}

    def abort(self, now):
        """the port did not take the data: what was on its way starts again later"""
        self.job = None
        self.pause_until = now + 0.5

    def step(self, now):
        """the bytes to send now (maybe none)"""
        if not self.enabled or now < self.pause_until:
            return b''
        job = self.job
        if job is not None:
            tile = job['tile']
            current = self.wanted[tile.kind]
            if current is None or current.key != tile.key:
                self.job = job = None           # something newer is wanted: the Navigon drops the old one itself
        if job is None:
            for kind in self.order:
                tile = self.wanted[kind]
                if tile is None or self.shown[kind] == tile.key:
                    continue
                gave = self.given_up.get(kind)
                if gave is not None and gave[0] == tile.key and now - gave[1] < 30.0:
                    continue
                self._start(tile)
                break
            job = self.job
            if job is None:
                return b''
        question = ('Q %d %d %08x\n' % (job['id'], job['count'], job['crc'])).encode('ascii')
        if job['waiting']:
            if now - job['since'] < self.WAIT:
                return b''
            if job['asked'] < 2:
                job['asked'] += 1               # perhaps only the answer got lost: ask once more
                job['since'] = now
                return question
            self._again(now, 'no answer from the Navigon')
            return b''
        tile = job['tile']
        out = []
        size = 0
        if not job['begun']:
            job['begun'] = True
            out.append(('I %d %s %s\n' % (job['id'], tile.head, tile.words)).encode('ascii'))
        while job['pos'] < len(tile.rows):
            y, data = tile.rows[job['pos']]
            line = b'R %d %d ' % (job['id'], y) + base64.b64encode(data) + b'\n'
            if size and size + len(line) > job['batch']:
                break
            out.append(line)
            size += len(line)
            job['crc'] = zlib.crc32(bytes((y & 255, y >> 8)) + data, job['crc']) & 0xFFFFFFFF
            job['count'] += 1
            job['pos'] += 1
        out.append(('Q %d %d %08x\n' % (job['id'], job['count'], job['crc'])).encode('ascii'))
        job['waiting'] = True
        job['since'] = now
        job['asked'] = 1
        return b''.join(out)


def time_line(now=None):
    t = time.localtime() if now is None else now
    return 'T %d %d %d %d %d %d %d' % (t.tm_year, t.tm_mon, t.tm_mday, t.tm_wday, t.tm_hour, t.tm_min, t.tm_sec)


def focus_done(out, phase):
    """the Navigon's focus timer finished a phase: a sound on the PC too"""
    text = {'0': 'Focus time is over: take a break.', '1': 'The break is over.',
            '2': 'The long break is over.'}.get(phase, 'The focus timer finished.')
    out.event('Focus timer: %s' % text)
    if IS_WINDOWS:
        try:
            import winsound
            winsound.MessageBeep(0x40)          # MB_ICONASTERISK
        except Exception:
            pass


def fmt(value, unit):
    return '--' if value is None else '%d%s' % (int(round(value)), unit)


class Link(object):
    """talks to the Navigon over one open serial port"""

    REFRESH = {'D': 5.0, 'X': 2.0, 'W': 60.0, 'B': 5.0, 'P': 10.0, 'G': 1.0, 'N': 30.0,
               'O': 20.0, 'E0': 30.0, 'E1': 30.0, 'E2': 30.0, 'E3': 30.0, 'V': 5.0, 'Y': 10.0, 'U': 5.0,
               'J': 10.0, 'Z': 20.0, 'F': 30.0, 'K': 2.0}   # sent again this often
    GAME_KINDS = ('O', 'E0', 'E1', 'E2', 'E3')   # only for a Navigon with game mode and messages (2.3)
    NEW_KINDS = ('B', 'P', 'p5', 'p6')      # only for a Navigon with the Buttons and Power modes (1.5)
    MSG_PICTURES = ('p7', 'p8')             # only for a Navigon that shows messages as pictures (2.3.1)
    FACE_KINDS = tuple('a%d' % (8 + i) for i in range(MSG_FACES))   # ... and the senders' pictures
    HUB_KINDS = ('G', 'N')                  # only for a Navigon with the PC hub (2.0)
    OBS_KINDS = ('V',)                      # only for a Navigon with the OBS screen (2.4)
    GRAPH_SCREEN = 22                       # 2.4: "Y" only while the Navigon shows its graph
    LYRICS_SCREEN = 23                      # ... "U" only while it shows the lyrics
    LYRICS_PICTURES = ('p9',)               # ... and their picture only to a Navigon that has them
    MAP_SCREEN = 24                         # 2.5: the Tarkov map's pictures only while the Navigon shows it
    TASKS_SCREEN = 12                       # 2.6: the apps only while the Navigon shows them
    MAP_PICTURES = ('m', 'p10')

    def __init__(self, out, ser, port_name, collector, keys, max_seconds=None, watch=None, media=None, panels=None):
        self.out = out
        self.panels = panels
        self.modes = False              # the Navigon has the menu with the modes (1.3)
        self.buttons_ok = False         # ... and the Buttons and Power modes (1.5)
        self.hub_ok = False             # ... and the PC hub (2.0)
        self.menu_ok = False            # ... and the menu's settings (2.2)
        self.game_ok = False            # ... and game mode, messages (2.3)
        self.msgpic_ok = False          # ... and messages as pictures (2.3.1)
        self.msgface_ok = False         # ... with the senders' pictures (2.3.1)
        self.obs_ok = False             # ... and OBS (2.4)
        self.lyrics_ok = False          # ... and the lyrics (2.4)
        self.map_ok = False             # ... and the Tarkov map (2.5)
        self.tasks_ok = False           # ... and Tasks (2.6)
        self.menu = None                # (order, hidden) as the Navigon has it
        self.mode_sent = {}             # line kind -> (text, when)
        self.screen = None
        self.watch = watch
        self.ser = ser
        self.port_name = port_name
        self.collector = collector
        self.keys = keys
        self.media = media
        self.sender = PictureSender(out) if media is not None else None
        self.reader = LineReader()
        self.max_seconds = max_seconds
        self.answering = False
        self.answered = False           # at least once on this connection
        self.last_answer = 0.0
        self.sent = 0
        self.write_failures = 0
        self.navigon = None             # what the Navigon says it is
        self.pictures_said = None
        self.sent_state = None
        self.last_line = 0.0
        self.next_send = None

    def hello(self, text):
        """the Navigon's hello line: its name and version, then what it can do as key=number"""
        words = text.split()
        name = ' '.join(w for w in words if '=' not in w)
        info = {}
        for w in words:
            key, sep, value = w.partition('=')
            if sep and value.isdigit() and len(value) <= 6:
                info[key] = int(value)
        if not self.answering or name != self.navigon:
            self.answering = True
            self.navigon = name
            self.out.event('The Navigon is answering (%s). The link is working.' % name)
            self.out.state('navigon', 'linked ' + self.port_name)
        if self.sender is None:
            return
        wants = info.get('np') == 1
        if wants:
            cover, width, height = info.get('cv', 132), info.get('tw', 240), info.get('th', 70)
            if 16 <= cover <= 256 and 32 <= width <= 480 and 16 <= height <= 272:
                self.media.set_sizes(cover, width, height)
            else:
                wants = False
                info['np'] = 0
        self.sender.hello(info)
        modes = wants and 'md' in info and self.panels is not None
        if modes != self.modes:
            self.modes = modes
            self.mode_sent = {}
            if modes:
                self.out.note('modes: the Navigon has the menu (Discord, mixer, focus timer, clock)')
        self.buttons_ok = modes and 'p5' in info
        self.hub_ok = modes and info.get('hb') == 1
        self.menu_ok = modes and info.get('mn') == 1
        self.game_ok = modes and info.get('gm') == 1
        self.obs_ok = modes and info.get('ob') == 1
        self.lyrics_ok = modes and 'p9' in info
        self.map_ok = modes and info.get('tk') == 1 and 'p10' in info
        self.tasks_ok = modes and info.get('ts') in (1, 2)
        if self.tasks_ok and getattr(self.panels, 'tasks', None) is not None:
            self.panels.tasks.form = info['ts']     # 2.7's Navigon (ts=2) takes the line with both lists
        self.msgpic_ok = modes and 'p7' in info
        self.msgface_ok = modes and 'a8' in info
        if modes:
            self.set_screen(info.get('md'))
        if wants != self.pictures_said:
            self.pictures_said = wants
            if wants:
                self.out.note('pictures: the Navigon shows cover and text')
            elif 'np' in info:
                self.out.event('This Navigon cannot show cover and text (its navilink_log.txt says why).')
                self.out.event('  Temperatures and buttons work as before.')
            else:
                self.out.event('The program on the Navigon is an older one: it shows the temperatures, but')
                self.out.event('  no cover and text. Copy the new ManualReader.exe to the Navigon for those.')

    SCREENS = {0: 'menu', 1: 'music', 2: 'Discord', 3: 'mixer', 4: 'focus timer', 5: 'clock', 6: 'buttons',
               7: 'power buttons', 8: 'PC hub', 9: 'game', 10: 'messages', 11: 'OBS', 12: 'tasks', 22: 'PC graph',
               23: 'lyrics',
               24: 'Tarkov map'}

    def set_screen(self, number):
        if number is None or number == self.screen:
            return
        self.screen = number
        self.out.note('modes: the Navigon shows the %s' % self.SCREENS.get(number, 'screen %s' % number))
        if number in (8, 9, 12, 23, 24):
            # 2.4: what that screen shows is sent at once, not at its next turn (the names of the PC's
            # parts are sent only every 30 s; the lyrics' line every 5)
            for kind in ('N', 'U', 'J', 'Z', 'F', 'K'):
                self.mode_sent.pop(kind, None)
        if self.panels is not None:
            self.panels.screen(number)
        if self.sender is not None:
            first = {2: ['p1', 'p2'] + ['a%d' % i for i in range(8)], 3: ['p3', 'p6'], 5: ['p4'],
                     6: ['p5'], 10: ['p7', 'p8'] + ['a%d' % (8 + i) for i in range(MSG_FACES)], 23: ['p9'],
                     24: ['p10', 'm']}.get(number, [])
            self.sender.order = first + [k for k in self.sender.kinds if k not in first]

    def command(self, words):
        """a button of a mode on the Navigon"""
        if not words or self.panels is None:
            return
        if words[0] == 'dc' and len(words) == 2 and self.panels.discord is not None:
            self.keys.count += 1
            self.panels.discord.command(words[1])
        elif words[0] in ('mx', 'mm', 'mp') and self.panels.mixer is not None:
            self.panels.mixer.command(words)
        elif words[0] == 'fc' and len(words) == 2:
            focus_done(self.out, words[1])
        elif words[0] == 'bt' and len(words) == 3 and self.panels.buttons is not None:
            self.keys.count += 1
            self.panels.buttons.press(words[1], words[2])
        elif words[0] == 'bp' and len(words) == 2 and self.panels.buttons is not None:
            try:
                self.panels.buttons.set_page(int(words[1]))
            except ValueError:
                pass
        elif words[0] == 'pw' and len(words) == 2 and self.panels.power is not None:
            self.keys.count += 1
            self.panels.power.command(words[1])
        elif words[0] == 'fb' and len(words) == 3 and self.panels.hub is not None:
            self.keys.count += 1
            self.panels.hub.command(words)
        elif words[0] in ('mb', 'mg') and getattr(self.panels, 'board', None) is not None:
            if self.panels.board.command(words):
                self.panels.changed.set()
        elif words[0] == 'gr' and len(words) == 3 and words[1].isdigit() and words[2].isdigit():
            self.panels.graph = (int(words[1]), int(words[2]))
            self.mode_sent.pop('Y', None)           # asked: sent at once, even if the same
            self.panels.changed.set()
        elif words[0] == 'ob' and getattr(self.panels, 'obs', None) is not None:
            self.keys.count += 1
            self.panels.obs.command(words)
            self.panels.changed.set()
        elif words[0] == 'tk' and len(words) in (2, 3) and all(w.isdigit() and len(w) <= 3 for w in words[1:]) \
                and getattr(self.panels, 'tarkov', None) is not None:
            self.panels.tarkov.command(int(words[1]), int(words[2]) if len(words) == 3 else None)
            self.panels.changed.set()
        elif words[0] == 'ts' and len(words) == 3 and all(w.isdigit() and len(w) <= 7 for w in words[1:]) \
                and getattr(self.panels, 'tasks', None) is not None:
            self.panels.tasks.command(int(words[1]), int(words[2]))
        elif words[0] == 'ao' and len(words) == 2 and self.panels.mixer is not None:
            self.keys.count += 1
            self.panels.mixer.command(['ao', words[1]])

    def handle(self, line, now=None):
        if now is None:
            now = time.time()
        if line.startswith('M '):
            self.last_answer = now
            self.answered = True
            word = line[2:].strip()
            if word.isdigit() and len(word) <= 2:
                self.set_screen(int(word))
        elif line.startswith('C '):
            self.last_answer = now
            self.answered = True
            self.command(line[2:].split()[:5])
        elif line.startswith('H '):
            self.last_answer = now
            self.answered = True
            self.hello(line[2:])
        elif line.startswith('A '):
            self.last_answer = now
            self.answered = True
            words = line.split()
            if self.sender is not None and len(words) == 4 and all(w.isdigit() and len(w) <= 6 for w in words[1:]):
                self.sender.answer(int(words[1]), int(words[2]), int(words[3]), now)
        elif line.startswith('L '):
            # 2.2: the Navigon's menu, at the start and whenever it changes
            self.last_answer = now
            self.answered = True
            menu = menu_parse(line.split()[1:])
            if menu is not None and menu != self.menu:
                self.menu = menu
                self.out.event('Menu of the Navigon: %s.' % ', '.join(
                    MODE_NAMES[v] + (' (hidden)' if (menu[1] >> v) & 1 else '') for v in menu[0]))
                self.out.state('menu', {'order': list(menu[0]), 'hidden': menu[1]})
        elif line.startswith('K '):
            self.last_answer = now
            self.answered = True
            name = line[2:].strip()
            if name in KEY_NAMES:
                player = None
                if self.media is not None and not self.keys.dry_run:
                    player = self.media.key(name)
                if player is not None:
                    self.keys.count += 1
                    self.out.event('Key from the Navigon: %s (passed to %s)' % (KEY_NAMES[name], player))
                else:
                    done = self.keys.send(name)
                    self.out.event('Key from the Navigon: %s%s' % (
                        KEY_NAMES[name], '' if done else ' (not pressed)'))
            else:
                self.out.event('Unknown key from the Navigon: %r' % name[:20])
        # anything else: ignored (a newer NaviLink may send more)

    def write(self, serial, data):
        """True if the port took all of it"""
        try:
            written = self.ser.write(data)
        except serial.SerialTimeoutException:
            written = 0
        return written is None or written == len(data)

    def step(self, serial, now):
        """
        One round: sends what is due and reads what has arrived. Returns
        (reason, rest): reason is None, or says why the link is over; rest
        is the time in seconds to wait before the next round.
        """
        if self.next_send is None:
            self.next_send = now
        # the values: once a second, and at once when the player starts or stops
        state = self.media.state() if self.media is not None else None
        due = now >= self.next_send
        if due or (state != self.sent_state and now - self.last_line >= 0.15):
            stats = self.collector.get()
            line = build_line(stats, media=state)
            if self.write(serial, line):
                self.sent += 1
                self.write_failures = 0
                self.sent_state = state
            else:
                self.write_failures += 1
                if self.write_failures == 1:
                    self.out.event('The Navigon is not taking data at the moment.')
                if self.write_failures >= 5:
                    return 'the Navigon stopped taking data', 0
            self.last_line = now
            if due:
                self.next_send = max(self.next_send + 1.0, now + 0.5)
                if self.watch is not None:
                    self.watch.look(quick_only=True)        # keeps the log of USB changes going
                if self.answering and now - self.last_answer > 12.0:
                    self.answering = False
                    if self.sender is not None:
                        self.sender.hello({})
                    self.out.event('The Navigon stopped answering (is NaviLink still on its screen?).')
                    self.out.state('navigon', 'silent ' + self.port_name)
                music = ''
                if self.media is not None and self.answering:
                    music = ' | music %s' % self.media.word()
                live = {'port': self.port_name, 'answering': self.answering, 'navigon': self.navigon,
                        'ct': stats.ct, 'cl': stats.cl, 'gt': stats.gt, 'gl': stats.gl, 'rm': stats.rm,
                        'keys': self.keys.count, 'music': None}
                if self.media is not None and self.answering:
                    try:
                        player = self.media.source.summary['player']
                        if player is not None:
                            live['music'] = {'word': self.media.word(), 'title': player.get('title') or '',
                                             'artist': player.get('artist') or '',
                                             'source': player.get('name') or ''}
                    except Exception:
                        pass
                self.out.state('live', live)
                self.out.status('%s %s | CPU %s %s | GPU %s %s | RAM %s%s | keys %d' % (
                    self.port_name, 'linked' if self.answering else 'waiting for an answer',
                    fmt(stats.ct, ' C'), fmt(stats.cl, '%'), fmt(stats.gt, ' C'), fmt(stats.gl, '%'),
                    fmt(stats.rm, '%'), music, self.keys.count))
        if self.media is not None:
            for name in self.media.failed():
                done = self.keys.send(name, count=False)
                self.out.event('  The player in the browser could not do it: %s' % (
                    'pressed as a key on the keyboard instead.' if done else 'key not pressed.'))
        # the lines of the modes: when they change, and again now and then
        if self.modes and self.answering:
            due = []
            sent = self.mode_sent.get('T')
            if sent is None or now - sent[1] >= 30.0:
                due.append(('T', time_line()))
            for kind, every in self.REFRESH.items():
                if kind in self.NEW_KINDS and not self.buttons_ok:
                    continue
                if kind in self.HUB_KINDS and not self.hub_ok:
                    continue
                if kind in self.GAME_KINDS and not self.game_ok:
                    continue
                if kind in self.OBS_KINDS and not self.obs_ok:
                    continue
                if kind == 'Y' and self.screen != self.GRAPH_SCREEN:
                    continue
                if kind == 'U' and self.screen != self.LYRICS_SCREEN:
                    continue
                if kind == 'J' and not self.map_ok:
                    continue
                if kind in ('Z', 'F') and not (self.map_ok and self.screen == self.MAP_SCREEN):
                    continue
                if kind == 'K' and not (self.tasks_ok and self.screen == self.TASKS_SCREEN):
                    continue
                text = self.panels.lines.get(kind)
                sent = self.mode_sent.get(kind)
                if text and (sent is None or sent[0] != text or now - sent[1] >= every):
                    due.append((kind, text))
            if due:
                data = ''.join(text + '\n' for _, text in due).encode('ascii', 'replace')
                if self.write(serial, data):
                    for kind, text in due:
                        self.mode_sent[kind] = (text, now)
        # 2.2: what the app asks for (the menu set on the PC)
        while True:
            try:
                req = LINK_REQUESTS.get_nowait()
            except Exception:
                break
            if req[0] == 'menu' and self.menu_ok and self.answering:
                self.write(serial, (menu_line(req[1], req[2]) + '\n').encode('ascii'))
                self.out.note('menu: set on the PC, sent to the Navigon')
        # cover and text, a few lines at a time
        if self.sender is not None and self.answering:
            self.sender.want('t', self.media.text)
            self.sender.want('c', self.media.cover)
            if self.modes:
                for kind, tile in list(self.panels.tiles.items()):
                    if kind in self.NEW_KINDS and not self.buttons_ok:
                        continue
                    if kind in self.MSG_PICTURES and not self.msgpic_ok:
                        continue
                    if kind in self.FACE_KINDS and not self.msgface_ok:
                        continue
                    if kind in self.LYRICS_PICTURES and not self.lyrics_ok:
                        continue
                    if kind in self.MAP_PICTURES and not (self.map_ok and self.screen == self.MAP_SCREEN):
                        self.sender.want(kind, None)    # 32 KB: only while the map is on the screen
                        continue
                    self.sender.want(kind, tile)
            data = self.sender.step(now)
            if data and not self.write(serial, data):
                self.sender.abort(now)
        # Only what has already arrived is read, so no read ever waits.
        # (Waiting reads end differently from driver to driver.)
        waiting = self.ser.in_waiting
        if waiting:
            data = self.ser.read(min(waiting, 4096))
            for line in self.reader.feed(data):
                self.handle(line, now)
            return None, 0
        if self.sender is not None and self.sender.busy:
            return None, 0.003          # an answer from the Navigon is on its way
        return None, 0.03

    ASLEEP = 15.0               # 2.5: a round this much later than it should: the PC was asleep
    REOPEN_SILENT = 25.0        # ... the Navigon answered, then not for this long: the port is opened again

    def run(self, serial, started):
        """returns when the port stops working; raises KeyboardInterrupt through"""
        last = time.time()
        opened = last
        while True:
            now = time.time()
            # 2.5: after sleep, Windows' port of the Navigon is often a new one: this one is closed and the
            # Navigon looked for again
            if now - last > self.ASLEEP:
                return 'the PC was asleep; looking for the Navigon again'
            last = now
            if self.answered and not self.answering and \
                    now - max(self.last_answer, opened) > self.REOPEN_SILENT:
                return 'no answer for %d s; opening the port again' % self.REOPEN_SILENT
            if self.max_seconds is not None and now - started >= self.max_seconds:
                return 'time'
            if STOP.is_set():
                return 'stopped'
            reason, rest = self.step(serial, now)
            if reason:
                return reason
            if rest:
                time.sleep(rest)
