"""
NaviLink PC - Music from the browser: the WebNowPlaying extension connects to this little
WebSocket server (WnpServer).
"""

import base64
import collections
import hashlib
import re
import select
import socket
import struct
import threading
import time

from .common import IS_WINDOWS, VERSION
from .pictures import MAX_PICTURE_BYTES


# --------------------------------------------------------------------------
# WebNowPlaying: what is playing in the browser
# --------------------------------------------------------------------------
#
# WebNowPlaying is a browser extension that tells other programs
# ("adapters") what is playing in the browser and lets them press play,
# pause, next and previous there. The extension connects to each adapter
# on a port of this computer and speaks WebSocket; this program is such an
# adapter. In the extension's settings it is added as a "custom adapter"
# with the port below.
#
# How the extension talks (its "revision 3"): after the adapter has said
# who it is, the extension sends one line of text for every change:
#   0 <id> <fields>   a player (a browser tab that can play) appeared
#   1 <id> <fields>   something about it changed; empty fields did not
#   2 <id>            it is gone
#   3 <event> <1|2>   an action asked for by the adapter worked / did not
# and, before the line that names a new cover, the cover itself as a PNG
# file (4 bytes with the player's id in front). The adapter asks for an
# action with "<id> <event number> <action> <value>".

WNP_PORT = 6284
WNP_HELLO = 'ADAPTER_VERSION %s.0;WNPLIB_REVISION 3'
WNP_FIELDS = ('id', 'name', 'title', 'artist', 'album', 'cover', 'state', 'position', 'duration', 'volume',
              'rating', 'repeat', 'shuffle', 'rating_system', 'available_repeat', 'can_set_state',
              'can_skip_previous', 'can_skip_next', 'can_set_position', 'can_set_volume', 'can_set_rating',
              'can_set_repeat', 'can_set_shuffle', 'created_at', 'updated_at', 'active_at')
WNP_TEXT_FIELDS = ('name', 'title', 'artist', 'album', 'cover')
WNP_PLAYING, WNP_PAUSED, WNP_STOPPED = 0, 1, 2
WNP_SET_STATE, WNP_SKIP_PREVIOUS, WNP_SKIP_NEXT = 0, 1, 2

WS_GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
WS_MAX_TEXT = 8 * 1024 * 1024
WS_MAX_BINARY = MAX_PICTURE_BYTES + 16

_WNP_SEPARATOR = re.compile(r'(?<!\\)\|')
_WNP_ID = re.compile(r'^(?:0|[1-9][0-9]{0,17})$')
WNP_LATE = 30.0         # seconds in which a line can still be overtaken by a newer one
WNP_LOW = 0xFFFFFFFF    # a cover comes with only this much of its player's number


def wnp_new_player():
    player = dict((name, 0) for name in WNP_FIELDS)
    for name in WNP_TEXT_FIELDS:
        player[name] = ''
    player['state'] = WNP_STOPPED
    player['volume'] = 100
    player['png'] = None                # the cover as the extension sent it
    player['known'] = False             # the line that introduces the player has arrived
    player['since'] = 0.0
    player['png_late'] = -1000.0
    player['stamps'] = {}               # field -> (the browser's time, the time here) of the line that set it
    return player


def wnp_fields(text):
    """the fields of a player line: separated by '|', a '|' inside a field is written as '\\|'"""
    return [part.replace('\\|', '|') for part in _WNP_SEPARATOR.split(text)[:-1]]


def wnp_apply(player, fields, now=0.0):
    """
    Takes over the fields that were sent. Returns the names of those that
    changed and of those that were left alone.

    The extension fetches a cover before it sends the line that names it,
    and does not hold other lines back meanwhile, so lines can arrive in
    another order than they were made in (skip two tracks quickly and the
    first one's cover may be the slower one). Every line says when it was
    made: a field is left alone if a line made later has set it already.
    """
    values = {}
    for name, raw in zip(WNP_FIELDS, fields):
        if raw == '':
            continue                    # not sent
        if name in WNP_TEXT_FIELDS:
            values[name] = '' if raw == '\x01' else raw
        else:
            try:
                values[name] = int(float(raw))
            except (ValueError, OverflowError):
                pass
    made = values.get('updated_at', 0)
    stamps = player['stamps']
    changed, late = [], []
    for name, value in values.items():
        if made > 0:
            newest = stamps.get(name)
            if newest is not None and newest[0] > made and now - newest[1] < WNP_LATE:
                late.append(name)
                continue
            stamps[name] = (made, now)
        if player.get(name) != value:
            player[name] = value
            changed.append(name)
    return changed, late


def wnp_active(players):
    """the player to show, chosen the way the extension itself does it for older adapters"""
    active = None
    newest = 0
    found = False
    for p in players:
        playing = p['state'] == WNP_PLAYING
        if playing and p['volume'] > 0 and p['active_at'] > newest:
            active, newest, found = p, p['active_at'], True
        elif playing and not found:
            active, newest = p, p['active_at']
        elif not playing and p['active_at'] > newest and not found:
            if active is None or active['state'] != WNP_PLAYING:
                active, newest = p, p['active_at']
    return active


def ws_accept_key(key):
    return base64.b64encode(hashlib.sha1(key.strip().encode('ascii', 'replace') + WS_GUID).digest()).decode('ascii')


def ws_unmask(data, key):
    """a browser hides what it sends behind four bytes used over and over: this takes them off"""
    n = len(data)
    if not n:
        return b''
    pad = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, 'little') ^ int.from_bytes(pad, 'little')).to_bytes(n, 'little')


def ws_frame(opcode, payload):
    """one complete message from the adapter (never hidden, never in parts)"""
    n = len(payload)
    if n < 126:
        head = bytes([0x80 | opcode, n])
    elif n < 65536:
        head = bytes([0x80 | opcode, 126]) + struct.pack('>H', n)
    else:
        head = bytes([0x80 | opcode, 127]) + struct.pack('>Q', n)
    return head + payload


def origin_allowed(origin):
    """
    Only a browser extension may talk to this port, not a web page: every
    page could try, and would be shown on the Navigon. A browser always
    says where a connection comes from; other programs usually do not.
    """
    if not origin or origin == 'null':
        return True
    scheme = origin.split(':', 1)[0].lower()
    return scheme.endswith('-extension') or scheme == 'extension'


class WnpConnection(object):
    def __init__(self, sock, number):
        self.sock = sock
        self.number = number
        self.inbuf = bytearray()
        self.out = bytearray()
        self.ready = False              # the WebSocket greeting is done
        self.closing = False
        self.since = time.time()
        self.heard = False              # the extension has said something
        self.warned = False
        self.parts = None               # a message that arrives in several parts
        self.parts_kind = 0
        self.parts_size = 0
        self.players = {}               # id -> player
        self.had_players = False        # a page with music was open in this browser
        self.pending = {}               # covers that no line has named yet: number -> (PNG, time)
        self.origin = ''


class WnpServer(threading.Thread):
    """the adapter: waits for the extension, keeps track of the players, passes actions on"""

    def __init__(self, out, port=WNP_PORT, version=VERSION):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.port = port
        self.hello = (WNP_HELLO % version).encode('ascii')
        self.stop_flag = False
        self.listener = None
        self.listen_error = None
        self.next_listen = 0.0
        self.conns = []
        self.count = 0
        self.actions = collections.deque()      # (connection number, player, action, value) from the main thread
        self.next_event = 0
        self.asked = {}                         # event number -> (action, time): the browser has not answered yet
        self.failed = collections.deque()       # actions the browser could not do
        self.summary = {'connected': False, 'player': None, 'seen': False}
        self.version = 0                        # goes up when the summary changes
        self.seen = False                       # the extension has been connected at least once
        self.said = None                        # what the window was told last: True connected, False not
        self.changed = threading.Event()
        self.refused = set()
        self.started = time.time()
        self.hinted = False
        try:
            self.wake_r, self.wake_w = socket.socketpair()
            self.wake_r.setblocking(False)
            self.wake_w.setblocking(False)
        except (OSError, AttributeError):
            self.wake_r = self.wake_w = None

    # ---- for the other threads
    def stop(self):
        self.stop_flag = True
        self._wake()

    def _wake(self):
        if self.wake_w is not None:
            try:
                self.wake_w.send(b'x')
            except OSError:
                pass

    def act(self, player, action, value=0):
        """asks the browser to do something with a player (as found in the summary)"""
        number, player_id = player['key']
        self.actions.append((number, player_id, action, value))
        self._wake()

    # ---- the thread
    def run(self):
        try:
            while not self.stop_flag:
                self._listen()
                self._round()
        except Exception as e:                  # never take the whole program down
            self.out.event('Music: the part that listens for the browser has stopped (%r).' % (e,))
        finally:
            for conn in list(self.conns):
                self._drop(conn, quiet=True)
            if self.listener is not None:
                try:
                    self.listener.close()
                except OSError:
                    pass
            self._summarise()

    def _listen(self):
        if self.listener is not None or time.time() < self.next_listen:
            return
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if IS_WINDOWS:
                # nobody else may take this port while it is in use here
                sock.setsockopt(socket.SOL_SOCKET, getattr(socket, 'SO_EXCLUSIVEADDRUSE', -5), 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', self.port))         # this computer only
            sock.listen(8)
            sock.setblocking(False)
        except OSError as e:
            if sock is not None:
                sock.close()
            self.next_listen = time.time() + 15.0
            if self.listen_error is None:
                self.listen_error = str(e)
                self.out.event('Music: port %d of this PC cannot be used (%s).' % (self.port, e))
                self.out.event('  Is a second NaviLink window open? Otherwise choose another port with')
                self.out.event('  --music-port and enter the same number in WebNowPlaying.')
            return
        if self.listen_error is not None:
            self.out.event('Music: port %d can be used now.' % self.port)
        self.listen_error = None
        self.listener = sock

    def _round(self):
        reading = [c.sock for c in self.conns]
        if self.listener is not None:
            reading.append(self.listener)
        if self.wake_r is not None:
            reading.append(self.wake_r)
        writing = [c.sock for c in self.conns if c.out]
        if not reading:
            time.sleep(0.5)
            return
        try:
            readable = select.select(reading, writing, [], 0.5)[0]
        except (OSError, ValueError):
            time.sleep(0.2)
            readable = []
            for conn in list(self.conns):       # a socket has gone bad: find it
                try:
                    select.select([conn.sock], [], [], 0)
                except (OSError, ValueError):
                    self._drop(conn)
        if self.wake_r is not None and self.wake_r in readable:
            try:
                self.wake_r.recv(256)
            except OSError:
                pass
        if self.listener is not None and self.listener in readable:
            self._accept()
        for conn in list(self.conns):
            if conn.sock in readable:
                self._read(conn)
        now = time.time()
        while self.actions:
            number, player_id, action, value = self.actions.popleft()
            passed_on = False
            for conn in self.conns:
                if conn.number == number and conn.ready and not conn.closing:
                    self.next_event = (self.next_event + 1) % 512
                    self.asked[self.next_event] = (action, now)
                    conn.out += ws_frame(1, ('%d %d %d %d' % (player_id, self.next_event, action, value)).encode('ascii'))
                    passed_on = True
            if not passed_on:
                self.failed.append(action)      # the browser has just gone
        for event in [e for e, (_, since) in self.asked.items() if now - since > 10.0]:
            del self.asked[event]
        if not self.hinted and self.count == 0 and self.listener is not None and now - self.started > 40.0:
            self.hinted = True
            self.out.event('Music: the browser has not connected yet. In the browser, click the WebNowPlaying')
            self.out.event('  symbol, choose "Add custom adapter" and type %d into its "Port" box.' % self.port)
            self.out.event('  (README.txt has the steps. Without WebNowPlaying, everything else still works.)')
        tidied = False
        for conn in self.conns:
            tidied = self._tidy(conn, time.monotonic()) or tidied
        if tidied:
            self._summarise()
        for conn in list(self.conns):
            if conn not in self.conns:
                continue
            if conn.out:
                self._write(conn)
            if conn in self.conns and conn.closing and not conn.out:
                self._drop(conn)
            elif not conn.ready and now - conn.since > 10.0:
                self._drop(conn, quiet=True)
            elif conn.ready and not conn.heard and not conn.warned and now - conn.since > 6.0:
                conn.warned = True
                self.out.event('Music: the browser has connected but says nothing. This needs version 3 of')
                self.out.event('  the WebNowPlaying extension; please update it in the browser.')

    def _accept(self):
        try:
            sock, _ = self.listener.accept()
        except OSError:
            return
        if len(self.conns) >= 8:
            sock.close()
            return
        try:
            sock.setblocking(False)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.count += 1
        self.conns.append(WnpConnection(sock, self.count))

    def _drop(self, conn, quiet=False):
        if conn in self.conns:
            self.conns.remove(conn)
        try:
            conn.sock.close()
        except OSError:
            pass
        if conn.ready and not quiet:
            if conn.had_players and not any(c.ready for c in self.conns):
                self.said = False
                self.out.event('Music: the browser has disconnected.')
            else:
                self.out.note('music: connection %d has ended' % conn.number)
        conn.players = {}
        self._summarise()

    def _write(self, conn):
        try:
            sent = conn.sock.send(bytes(conn.out[:65536]))
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            self._drop(conn)
            return
        del conn.out[:sent]

    def _read(self, conn):
        try:
            data = conn.sock.recv(262144)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            self._drop(conn)
            return
        if not data:
            self._drop(conn)
            return
        conn.inbuf += data
        try:
            if not conn.ready:
                self._greet(conn)
            if conn.ready:
                self._frames(conn)
        except Exception as e:                  # whatever arrives must not stop the thread
            self.out.note('music: connection %d closed after %r' % (conn.number, e))
            self._drop(conn)
            return
        self._summarise()

    def _greet(self, conn):
        """the WebSocket greeting: the browser asks in the form of a web request"""
        end = conn.inbuf.find(b'\r\n\r\n')
        if end < 0:
            if len(conn.inbuf) > 16384:
                raise ValueError('greeting too long')
            return
        head = bytes(conn.inbuf[:end]).decode('latin-1')
        del conn.inbuf[:end + 4]
        lines = head.split('\r\n')
        fields = {}
        for line in lines[1:]:
            name, sep, value = line.partition(':')
            if sep:
                fields[name.strip().lower()] = value.strip()
        key = fields.get('sec-websocket-key', '')
        conn.origin = fields.get('origin', '')
        if not lines[0].upper().startswith('GET ') or 'websocket' not in fields.get('upgrade', '').lower() or not key:
            conn.out += (b'HTTP/1.1 426 Upgrade Required\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n'
                         b'NaviLink: this port is for the WebNowPlaying browser extension.\r\n')
            conn.closing = True
            return
        if not origin_allowed(conn.origin):
            conn.out += b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n'
            conn.closing = True
            if conn.origin not in self.refused and len(self.refused) < 20:
                self.refused.add(conn.origin)
                self.out.event('Music: a web page (%s) tried to use the port for WebNowPlaying and was turned away.'
                               % conn.origin[:80])
            return
        conn.out += ('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                     'Sec-WebSocket-Accept: %s\r\n\r\n' % ws_accept_key(key)).encode('ascii')
        conn.out += ws_frame(1, self.hello)
        conn.ready = True
        conn.since = time.time()
        # A browser without a page with music may end the connection after a
        # while and come back with the next page it loads: said once only.
        if self.said is not True:
            self.said = True
            self.out.event('Music: the browser has connected (WebNowPlaying).')
        self.out.note('music: connection %d from %s' % (conn.number, conn.origin or 'a program'))

    def _frames(self, conn):
        buf = conn.inbuf
        while not conn.closing:
            if len(buf) < 2:
                return
            first, second = buf[0], buf[1]
            size = second & 0x7F
            pos = 2
            if size == 126:
                if len(buf) < 4:
                    return
                size = struct.unpack_from('>H', buf, 2)[0]
                pos = 4
            elif size == 127:
                if len(buf) < 10:
                    return
                size = struct.unpack_from('>Q', buf, 2)[0]
                pos = 10
            opcode = first & 0x0F
            if first & 0x70 or not second & 0x80:
                raise ValueError('not what a browser sends')
            if size > WS_MAX_BINARY or (opcode >= 8 and (size > 125 or not first & 0x80)):
                raise ValueError('message too large')
            if len(buf) < pos + 4 + size:
                return
            payload = ws_unmask(bytes(buf[pos + 4:pos + 4 + size]), bytes(buf[pos:pos + 4]))
            del buf[:pos + 4 + size]
            if opcode == 8:                             # goodbye
                conn.out += ws_frame(8, payload[:2])
                conn.closing = True
                return
            if opcode == 9:                             # "are you there?"
                conn.out += ws_frame(10, payload)
                continue
            if opcode == 10:
                continue
            if opcode in (1, 2):
                if conn.parts is not None:
                    raise ValueError('a new message inside another')
                conn.parts, conn.parts_kind, conn.parts_size = [], opcode, 0
            elif opcode != 0 or conn.parts is None:
                raise ValueError('unknown kind of message')
            conn.parts.append(payload)
            conn.parts_size += len(payload)
            if conn.parts_size > (WS_MAX_TEXT if conn.parts_kind == 1 else WS_MAX_BINARY):
                raise ValueError('message too large')
            if first & 0x80:
                message = b''.join(conn.parts)
                kind = conn.parts_kind
                conn.parts = None
                conn.heard = True
                if kind == 1:
                    self._text(conn, message.decode('utf-8', 'replace'))
                else:
                    self._binary(conn, message)

    # ---- what the extension says
    def _text(self, conn, text, now=None):
        kind, _, rest = text.partition(' ')
        if kind in ('0', '1'):
            id_text, _, fields = rest.partition(' ')
            if not _WNP_ID.match(id_text):
                return
            player_id = int(id_text)
            if now is None:
                now = time.monotonic()
            cover = conn.pending.pop(player_id & WNP_LOW, None)
            player = conn.players.get(player_id)
            if player is None:
                if len(conn.players) >= 64:
                    waiting = [k for k, p in conn.players.items() if not p['known']]
                    if kind != '0' or not waiting:
                        return
                    del conn.players[min(waiting, key=lambda k: conn.players[k]['since'])]
                # A line about a player can come before the line that introduces
                # it (that one waits for the cover). It is kept, not shown.
                player = wnp_new_player()
                player['key'] = (conn.number, player_id)
                player['since'] = now
                conn.players[player_id] = player
            if kind == '0':
                player['known'] = True
                conn.had_players = True
            sent = wnp_fields(fields)
            changed, late = wnp_apply(player, sent, now)
            player['id'] = player_id
            names_cover = len(sent) > 5 and sent[5] != ''
            if 'cover' in late:
                pass                            # the cover of a track that is over already
            elif names_cover and not player['cover']:
                player['png'] = None            # this track has none (or the browser could not fetch it)
            elif cover is not None:
                player['png'] = cover[0]
            elif 'cover' in changed and now - player['png_late'] > 5.0:
                player['png'] = None            # a new cover is named, but none has come
        elif kind == '2':
            if _WNP_ID.match(rest.strip()):
                conn.players.pop(int(rest.strip()), None)
        elif kind == '3':
            words = rest.split()
            if len(words) >= 2 and words[0].isdigit() and len(words[0]) <= 4:
                asked = self.asked.pop(int(words[0]), None)
                if words[1] == '2':
                    self.out.note('music: the browser could not do what was asked (event %s)' % words[0])
                    if asked is not None and time.time() - asked[1] < 3.0:
                        self.failed.append(asked[0])
        # anything else (for example "4 ...", a setting of the extension) is not needed here

    def _binary(self, conn, data, now=None):
        """
        A cover: a PNG file behind four bytes with its player's number, of
        which only the lower 32 bits fit (browsers number their tabs with
        large numbers). It comes just before the line that names it.
        """
        if len(data) < 4:
            return
        low = struct.unpack_from('<I', data, 0)[0]
        if low not in conn.pending and len(conn.pending) >= 8:
            del conn.pending[min(conn.pending, key=lambda k: conn.pending[k][1])]
        conn.pending[low] = (bytes(data[4:]), time.monotonic() if now is None else now)

    def _tidy(self, conn, now):
        """a cover that no line has named after half a second belongs to its player all the same"""
        changed = False
        for low, (png, since) in list(conn.pending.items()):
            if now - since < 0.5:
                continue
            owners = [p for k, p in conn.players.items() if k & WNP_LOW == low and p['known']]
            if owners:
                owners[0]['png'] = png
                owners[0]['png_late'] = now
                del conn.pending[low]
                changed = True
            elif now - since > 60.0:
                del conn.pending[low]
        for key, player in list(conn.players.items()):
            if not player['known'] and now - player['since'] > 120.0:
                del conn.players[key]           # was never introduced
        return changed

    def timeline(self):
        """2.4: (seconds in, length, when that was (time.time()), playing) of the player shown, or None"""
        try:
            players = []
            for conn in self.conns:
                players += [p for p in conn.players.values() if p['known']]
            p = wnp_active(players)
            if p is None or not p.get('duration'):
                return None
            stamp = p['stamps'].get('position')
            at = time.time() - (time.monotonic() - stamp[1]) if stamp else time.time()
            return float(p['position']), float(p['duration']), at, p['state'] == WNP_PLAYING
        except Exception:
            return None

    def _summarise(self):
        """what the rest of the program needs to know, as one object that is replaced as a whole"""
        players = []
        for conn in self.conns:
            players += [p for p in conn.players.values() if p['known']]
        connected = any(conn.ready and conn.heard for conn in self.conns)
        if connected:
            self.seen = True
        active = wnp_active(players)
        shown = None
        if active is not None and (active['title'] or active['artist']):
            shown = {'key': active['key'], 'name': active['name'], 'title': active['title'],
                     'artist': active['artist'], 'album': active['album'], 'state': active['state'],
                     'can_play': bool(active['can_set_state']), 'can_previous': bool(active['can_skip_previous']),
                     'can_next': bool(active['can_skip_next']), 'png': active['png']}
        old = self.summary
        same = old['connected'] == connected and old['seen'] == self.seen and \
            (old['player'] is None) == (shown is None)
        if same and shown is not None:
            same = all(old['player'][k] == shown[k] for k in shown if k != 'png') and \
                old['player']['png'] is shown['png']
        if not same:
            self.summary = {'connected': connected, 'player': shown, 'seen': self.seen}
            self.version += 1
            self.changed.set()
