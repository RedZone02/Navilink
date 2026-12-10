"""
NaviLink PC - The Discord voice panel: Discord's local interface (DiscordPipe), the panel's state
(Discord), and its demo.
"""

import collections
import itertools
import json
import os
import re
import socket
import struct
import threading
import time

from .common import HERE, IS_WINDOWS, SETTINGS_NAME, http_json, read_protected_json, write_protected_json


# ---- Discord -------------------------------------------------------------------
#
# Discord lets other programs on the same PC talk to it through a named
# pipe (\\.\pipe\discord-ipc-0; on Linux a socket). Messages are JSON with
# an 8-byte head (kind, length). To see the voice channel the program needs
# the user's permission once (Discord shows a window for it), which gives a
# code; with the code, the "client secret" of the application the user
# registered, and Discord's web service, the program gets a key ("token")
# that it keeps in navilink_discord_token.json for the next times.

DISCORD_TOKEN_NAME = 'navilink_discord_token.json'
DISCORD_SCOPES = ['rpc', 'rpc.voice.read', 'rpc.voice.write', 'rpc.notifications.read']   # 2.3: messages
MESSAGES_KEPT = 20
DND_SCOPE = 'messages.read'     # 2.3.1: messages also while Discord is on Do Not Disturb (MESSAGE_CREATE)
CHANNELS_NAME = 'navilink_discord_channels.json'
CHANNELS_KEPT = 40
DISCORD_REDIRECT = 'http://localhost'
DISCORD_TOKEN_URL = 'https://discord.com/api/oauth2/token'
OP_HANDSHAKE, OP_FRAME, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 3, 4


class DiscordGone(Exception):
    pass


class DiscordPipe(object):
    """the connection to the Discord program; never waits for data"""

    def __init__(self, paths=None):
        self.f = None
        self.sock = None
        self.buf = b''
        self.paths = paths

    def candidates(self):
        if self.paths:
            return list(self.paths)
        if IS_WINDOWS:
            return [r'\\.\pipe\discord-ipc-%d' % i for i in range(10)]
        dirs = [os.environ.get(k) for k in ('XDG_RUNTIME_DIR', 'TMPDIR', 'TMP', 'TEMP')] + ['/tmp']
        out = []
        for d in dirs:
            if not d:
                continue
            for sub in ('', 'app/com.discordapp.Discord', 'snap.discord'):
                for i in range(10):
                    out.append(os.path.join(d, sub, 'discord-ipc-%d' % i))
        return out

    def open(self):
        for path in self.candidates():
            try:
                if IS_WINDOWS and path.startswith('\\\\.\\pipe\\'):
                    self.f = open(path, 'r+b', buffering=0)
                    self._win_setup()
                else:
                    if not os.path.exists(path):
                        continue
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(2.0)
                    s.connect(path)
                    s.setblocking(False)
                    self.sock = s
                self.buf = b''
                return path
            except OSError:
                self.close()
        return None

    def _win_setup(self):
        import ctypes
        import msvcrt
        from ctypes import wintypes
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.PeekNamedPipe.restype = wintypes.BOOL
        k.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                    ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        self._peek = k.PeekNamedPipe
        self._handle = msvcrt.get_osfhandle(self.f.fileno())
        self._ct = ctypes
        self._dword = wintypes.DWORD

    def close(self):
        for thing in (self.f, self.sock):
            try:
                if thing is not None:
                    thing.close()
            except Exception:
                pass
        self.f = None
        self.sock = None

    def send(self, op, payload):
        data = json.dumps(payload).encode('utf-8')
        frame = struct.pack('<II', op, len(data)) + data
        try:
            if self.f is not None:
                self.f.write(frame)
            elif self.sock is not None:
                self.sock.setblocking(True)
                try:
                    self.sock.sendall(frame)
                finally:
                    self.sock.setblocking(False)
            else:
                raise DiscordGone('not connected')
        except OSError as e:
            raise DiscordGone(str(e))

    def _read_some(self):
        if self.f is not None:
            avail = self._dword(0)
            if not self._peek(self._handle, None, 0, None, self._ct.byref(avail), None):
                raise DiscordGone('the pipe was closed')
            if not avail.value:
                return b''
            data = self.f.read(min(avail.value, 65536))
            if not data:
                raise DiscordGone('the pipe was closed')
            return data
        if self.sock is not None:
            try:
                data = self.sock.recv(65536)
            except (BlockingIOError, InterruptedError):
                return b''
            except OSError as e:
                raise DiscordGone(str(e))
            if not data:
                raise DiscordGone('the connection was closed')
            return data
        raise DiscordGone('not connected')

    def frames(self):
        """the messages that have arrived: [(kind, object)]"""
        while True:
            data = self._read_some()
            if not data:
                break
            self.buf += data
            if len(self.buf) > 4 * 1024 * 1024:
                raise DiscordGone('too much data')
        out = []
        while len(self.buf) >= 8:
            op, n = struct.unpack('<II', self.buf[:8])
            if len(self.buf) < 8 + n:
                break
            body, self.buf = self.buf[8:8 + n], self.buf[8 + n:]
            try:
                out.append((op, json.loads(body.decode('utf-8'))))
            except ValueError:
                raise DiscordGone('a message from Discord could not be read')
        return out


class Discord(threading.Thread):
    """the voice channel the user is in, from the Discord program on this PC"""

    def __init__(self, out, client_id='', client_secret='', token_path=None, pipe=None, post=None,
                 in_dnd=False, watch=(), channels_path=None):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.client_id = (client_id or '').strip()
        self.client_secret = (client_secret or '').strip()
        self.token_path = token_path or os.path.join(HERE, DISCORD_TOKEN_NAME)
        self.pipe = pipe or DiscordPipe()
        self.post = post or self._post
        self.changed = threading.Event()
        self.commands = collections.deque()
        self.stop_flag = False
        self.lock = threading.Lock()
        # what the Navigon shows; snapshot() gives a copy
        self.state = 0              # 0 not available, 1 no voice channel, 2 in a voice channel
        self.text = 'Discord panel not set up'
        self.channel = None         # {'id', 'name', 'guild_id', 'guild'}
        self.people = collections.OrderedDict()     # user id -> {'name', 'avatar', 'mute', 'deaf', 'talk'}
        self.mute = False
        self.deaf = False
        self.user_id = None
        self._nonce = itertools.count(1)
        self._subs = []
        self._token = None
        self._asked = False         # the permission window was shown in this run
        self._told = set()
        # 2.3: Discord's notifications (mentions, direct messages), newest first
        self.messages = collections.deque(maxlen=MESSAGES_KEPT)
        self._last_id = 0
        # 2.3.1: Discord sends no notifications while on Do Not Disturb. With in_dnd, NaviLink listens to
        # channels itself: those it had notifications from (kept in navilink_discord_channels.json) and those
        # in the settings (watch: all their messages). Direct messages: all; other channels: mentions of you.
        self.in_dnd = bool(in_dnd)
        self.watch = [str(c).strip() for c in watch if str(c).strip().isdigit()]
        self.channels_path = channels_path or os.path.join(HERE, CHANNELS_NAME)
        self.learned = self._load_channels()
        self.chan_info = {}         # channel id -> {'guild_id', 'name', 'type'}
        self._watching = set()      # channels subscribed to
        self._watch_nonces = set()
        self._seen_msgs = collections.deque(maxlen=200)     # Discord's message ids, for one banner only
        self._dnd_retry = False
        self._dnd_refused = False   # Discord would not give messages.read: not asked again (kept with the key)

    # ---- for the other threads
    def snapshot(self):
        with self.lock:
            return (self.state, self.text, self.mute, self.deaf,
                    tuple((uid, p['name'], p['avatar'], p['talk'], p['mute'], p['deaf'])
                          for uid, p in self.people.items()))

    def command(self, name):
        self.commands.append(name)

    def stop(self):
        self.stop_flag = True

    # ---- inside
    def _tell(self, key, text, event=True):
        if key not in self._told:
            self._told.add(key)
            (self.out.event if event else self.out.note)(text)

    def _set(self, state=None, text=None):
        with self.lock:
            if state is not None:
                self.state = state
            if text is not None:
                self.text = text
        self.changed.set()

    def _send(self, cmd, args=None, evt=None):
        msg = {'cmd': cmd, 'args': args or {}, 'nonce': str(next(self._nonce))}
        if evt:
            msg['evt'] = evt
        self.pipe.send(OP_FRAME, msg)

    def _post(self, url, fields):
        from urllib.parse import urlencode
        return http_json(url, timeout=15.0, data=urlencode(fields).encode('ascii'),
                         headers={'Content-Type': 'application/x-www-form-urlencoded'})

    def _load_token(self):
        try:
            t = read_protected_json(self.token_path, self.out)          # 2.4: Windows' encryption
            if isinstance(t, dict) and t.get('client_id') == self.client_id and t.get('access_token'):
                return t
        except (OSError, ValueError):
            pass
        return None

    def _save_token(self, answer):
        t = {'client_id': self.client_id, 'access_token': answer['access_token'],
             'refresh_token': answer.get('refresh_token'), 'scope': answer.get('scope', ''),
             'dnd_refused': self._dnd_refused,
             'expires_at': time.time() + float(answer.get('expires_in', 604800)) - 300}
        try:
            write_protected_json(self.token_path, t, self.out)          # 2.4: Windows' encryption
        except OSError as e:
            self.out.note('discord: the key cannot be kept in %s (%s)' % (DISCORD_TOKEN_NAME, e))
        return t

    def _forget_token(self):
        self._token = None
        try:
            os.remove(self.token_path)
        except OSError:
            pass

    def _exchange(self, fields):
        fields = dict(fields, client_id=self.client_id, client_secret=self.client_secret)
        try:
            answer = self.post(DISCORD_TOKEN_URL, fields)
        except Exception as e:
            detail = ''
            body = getattr(e, 'read', None)
            if body is not None:
                try:
                    detail = ' - ' + body().decode('utf-8', 'replace')[:200]
                except Exception:
                    pass
            raise RuntimeError('%s%s' % (str(e)[:120], detail))
        if not isinstance(answer, dict) or not answer.get('access_token'):
            raise RuntimeError('Discord gave no key (%r)' % (answer,))
        return self._save_token(answer)

    def _login(self):
        """after the handshake: the key from the last time, a fresh one, or the permission window"""
        t = self._token or self._load_token()
        have = str((t or {}).get('scope', '')).split()
        if t and self.in_dnd and DND_SCOPE not in have and not t.get('dnd_refused'):
            self.out.event('Discord: for messages while on Do Not Disturb, Discord asks once more for permission.')
            self._forget_token()
            t = None
        if t and 'rpc.notifications.read' not in have:
            # a key from before 2.3: without the messages. Discord asks once more.
            self.out.event('Discord: NaviLink also shows your Discord messages; Discord asks for that once.')
            self._forget_token()
            t = None
        if t and t.get('expires_at', 0) < time.time() and t.get('refresh_token'):
            try:
                t = self._exchange({'grant_type': 'refresh_token', 'refresh_token': t['refresh_token']})
            except Exception as e:
                self.out.note('discord: the key could not be renewed (%s)' % e)
                t = None
        if t and t.get('expires_at', 0) >= time.time():
            self._token = t
            self._send('AUTHENTICATE', {'access_token': t['access_token']})
            return
        self._authorize()

    def scopes(self):
        return DISCORD_SCOPES + ([DND_SCOPE] if self.in_dnd else [])

    def _authorize(self):
        if self._asked:
            self._set(0, 'Allow NaviLink in Discord (restart NaviLink PC)')
            return
        self._asked = True
        self.out.event('Discord: asking for permission - look at the Discord window and press "Authorize".')
        self._set(0, 'Allow NaviLink in the Discord window')
        self._send('AUTHORIZE', {'client_id': self.client_id, 'scopes': self.scopes()})

    def _drop_read(self, why):
        """
        2.3.1: something went wrong while Discord was asked for messages.read as well: ask again without
        it (once), so that the rest (voice panel, notifications) works. True if it does that.
        """
        if not self.in_dnd or self._dnd_retry:
            return False
        self._dnd_retry = True
        self.in_dnd = False
        self._dnd_refused = True
        self.out.event('Discord: reading messages (for Do Not Disturb) did not work (%s); going on without it: '
                       'messages when you are not on Do Not Disturb.' % why)
        self._forget_token()
        self._asked = False
        self._authorize()
        return True

    # ---- 2.3.1: messages while on Do Not Disturb
    def _load_channels(self):
        try:
            got = read_protected_json(self.channels_path, self.out)
            return [str(c) for c in got if str(c).isdigit()][:CHANNELS_KEPT]
        except (OSError, ValueError, TypeError):
            return []

    def _learn(self, cid):
        cid = str(cid or '')
        if not cid.isdigit():
            return
        if cid in self.learned:
            if self.learned[0] != cid:
                self.learned.remove(cid)
                self.learned.insert(0, cid)
            return
        self.learned.insert(0, cid)
        del self.learned[CHANNELS_KEPT:]
        try:
            write_protected_json(self.channels_path, self.learned, self.out)
        except OSError as e:
            self.out.note('discord: %s cannot be written (%s)' % (CHANNELS_NAME, e))
        self._watch_one(cid)

    def _can_read(self):
        t = self._token or {}
        return self.in_dnd and DND_SCOPE in str(t.get('scope', '')).split()

    def _watch_one(self, cid):
        if not self._can_read() or cid in self._watching:
            return
        self._watching.add(cid)
        nonce = str(next(self._nonce))
        self._watch_nonces.add(nonce)
        self.pipe.send(OP_FRAME, {'cmd': 'SUBSCRIBE', 'args': {'channel_id': cid}, 'evt': 'MESSAGE_CREATE',
                                  'nonce': nonce})
        self._send('GET_CHANNEL', {'channel_id': cid})

    def _watch_all(self):
        if not self._can_read():
            return
        for cid in self.watch + self.learned:
            self._watch_one(cid)
        self.out.note('discord: listening to %d channels for messages (also on Do Not Disturb)'
                      % len(self._watching))

    def _seen(self, msg_id):
        """Discord's id of a message: True if it was shown already (as a notification or a message)"""
        msg_id = str(msg_id or '')
        if not msg_id:
            return False
        if msg_id in self._seen_msgs:
            return True
        self._seen_msgs.append(msg_id)
        return False

    def _message(self, data):
        """MESSAGE_CREATE of a channel listened to"""
        cid = str(data.get('channel_id') or '')
        msg = data.get('message') or {}
        author = msg.get('author') or {}
        if str(author.get('id') or '') == (self.user_id or '-') or author.get('bot') and cid not in self.watch:
            return
        info = self.chan_info.get(cid) or {}
        direct = info.get('type') in (1, 3) or (not info.get('guild_id') and info.get('type') is not None)
        mentioned = bool(msg.get('mention_everyone')) or any(
            str((m or {}).get('id') or '') == (self.user_id or '-') for m in msg.get('mentions') or [])
        if not (direct or mentioned or cid in self.watch):
            return
        if self._seen(msg.get('id')):
            return
        who = author.get('global_name') or author.get('username') or 'Discord'
        if direct:
            where = 'direct message' if info.get('type') != 3 else (info.get('name') or 'group message')
        else:
            where = '#' + info['name'] if info.get('name') else 'a channel'
        body = ' '.join(str(msg.get('content') or '').split())
        if not body and msg.get('attachments'):
            body = '(a picture or file)'
        m = {'who': who, 'where': where, 'body': body, 'id': self._new_id(), 'when': time.time(),
             'uid': str(author.get('id') or ''), 'avatar': str(author.get('avatar') or '')}
        with self.lock:
            self.messages.appendleft(m)
        self.out.note('discord: a message from %s (%s), heard directly' % (who, where))
        self.changed.set()

    def _person(self, vs):
        user = vs.get('user') or {}
        uid = str(user.get('id') or '')
        if not uid:
            return None, None
        state = vs.get('voice_state') or {}
        name = vs.get('nick') or user.get('global_name') or user.get('username') or '?'
        return uid, {'name': name, 'avatar': user.get('avatar') or '',
                     'mute': bool(state.get('mute') or state.get('self_mute') or vs.get('mute')),
                     'deaf': bool(state.get('deaf') or state.get('self_deaf')), 'talk': False}

    def _channel(self, data):
        """the answer to GET_SELECTED_VOICE_CHANNEL"""
        for evt in ('VOICE_STATE_CREATE', 'VOICE_STATE_UPDATE', 'VOICE_STATE_DELETE', 'SPEAKING_START',
                    'SPEAKING_STOP'):
            for cid in self._subs:
                self._send('UNSUBSCRIBE', {'channel_id': cid}, evt)
        self._subs = []
        with self.lock:
            self.people = collections.OrderedDict()
            if not data:
                self.channel = None
                self.state = 1
                self.text = 'Not in a voice channel'
            else:
                self.channel = {'id': data.get('id'), 'name': data.get('name') or 'Voice channel',
                                'guild_id': data.get('guild_id'), 'guild': None}
                people = [self._person(vs) for vs in data.get('voice_states') or []]
                people = [(u, p) for u, p in people if u]
                people.sort(key=lambda up: up[0] != self.user_id)      # this user first
                for uid, p in people:
                    self.people[uid] = p
                self.state = 2
                self.text = self.channel['name']
        self.changed.set()
        if data and data.get('id'):
            cid = data['id']
            self._subs = [cid]
            for evt in ('VOICE_STATE_CREATE', 'VOICE_STATE_UPDATE', 'VOICE_STATE_DELETE', 'SPEAKING_START',
                        'SPEAKING_STOP'):
                self._send('SUBSCRIBE', {'channel_id': cid}, evt)
            if data.get('guild_id'):
                self._send('GET_GUILD', {'guild_id': data['guild_id']})
            self.out.event('Discord: in the voice channel "%s" (%d there).' % (self.text, len(self.people)))

    def _notification(self, data):
        """2.3: a notification of Discord: who, where, what"""
        self._learn(data.get('channel_id'))
        if self._seen((data.get('message') or {}).get('id')):
            return
        m = parse_notification(data)
        m['id'] = self._new_id()
        m['when'] = time.time()
        with self.lock:
            self.messages.appendleft(m)
        self.out.note('discord: a message from %s (%s)' % (m['who'], m['where']))
        self.changed.set()

    def recent(self):
        with self.lock:
            return list(self.messages)

    def _new_id(self):
        """
        the number of a message for the Navigon: tenths of a second, so that it goes on growing when NaviLink
        starts again on the PC while the Navigon keeps running (2.3 counted from 1 at every start: the
        Navigon took a new message for one it had, and showed nothing). Nine digits: the Navigon reads that many.
        """
        n = max(int(time.time() * 10) % 1000000000, self._last_id + 1)
        self._last_id = n
        return n

    def _on_message(self, op, msg):
        if op == OP_PING:
            self.pipe.send(OP_PONG, msg)
            return
        if op == OP_CLOSE:
            raise DiscordGone('Discord closed the connection: %s' % (msg.get('message') or msg))
        if op != OP_FRAME or not isinstance(msg, dict):
            return
        cmd, evt, data = msg.get('cmd'), msg.get('evt'), msg.get('data') or {}
        if evt == 'ERROR':
            code, text = data.get('code'), data.get('message', '')
            if cmd == 'AUTHENTICATE':
                self.out.note('discord: the key was not accepted (%s %s); asking again' % (code, text))
                if self._drop_read('no permission to read messages: %s' % (text or code)):
                    return
                self._forget_token()
                self._authorize()
            elif cmd == 'AUTHORIZE' and self._drop_read('no permission to read messages: %s' % (text or code)):
                pass
            elif cmd == 'AUTHORIZE':
                self.out.event('Discord: permission not given (%s).' % (text or code))
                self._set(0, 'Discord: permission not given')
            elif cmd == 'SUBSCRIBE' and msg.get('nonce') in self._watch_nonces:
                self._tell('dnd-refused', 'Discord: listening to channels was refused (%s); messages only when not '
                           'on Do Not Disturb.' % (text or code))
            else:
                self.out.note('discord: %s failed: %s %s' % (cmd, code, text))
            return
        if cmd == 'DISPATCH' and evt == 'READY':
            self._login()
        elif cmd == 'AUTHORIZE':
            try:
                self._token = self._exchange({'grant_type': 'authorization_code', 'code': data.get('code', ''),
                                              'redirect_uri': DISCORD_REDIRECT})
            except Exception as e:
                if self._drop_read('no key with permission to read messages: %s' % str(e)[:120]):
                    return
                self.out.event('Discord: the permission could not be turned into a key (%s).' % e)
                self.out.event('  Check discord_client_secret in %s and the redirect "%s" in the '
                               'application (README.txt).' % (SETTINGS_NAME, DISCORD_REDIRECT))
                self._set(0, 'Discord: see the NaviLink window on the PC')
                return
            self._send('AUTHENTICATE', {'access_token': self._token['access_token']})
        elif cmd == 'AUTHENTICATE':
            self.user_id = str((data.get('user') or {}).get('id') or '') or None
            self._tell('ready', 'Discord: connected (messages: %s).' % (
                'also on Do Not Disturb' if self._can_read() else 'when not on Do Not Disturb'))
            self._set(1, 'Not in a voice channel')
            self._send('SUBSCRIBE', {}, 'VOICE_CHANNEL_SELECT')
            self._send('SUBSCRIBE', {}, 'VOICE_SETTINGS_UPDATE')
            self._send('GET_VOICE_SETTINGS')
            self._send('GET_SELECTED_VOICE_CHANNEL')
            self._send('SUBSCRIBE', {}, 'NOTIFICATION_CREATE')
            self._watch_all()
        elif cmd == 'GET_CHANNEL':
            cid = str(data.get('id') or '')
            if cid:
                self.chan_info[cid] = {'guild_id': data.get('guild_id'), 'name': data.get('name') or '',
                                       'type': data.get('type')}
        elif evt == 'MESSAGE_CREATE':
            try:
                self._message(data)
            except Exception as e:
                self.out.note('discord: a message could not be read (%r)' % (e,))
        elif cmd == 'GET_SELECTED_VOICE_CHANNEL':
            self._channel(msg.get('data'))
        elif cmd == 'GET_GUILD':
            name = data.get('name')
            with self.lock:
                if self.channel is not None and name:
                    self.channel['guild'] = name
                    self.text = '%s  \u00b7  %s' % (self.channel['name'], name)
            self.changed.set()
        elif cmd in ('GET_VOICE_SETTINGS', 'SET_VOICE_SETTINGS') or evt == 'VOICE_SETTINGS_UPDATE':
            with self.lock:
                if 'mute' in data:
                    self.mute = bool(data['mute'])
                if 'deaf' in data:
                    self.deaf = bool(data['deaf'])
            self.changed.set()
        elif evt == 'NOTIFICATION_CREATE':
            try:
                self._notification(data)
            except Exception as e:
                self.out.note('discord: a notification could not be read (%r)' % (e,))
        elif evt == 'VOICE_CHANNEL_SELECT':
            self._send('GET_SELECTED_VOICE_CHANNEL')
        elif evt in ('VOICE_STATE_CREATE', 'VOICE_STATE_UPDATE'):
            uid, p = self._person(data)
            if uid:
                with self.lock:
                    old = self.people.get(uid)
                    if old is not None:
                        p['talk'] = old['talk']
                    self.people[uid] = p
                self.changed.set()
        elif evt == 'VOICE_STATE_DELETE':
            uid = str(((data.get('user') or {}).get('id')) or '')
            with self.lock:
                self.people.pop(uid, None)
            self.changed.set()
        elif evt in ('SPEAKING_START', 'SPEAKING_STOP'):
            uid = str(data.get('user_id') or '')
            with self.lock:
                p = self.people.get(uid)
                if p is not None:
                    p['talk'] = evt == 'SPEAKING_START'
            self.changed.set()

    def _do(self, name):
        if self.state < 1:
            return
        if name == 'mute':
            self._send('SET_VOICE_SETTINGS', {'mute': not self.mute})
            self.out.event('Discord: %s.' % ('unmuted' if self.mute else 'muted'))
        elif name == 'deaf':
            self._send('SET_VOICE_SETTINGS', {'deaf': not self.deaf})
            self.out.event('Discord: %s.' % ('undeafened' if self.deaf else 'deafened'))
        elif name == 'leave' and self.state == 2:
            self._send('SELECT_VOICE_CHANNEL', {'channel_id': None})
            self.out.event('Discord: leaving the voice channel.')

    def session(self):
        path = self.pipe.open()
        if not path:
            raise DiscordGone('Discord is not running')
        self.out.note('discord: connected to %s' % path)
        self._set(0, 'Connecting to Discord')
        self.pipe.send(OP_HANDSHAKE, {'v': 1, 'client_id': self.client_id})
        while not self.stop_flag:
            for op, msg in self.pipe.frames():
                self._on_message(op, msg)
            while self.commands:
                self._do(self.commands.popleft())
            time.sleep(0.03)

    def run(self):
        if not self.client_id:
            self._set(0, 'Set up Discord: see README.txt')
            self._tell('setup', 'Discord: not set up (discord_client_id in %s; README.txt says how).' %
                       SETTINGS_NAME)
            return
        if not self.client_secret:
            self._tell('secret', 'Discord: discord_client_secret is missing in %s.' % SETTINGS_NAME)
        quiet = 0
        while not self.stop_flag:
            try:
                self.session()
            except DiscordGone as e:
                text = str(e)
                if 'not running' not in text:
                    self.out.note('discord: %s' % text)
                self._tell('notrunning', 'Discord: waiting for the Discord program on this PC.', event=False)
            except Exception as e:
                self.out.note('discord: stopped (%r)' % (e,))
            finally:
                self.pipe.close()
            with self.lock:
                self.people = collections.OrderedDict()
                self.channel = None
            self._subs = []
            self._set(0, 'Discord is not running')
            quiet += 1
            for _ in range(50 if quiet > 1 else 20):
                if self.stop_flag:
                    break
                time.sleep(0.1)


def parse_notification(data):
    """
    NOTIFICATION_CREATE: {'title': 'Alex (#general, Night Squad)', 'body': ..., 'channel_id', 'icon_url',
    'message': {'author': {...}, 'content': ...}} -> {'who', 'where', 'body'}
    """
    data = data or {}
    msg = data.get('message') or {}
    author = msg.get('author') or {}
    title = str(data.get('title') or '').strip()
    who = author.get('global_name') or author.get('username') or ''
    where = ''
    m = re.match(r'^(.*?)\s*\((.+)\)\s*$', title)
    if m:
        who = who or m.group(1)
        inside = [x.strip() for x in m.group(2).split(',')]
        where = ' \u00b7 '.join(x for x in inside if x)
    elif title and not who:
        who = title
    elif title and title != who:
        where = title
    body = str(data.get('body') or msg.get('content') or '').strip()
    if not body and msg.get('attachments'):
        body = '(a picture or file)'
    return {'who': who or 'Discord', 'where': where or 'direct message', 'body': ' '.join(body.split()),
            'uid': str(author.get('id') or ''), 'avatar': str(author.get('avatar') or '')}   # 2.3.1: the picture


class DemoDiscord(object):
    """made-up voice channel (--demo)"""

    def __init__(self):
        self.changed = None
        self.mute = self.deaf = False
        self.t0 = time.time()

    def recent(self):
        """2.3: two old messages; with NAVILINK_DEMO_MESSAGES=1, one more every 30 seconds (with a banner)"""
        texts = (('Alex', '#general \u00b7 Night Squad', 'gg, one more round?'),
                 ('Mira', 'direct message', 'sent you the link for tonight'),
                 ('Jonas', '#clips \u00b7 Night Squad', '@you look at this one'))
        out = [{'id': 1, 'when': self.t0 - 3600, 'who': 'Jonas', 'where': texts[2][1], 'body': 'who is online later?'},
               {'id': 2, 'when': self.t0 - 600, 'who': '\u0218tefan', 'where': texts[1][1],
                'body': 'gata, \u00een cinci minute \u00eencepem'}]
        if os.environ.get('NAVILINK_DEMO_MESSAGES') == '1':
            for k in range(int((time.time() - self.t0) / 30.0)):
                t = texts[k % 3]
                out.append({'id': 3 + k, 'when': self.t0 + 30.0 * (k + 1), 'who': t[0], 'where': t[1], 'body': t[2]})
        return list(reversed(out))[:MESSAGES_KEPT]

    def start(self):
        pass

    def stop(self):
        pass

    def command(self, name):
        if name == 'mute':
            self.mute = not self.mute
        elif name == 'deaf':
            self.deaf = not self.deaf

    def snapshot(self):
        tick = int((time.time() - self.t0) * 2)
        names = ('You', 'Andrei', 'Maria', 'cloudyfield', 'Ioana')
        people = tuple(('%d' % (100000000000000000 + (i << 22)), n, '', (tick + i * 3) % 7 < 2, i == 3, i == 4)
                       for i, n in enumerate(names))
        return (2, 'Demo channel  \u00b7  NaviLink', self.mute, self.deaf, people)
