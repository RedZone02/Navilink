#!/usr/bin/env python3
"""Tests of the PC side of NaviLink's modes: Discord (against a fake Discord), mixer, weather, settings, link,
buttons, power and the sound output (1.5)."""
import base64
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink import main as n  # noqa: E402


class Out(object):
    def __init__(self):
        self.lines = []

    def event(self, t):
        self.lines.append(t)

    def note(self, t):
        self.lines.append(t)

    def status(self, t):
        pass

    def state(self, key, value):
        self.lines.append('state %s %s' % (key, value))

    def text(self):
        return '\n'.join(self.lines)


# ---- a fake Discord program ------------------------------------------------------

ME = '111111111111111111'
FRIEND = '222222222222222222'


class FakeDiscord(threading.Thread):
    """speaks Discord's IPC on a Unix socket, like the real program would"""

    def __init__(self, path, deny=False, bad_token=None, deny_read=False, read_key_refused=False):
        threading.Thread.__init__(self)
        self.daemon = True
        self.path = path
        self.deny = deny
        self.deny_read = deny_read      # 2.3.1: no messages.read
        self.read_key_refused = read_key_refused    # ... AUTHENTICATE refuses a key with messages.read
        # 2.3.1: channels GET_CHANNEL knows: a direct message, a server channel
        self.channels = {'444': {'id': '444', 'guild_id': None, 'name': '', 'type': 1},
                         '666': {'id': '666', 'guild_id': '555', 'name': 'general', 'type': 0},
                         '777': {'id': '777', 'guild_id': '555', 'name': 'clips', 'type': 0}}
        self.bad_token = bad_token      # this token is refused
        self.got = []                   # commands received
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(1)
        self.conn = None
        self.mute = False
        self.deaf = False
        self.in_channel = True
        self.subs = []
        self.stop_flag = False

    def send(self, op, obj):
        data = json.dumps(obj).encode()
        self.conn.sendall(struct.pack('<II', op, len(data)) + data)

    def dispatch(self, evt, data):
        self.send(1, {'cmd': 'DISPATCH', 'evt': evt, 'data': data})

    def recv(self):
        head = b''
        while len(head) < 8:
            chunk = self.conn.recv(8 - len(head))
            if not chunk:
                return None
            head += chunk
        op, size = struct.unpack('<II', head)
        body = b''
        while len(body) < size:
            body += self.conn.recv(size - len(body))
        return op, json.loads(body.decode())

    def channel(self):
        if not self.in_channel:
            return None
        return {'id': '999', 'name': 'General', 'guild_id': '555', 'voice_states': [
            {'nick': None, 'mute': False, 'voice_state': {'mute': False, 'deaf': False, 'self_mute': False,
                                                          'self_deaf': False},
             'user': {'id': FRIEND, 'username': 'andrei', 'global_name': 'Andrei', 'avatar': 'abc'}},
            {'nick': 'Robert', 'mute': False, 'voice_state': {'mute': False, 'deaf': False, 'self_mute': self.mute,
                                                              'self_deaf': self.deaf},
             'user': {'id': ME, 'username': 'rob', 'avatar': None}},
        ]}

    def run(self):
        self.conn, _ = self.srv.accept()
        while not self.stop_flag:
            try:
                m = self.recv()
            except OSError:
                return
            if m is None:
                return
            op, msg = m
            if op == 0:
                self.dispatch('READY', {'v': 1, 'user': {'id': ME}})
                continue
            cmd, args, nonce = msg.get('cmd'), msg.get('args', {}), msg.get('nonce')
            self.got.append((cmd, msg.get('evt'), args))
            if cmd == 'AUTHORIZE':
                if self.deny_read and 'messages.read' in args.get('scopes', []):
                    self.send(1, {'cmd': cmd, 'evt': 'ERROR', 'nonce': nonce,
                                  'data': {'code': 5000, 'message': 'OAuth2 Error: invalid_scope'}})
                elif self.deny:
                    self.send(1, {'cmd': cmd, 'evt': 'ERROR', 'nonce': nonce,
                                  'data': {'code': 5000, 'message': 'OAuth2 Error: access_denied'}})
                else:
                    self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': {'code': 'CODE123'}})
            elif cmd == 'AUTHENTICATE':
                if args.get('access_token') == self.bad_token or (
                        self.read_key_refused and str(args.get('access_token', '')).endswith('-READ')):
                    self.send(1, {'cmd': cmd, 'evt': 'ERROR', 'nonce': nonce,
                                  'data': {'code': 4009, 'message': 'Invalid token'}})
                else:
                    self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': {'user': {'id': ME}, 'scopes': []}})
            elif cmd == 'GET_SELECTED_VOICE_CHANNEL':
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': self.channel()})
            elif cmd == 'GET_CHANNEL':
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': self.channels.get(args.get('channel_id'), {})})
            elif cmd == 'GET_GUILD':
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': {'id': '555', 'name': 'Midnight Club'}})
            elif cmd == 'GET_VOICE_SETTINGS':
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': {'mute': self.mute, 'deaf': self.deaf}})
            elif cmd == 'SET_VOICE_SETTINGS':
                if 'mute' in args:
                    self.mute = args['mute']
                if 'deaf' in args:
                    self.deaf = args['deaf']
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': {'mute': self.mute, 'deaf': self.deaf}})
                self.dispatch('VOICE_SETTINGS_UPDATE', {'mute': self.mute, 'deaf': self.deaf})
            elif cmd == 'SELECT_VOICE_CHANNEL':
                self.in_channel = args.get('channel_id') is not None
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': None})
                self.dispatch('VOICE_CHANNEL_SELECT', {'channel_id': None, 'guild_id': None})
            elif cmd in ('SUBSCRIBE', 'UNSUBSCRIBE'):
                self.send(1, {'cmd': cmd, 'nonce': nonce, 'data': {'evt': msg.get('evt')}})

    def close(self):
        self.stop_flag = True
        try:
            self.conn.close()
        except Exception:
            pass
        self.srv.close()


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class DiscordTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.sock = os.path.join(self.dir, 'discord-ipc-0')
        self.token = os.path.join(self.dir, 'token.json')
        self.posts = []

    def post(self, url, fields):
        self.posts.append((url, dict(fields)))
        asked = [g for g in getattr(self, 'fake', None).got if g[0] == 'AUTHORIZE' and 'evt' != g[1]] \
            if getattr(self, 'fake', None) else []
        scopes = asked[-1][2]['scopes'] if asked else ['rpc', 'rpc.voice.read', 'rpc.voice.write',
                                                       'rpc.notifications.read']
        if 'messages.read' in scopes and getattr(self, 'token_refused', False):
            raise OSError('HTTP Error 400: invalid_scope')
        return {'access_token': 'TOKEN-%d%s' % (len(self.posts), '-READ' if 'messages.read' in scopes else ''),
                'refresh_token': 'R', 'expires_in': 604800, 'scope': ' '.join(scopes)}

    def start(self, discord_kw=None, **kw):
        self.fake = FakeDiscord(self.sock, **kw)
        self.fake.start()
        self.out = Out()
        self.d = n.Discord(self.out, 'CLIENT', 'SECRET', token_path=self.token, pipe=n.DiscordPipe([self.sock]),
                           post=self.post, channels_path=os.path.join(self.dir, 'channels.json'),
                           **(discord_kw or {}))
        self.d.start()

    def tearDown(self):
        self.d.stop()
        self.fake.close()

    def test_first_time_then_voice_and_buttons(self):
        self.start()
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        state, text, mute, deaf, people = self.d.snapshot()
        self.assertTrue(wait_until(lambda: 'Midnight Club' in self.d.snapshot()[1]))
        self.assertEqual(self.d.snapshot()[1], 'General  ·  Midnight Club')
        # the user comes first; the nick wins over the name
        self.assertEqual([p[1] for p in people], ['Robert', 'Andrei'])
        # the code was exchanged with the secret and the redirect address
        url, fields = self.posts[0]
        self.assertEqual(url, n.DISCORD_TOKEN_URL)
        self.assertEqual(fields['grant_type'], 'authorization_code')
        self.assertEqual(fields['code'], 'CODE123')
        self.assertEqual(fields['client_secret'], 'SECRET')
        self.assertEqual(fields['redirect_uri'], 'http://localhost')
        self.assertTrue(os.path.exists(self.token))
        auth = [g for g in self.fake.got if g[0] == 'AUTHORIZE'][0]
        self.assertEqual(auth[2]['scopes'], ['rpc', 'rpc.voice.read', 'rpc.voice.write', 'rpc.notifications.read'])
        self.assertIn(('SUBSCRIBE', 'NOTIFICATION_CREATE', {}), self.fake.got)
        # 2.3: a message
        self.fake.dispatch('NOTIFICATION_CREATE', {'channel_id': '42', 'title': 'Alex (#general, Night Squad)',
                                                   'body': 'gg, one   more round?', 'icon_url': 'https://x/y.png',
                                                   'message': {'author': {'username': 'alex', 'global_name': 'Alex'},
                                                               'content': 'gg, one more round?'}})
        self.assertTrue(wait_until(lambda: len(self.d.recent()) == 1))
        m = self.d.recent()[0]
        self.assertEqual((m['who'], m['where'], m['body']), ('Alex', '#general \u00b7 Night Squad', 'gg, one more round?'))
        subs = [(g[1], g[2].get('channel_id')) for g in self.fake.got if g[0] == 'SUBSCRIBE']
        for evt in ('VOICE_STATE_CREATE', 'SPEAKING_START', 'SPEAKING_STOP', 'VOICE_STATE_DELETE'):
            self.assertIn((evt, '999'), subs)
        # someone talks
        self.fake.dispatch('SPEAKING_START', {'user_id': FRIEND, 'channel_id': '999'})
        self.assertTrue(wait_until(lambda: self.d.snapshot()[4][1][3]))
        self.fake.dispatch('SPEAKING_STOP', {'user_id': FRIEND})
        self.assertTrue(wait_until(lambda: not self.d.snapshot()[4][1][3]))
        # someone joins and leaves
        self.fake.dispatch('VOICE_STATE_CREATE', {'nick': None, 'voice_state': {'self_mute': True},
                                                  'user': {'id': '333', 'username': 'maria'}})
        self.assertTrue(wait_until(lambda: len(self.d.snapshot()[4]) == 3))
        self.assertTrue(self.d.snapshot()[4][2][4])           # muted
        self.fake.dispatch('VOICE_STATE_DELETE', {'user': {'id': '333'}})
        self.assertTrue(wait_until(lambda: len(self.d.snapshot()[4]) == 2))
        # the buttons of the Navigon
        self.d.command('mute')
        self.assertTrue(wait_until(lambda: self.d.snapshot()[2]))
        self.d.command('deaf')
        self.assertTrue(wait_until(lambda: self.d.snapshot()[3]))
        self.d.command('leave')
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 1))
        self.assertEqual(self.d.snapshot()[4], ())
        sel = [g for g in self.fake.got if g[0] == 'SELECT_VOICE_CHANNEL'][0]
        self.assertIsNone(sel[2]['channel_id'])

    def test_key_is_kept(self):
        with open(self.token, 'w') as f:
            json.dump({'client_id': 'CLIENT', 'access_token': 'OLD', 'refresh_token': 'R', 'scope': 'rpc rpc.voice.read rpc.voice.write rpc.notifications.read', 
                       'expires_at': time.time() + 1000}, f)
        self.start()
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        self.assertEqual(self.posts, [])
        self.assertNotIn('AUTHORIZE', [g[0] for g in self.fake.got])

    def test_key_from_before_messages_asks_again(self):
        """2.3: a key without rpc.notifications.read: Discord asks once more"""
        with open(self.token, 'w') as f:
            json.dump({'client_id': 'CLIENT', 'access_token': 'OLD', 'refresh_token': 'R',
                       'expires_at': time.time() + 1000}, f)
        self.start()
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        self.assertIn('AUTHORIZE', [g[0] for g in self.fake.got])
        self.assertIn('Discord asks for that once', self.out.text())

    def test_old_key_is_renewed(self):
        with open(self.token, 'w') as f:
            json.dump({'client_id': 'CLIENT', 'access_token': 'OLD', 'refresh_token': 'R1', 'scope': 'rpc rpc.voice.read rpc.voice.write rpc.notifications.read', 
                       'expires_at': time.time() - 10}, f)
        self.start()
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        self.assertEqual(self.posts[0][1]['grant_type'], 'refresh_token')
        self.assertEqual(self.posts[0][1]['refresh_token'], 'R1')

    def test_refused_key_asks_again(self):
        with open(self.token, 'w') as f:
            json.dump({'client_id': 'CLIENT', 'access_token': 'BAD', 'scope': 'rpc rpc.voice.read rpc.voice.write rpc.notifications.read', 'expires_at': time.time() + 1000}, f)
        self.start(bad_token='BAD')
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        self.assertIn('AUTHORIZE', [g[0] for g in self.fake.got])

    def test_permission_refused(self):
        self.start(deny=True)
        self.assertTrue(wait_until(lambda: 'not given' in self.d.snapshot()[1]), self.out.text())
        self.assertEqual(self.d.snapshot()[0], 0)
        self.assertEqual(len([g for g in self.fake.got if g[0] == 'AUTHORIZE']), 1)

    def test_not_in_a_channel(self):
        self.start()
        self.fake.in_channel = False
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 1), self.out.text())
        self.assertEqual(self.d.snapshot()[1], 'Not in a voice channel')


class DiscordDndTest(DiscordTest):
    """2.3.1: messages while Discord is on Do Not Disturb (it sends no notifications then)"""

    def test_listens_to_channels(self):
        with open(os.path.join(self.dir, 'channels.json'), 'w') as f:
            json.dump(['444'], f)                       # a direct message, notified before
        self.start({'in_dnd': True, 'watch': ['777']})
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        auth = [g for g in self.fake.got if g[0] == 'AUTHORIZE'][0]
        self.assertIn('messages.read', auth[2]['scopes'])
        self.assertTrue(wait_until(lambda: {('MESSAGE_CREATE', '777'), ('MESSAGE_CREATE', '444')} <= {
            (g[1], g[2].get('channel_id')) for g in self.fake.got if g[0] == 'SUBSCRIBE'}))
        self.assertTrue(wait_until(lambda: '777' in self.d.chan_info and '444' in self.d.chan_info))
        friend = {'id': FRIEND, 'username': 'andrei', 'global_name': 'Andrei'}
        # a direct message: shown
        self.fake.dispatch('MESSAGE_CREATE', {'channel_id': '444', 'message': {
            'id': 'm1', 'author': friend, 'content': 'are you there?', 'mentions': []}})
        self.assertTrue(wait_until(lambda: len(self.d.recent()) == 1))
        self.assertEqual({k: self.d.recent()[0][k] for k in ('who', 'where', 'body')},
                         {'who': 'Andrei', 'where': 'direct message', 'body': 'are you there?'})
        # the same message as a notification too (not on Do Not Disturb): once only
        self.fake.dispatch('NOTIFICATION_CREATE', {'channel_id': '444', 'title': 'Andrei', 'body': 'are you there?',
                                                   'message': {'id': 'm1', 'author': friend}})
        # a channel of the settings: all its messages; my own: not
        self.fake.dispatch('MESSAGE_CREATE', {'channel_id': '777', 'message': {
            'id': 'm2', 'author': friend, 'content': 'new clip', 'mentions': []}})
        self.fake.dispatch('MESSAGE_CREATE', {'channel_id': '777', 'message': {
            'id': 'm3', 'author': {'id': ME, 'username': 'rob'}, 'content': 'mine', 'mentions': []}})
        self.assertTrue(wait_until(lambda: len(self.d.recent()) == 2))
        time.sleep(0.2)
        self.assertEqual([m['body'] for m in self.d.recent()], ['new clip', 'are you there?'])
        self.assertEqual(self.d.recent()[0]['where'], '#clips')
        # a server channel learned from a notification: only messages that mention me
        self.fake.dispatch('NOTIFICATION_CREATE', {'channel_id': '666', 'title': 'Andrei (#general, Club)',
                                                   'body': '@rob hi', 'message': {'id': 'm4', 'author': friend}})
        self.assertTrue(wait_until(lambda: ('MESSAGE_CREATE', '666') in {
            (g[1], g[2].get('channel_id')) for g in self.fake.got if g[0] == 'SUBSCRIBE'}))
        self.assertTrue(wait_until(lambda: '666' in self.d.chan_info))
        self.fake.dispatch('MESSAGE_CREATE', {'channel_id': '666', 'message': {
            'id': 'm5', 'author': friend, 'content': 'just talk', 'mentions': []}})
        self.fake.dispatch('MESSAGE_CREATE', {'channel_id': '666', 'message': {
            'id': 'm6', 'author': friend, 'content': '@rob look', 'mentions': [{'id': ME}]}})
        self.assertTrue(wait_until(lambda: len(self.d.recent()) == 4))
        time.sleep(0.2)
        self.assertEqual([m['body'] for m in self.d.recent()], ['@rob look', '@rob hi', 'new clip', 'are you there?'])
        with open(os.path.join(self.dir, 'channels.json')) as f:
            self.assertEqual(json.load(f), ['666', '444'])          # learned, kept for the next time

    def test_permission_to_read_refused(self):
        """Discord will not give messages.read: asked again without it, the rest works; not asked again later"""
        self.start({'in_dnd': True}, deny_read=True)
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        auths = [g[2]['scopes'] for g in self.fake.got if g[0] == 'AUTHORIZE']
        self.assertEqual(len(auths), 2)
        self.assertNotIn('messages.read', auths[1])
        self.assertIn('no permission to read messages', self.out.text())
        self.assertIn('going on without it', self.out.text())
        self.assertNotIn('MESSAGE_CREATE', [g[1] for g in self.fake.got if g[0] == 'SUBSCRIBE'])
        with open(self.token) as f:
            self.assertTrue(json.load(f)['dnd_refused'])

    def check_works_without_reading(self):
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        self.assertIn('going on without it', self.out.text())
        self.assertIn('Discord: connected (messages: when not on Do Not Disturb)', self.out.text())
        self.fake.dispatch('NOTIFICATION_CREATE', {'channel_id': '444', 'title': 'Andrei', 'body': 'still here',
                                                   'message': {'id': 'x1'}})
        self.assertTrue(wait_until(lambda: len(self.d.recent()) == 1))      # notifications as before
        with open(self.token) as f:
            self.assertTrue(json.load(f)['dnd_refused'])                   # and not asked again next time

    def test_key_with_reading_not_given(self):
        """the bug of the first 2.3.1: Discord took the permission, but gave no key for it"""
        self.token_refused = True
        self.start({'in_dnd': True})
        self.check_works_without_reading()

    def test_key_with_reading_refused_later(self):
        """... or gave a key, but refused it"""
        self.start({'in_dnd': True}, read_key_refused=True)
        self.check_works_without_reading()

    def test_older_key_asks_once_more(self):
        with open(self.token, 'w') as f:
            json.dump({'client_id': 'CLIENT', 'access_token': 'OLD', 'refresh_token': 'R',
                       'scope': 'rpc rpc.voice.read rpc.voice.write rpc.notifications.read',
                       'expires_at': time.time() + 1000}, f)
        self.start({'in_dnd': True})
        self.assertTrue(wait_until(lambda: self.d.snapshot()[0] == 2), self.out.text())
        self.assertIn('Do Not Disturb, Discord asks once more', self.out.text())


class MessageNumbersTest(unittest.TestCase):
    """2.3.1: the numbers of messages go on growing when NaviLink starts again (the Navigon keeps its own)"""

    def test_after_a_new_start(self):
        out = Out()
        first = n.Discord(out, 'C', 'S', token_path=os.devnull, channels_path=os.devnull)
        a = [first._new_id() for _ in range(3)]
        time.sleep(0.15)                            # a new start takes longer than this
        again = n.Discord(out, 'C', 'S', token_path=os.devnull, channels_path=os.devnull)   # a new start
        b = again._new_id()
        self.assertEqual(a, sorted(set(a)))
        self.assertGreater(b, a[0])                 # not 1 again
        self.assertLess(b, 10 ** 9)                 # the Navigon reads nine digits


class DiscordAbsentTest(unittest.TestCase):
    def test_not_set_up(self):
        out = Out()
        d = n.Discord(out, '', '')
        d.run()
        self.assertEqual(d.snapshot()[0], 0)
        self.assertIn('README', d.snapshot()[1])

    def test_not_running(self):
        out = Out()
        d = n.Discord(out, 'X', 'Y', pipe=n.DiscordPipe(['/nonexistent/discord-ipc-0']))
        d.start()
        self.assertTrue(wait_until(lambda: d.snapshot()[1] == 'Discord is not running'))
        d.stop()


# ---- mixer ---------------------------------------------------------------------------

class MixerTest(unittest.TestCase):
    def setUp(self):
        self.out = Out()
        self.backend = n.DemoMixerBackend()
        self.m = n.Mixer(self.out, lambda: self.backend)
        self.m.start()
        self.m.show(True)
        self.assertTrue(wait_until(lambda: self.m.state is not None))

    def tearDown(self):
        self.m.stop()

    def test_rows_pages_and_commands(self):
        number, page, pages, rows = self.m.state
        self.assertEqual((page, pages), (0, 2))
        self.assertEqual([r[0] for r in rows], ['PC volume', 'Counter-Strike 2', 'Discord', 'OBS Studio', 'Spotify'])
        self.m.command(['mx', str(number), '1', '33'])
        self.assertTrue(wait_until(lambda: self.backend.vols['game'][0] == 33))
        self.m.command(['mx', str(number), '0', '12'])
        self.assertTrue(wait_until(lambda: self.backend.vols['pc'][0] == 12))
        self.m.command(['mm', str(number), '4'])
        self.assertTrue(wait_until(lambda: self.backend.vols['spotify'][1]))
        # a command for an old list is not used
        self.m.command(['mx', str(number + 1), '1', '90'])
        time.sleep(0.6)
        self.assertEqual(self.backend.vols['game'][0], 33)
        self.m.command(['mp', str(number), '1'])
        self.assertTrue(wait_until(lambda: self.m.state[1] == 1))
        self.assertEqual([r[0] for r in self.m.state[3]], ['PC volume', 'Vivaldi'])
        self.m.command(['mx', str(self.m.state[0]), '1', '5'])
        self.assertTrue(wait_until(lambda: self.backend.vols['vivaldi'][0] == 5))

    def test_new_program_changes_the_list_number(self):
        number = self.m.state[0]
        self.backend.vols['zoom'] = [50, False]
        self.backend.names['zoom'] = 'Zoom'
        self.assertTrue(wait_until(lambda: self.m.state[0] != number))

    def test_no_backend(self):
        def broken():
            raise ImportError('No module named comtypes')
        out = Out()
        m = n.Mixer(out, broken)
        m.start()
        m.show(True)
        self.assertTrue(wait_until(lambda: m.state is not None))
        self.assertEqual(m.state[3], ())
        self.assertIn('Mixer: not available', out.text())
        m.stop()


# ---- weather ---------------------------------------------------------------------------

FORECAST = {'current': {'temperature_2m': 8.6, 'weather_code': 2, 'is_day': 0},
            'daily': {'weather_code': [3, 61, 0, 71], 'temperature_2m_max': [12.4, 11, 14, 7.6],
                      'temperature_2m_min': [3.1, 4, -2.5, -1]}}


class WeatherTest(unittest.TestCase):
    def test_city(self):
        asked = []

        def fetch(url):
            asked.append(url)
            if 'geocoding' in url:
                return {'results': [{'latitude': 44.43, 'longitude': 26.1, 'name': 'Bucharest'}]}
            return FORECAST
        w = n.Weather(Out(), 'Bucuresti', 'C', fetch=fetch)
        w.once()
        line, text, place = w.state
        # night: the moon with a cloud; 9 degrees now; 12 / 3 today; then rain, sun, snow
        self.assertEqual(line, 'W 3 9 12 3 6 11 4 0 14 -2 7 8 -1')
        self.assertEqual((text, place), ('Partly cloudy', 'Bucharest'))
        self.assertIn('name=Bucuresti', asked[0])
        self.assertNotIn('fahrenheit', asked[1])

    def test_from_internet_address_and_fahrenheit(self):
        asked = []

        def fetch(url):
            asked.append(url)
            if 'ip-api' in url:
                return {'status': 'success', 'city': 'Cluj', 'lat': 46.77, 'lon': 23.6}
            return FORECAST
        w = n.Weather(Out(), '', 'F', fetch=fetch)
        w.once()
        self.assertEqual(w.state[2], 'Cluj')
        self.assertIn('temperature_unit=fahrenheit', asked[1])

    def test_unknown_city(self):
        w = n.Weather(Out(), 'Nowhere', 'C', fetch=lambda url: {'results': []})
        with self.assertRaises(ValueError):
            w.once()


# ---- settings, pictures, the link ----------------------------------------------------------

class SettingsTest(unittest.TestCase):
    def test_template_written_and_read(self):
        path = os.path.join(tempfile.mkdtemp(), 'navilink_settings.txt')
        s = n.load_settings(Out(), path)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(s['weather_units'], 'C')
        self.assertEqual(s['discord_client_id'], '')
        with open(path, 'a') as f:
            f.write('\nweather_city = Cluj-Napoca\ndiscord_client_id = "12345"\n')
        s = n.load_settings(Out(), path)
        self.assertEqual(s['weather_city'], 'Cluj-Napoca')
        self.assertEqual(s['discord_client_id'], '12345')


class FakeSerial(object):
    class SerialTimeoutException(Exception):
        pass


class Port(object):
    def __init__(self):
        self.data = b''
        self.incoming = b''

    def write(self, b):
        self.data += b
        return len(b)

    @property
    def in_waiting(self):
        return len(self.incoming)

    def read(self, k):
        b, self.incoming = self.incoming[:k], self.incoming[k:]
        return b


class Keys(object):
    dry_run = False
    count = 0

    def send(self, name, count=True):
        return True


class Collector(object):
    def get(self):
        return n.Stats(50, 60, 10, 20, 30)


class LinkTest(unittest.TestCase):
    def make(self):
        out = Out()
        panels = n.Panels(out, n.DemoDiscord(), n.Mixer(out, n.DemoMixerBackend), n.DemoWeather(), None,
                          plain=True)
        panels.mixer.start()
        panels.mixer.show(True)
        wait_until(lambda: panels.mixer.state is not None)
        panels.update()
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        port = Port()
        link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
        return out, panels, port, link

    def test_lines_and_pictures_after_the_hello(self):
        out, panels, port, link = self.make()
        hello = 'H NaviLink 1.3 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=3 p1=0 p2=0 p3=0 p4=0 ' + \
                ' '.join('a%d=0' % i for i in range(8))
        link.handle(hello, 100.0)
        self.assertTrue(link.modes)
        self.assertEqual(link.sender.order[0], 'p3')        # the mixer is shown: its names first
        for t in range(40):
            link.step(FakeSerial, 100.0 + t * 0.1)
            # the Navigon confirms every picture at once
            for q in [l for l in port.data.decode().split('\n') if l.startswith('Q ')]:
                w = q.split()
                link.handle('A %s %s 2' % (w[1], w[2]), 100.0 + t * 0.1)
            port.data_seen = getattr(port, 'data_seen', b'') + port.data
            port.data = b''
        sent = port.data_seen.decode()
        for start in ('T 20', 'D 2 0 0 5', 'X ', 'W 2 9 12 3', 'I '):
            self.assertIn('\n' + start, '\n' + sent, start)
        heads = [l.split()[2] + (' ' + l.split()[3] if l.split()[2] in 'pa' else '')
                 for l in sent.split('\n') if l.startswith('I ')]
        for want in ('t', 'c', 'p 1', 'p 2', 'p 3', 'p 4', 'a 0', 'a 4'):
            self.assertIn(want, heads)
        # a text slot announced as the Navigon expects it
        p3 = [l for l in sent.split('\n') if l.startswith('I ') and l.split()[2:4] == ['p', '3']][0].split()
        self.assertEqual(p3[4:6], ['120', '100'])
        panels.mixer.stop()

    def test_old_navigon_gets_no_mode_lines(self):
        out, panels, port, link = self.make()
        link.handle('H NaviLink 1.2 np=1 cv=132 tw=240 th=70 ti=0 ci=0', 100.0)
        self.assertFalse(link.modes)
        for t in range(10):
            link.step(FakeSerial, 100.0 + t * 0.1)
        sent = port.data.decode()
        for start in ('T ', 'D ', 'X ', 'W '):
            self.assertNotIn('\n' + start, '\n' + sent)
        self.assertNotIn(' p ', sent)
        panels.mixer.stop()

    def test_commands_from_the_navigon(self):
        out, panels, port, link = self.make()
        link.handle('M 2', 1.0)
        self.assertFalse(panels.mixer.shown)
        link.handle('M 3', 1.0)
        self.assertTrue(panels.mixer.shown)
        link.handle('C dc mute', 1.0)
        self.assertTrue(panels.discord.mute)
        number = panels.mixer.state[0]
        link.handle('C mx %d 2 7' % number, 1.0)
        self.assertTrue(wait_until(lambda: panels.mixer.factory is not None and panels.mixer.state[3][2][1] == 7))
        link.handle('C fc 0', 1.0)
        self.assertIn('Focus time is over', out.text())
        link.handle('C bogus 1 2 3', 1.0)
        panels.mixer.stop()


class PictureTest(unittest.TestCase):
    def test_slot_tile_rows_are_4_bit(self):
        p = n.Painter(Out(), plain=True)
        lines = p.stack(2, ['Robert', 'Andrei'])
        tile = n.slot_tile(2, 'k', lines)
        self.assertEqual(tile.head, 'p')
        self.assertTrue(tile.words.startswith('2 152 160 '))
        self.assertTrue(all(len(b) <= 76 for _, b in tile.rows))
        self.assertTrue(all(y < 40 for y, _ in tile.rows))      # two names: the first 40 lines only

    def test_avatar_tile(self):
        lines = [bytes(56)] * 28
        t = n.avatar_tile(3, 'k', lines, (1, 2, 3))
        self.assertEqual(t.words, '3 28 28 28 010203')
        self.assertEqual(n.avatar_tile(3, 'k', None, (1, 2, 3)).words, '3 0 0 0 010203')


# ---- buttons, power, sound output (1.5) ----------------------------------------------

class ButtonsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'buttons.txt')
        self.out = Out()

    def write(self, text):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(text)
        # a new time, as an editor saving the file would give it
        t = time.time() + getattr(self, '_bump', 0)
        self._bump = getattr(self, '_bump', 0) + 10
        os.utime(self.path, (t, t))

    def test_lines_and_their_problems(self):
        buttons, problems = n.parse_buttons(
            '# a note\n'
            'Calc | calculator | blue | run calc.exe\n'
            'Web | globe | | open https://example.com\n'
            'Shot | camera | purple | keys win+shift+s\n'
            'Two | | | keys ctrl+c ctrl+v\n'
            'Hi | H | green | type Hello there\n'
            'Out | headphones | teal | audio next\n'
            'Lock | lock | | lock\n'
            'Bad colour | star | violet | run x.exe\n'
            'no parts here\n'
            'What | star | | fly away\n'
            'Keys | star | | keys ctrl+banana\n'
            'Empty | star | | run\n'
            ' | star | | run x.exe\n')
        names = [b.name for b in buttons]
        self.assertEqual(names, ['Calc', 'Web', 'Shot', 'Two', 'Hi', 'Out', 'Lock', 'Bad colour'])
        self.assertEqual([b.colour for b in buttons][:3], [1, 0, 5])
        self.assertEqual(buttons[7].colour, 0)          # unknown colour: the usual one, and a note
        self.assertEqual(buttons[4].arg, 'Hello there')
        lines = [p[0] for p in problems]
        self.assertEqual(lines, [9, 10, 11, 12, 13, 14])
        self.assertIn('banana', ' '.join(p[1] for p in problems))

    def test_keys(self):
        self.assertEqual(n.parse_keys('ctrl+shift+esc'), [[(0x11, False), (0x10, False), (0x1B, False)]])
        self.assertEqual(n.parse_keys('win+d'), [[(0x5B, True), (0x44, False)]])
        self.assertEqual(len(n.parse_keys('ctrl+c, ctrl+v')), 2)
        self.assertEqual(n.parse_keys('ctrl+plus'), [[(0x11, False), (0xBB, False)]])
        self.assertEqual(n.parse_keys('F5'), [[(0x74, False)]])
        for bad in ('', 'ctrl+', 'hyper+x'):
            with self.assertRaises(ValueError):
                n.parse_keys(bad)

    def test_icons(self):
        self.assertEqual(n.icon_char('lock', 'x'), (chr(0xE72E), True))
        self.assertEqual(n.icon_char('U+E8EF', 'x'), (chr(0xE8EF), True))
        self.assertEqual(n.icon_char('A', 'x'), ('A', False))
        self.assertEqual(n.icon_char('', 'zoom'), ('Z', False))

    def test_file_written_read_and_read_again(self):
        panel = n.ButtonPanel(self.out, self.path, runner=lambda b: None)
        self.assertTrue(panel.check(1000.0))
        self.assertTrue(os.path.exists(self.path))          # written with a few to start with
        self.assertEqual(len(panel.buttons), 8)
        self.write('A | | | run a.exe\nB | | | run b.exe\n')
        self.assertFalse(panel.check(1001.0))                # not looked at again so soon
        self.assertTrue(panel.check(1003.0))
        self.assertEqual([b.name for b in panel.buttons], ['A', 'B'])
        self.assertEqual(panel.pages, 1)

    def test_pages_and_presses(self):
        done = []
        mixer_cmds = []

        class M(object):
            def command(self, words):
                mixer_cmds.append(words)
        self.write(''.join('B%d | | | run b%d.exe\n' % (i, i) for i in range(10)) +
                   'Out | | | audio Headphones\n')
        panel = n.ButtonPanel(self.out, self.path, M(), runner=lambda b: done.append(b.name))
        panel.check(1000.0)
        self.assertEqual(panel.pages, 2)
        self.assertEqual([b.name for b in panel.shown()], ['B%d' % i for i in range(8)])
        panel.press(0, 3)
        self.assertTrue(wait_until(lambda: done == ['B3']))
        panel.press(1, 0)                   # the Navigon showed another page: nothing
        panel.set_page(1)
        self.assertEqual([b.name for b in panel.shown()], ['B8', 'B9', 'Out'])
        panel.press(1, 1)
        panel.press(1, 2)
        panel.press(1, 7)                   # no button there
        self.assertTrue(wait_until(lambda: done == ['B3', 'B9'] and mixer_cmds == [['ao', 'Headphones']]))
        panel.set_page(9)
        self.assertEqual(panel.page, 1)

    def test_a_failing_button_is_reported(self):
        def runner(b):
            raise OSError('not found')
        self.write('Bad | | | run nothing.exe\n')
        panel = n.ButtonPanel(self.out, self.path, runner=runner)
        panel.check(1000.0)
        panel.press(0, 0)
        self.assertTrue(wait_until(lambda: 'did not work: not found' in self.out.text()))

    def test_picture_of_a_page(self):
        self.write('Calculator | calculator | blue | run calc.exe\nSpeakers / Headphones | | | audio next\n')
        panel = n.ButtonPanel(self.out, self.path, runner=lambda b: None)
        panel.check(1000.0)
        rows = n.ButtonPainter(n.Painter(self.out, plain=True)).page(panel.shown())
        self.assertEqual((len(rows[0]), len(rows)), n.BT_GRID)
        # something in the first two cells, nothing in the others
        self.assertTrue(any(any(r[0:n.BT_W]) for r in rows[:n.BT_H]))
        self.assertTrue(any(any(r[110:110 + n.BT_W]) for r in rows[:n.BT_H]))
        self.assertFalse(any(any(r[220:]) for r in rows))
        self.assertFalse(any(any(r) for r in rows[n.BT_H:]))
        # a long name on two lines: something in both line bands of the second cell
        cell = [r[110:110 + n.BT_W] for r in rows[:n.BT_H]]
        self.assertTrue(any(any(r) for r in cell[50:66]) and any(any(r) for r in cell[67:84]))

    def test_power(self):
        self.assertEqual(n.power_mask(''), 15)
        self.assertEqual(n.power_mask('off'), 0)
        self.assertEqual(n.power_mask('lock, sleep'), 3)
        self.assertEqual(n.power_mask('lock restart shut-down'), 13)
        done = []
        p = n.Power(self.out, n.power_mask('lock, sleep'), runner=done.append)
        p.command('lock')
        p.command('shutdown')               # not allowed
        p.command('format')                 # not a thing
        self.assertTrue(wait_until(lambda: done == ['lock']))
        self.assertIn('refused', self.out.text())


class SoundOutputTest(unittest.TestCase):
    def test_next_and_by_name(self):
        out = Out()
        n.DemoMixerBackend.current = 'spk'
        backend = n.DemoMixerBackend()
        m = n.Mixer(out, lambda: backend)
        m.start()
        try:
            m.show(True)
            self.assertTrue(wait_until(lambda: m.output == 'Speakers (Realtek Audio)'))
            m.command(['ao', 'next'])
            self.assertTrue(wait_until(lambda: m.output == 'Headphones (USB Audio)'))
            m.command(['ao', 'tv'])
            self.assertTrue(wait_until(lambda: m.output == 'LG TV (HDMI)'))
            m.command(['ao', 'next'])
            self.assertTrue(wait_until(lambda: m.output == 'Speakers (Realtek Audio)'))
            m.command(['ao', 'nothing like it'])
            self.assertTrue(wait_until(lambda: 'none is called' in out.text()))
            # a button while the mixer is not shown: done all the same
            m.show(False)
            m.command(['ao', 'next'])
            self.assertTrue(wait_until(lambda: backend.current == 'hp'))
        finally:
            m.stop()


class ButtonsLinkTest(unittest.TestCase):
    def make(self, hello):
        out = Out()
        d = tempfile.mkdtemp()
        path = os.path.join(d, 'b.txt')
        with open(path, 'w') as f:
            f.write('A | lock | red | run a.exe\nB | | | lock\n')
        done = []
        mixer = n.Mixer(out, n.DemoMixerBackend)
        buttons = n.ButtonPanel(out, path, mixer, runner=lambda b: done.append(b.name))
        power = n.Power(out, 15, runner=done.append)
        panels = n.Panels(out, None, mixer, None, None, plain=True, buttons=buttons, power=power)
        panels.update()
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        port = Port()
        link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
        link.handle(hello, 100.0)
        sent = b''
        for t in range(40):
            link.step(FakeSerial, 100.0 + t * 0.1)
            for q in [l for l in port.data.decode().split('\n') if l.startswith('Q ')]:
                w = q.split()
                link.handle('A %s %s 2' % (w[1], w[2]), 100.0 + t * 0.1)
            sent += port.data
            port.data = b''
        return link, sent.decode(), done

    def test_new_navigon(self):
        link, sent, done = self.make('H NaviLink 1.5 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=6 ' +
                                     ' '.join('p%d=0' % i for i in range(1, 7)) + ' ' +
                                     ' '.join('a%d=0' % i for i in range(8)))
        self.assertTrue(link.buttons_ok)
        self.assertEqual(link.sender.order[0], 'p5')
        self.assertIn('\nB 0 1 2 3 0\n', '\n' + sent)
        self.assertIn('\nP 15\n', '\n' + sent)
        self.assertIn(' p 5 432 180 ', sent)
        link.handle('C bt 0 1', 105.0)
        link.handle('C pw sleep', 105.0)
        link.handle('C bt 0 7', 105.0)      # no such button
        self.assertTrue(wait_until(lambda: sorted(done) == ['B', 'sleep']))

    def test_navigon_of_1_4_gets_none_of_it(self):
        link, sent, done = self.make('H NaviLink 1.4.1 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=1 ' +
                                     ' '.join('p%d=0' % i for i in range(1, 5)) + ' ' +
                                     ' '.join('a%d=0' % i for i in range(8)))
        self.assertTrue(link.modes)
        self.assertFalse(link.buttons_ok)
        self.assertNotIn('\nB ', '\n' + sent)
        self.assertNotIn('\nP ', '\n' + sent)
        self.assertNotIn(' p 5 ', sent)


class ButtonPicturesTest(unittest.TestCase):
    """1.8: a button's picture from the program's own icon ("app") or from a picture file"""

    def test_command_program(self):
        files = {r'C:\Program Files (x86)\Steam\steam.exe', r'C:\Program Files\App\app.exe', r'C:\Tools\x.exe'}
        exists = files.__contains__
        which = {'notepad.exe': r'C:\Windows\notepad.exe', 'notepad': r'C:\Windows\notepad.exe'}.get
        cp = lambda c: n.command_program(c, which, exists)        # noqa: E731
        self.assertEqual(cp(r'"C:\Program Files (x86)\Steam\steam.exe" -silent'),
                         r'C:\Program Files (x86)\Steam\steam.exe')
        self.assertEqual(cp(r'C:\Program Files\App\app.exe --flag'), r'C:\Program Files\App\app.exe')
        self.assertEqual(cp(r'C:\Tools\x --go'), r'C:\Tools\x.exe')        # ".exe" may be left out
        self.assertEqual(cp('notepad.exe C:\\a.txt'), r'C:\Windows\notepad.exe')
        self.assertIsNone(cp('nothing-like-this.exe'))
        self.assertIsNone(cp(''))

    def test_picture_source(self):
        steam = {'steam': r'C:\Steam\steam.exe'}.get
        def src(icon, action, arg):
            return n.picture_source(n.Button('X', icon, 0, action, arg, 1), steam, lambda w: None, lambda p: True)
        self.assertEqual(src('app', 'open', 'steam://open/main'), ('app', r'C:\Steam\steam.exe'))
        self.assertIsNone(src('app', 'open', 'unknownapp://x'))          # nothing opens it: the letter
        self.assertEqual(src('app', 'open', r'C:\Users\Me\Music'), ('app', r'C:\Users\Me\Music'))
        self.assertEqual(src('app', 'run', r'"C:\Games\game.exe" -w'), ('app', r'C:\Games\game.exe'))
        self.assertEqual(src('app', 'script', r'C:\Tools\backup.bat'), ('app', r'C:\Tools\backup.bat'))
        self.assertIsNone(src('app', 'keys', 'ctrl+c'))
        self.assertEqual(src(r'app:C:\Spotify\Spotify.exe', 'keys', 'play'), ('app', r'C:\Spotify\Spotify.exe'))
        self.assertEqual(src(r'C:\Pictures\steam.png', 'run', 'x'), ('file', r'C:\Pictures\steam.png'))
        self.assertIsNone(src('star', 'run', 'x'))
        self.assertIsNone(src('S', 'run', 'x'))
        # the sign used when the picture cannot be had: the first letter
        self.assertEqual(n.icon_char('app', 'Steam'), ('S', False))
        self.assertEqual(n.icon_char(r'C:\x.png', 'Photos'), ('P', False))
        self.assertEqual(n.icon_char('game', 'Steam')[1], True)

    @staticmethod
    def disc_with_bar():
        """like many program icons: a dark disc with a light sign on it"""
        from PIL import Image, ImageDraw
        img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((2, 2, 61, 61), fill=(23, 42, 87, 255))
        d.rectangle((14, 28, 49, 35), fill=(255, 255, 255, 255))
        return img

    def test_one_colour(self):
        from PIL import Image
        rows = n.one_colour(self.disc_with_bar(), 36)
        self.assertEqual((len(rows), len(rows[0])), (36, 36))
        self.assertEqual(rows[0][0], 0)                             # outside: nothing
        self.assertGreater(rows[17][18], 240)                       # the light sign: full
        self.assertTrue(80 <= rows[6][18] <= 115, rows[6][18])     # the dark disc: faint (about 38 %)
        flat = Image.new('RGBA', (20, 10), (200, 30, 30, 255))      # one colour: just the shape
        rows = n.one_colour(flat, 36)
        self.assertEqual(rows[18][18], 255)
        self.assertEqual(rows[0][18], 0)                            # 2:1, centred: empty above and below
        self.assertIsNone(n.one_colour(Image.new('RGBA', (16, 16), (0, 0, 0, 0)), 36))

    def test_icon_from_two(self):
        """the icon drawn by Windows on white and on black gives back its colours and transparency"""
        size = 4
        pixels = [(200, 40, 10, 255), (0, 0, 0, 0), (60, 120, 240, 128), (255, 255, 255, 64)] * 4
        on_white, on_black = bytearray(), bytearray()
        for r, g, b, a in pixels:
            for c in (b, g, r):                                  # the bitmap is B, G, R, A
                on_black.append(c * a // 255)
                on_white.append(c * a // 255 + (255 - a))
            on_black.append(0)
            on_white.append(0)
        img = n.icon_from_two(bytes(on_white), bytes(on_black), size)
        got = [tuple(img.tobytes()[i:i + 4]) for i in range(0, size * size * 4, 4)]
        for (r, g, b, a), (r2, g2, b2, a2) in zip(pixels, got):
            self.assertEqual(a2, a)
            if a:
                for x, y in ((r, r2), (g, g2), (b, b2)):
                    self.assertLessEqual(abs(x - y), 3)

    def test_painted_button(self):
        d = tempfile.mkdtemp()
        png = os.path.join(d, 'steam.png')
        self.disc_with_bar().save(png)
        painter = n.ButtonPainter(n.Painter(Out(), plain=True))
        cell = painter.cell(n.Button('Steam', png, 1, 'open', 'steam://open/main', 1))
        want = n.one_colour(self.disc_with_bar(), n.PICTURE_SIZE)
        pad = (n.BT_W - n.PICTURE_SIZE) // 2
        for y in range(n.PICTURE_SIZE):
            self.assertEqual(cell[6 + 2 + y][pad:pad + n.PICTURE_SIZE], want[y])
        self.assertTrue(any(any(r) for r in cell[58:]))              # the name below it
        # a picture file that is not there: the first letter instead, nothing breaks
        gone = painter.cell(n.Button('Steam', os.path.join(d, 'nope.png'), 1, 'run', 'x', 1))
        letter = painter.cell(n.Button('Steam', 'S', 1, 'run', 'x', 1))
        self.assertEqual(gone, letter)
        # the buttons file takes these pictures
        buttons, problems = n.parse_buttons('Steam | app | blue | open steam://open/main\n'
                                            'Photos | %s | | open C:\\Pictures\n' % png)
        self.assertEqual(([b.icon for b in buttons], problems), (['app', png], []))


class WindowsMediaAppsTest(unittest.TestCase):
    """1.9: the music screen shows any app that tells Windows what it plays (YouTube Music, Spotify ...)"""

    def test_app_label(self):
        self.assertEqual(n.app_label('com.github.th-ch.youtube-music'), 'YouTube Music')
        self.assertEqual(n.app_label('Chrome._crx_cinhimbnkkaeohfgghhklpknlkffjgod'), 'YouTube Music')
        self.assertEqual(n.app_label('Spotify.exe'), 'Spotify')
        self.assertEqual(n.app_label('SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify'), 'Spotify')
        self.assertEqual(n.app_label('Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic'), 'Media Player')
        self.assertEqual(n.app_label('MSEdge'), 'Edge')
        self.assertEqual(n.app_label('Chrome'), 'Chrome')
        self.assertEqual(n.app_label(r'C:\\Program Files\\Foo\\SomePlayer.exe'), 'SomePlayer')
        self.assertEqual(n.app_label(''), 'an app')

    def test_pick_session(self):
        PLAY, PAUSE = n.WIN_STATUS_PLAYING, 5
        pick = lambda xs, cur: n.pick_session(xs, cur, lambda x: x[1], lambda x: x[0])     # noqa: E731
        ytm, spot, chrome = ('ytm', PLAY), ('spotify', PAUSE), ('chrome', PLAY)
        self.assertEqual(pick([], None), (None, False))
        self.assertEqual(pick([spot, ytm], None), (ytm, True))                   # an app, not a browser: shown
        self.assertEqual(pick([chrome, ytm], ('ytm', PLAY)), (ytm, True))         # both play: Windows' own choice
        self.assertEqual(pick([chrome, ytm], ('spotify', PAUSE)), (chrome, True))  # its choice does not play
        self.assertEqual(pick([spot, ('x', PAUSE)], ('spotify', PAUSE)), (spot, False))  # none play: its choice
        self.assertEqual(pick([('x', PAUSE), spot], None), (('x', PAUSE), False))

    def test_poll(self):
        """the real polling, on sessions shaped like Windows' own"""
        import asyncio

        class Obj(object):
            def __init__(self, **kw):
                self.__dict__.update(kw)

        def session(aumid, status, title, artist):
            controls = Obj(is_play_pause_toggle_enabled=True, is_play_enabled=True, is_previous_enabled=True,
                           is_next_enabled=True)
            info = Obj(playback_status=status, controls=controls)
            props = Obj(title=title, artist=artist, album_title='', thumbnail=None)

            async def properties():
                return props
            return Obj(source_app_user_model_id=aumid, get_playback_info=lambda: info,
                       try_get_media_properties_async=properties)

        ytm = session('com.github.th-ch.youtube-music', n.WIN_STATUS_PLAYING, 'Lantern Street', 'Northern Signal')
        game = session('SomeGame.exe', 5, 'Menu music', '')
        manager = Obj(get_sessions=lambda: [game, ytm], get_current_session=lambda: game)
        out = Out()
        media = n.WindowsMedia(out)
        asyncio.run(media._poll(manager))
        p = media.player
        self.assertEqual((p['name'], p['title'], p['artist'], p['state']),
                         ('YouTube Music', 'Lantern Street', 'Northern Signal', n.WNP_PLAYING))
        self.assertIs(media.session, ytm)
        self.assertTrue(any('YouTube Music' in line for line in out.lines))
        # nothing plays any more and Windows shows nothing: no player
        asyncio.run(media._poll(Obj(get_sessions=lambda: [], get_current_session=lambda: None)))
        self.assertIsNone(media.player)


class FocusTest(unittest.TestCase):
    """1.10: "focus": the program's window to the front, or the program started (like the taskbar)"""

    VIV = r'C:\\Users\\Me\\AppData\\Local\\Vivaldi\\Application\\vivaldi.exe'
    NOTE = r'C:\\Windows\\notepad.exe'

    def test_choice(self):
        wins = [(11, self.NOTE, False), (22, self.VIV, False), (33, self.VIV, True)]     # front first
        self.assertEqual(n.window_choice([], 'vivaldi.exe', None), ('start', None))
        self.assertEqual(n.window_choice([(11, self.NOTE, False)], 'vivaldi.exe', 11), ('start', None))
        self.assertEqual(n.window_choice(wins, 'vivaldi.exe', 11), ('show', 22))       # the one used last
        self.assertEqual(n.window_choice(wins, self.VIV, 11), ('show', 22))           # the full path: the same
        self.assertEqual(n.window_choice(wins, 'Vivaldi', 11), ('show', 22))          # no .exe, other case
        self.assertEqual(n.window_choice(wins, 'vivaldi.exe', 22), ('show', 33))       # in front: the next one
        self.assertEqual(n.window_choice([(22, self.VIV, False)], 'vivaldi.exe', 22), ('minimize', 22))
        self.assertEqual(n.window_choice([(22, self.VIV, True)], 'vivaldi.exe', 11), ('show', 22))   # minimized
        self.assertFalse(n.same_program(self.VIV, 'vivaldi-helper.exe'))
        self.assertFalse(n.same_program('', 'vivaldi.exe'))

    def test_found_by_name(self):
        """a program Windows knows by name (App Paths), not on PATH"""
        reg = {'vivaldi.exe': self.VIV}
        self.assertEqual(n.command_program('vivaldi.exe --new-window', reg.get, lambda p: False), self.VIV)
        self.assertEqual(n.split_command('"C:\\Program Files\\x.exe" -a b'), ('C:\\Program Files\\x.exe', '-a b'))
        self.assertEqual(n.split_command('vivaldi.exe --new-window'), ('vivaldi.exe', '--new-window'))
        self.assertEqual(n.split_command('vivaldi.exe'), ('vivaldi.exe', ''))

    def test_file_and_picture(self):
        buttons, problems = n.parse_buttons('Vivaldi | app | red | focus vivaldi.exe\nX | | | focus\n')
        self.assertEqual([b.action for b in buttons], ['focus'])
        self.assertEqual(len(problems), 1)                      # "focus" needs the program
        b = buttons[0]
        self.assertEqual(n.picture_source(b, lambda s: None, {'vivaldi.exe': self.VIV}.get, lambda p: False),
                         ('app', self.VIV))


class FakeLhm(threading.Thread):
    """
    LibreHardwareMonitor's web server as far as the hub uses it (as its HttpServer.cs answers):
    data.json; Sensor?action=Set by GET answers {} when it worked and fails with an error page
    when not; by POST it answers {"result": "ok"} or {"result": "fail", "message": ...}.
    get_only: a server without POST (405).
    """

    def __init__(self, tree, refuse=False, get_only=False):
        threading.Thread.__init__(self)
        self.daemon = True
        import http.server
        self.tree, self.refuse, self.get_only, self.sets = tree, refuse, get_only, []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, code, body):
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                from urllib.parse import urlparse, parse_qs
                u = urlparse(self.path)
                if u.path == '/data.json':
                    return self.answer(200, json.dumps(outer.tree).encode())
                if u.path == '/Sensor':
                    q = parse_qs(u.query)
                    outer.sets.append((q['action'][0], q['id'][0], q['value'][0]))
                    if outer.refuse:
                        return self.answer(500, b'')
                    return self.answer(200, b'{}')
                self.answer(404, b'')

            def do_POST(self):
                from urllib.parse import urlparse, parse_qs
                u = urlparse(self.path)
                n = int(self.headers.get('Content-Length') or 0)
                self.rfile.read(n)
                if outer.get_only:
                    return self.answer(405, b'')
                q = parse_qs(u.query)
                outer.sets.append((q['action'][0], q['id'][0], q['value'][0]))
                if outer.refuse:
                    body = {'result': 'fail', 'message': "System.ArgumentException: Specified sensor '%s' can "
                                                         "not be set\r\n   at HttpServer.Set" % q['id'][0]}
                else:
                    body = {'result': 'ok'}
                self.answer(200, json.dumps(body).encode())
        self.srv = http.server.HTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d/data.json' % self.srv.server_address[1]

    def run(self):
        self.srv.serve_forever()


def lhm_tree():
    """shaped like the LibreHardwareMonitor of an i5-7400 / GTX 1650 / MSI H110M PRO-D PC"""
    def s(text, sid, typ, val):
        return {'Text': text, 'SensorId': sid, 'Type': typ, 'Value': val, 'Children': []}

    def g(text, img, kids):
        return {'Text': text, 'ImageURL': 'images_icon/' + img, 'Children': kids}
    board = {'Text': 'MSI H110M PRO-D (MS-7996)', 'HardwareId': '/motherboard', 'ImageURL': 'images_icon/mainboard.png',
             'Children': [{'Text': 'Nuvoton NCT6795D', 'HardwareId': '/lpc/nct6795d/0', 'Children': [
                 g('Temperatures', 'temperature.png', [
                     s('CPU Core', '/lpc/nct6795d/0/temperature/0', 'Temperature', '48.0 °C'),
                     s('Temperature #2', '/lpc/nct6795d/0/temperature/1', 'Temperature', '111.0 °C')]),
                 g('Fans', 'fan.png', [s('Fan #1', '/lpc/nct6795d/0/fan/0', 'Fan', '0 RPM'),
                                       s('Fan #2', '/lpc/nct6795d/0/fan/1', 'Fan', '1048 RPM')]),
                 g('Controls', 'control.png', [s('Fan #1', '/lpc/nct6795d/0/control/0', 'Control', '60.0 %'),
                                               s('Fan #2', '/lpc/nct6795d/0/control/1', 'Control', '28.6 %')])]}]}
    cpu = {'Text': 'Intel Core i5-7400', 'HardwareId': '/intelcpu/0', 'Children': [
        g('Clocks', 'clock.png', [s('Bus Speed', '/intelcpu/0/clock/0', 'Clock', '100.0 MHz')] +
          [s('CPU Core #%d' % i, '/intelcpu/0/clock/%d' % i, 'Clock', '3300.0 MHz') for i in range(1, 5)]),
        g('Load', 'load.png', [s('CPU Total', '/intelcpu/0/load/0', 'Load', '12.0 %')]),
        g('Powers', 'power.png', [s('CPU Package', '/intelcpu/0/power/0', 'Power', '27.6 W')])]}
    gpu = {'Text': 'NVIDIA GeForce GTX 1650', 'HardwareId': '/gpu-nvidia/0', 'Children': [
        g('Temperatures', 'temperature.png', [s('GPU Core', '/gpu-nvidia/0/temperature/0', 'Temperature',
                                                '45.0 °C')]),
        g('Powers', 'power.png', [s('GPU Package', '/gpu-nvidia/0/power/0', 'Power', '12.1 W')]),
        g('Fans', 'fan.png', [s('GPU Fan 1', '/gpu-nvidia/0/fan/1', 'Fan', '997 RPM'),
                              s('GPU Fan 2', '/gpu-nvidia/0/fan/2', 'Fan', '1059 RPM')]),
        g('Controls', 'control.png', [s('GPU Fan 1', '/gpu-nvidia/0/control/1', 'Control', '24.0 %'),
                                      s('GPU Fan 2', '/gpu-nvidia/0/control/2', 'Control', '24.0 %')]),
        g('Data', 'data.png', [s('GPU Memory Used', '/gpu-nvidia/0/smalldata/1', 'SmallData', '731.0 MB'),
                               s('GPU Memory Total', '/gpu-nvidia/0/smalldata/2', 'SmallData', '4096.0 MB'),
                               s('D3D Shared Memory Used', '/gpu-nvidia/0/smalldata/4', 'SmallData', '109.9 MB')])]}
    disk = {'Text': 'WDC WD10EZEX-08WN4A0', 'HardwareId': '/hdd/0', 'Children': [
        g('Temperatures', 'temperature.png', [s('Temperature', '/hdd/0/temperature/0', 'Temperature',
                                                '28.0 °C')])]}
    return {'Text': 'Sensor', 'Children': [{'Text': 'WIN-PC', 'Children': [board, cpu, gpu, disk]}]}


class HubTest(unittest.TestCase):
    """2.0: the PC hub and the fan boost"""

    def collector(self, url):
        c = n.Collector(Out(), url)
        c.stats = c.collect()
        return c

    def test_values_from_the_sensor_program(self):
        lhm = FakeLhm(lhm_tree())
        lhm.start()
        hub = n.Hub(Out(), self.collector(lhm.url), lhm.url)
        v = hub.values()
        self.assertEqual(v['ct'], 48.0)                     # "CPU Core" of the board, not the 111 degrees
        self.assertEqual((v['cmhz'], v['cw'], v['gw'], v['dt']), (3300.0, 27.6, 12.1, 28.0))
        self.assertEqual((round(v['vram']), round(v['vramt'])), (7, 40))        # tenths of GB
        self.assertEqual((v['crpm'], v['grpm'], v['gfan']), (1048.0, 1028.0, 24.0))
        self.assertEqual(hub.fan_ids, (['/lpc/nct6795d/0/control/1'],
                                       ['/gpu-nvidia/0/control/1', '/gpu-nvidia/0/control/2']))
        self.assertEqual((v['cb'], v['gb']), (0, 0))         # both can be boosted, none is
        self.assertEqual(hub.names[:3], ('i5-7400', 'GTX 1650', 'MSI H110M PRO-D (MS-7996)'))
        line = hub.lines()['G'].split()
        self.assertEqual(line[0], 'G')
        self.assertEqual(len(line), 1 + len(n.G_FIELDS))
        self.assertTrue(hub.lines()['N'].startswith('N i5-7400|GTX 1650|MSI H110M PRO-D (MS-7996)|'))
        lhm.srv.shutdown()
        lhm.srv.server_close()

    def test_boost_sets_and_gives_back(self):
        lhm = FakeLhm(lhm_tree())
        lhm.start()
        out = Out()
        hub = n.Hub(out, self.collector(lhm.url), lhm.url)
        hub.values(1000.0)
        hub.command(['fb', '0', '30'])
        self.assertTrue(wait_until(lambda: lhm.sets == [('Set', '/lpc/nct6795d/0/control/1', '100')]))
        left, length = hub.booster.left(0)
        self.assertTrue(29 <= left <= 30 and length == 30)
        v = hub.values()
        self.assertTrue(v['cb'] >= 29 and v['cbt'] == 30 and v['gb'] == 0)
        hub.command(['fb', '1', '60'])
        self.assertTrue(wait_until(lambda: len(lhm.sets) == 3))
        self.assertEqual(sorted(x[1] for x in lhm.sets[1:]), ['/gpu-nvidia/0/control/1', '/gpu-nvidia/0/control/2'])
        # the time is up: back to automatic ("null")
        hub.booster.check(time.time() + 31)
        self.assertEqual(lhm.sets[3], ('Set', '/lpc/nct6795d/0/control/1', 'null'))
        self.assertIn('CPU fan back to automatic (time is up)', out.text())
        # stopped on the Navigon
        hub.command(['fb', '1', '0'])
        self.assertTrue(wait_until(lambda: len(lhm.sets) == 6))
        self.assertEqual({x[2] for x in lhm.sets[4:]}, {'null'})
        # NaviLink stops during a boost: given back too
        hub.command(['fb', '0', '300'])
        self.assertTrue(wait_until(lambda: len(lhm.sets) == 7))
        hub.stop()
        self.assertEqual(lhm.sets[-1], ('Set', '/lpc/nct6795d/0/control/1', 'null'))
        for bad in (['fb', '2', '30'], ['fb', '0', '-5'], ['fb', 'x', '1'], ['fb', '0']):
            hub.command(bad)
        time.sleep(0.2)
        self.assertEqual(len(lhm.sets), 8)
        lhm.srv.shutdown()
        lhm.srv.server_close()

    def test_boost_refused(self):
        lhm = FakeLhm(lhm_tree(), refuse=True)
        lhm.start()
        out = Out()
        hub = n.Hub(out, self.collector(lhm.url), lhm.url)
        hub.values()
        self.assertFalse(hub.booster.start(0, 30, hub.fan_ids[0]))
        self.assertEqual(hub.booster.left(0), (0, 0))
        self.assertIn("LibreHardwareMonitor did not take it (System.ArgumentException: Specified sensor "
                      "'/lpc/nct6795d/0/control/1' can not be set)", out.text())
        # and back to automatic all the same, so that no fan is left at full speed
        self.assertEqual(lhm.sets[-1], ('Set', '/lpc/nct6795d/0/control/1', 'null'))
        lhm.srv.shutdown()
        lhm.srv.server_close()

    def test_server_that_only_takes_get(self):
        """a GET that worked is answered with {}: that is a yes (the bug of 2.0)"""
        lhm = FakeLhm(lhm_tree(), get_only=True)
        lhm.start()
        out = Out()
        hub = n.Hub(out, self.collector(lhm.url), lhm.url)
        hub.values()
        self.assertTrue(hub.booster.start(0, 30, hub.fan_ids[0]))
        self.assertEqual(lhm.sets, [('Set', '/lpc/nct6795d/0/control/1', '100')])
        self.assertNotIn('did not take it', out.text())
        hub.booster.stop(0)
        self.assertEqual(lhm.sets[-1], ('Set', '/lpc/nct6795d/0/control/1', 'null'))

    def test_stop_without_a_known_boost(self):
        """the Navigon says stop, the PC knows of no boost (it was restarted ...): back to automatic anyway"""
        lhm = FakeLhm(lhm_tree())
        lhm.start()
        out = Out()
        hub = n.Hub(out, self.collector(lhm.url), lhm.url)
        hub.values()
        hub.command(['fb', '1', '0'])
        self.assertTrue(wait_until(lambda: len(lhm.sets) == 2))
        self.assertEqual(sorted(lhm.sets), [('Set', '/gpu-nvidia/0/control/1', 'null'),
                                            ('Set', '/gpu-nvidia/0/control/2', 'null')])
        lhm.srv.shutdown()
        lhm.srv.server_close()

    def test_without_the_sensor_program(self):
        hub = n.Hub(Out(), n.Collector(Out(), None), None)
        v = hub.values()
        self.assertEqual((v['cb'], v['gb']), (-1, -1))      # nothing to boost
        self.assertIsNone(v.get('ct'))
        self.assertEqual(n.g_line({}).split()[1:], ['-'] * len(n.G_FIELDS))

    def test_names(self):
        self.assertEqual(n.short_name('Intel(R) Core(TM) i5-7400 CPU @ 3.00GHz'), 'i5-7400')
        self.assertEqual(n.short_name('AMD Ryzen 5 5600X'), '5 5600X')
        self.assertEqual(n.short_name('NVIDIA GeForce RTX 3060'), 'RTX 3060')
        self.assertEqual(n.size_text(1000204886016), '1 TB')
        self.assertEqual(n.size_text(480103981056), '480 GB')
        self.assertEqual(n.n_line('a|b', 'Gé', 'x' * 40, ''), 'N a/b|G|' + 'x' * 31 + '||')

    def test_link_sends_the_hub_only_to_a_navigon_with_it(self):
        out = Out()
        hub = n.Hub(out, demo=True)
        panels = n.Panels(out, None, None, None, None, plain=True, hub=hub)
        panels.update()
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        hello = 'H NaviLink %s np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=8 ' + \
                ' '.join('p%d=0' % i for i in range(1, 7)) + ' ' + ' '.join('a%d=0' % i for i in range(8))
        for version, extra, want in (('1.7', '', False), ('2.0', ' hb=1', True)):
            port = Port()
            link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
            link.handle(hello % version + extra, 100.0)
            for t in range(5):
                link.step(FakeSerial, 100.0 + t * 0.1)
            sent = port.data.decode()
            self.assertEqual('\nG ' in '\n' + sent, want)
            self.assertEqual('\nN i5-7400|GTX 1650|' in '\n' + sent, want)
        link.handle('C fb 0 30', 101.0)
        self.assertTrue(wait_until(lambda: hub.booster.left(0)[0] > 0))
        self.assertIn('Demo: the fan control /lpc/demo/control/1 would be set to 100 %.', out.text())
        hub.stop()
        self.assertIn('back to automatic (NaviLink stopped)', out.text())


class MenuSettingsTest(unittest.TestCase):
    """2.2: the Navigon's menu (order, hidden) to the PC and back"""

    def make(self, hello_extra):
        out = Out()
        panels = n.Panels(out, None, None, None, None, plain=True)
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        port = Port()
        link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
        link.handle('H NaviLink 2.2 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=1 ' +
                    ' '.join('p%d=0' % i for i in range(1, 7)) + ' ' + ' '.join('a%d=0' % i for i in range(8)) +
                    hello_extra, 100.0)
        while not n.LINK_REQUESTS.empty():
            n.LINK_REQUESTS.get_nowait()
        return out, port, link

    def test_parse(self):
        self.assertEqual(n.menu_parse('2 1 3 4 5 6 7 8 2'.split()), ([2, 1, 3, 4, 5, 6, 7, 8], 2))
        self.assertEqual(n.menu_parse('1 2 10 3 4 5 6 7 8 9 2'.split()), ([1, 2, 10, 3, 4, 5, 6, 7, 8, 9], 2))
        for bad in ('1 1 3 4 5 6 7 8 0', '1 2 3 4 5 6 8 0', '1 2 3 4 5 6 7 8 9 0', '1 2 3 4 5 6 7 8 x',
                    '1 2 3 4 5 6 7 8 510', '1 2 3 4 5 6 7 8 -1'):
            self.assertIsNone(n.menu_parse(bad.split()), bad)
        self.assertEqual(n.menu_parse('1 2 3 4 5 6 7 8 1'.split()), ([1, 2, 3, 4, 5, 6, 7, 8], 0))
        self.assertEqual(n.menu_line([2, 1, 3, 4, 5, 6, 7, 8], 2), 'L 2 1 3 4 5 6 7 8 2')

    def test_from_the_navigon(self):
        out, port, link = self.make(' hb=1 mn=1')
        self.assertTrue(link.menu_ok)
        link.handle('L 2 1 3 4 5 6 7 8 2', 101.0)
        self.assertEqual(link.menu, ([2, 1, 3, 4, 5, 6, 7, 8], 2))
        self.assertIn("state menu {'order': [2, 1, 3, 4, 5, 6, 7, 8], 'hidden': 2}", out.text())
        self.assertIn('Menu of the Navigon: Discord, Music (hidden), Mixer', out.text())
        link.handle('L 1 1 1 1 1 1 1 1 0', 101.0)          # not taken
        self.assertEqual(link.menu, ([2, 1, 3, 4, 5, 6, 7, 8], 2))

    def test_to_the_navigon(self):
        out, port, link = self.make(' hb=1 mn=1')
        n.LINK_REQUESTS.put(('menu', [8, 7, 6, 5, 4, 3, 2, 1], 0))
        link.step(FakeSerial, 101.0)
        self.assertIn('\nL 8 7 6 5 4 3 2 1 0\n', '\n' + port.data.decode())

    def test_an_older_navigon_gets_nothing(self):
        out, port, link = self.make(' hb=1')
        n.LINK_REQUESTS.put(('menu', [8, 7, 6, 5, 4, 3, 2, 1], 0))
        link.step(FakeSerial, 101.0)
        self.assertNotIn('L ', port.data.decode())


class GameModeTest(unittest.TestCase):
    """2.3: what is a game, its name, the frames from PresentMon, when game mode starts and ends"""

    def test_is_game(self):
        steam = r'C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe'
        self.assertTrue(n.is_game(steam))
        self.assertTrue(n.is_game(r'D:\Epic Games\Fortnite\FortniteGame\Binaries\Win64\FortniteClient-Win64-Shipping.exe'))
        self.assertFalse(n.is_game(r'C:\Program Files (x86)\Steam\steam.exe'))
        self.assertFalse(n.is_game(r'C:\Program Files (x86)\Steam\steamapps\common\X\UnityCrashHandler64.exe'))
        self.assertFalse(n.is_game(r'C:\Program Files\Vivaldi\Application\vivaldi.exe'))
        self.assertTrue(n.is_game(r'C:\Games\minecraft\javaw.exe', extra={'javaw.exe'}))
        self.assertFalse(n.is_game(steam, never={'cs2.exe'}))
        self.assertFalse(n.is_game(''))

    def test_names(self):
        self.assertEqual(n.game_name(r'C:\x\cs2.exe', 'Counter-Strike 2'), 'Counter-Strike 2')
        self.assertEqual(n.game_name(r'C:\x\FortniteClient-Win64-Shipping.exe', ''), 'FortniteClient')
        self.assertEqual(n.ascii_text('Gr\u00e4ber \u0219i \u021b \U0001F600 a|b'), 'Graber si t a/b')
        self.assertEqual(n.ascii_text('#clips \u00b7 Night Squad'), '#clips - Night Squad')

    def test_frame_times(self):
        ft = n.FrameTimes()
        for i in range(600):                    # 10 s at 60 fps, one slow frame in each second
            ft.add(1000.0 + i / 60.0, 50.0 if i % 60 == 0 else 16.0)
        fps, low, ms = ft.numbers(1000.0 + 600 / 60.0)
        self.assertTrue(55 < fps < 62, fps)
        self.assertTrue(19 < low < 21, low)     # the 1 % slowest: 50 ms
        self.assertEqual(ft.numbers(1100.0), (None, None, None))       # no frames lately

    def test_presentmon(self):
        class FakeProc(object):
            def __init__(self, args, **kw):
                FakeProc.args = args
                lines = ['Application,ProcessID,SwapChainAddress,PresentRuntime,SyncInterval,PresentFlags,'
                         'MsBetweenPresents,MsInPresentAPI']
                lines += ['cs2.exe,4242,0x1,DXGI,0,0,%.3f,0.1' % 7.0 for _ in range(50)]
                self.stdout = iter([(x + '\n').encode() for x in lines])
                self.stderr = iter([b'error: failed to start trace session (access denied).\n'])

            def poll(self):
                return 0
        out = Out()
        r = n.PresentMonReader(out, 'PresentMon.exe', 4242, popen=FakeProc)
        self.assertTrue(wait_until(lambda: len(r.frames.frames) == 50))
        self.assertEqual(FakeProc.args[:3], ['PresentMon.exe', '--process_id', '4242'])
        for a in ('--output_stdout', '--no_console_stats', '--stop_existing_session', '--terminate_on_proc_exit'):
            self.assertIn(a, FakeProc.args)
        fps, low, ms = r.frames.numbers(time.time())
        self.assertAlmostEqual(fps, 1000 / 7.0, 1)
        self.assertTrue(wait_until(lambda: 'Performance Log Users' in out.text()))

    def test_watch(self):
        fg = [None]
        alive = {1234: True}
        w = n.GameWatch(Out(), {'not_games': 'launcher2.exe'}, foreground=lambda: fg[0],
                        alive=lambda pid: alive.get(pid, False), presentmon='')
        game = r'C:\Steam\steamapps\common\Game\game.exe'
        fg[0] = (1234, game, 'My Game')
        w.poll(100.0)
        self.assertEqual(w.values(100.0)[0]['game'], 0)          # not yet: two seconds in front first
        w.poll(102.5)
        v, name = w.values(102.5)
        self.assertEqual((v['game'], name, v['fps']), (1, 'My Game', -1))    # -1: no FPS counter
        fg[0] = (99, r'C:\Program Files\Vivaldi\vivaldi.exe', 'Vivaldi')
        w.poll(105.0)
        self.assertEqual(w.values(105.0)[0]['game'], 1)          # another window in front: the game goes on
        alive[1234] = False
        w.poll(106.0)
        self.assertEqual(w.values(106.0), ({'game': 0}, ''))     # closed: over

    def test_launchers_and_choices(self):
        """2.4: GTA V's BattlEye launcher got stuck in front and was taken for the game"""
        gta = 'D:\\SteamLibrary\\steamapps\\common\\Grand Theft Auto V Enhanced\\'
        for name in ('GTA5_Enhanced_BE.exe', 'GTA5_BE.exe', 'PlayGTAV.exe', 'RockstarLauncher.exe',
                     'start_protected_game.exe_eac.exe', 'BattlEyeLauncher.exe', 'UnityCrashHandler64.exe'):
            self.assertFalse(n.is_game(gta + name), name)
        self.assertTrue(n.is_game(gta + 'GTA5_Enhanced.exe'))
        self.assertTrue(n.is_game(r'C:\Games\GTA5_BE.exe', extra={'gta5_be.exe'}))     # the user's choice first
        fg = [None]
        alive = {1: True, 2: True}
        w = n.GameWatch(Out(), {}, foreground=lambda: fg[0], alive=lambda pid: alive.get(pid, False),
                        presentmon='')
        fg[0] = (1, gta + 'GTA5_Enhanced.exe', 'Grand Theft Auto V')
        w.poll(100.0)
        w.poll(102.5)
        self.assertEqual(w.values(102.5)[1], 'Grand Theft Auto V')
        fg[0] = (2, r'C:\Steam\steamapps\common\Other\other.exe', 'Other Game')
        w.poll(103.0)
        self.assertEqual(w.values(103.0)[1], 'Grand Theft Auto V')     # not yet
        w.poll(105.5)
        self.assertEqual(w.values(105.5)[1], 'Other Game')             # another game two seconds in front
        self.assertEqual(w.not_this(), 'other.exe')
        self.assertEqual(w.values(105.6), ({'game': 0}, ''))
        w.poll(106.0)
        w.poll(109.0)
        self.assertEqual(w.values(109.0), ({'game': 0}, ''))           # never again
        fg[0] = (3, r'C:\Tools\emu.exe', 'Emulator')
        self.assertEqual(w.is_this(r'C:\Tools\emu.exe'), 'emu.exe')
        alive[3] = True
        w.poll(110.0)
        w.poll(112.5)
        self.assertEqual(w.values(112.5)[1], 'Emulator')

    def test_hub_line_with_a_game(self):
        class Game(object):
            def values(self, now=None):
                return {'game': 1, 'fps': 1434, 'low': 980, 'ft': 697}, 'Counter-Strike 2'

            def stop(self):
                pass
        hub = n.Hub(Out(), demo=True, game=Game())
        lines = hub.lines()
        g = lines['G'].split()
        self.assertEqual(len(g), 1 + len(n.G_FIELDS))
        self.assertEqual(g[-4:], ['1', '1434', '980', '697'])
        self.assertTrue(lines['N'].endswith('|Counter-Strike 2'))


class MessagesTest(unittest.TestCase):
    """2.3: Discord's notifications as lines for the Navigon, and the banner switches"""

    def test_parse(self):
        def p(data):
            m = n.parse_notification(data)
            del m['uid'], m['avatar']           # 2.3.1: for the picture (test_pictures_of_the_senders)
            return m
        self.assertEqual(p({'title': 'Alex (#general, Night Squad)', 'body': 'hi',
                            'message': {'author': {'username': 'alex'}}}),
                         {'who': 'alex', 'where': '#general \u00b7 Night Squad', 'body': 'hi'})
        self.assertEqual(p({'title': 'Mira', 'body': 'sent you the link'}),
                         {'who': 'Mira', 'where': 'direct message', 'body': 'sent you the link'})
        self.assertEqual(p({'title': 'Jonas', 'message': {'attachments': [{}]}})['body'], '(a picture or file)')
        self.assertEqual(p(None)['who'], 'Discord')

    def test_lines_and_banners(self):
        board = n.MessageBoard(Out(), {'message_banners': 'on', 'banners_in_games': 'off'})
        now = 5000.0
        msgs = [{'id': 3, 'when': now - 2, 'who': 'Al\u00e9x', 'where': '#general', 'body': 'gg \U0001F600 | ok'},
                {'id': 2, 'when': now - 125, 'who': 'Mira', 'where': 'direct message', 'body': 'later'}]
        lines = board.lines(msgs, game_on=False, now=now)
        self.assertEqual(lines['E0'], 'E 3 1 0 Alex|#general|gg / ok')
        self.assertEqual(lines['E1'], 'E 2 0 2 Mira|direct message|later')        # old: no banner
        self.assertEqual(lines['O'], 'O 1 0')
        self.assertNotIn('E2', lines)
        self.assertEqual(board.lines(msgs, game_on=True, now=now)['E0'][:7], 'E 3 0 0')   # quiet in games

    def test_pictures_of_messages(self):
        """2.3.1: names and texts drawn on the PC (any language) for slots 7 and 8"""
        board = n.MessageBoard(Out())
        painter = n.Painter(Out(), plain=True)
        msgs = [{'id': 3, 'when': 0, 'who': '\u304f\u3082', 'where': 'direct message', 'body': '\u3053\u3093\u306b\u3061\u306f'},
                {'id': 2, 'when': 0, 'who': '\u0218tefan', 'where': '#general \u00b7 Club', 'body': 'gata'}]
        tiles = board.tiles(painter, msgs)
        self.assertEqual(sorted(tiles), ['p7', 'p8'])
        self.assertEqual(tiles['p7'].words.split()[:3], ['7', '426', '176'])
        self.assertEqual(tiles['p8'].words.split()[:3], ['8', '422', '60'])
        rows = dict(tiles['p7'].rows)
        self.assertTrue(any(y < n.MSG_ROW for y in rows) and any(n.MSG_ROW <= y < 2 * n.MSG_ROW for y in rows))
        self.assertFalse(any(y >= 2 * n.MSG_ROW for y in rows))     # two messages: two rows
        self.assertEqual(board.tiles(painter, msgs), {})            # nothing new: not drawn again
        self.assertEqual(sorted(board.tiles(painter, msgs[1:])), ['p7', 'p8'])

    def test_pictures_of_the_senders(self):
        """2.3.1: the Discord pictures of the senders (a8 .. a11), only to a Navigon that has them"""
        class Disc(n.DemoDiscord):
            def recent(self):
                return [{'id': 5, 'when': 0, 'who': 'kumo', 'where': 'direct message', 'body': 'hi',
                         'uid': '123', 'avatar': 'abc'},
                        {'id': 4, 'when': 0, 'who': 'Alex', 'where': 'direct message', 'body': 'yo'}]
        out = Out()
        panels = n.Panels(out, Disc(), None, None, None, plain=True, board=n.MessageBoard(Out()))
        panels.update()
        self.assertEqual(panels.tiles['a8'].key, ('av', '123', 'abc'))
        self.assertEqual(panels.tiles['a9'].key, ('none',))         # no picture: the Navigon shows the letter
        self.assertEqual(panels.tiles['a11'].key, ('none',))
        self.assertEqual(panels.tiles['a8'].words.split()[0], '8')
        self.assertEqual(n.parse_notification({'message': {'author': {'id': '77', 'avatar': 'h'}}})['uid'], '77')
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        base = 'H NaviLink 2.3.1 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=10 ' + \
            ' '.join('p%d=0' % i for i in range(1, 9)) + ' hb=1 mn=1 gm=1 '
        for faces, want in ((8, False), (12, True)):
            port = Port()
            link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
            link.handle(base + ' '.join('a%d=0' % i for i in range(faces)), 100.0)
            for t in range(40):
                link.step(FakeSerial, 100.0 + t * 0.1)
                if link.sender.job is not None and link.sender.job['waiting']:
                    job = link.sender.job
                    link.sender.answer(job['id'], job['count'], 2 if job['pos'] >= len(job['tile'].rows) else 1,
                                       100.0 + t * 0.1)
            heads = [l.split()[2:4] for l in port.data.decode().splitlines() if l.startswith('I ')]
            self.assertEqual(['a', '8'] in heads, want, heads)
            self.assertIn(['p', '7'], heads)

    def test_switches_from_the_navigon(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, 'navilink_settings.txt')
        with open(path, 'w') as f:
            f.write(n.SETTINGS_TEMPLATE)
        out = Out()
        board = n.MessageBoard(out, n.load_settings(out, path), path)
        self.assertTrue(board.command(['mb', '0']))
        self.assertTrue(board.command(['mg', '0']))
        self.assertFalse(board.command(['mb', '7']))
        s = n.load_settings(out, path)
        self.assertEqual((s['message_banners'], s['banners_in_games']), ('off', 'off'))
        self.assertEqual(board.lines([], False)['O'], 'O 0 0')
        self.assertIn('# Discord messages (2.3)', open(path).read())          # the notes stay




class GraphTest(unittest.TestCase):
    """2.4: the PC's last 10 or 30 minutes for the Navigon's graph"""

    def test_history(self):
        h = n.History()
        self.assertEqual(h.line(0, 30), 'Y 0 30 20 80 0 100|' + '"' * 90 + '|' + '"' * 90)    # nothing yet
        for i in range(200):
            h.add({'ct': 40 + (i >= 190) * 30, 'cl': 50, 'gt': None, 'gl': 10, 'crpm': 1000, 'grpm': 2000}, i * 5.0)
        self.assertEqual(len(h.samples), 100)               # one in 10 s
        y = h.line(0, 10)
        head, a, b = y.split('|')
        self.assertEqual(head, 'Y 0 10 30 90 0 100')
        self.assertEqual((len(a), len(b)), (60, 60))
        self.assertEqual(a[-1], chr(35 + round((70 - 30) * 88 / 60)))
        self.assertEqual(b[-1], chr(35 + 44))
        self.assertEqual(h.line(1, 30).split('|')[1], '"' * 90)                 # no GPU temperature known
        self.assertEqual(h.line(2, 30).split('|')[0], 'Y 2 30 0 2400 0 2400')
        self.assertEqual(h.line(7, 99).split()[1:3], ['0', '30'])               # odd asks: CPU, 30 minutes
        self.assertNotIn('|', ''.join(h.line(w, s).split('|', 1)[1].replace('|', '') for w in (0, 1, 2)
                                      for s in (10, 30)))

    def test_link(self):
        out = Out()
        hub = n.Hub(out, demo=True)
        panels = n.Panels(out, None, None, None, None, plain=True, hub=hub)
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        port = Port()
        link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
        link.handle('H NaviLink 2.4 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=1 ' +
                    ' '.join('p%d=0' % i for i in range(1, 9)) + ' ' + ' '.join('a%d=0' % i for i in range(12)) +
                    ' hb=1 mn=1 gm=1 ob=1 gr=1', 100.0)
        link.handle('C gr 1 10', 100.1)
        self.assertEqual(panels.graph, (1, 10))
        panels.update()
        for t in range(3):
            link.step(FakeSerial, 100.2 + t * 0.1)
        self.assertNotIn('\nY ', '\n' + port.data.decode())       # not on the graph screen
        link.handle('M 22', 100.6)
        for t in range(3):
            link.step(FakeSerial, 100.7 + t * 0.1)
        self.assertIn('\nY 1 10 ', '\n' + port.data.decode())



class LyricsTest(unittest.TestCase):
    """2.4: the words of the song, from LRCLIB (a fake here), in time"""

    def test_parse(self):
        self.assertEqual(n.parse_lrc('[00:01.50] one\n[ar: x]\nno time\n[01:02.00][00:00.20]two\n[00:03.00]'),
                         [(0.2, 'two'), (1.5, 'one'), (3.0, ''), (62.0, 'two')])
        self.assertEqual(n.split_line('we keep the windows down tonight'), ('we keep the windows', 'down tonight'))

    def test_fetch(self):
        import io
        import urllib.error
        asked = []

        def opener(req, timeout=10):
            asked.append(req.full_url)
            self.assertIn('NaviLink', req.headers['User-agent'])
            if '/get?' in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, 'not found', {}, None)
            hits = [{'duration': 300, 'syncedLyrics': '[00:01.00]far off'},
                    {'duration': 201, 'plainLyrics': 'plain only'},
                    {'duration': 203, 'syncedLyrics': '[00:01.00]right one'}]
            return io.BytesIO(json.dumps(hits).encode())
        got = n.lrclib_fetch('Night Drive', 'Example Artist', '', 200.4, opener=opener)
        self.assertEqual(got['synced'], [(1.0, 'right one')])
        self.assertIn('duration=200', asked[0])
        self.assertIn('/search?', asked[1])

        def down(req, timeout=10):
            raise urllib.error.URLError('offline')
        self.assertRaises(OSError, n.lrclib_fetch, 'a', 'b', '', 0, opener=down)

    def test_follow(self):
        class Music(object):
            summary = {'player': None}
            tl = None

            def timeline(self):
                return self.tl
        music = Music()
        fetched = []

        def fetch(title, artist, album, duration):
            fetched.append(title)
            return None if title == 'Silence' else n.demo_fetch(title, artist, album, duration)
        ly = n.Lyrics(Out(), music, fetch)
        ly.step(100.0)
        self.assertEqual(ly.lines(100.0)['U'], 'U 0 0 0 0')
        music.summary = {'player': {'title': 'Night Drive', 'artist': 'A', 'album': ''}}
        music.tl = (5.0, 200.0, 100.0, True)
        ly.step(100.0)
        self.assertTrue(wait_until(lambda: ly.st == 3))
        self.assertEqual(ly.lines(101.0)['U'], 'U 3 6 200 1')
        self.assertEqual(ly.current(100.0), 1)            # 5.0 + 0.5 s early: the second line (3.5 s)
        self.assertEqual(ly.current(101.5), 2)            # 6.5 + 0.5: the third (6.0 s)
        ly.step(101.5)
        five = ly.five(101.5)
        self.assertEqual(five[2], 'we keep the windows down tonight')
        self.assertEqual(five[:2], ['the radio low, the city asleep', 'no one to call, nowhere to be'])
        tiles = ly.tiles(n.Painter(Out(), plain=True), 101.5)
        self.assertEqual(tiles['p9'].words.split()[:3], ['9', '432', '180'])
        self.assertEqual(ly.tiles(n.Painter(Out(), plain=True), 101.5), {})    # the same: not again
        music.summary = {'player': {'title': 'Silence', 'artist': 'A', 'album': ''}}
        ly.step(102.0)
        self.assertTrue(wait_until(lambda: ly.st == 2))
        music.summary = {'player': {'title': 'Night Drive', 'artist': 'A', 'album': ''}}
        ly.step(103.0)
        self.assertEqual(fetched, ['Night Drive', 'Silence'])           # the second time: from the cache
        self.assertEqual(ly.st, 3)

    def test_link(self):
        out = Out()
        panels = n.Panels(out, None, None, None, None, plain=True)

        class Music(object):
            summary = {'player': {'title': 'Night Drive', 'artist': 'A', 'album': ''}}

            def timeline(self):
                return (6.2, 200.0, time.time(), False)
        ly = n.Lyrics(out, Music(), n.demo_fetch)
        panels.add_lyrics(ly)
        ly.cache[('Night Drive', 'A', '')] = n.demo_fetch('', '', '', 0)
        ly.step()
        panels.update()
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        base = 'H NaviLink 2.4 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=1 hb=1 mn=1 gm=1 ob=1 gr=1 ' + \
            ' '.join('a%d=0' % i for i in range(12)) + ' '
        for pics, want in ((8, False), (9, True)):
            port = Port()
            link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
            link.handle(base + ' '.join('p%d=0' % i for i in range(1, pics + 1)), 100.0)
            link.handle('M 23', 100.1)
            for t in range(30):
                link.step(FakeSerial, 100.2 + t * 0.1)
                job = link.sender.job if link.sender is not None else None
                if job is not None and job['waiting']:
                    link.sender.answer(job['id'], job['count'], 2 if job['pos'] >= len(job['tile'].rows) else 1,
                                       100.2 + t * 0.1)
            sent = port.data.decode()
            self.assertIn('\nU 3 6 200 0', '\n' + sent)
            self.assertEqual(any(l.split()[2:4] == ['p', '9'] for l in sent.splitlines() if l.startswith('I ')),
                             want)



class SecretsTest(unittest.TestCase):
    """2.4: the Discord client secret, the OBS password and the Discord key are not kept as plain text"""

    def setUp(self):
        from navilink import common
        self.common = common
        # in place of Windows' encryption: a reversible stand-in, so that the files can be looked at
        common.SECRET_CODEC = (lambda b: b'X' + b[::-1], lambda b: b[1:][::-1] if b[:1] == b'X' else 1 / 0)
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'settings.txt')

    def tearDown(self):
        self.common.SECRET_CODEC = None

    def test_settings(self):
        n.load_settings(Out(), self.path)                       # the file with its notes
        n.settings_write({'obs_password': 'hunter2', 'discord_client_secret': 'abc', 'weather_city': 'Iasi'},
                         self.path)
        text = open(self.path).read()
        self.assertNotIn('hunter2', text)
        self.assertIn('obs_password = protected:', text)
        self.assertIn('weather_city = Iasi', text)
        got = n.load_settings(Out(), self.path)
        self.assertEqual((got['obs_password'], got['discord_client_secret']), ('hunter2', 'abc'))

    def test_plain_ones_protected_when_read(self):
        n.load_settings(Out(), self.path)
        with open(self.path, 'a') as f:
            f.write('\nobs_password = typed by hand\n')
        out = Out()
        self.assertEqual(n.load_settings(out, self.path)['obs_password'], 'typed by hand')
        self.assertNotIn('typed by hand', open(self.path).read())
        self.assertIn('now kept protected', out.text())

    def test_not_readable(self):
        n.load_settings(Out(), self.path)
        n.settings_write({'obs_password': 'x'}, self.path)
        text = open(self.path).read().replace('obs_password = protected:', 'obs_password = protected:QUJD')
        open(self.path, 'w').write(text)
        out = Out()
        self.assertEqual(n.load_settings(out, self.path)['obs_password'], '')
        self.assertIn('cannot be read on this Windows account', out.text())

    def test_discord_key(self):
        path = os.path.join(self.dir, 'token.json')
        d = n.Discord(Out(), '123', 's', token_path=path)
        d._save_token({'access_token': 'tok-SECRET', 'refresh_token': 'r', 'expires_in': 1000})
        self.assertNotIn('tok-SECRET', open(path).read())
        self.assertEqual(d._load_token()['access_token'], 'tok-SECRET')
        with open(path, 'w') as f:                              # a key file of 2.3 (plain): still read,
            json.dump({'client_id': '123', 'access_token': 'old-SECRET'}, f)
        self.assertEqual(d._load_token()['access_token'], 'old-SECRET')
        self.assertNotIn('old-SECRET', open(path).read())       # and protected at once
        self.assertTrue(open(path).read().startswith('protected:'))
        self.assertEqual(d._load_token()['access_token'], 'old-SECRET')
        # the channels learned: not plain either
        d.channels_path = os.path.join(self.dir, 'channels.json')
        d.learned = []
        d._watch_one = lambda cid: None
        d._learn('123456789012345678')
        self.assertNotIn('123456789012345678', open(d.channels_path).read())
        self.assertEqual(d._load_channels(), ['123456789012345678'])

    def test_elsewhere_plain(self):
        self.common.SECRET_CODEC = None
        if not n.IS_WINDOWS:
            self.assertEqual(n.protect_text('a'), 'a')          # no encryption to use: as it is


class ObsTest(unittest.TestCase):
    """2.4: OBS over its remote control (a fake OBS on a real socket)"""

    def test_auth(self):
        # the example of obs-websocket's protocol description
        self.assertEqual(n.auth_string('supersecretpassword', 'lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=',
                                       '+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY='),
                         '1Ct943GAT+6YQUUX47Ia/ncufilbe6+oD6lY+5kaCu4=')

    def run_obs(self, fake, settings):
        out = Out()
        obs = n.Obs(out, settings, running=lambda: False)
        obs.port = fake.port
        n.STOP.clear()
        obs.start()
        return out, obs

    def test_session(self):
        from fake_obs import FakeObs
        fake = FakeObs('secret')
        out, obs = self.run_obs(fake, {'obs_password': 'secret'})
        try:
            self.assertTrue(wait_until(lambda: obs.lines()['V'].startswith('V 2 ')), out.text())
            self.assertEqual(obs.lines()['V'], 'V 2 0 0 0 0 0 0 3|Game|Just chatting|BRB')
            obs.command(['ob', '0'])
            self.assertTrue(wait_until(lambda: obs.lines()['V'].startswith('V 2 1 767 ')), obs.lines())
            obs.command(['ob', '2'])
            obs.command(['ob', '3', '2'])
            self.assertTrue(wait_until(lambda: obs.lines()['V'].startswith('V 2 1 7') and
                                       obs.lines()['V'].split()[6:8] == ['1', '2']), obs.lines())
            obs.command(['ob', '3', '9'])           # no such scene: nothing
            obs.command(['ob', 'x'])
            self.assertIn('OBS: connected (OBS 5.5.0).', out.text())
            self.assertIn('OBS: recording started (from the Navigon).', out.text())
            self.assertEqual(fake.cur, 'BRB')
        finally:
            n.STOP.set()
            fake.close()
            obs.thread.join(5)

    def test_password(self):
        from fake_obs import FakeObs
        for setting, want in (('', 'OBS wants its password'), ('wrong', 'the password is wrong')):
            fake = FakeObs('secret')
            out, obs = self.run_obs(fake, {'obs_password': setting})
            try:
                self.assertTrue(wait_until(lambda: want in out.text()), out.text())
                self.assertTrue(obs.lines()['V'].startswith('V 1 '))
            finally:
                n.STOP.set()
                fake.close()
                obs.thread.join(5)

    def test_not_open(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()                   # nothing listens there
        for running, st, words in ((False, '0', 'OBS: not open.'), (True, '3', 'remote control is off')):
            out = Out()
            obs = n.Obs(out, {}, running=lambda r=running: r)
            obs.port = port
            n.STOP.clear()
            obs.start()
            try:
                self.assertTrue(wait_until(lambda: words in out.text()), out.text())
                self.assertEqual(obs.lines()['V'], 'V %s 0 0 0 0 -1 -1 0' % st)
            finally:
                n.STOP.set()
                obs.thread.join(15)

    def test_demo_and_link(self):
        demo = n.DemoObs()
        line = demo.lines(demo.t0 + 10)['V']
        self.assertEqual(line, 'V 2 1 10 0 0 1 0 4|Game|Just chatting|Be right back|Starting soon')
        demo.command(['ob', '3', '2'])
        self.assertEqual(demo.lines()['V'].split('|')[0].split()[7], '2')
        self.assertEqual(n.menu_parse('1 2 10 3 4 5 6 7 8 9 11 0'.split())[0][-1], 11)
        self.assertEqual(n.MODE_NAMES[11], 'OBS')


def jline(t, now):
    """the map's line: ([numbers], map, floor)"""
    line = t.lines(now)['J']
    head, name, floor = line.split('|')
    return [int(v) for v in head.split()[1:]], name, floor


def put(path, mode, text):
    with open(path, mode) as f:
        f.write(text)


class TarkovTest(unittest.TestCase):
    """2.5: the Tarkov map: screenshot names, the game's log, the quests, the route, the pictures, the link"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.shots = os.path.join(self.dir, 'Screenshots')
        self.logs = os.path.join(self.dir, 'Logs')
        os.makedirs(self.shots)
        os.makedirs(os.path.join(self.logs, 'log_2026.12.01_18-00-00_1.0.0.1'))
        self.log = os.path.join(self.logs, 'log_2026.12.01_18-00-00_1.0.0.1',
                                'log_2026.12.01_18-00-00_1.0.0.1 application_000.log')
        put(self.log, 'w', '2026-12-01 18:00:01.000|1.0.0.1|Info|application|started\n')
        self.settings = os.path.join(self.dir, 'navilink_settings.txt')
        put(self.settings, 'w', 'tarkov_screenshots = %s\ntarkov_logs = %s\n' % (self.shots, self.logs))

    def test_screenshot_names(self):
        got = n.parse_shot('2026-08-30[17-30]_388.36, 2.64, -114.48_0.00027, 0.98771, -0.00171, 0.15626_8.60 (0).png')
        self.assertEqual((got['x'], got['y'], got['z']), (388.36, 2.64, -114.48))
        self.assertAlmostEqual(got['yaw'], 162.0, delta=0.5)        # turned round, a little to +x
        got = n.parse_shot('2024-01-05[12-30]_-80.40, 1.05, 1.89_0.00000, -0.70711, 0.00000, 0.70711 (1).png')
        self.assertAlmostEqual(got['yaw'], 270.0, delta=0.1)        # an older name: no speed; looking to -x
        self.assertEqual(n.parse_shot('C:\\x\\2024-01-05[12-30]_1, 2, 3_0, 0, 0, 1 (12).png')['yaw'], 0.0)
        for name in ('2026-08-30[17-30] (0).png', '2026-08-30[17-30]_hideout (0).png', 'notes.txt',
                     '2026-08-30[17-30]_1, 2_0, 0, 0, 1 (0).png'):
            self.assertIsNone(n.parse_shot(name), name)

    def test_log(self):
        text = '\n'.join([
            '2026-12-01 18:01:00|1.0|Info|application|scene preset path:maps/rezerv_base_preset.bundle Scene:x',
            '2026-12-01 18:01:30|1.0|Info|application|TRACE-NetworkGameCreate profileStatus: \'Profileid: 1, '
            'Status: Busy, RaidMode: Online, Ip: 1.2.3.4, Port: 17000, Location: RezervBase, Sid: abc, '
            'GameMode: deathmatch, shortId: ABC123\'',
            '2026-12-01 18:02:00|1.0|Info|application|GameStarted:1.0 real:1.0 diff:0',
            '2026-12-01 18:30:00|1.0|Info|push-notifications|Got notification | UserMatchOver',
            '2026-12-01 18:31:00|1.0|Info|application|scene preset path:maps/sandbox_high_preset.bundle'])
        self.assertEqual(n.log_events(text), [('scene', 'maps/rezerv_base_preset.bundle'), ('location', 'RezervBase'),
                                             ('start', None), ('end', None),
                                             ('scene', 'maps/sandbox_high_preset.bundle')])
        self.assertEqual(n.map_from_location('bigmap'), 'customs')
        self.assertEqual(n.map_from_location('TarkovStreets'), 'streets-of-tarkov')
        self.assertIsNone(n.map_from_scene('maps/hideout.bundle'))
        watch = n.LogWatch()
        self.assertEqual(watch.poll(self.logs), [])                 # what was there: read, nothing of interest
        with open(self.log, 'a') as f:
            f.write(text.splitlines()[0] + '\n' + '2026-12-01 18:01:31|half a li')
        self.assertEqual(watch.poll(self.logs), [('scene', 'maps/rezerv_base_preset.bundle')])
        with open(self.log, 'a') as f:
            f.write('ne|application|GameStarted\n')
        self.assertEqual(watch.poll(self.logs), [('start', None)])
        # the end of a raid is in the notifications log; both, in the order they happened
        notes = self.log.replace('application_000', 'notifications_000')
        put(notes, 'w', '2026-12-01 18:00:01.000|1.0|Info|notifications|started\n')
        self.assertEqual(watch.poll(self.logs), [])
        with open(notes, 'a') as f:
            f.write('2026-12-01 18:31:00.000|1.0|Info|push-notifications|Got notification | UserMatchOver\n'
                    '{ "location": "RezervBase" }\n')
        with open(self.log, 'a') as f:
            f.write('2026-12-01 18:33:00.000|1.0|Info|application|scene preset path:maps/woods_preset.bundle\n')
        self.assertEqual(watch.poll(self.logs), [('end', None), ('scene', 'maps/woods_preset.bundle')])
        # the game started again: a new folder of logs
        run2 = os.path.join(self.logs, 'log_2026.12.01_20-00-00_1.0.0.1')
        os.makedirs(run2)
        put(os.path.join(run2, 'log_2026.12.01_20-00-00_1.0.0.1 application_000.log'), 'w', 'started\n')
        self.assertEqual(watch.poll(self.logs), [('restart', None)])
        self.assertEqual(n.logs_folder('', ''), None)               # not set, no game, not Windows
        self.assertEqual(n.logs_folder(self.logs), self.logs)
        game = os.path.join(self.dir, 'EFT')
        os.makedirs(os.path.join(game, 'build', 'Logs'))
        self.assertEqual(n.logs_folder('', os.path.join(game, 'EscapeFromTarkov.exe')),
                         os.path.join(game, 'build', 'Logs'))

    def test_screenshot_folder(self):
        watch = n.ShotWatch()
        open(os.path.join(self.shots, '2026-01-01[10-00]_1, 2, 3_0, 0, 0, 1 (0).png'), 'w').close()
        self.assertIsNone(watch.poll(self.shots))                   # the ones there before are left alone
        self.assertIsNone(watch.poll(self.shots))
        a = '2026-12-01[18-05]_10.50, 1.00, -20.25_0.00000, 0.70711, 0.00000, 0.70711_0.00 (0).png'
        b = '2026-12-01[18-05]_12.00, 1.00, -21.00_0.00000, 0.70711, 0.00000, 0.70711_0.00 (1).png'
        for name in (a, b, '2026-12-01[18-06] (2).png'):
            open(os.path.join(self.shots, name), 'w').close()
        got = watch.poll(self.shots, delete=True)
        self.assertEqual((got['x'], got['z']), (12.0, -21.0))       # the newest
        self.assertAlmostEqual(got['yaw'], 90.0, delta=0.1)
        left = sorted(os.listdir(self.shots))
        self.assertEqual(len(left), 2)                              # the two with a place: deleted
        self.assertNotIn(a, left)
        self.assertIsNone(watch.poll(self.shots, delete=True))

    def raw_data(self):
        maps = {'maps': {'m1': {'id': 'm1', 'name': 'map-customs', 'normalizedName': 'customs', 'nameId': 'bigmap',
                                'extracts': [{'id': 'e1', 'name': 'ex-1', 'faction': 'pmc',
                                              'position': {'x': -334, 'y': 0, 'z': -88}},
                                             {'id': 'e2', 'name': 'ex-2', 'faction': 'scav',
                                              'position': {'x': 0, 'y': 0, 'z': 0}},
                                             {'id': 'e3', 'name': 'ex-3', 'faction': 'shared', 'position': None}],
                                'spawns': []},
                         'm2': {'id': 'm2', 'name': 'map-woods', 'normalizedName': 'woods', 'extracts': []}},
                'mobs': {}}
        maps_en = {'map-customs': 'Customs', 'map-woods': 'Woods', 'ex-1': 'Crossroads', 'ex-2': 'Scav exit'}
        tasks = {'tasks': {'t1': {'id': 't1', 'name': 'q1', 'minPlayerLevel': 2, 'objectives': [
            {'id': 'o1', 'description': 'd1', 'optional': False,
             'zones': [{'map': 'm1', 'position': {'x': 100, 'y': 1, 'z': -100}}]},
            {'id': 'o2', 'description': 'd2', 'optional': True,
             'possibleLocations': [{'map': 'm1', 'positions': [{'x': 70, 'y': 1, 'z': -60},
                                                               {'x': 75, 'y': 1, 'z': -65}]}]},
            {'id': 'o3', 'description': 'kill five', 'optional': False, 'maps': [{'id': 'm1'}]}]},
            't2': {'id': 't2', 'name': 'q2', 'objectives': [{'id': 'o4', 'description': 'd4', 'optional': False,
                                                              'zones': [{'map': 'nowhere', 'position': {'x': 1,
                                                                                                        'z': 1}}]}]}}}
        tasks_en = {'q1': 'Checking', 'd1': 'Find the watch', 'd2': 'A spare one'}
        return maps, maps_en, tasks, tasks_en

    def test_data(self):
        import io
        import urllib.error
        maps, maps_en, tasks, tasks_en = self.raw_data()
        data = n.reduce_data(maps, maps_en, tasks, tasks_en)
        self.assertEqual(data['maps']['customs']['name'], 'Customs')
        self.assertEqual([e['name'] for e in data['maps']['customs']['extracts']], ['Crossroads', 'Scav exit'])
        self.assertEqual([t['name'] for t in data['tasks']], ['Checking'])     # q2 has no place on a map
        objs = data['tasks'][0]['objectives']
        self.assertEqual([o['id'] for o in objs], ['o1', 'o2'])
        self.assertEqual(objs[1]['spots'], [['customs', 70.0, 1.0, -60.0], ['customs', 75.0, 1.0, -65.0]])
        self.assertEqual(n.quests_on(data, 'customs')[0][:2], ('t1', 'Checking'))
        self.assertEqual(n.quests_on(data, 'woods'), [])
        files = {'maps': maps, 'maps_en': maps_en, 'tasks': tasks, 'tasks_en': tasks_en}
        asked = []

        def opener(req, timeout=30):
            asked.append(req.full_url)
            self.assertIn('NaviLink', req.headers['User-agent'])
            return io.BytesIO(json.dumps({'data': files[req.full_url.rsplit('/', 1)[1]]}).encode())
        self.assertEqual(n.tarkov_dev_fetch('pve', opener=opener), data)
        self.assertEqual(asked[0], 'https://json.tarkov.dev/pve/maps')

        def broken(req, timeout=30):
            raise urllib.error.HTTPError(req.full_url, 503, 'busy', {}, None)
        self.assertRaises(OSError, n.tarkov_dev_fetch, 'regular', opener=broken)

        def offline(req, timeout=30):
            raise urllib.error.URLError('offline')
        self.assertRaises(OSError, n.tarkov_dev_fetch, 'regular', opener=offline)

    def test_route(self):
        p = lambda x, z: (float(x), 0.0, float(z))        # noqa: E731
        stops = [('0', [p(-6, 8)]), ('1', [p(-8, -2)]), ('2', [p(-7, 5)]), ('3', [p(4, 5)]), ('4', [p(10, 2)]),
                 ('none', [])]
        # nearest first: 58.5 m from 0, 0 to the end at 10, 0; made shorter by turning parts round: 37.6 m,
        # the shortest there is
        got = n.plan_route(stops, p(0, 0), p(10, 0))
        self.assertEqual([s for s, _ in got], ['1', '2', '0', '3', '4'])
        self.assertAlmostEqual(n.route_length([p(0, 0)] + [q for _, q in got] + [p(10, 0)]), 37.63, places=2)
        # with an end: the far side first, so that the way ends near it
        got = n.plan_route([('a', [p(10, 0)]), ('b', [p(20, 0)])], None, p(25, 0))
        self.assertEqual([s for s, _ in got], ['a', 'b'])
        # an objective that may be in two places: the nearer one
        got = n.plan_route([('a', [p(100, 0), p(2, 0)])], p(0, 0), None)
        self.assertEqual(got, [('a', p(2, 0))])
        self.assertEqual(n.plan_route([], p(0, 0), p(1, 1)), [])

    def test_maps(self):
        book = n.MapBook()
        customs = book.get('customs')
        self.assertIsNotNone(customs.info['image'])
        x, y = customs.pixel(200, 150)                              # the dorms: in the middle, low down
        self.assertTrue(0.4 * customs.size[0] < x < 0.55 * customs.size[0] and y > 0.75 * customs.size[1], (x, y))
        self.assertEqual(customs.layers[customs.floor(200, 4, 150)]['name'], '2nd Floor')
        self.assertEqual(customs.floor(200, 0, 150), -1)
        self.assertEqual(customs.floor(0, 4, 0), -1)                # 4 m up, but not in a building with floors
        self.assertIs(book.get('night-factory'), book.get('factory'))
        self.assertIsNone(book.get('the-lab').info['image'])        # no picture: the PC draws a grid
        for key, info in book.maps.items():
            if info.info['image']:
                self.assertTrue(os.path.exists(os.path.join(n.MAPS_DIR, info.info['image'])), key)
                for layer in info.layers:
                    if layer['image']:
                        self.assertTrue(os.path.exists(os.path.join(n.MAPS_DIR, layer['image'])), key)
        lab = book.get('the-lab')
        rows, colours = n.draw_map(lab, -1, n.view_box(lab, 2, lab.pixel(-200.0, -300.0)), [], [], None)
        self.assertEqual(len(rows), 256)
        self.assertTrue(all(len(r) == 128 for _, r in rows))
        self.assertEqual(len(colours), 16)

    def make(self, data=None):
        maps, maps_en, tasks, tasks_en = self.raw_data()
        data = data or n.reduce_data(maps, maps_en, tasks, tasks_en)
        n.save_picks({'quests': ['t1'], 'done': [], 'extract': {}, 'map': 'customs'}, self.dir)
        out = Out()
        t = n.Tarkov(out, self.settings, self.dir, fetch=lambda mode: json.loads(json.dumps(data)),
                     clock=lambda: 1000.0)
        return out, t

    def test_raid(self):
        out, t = self.make()
        t.step(1000.0)
        self.assertTrue(wait_until(lambda: t.data is not None and not t.fetching))
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'tarkov_data_pvp.json')))
        self.assertEqual(jline(t, 1000.0)[0], [1, 0, 4, -1, 0, 0, 1, -9999, -9999, 0, -9999, -9999])   # no raid
        self.assertNotIn('Z', t.lines(1000.0))
        with open(self.log, 'a') as f:
            f.write('2026-12-01 18:01:00|1.0|Info|application|scene preset path:maps/customs_preset.bundle\n')
        t.step(1001.0)
        self.assertEqual(jline(t, 1001.0), ([2, 0, 4, -1, 1, 0, 1, -9999, -9999, 0, -9999, -9999], 'Customs', ''))
        # the extracts, PMC and shared first, then scav; none chosen: the shortest way
        self.assertEqual(t.lines(1001.0)['Z'], 'Z 0 2|P:Crossroads|S:Scav exit')
        self.assertIn('Tarkov map: Customs is loading.', out.text())
        open(os.path.join(self.shots, '2026-12-01[18-05]_80.00, 1.00, -80.00_0.00000, 0.70711, 0.00000, '
                                      '0.70711_0.00 (0).png'), 'w').close()
        t.step(1004.0)
        nums, name, floor = jline(t, 1010.0)
        self.assertEqual(nums[:7], [3, 2, 4, 6, 1, 0, 1])                    # seen 6 s ago; zoomed in
        self.assertEqual((nums[7], nums[8]), (128, 128))                    # you: in the middle of the picture
        self.assertEqual(nums[9], 270)                                      # looking to +x: left on Customs
        self.assertTrue(nums[10] < 128 and nums[11] < 128, nums)             # the next one: up to the left
        painter = n.Painter(out, plain=True)
        tiles = t.tiles(painter)
        self.assertEqual(sorted(tiles), ['m', 'p10'])
        words = tiles['m'].words.split()
        self.assertEqual(words[:3], ['256', '256', '256'])
        self.assertEqual(len(words[3]), 96)
        self.assertEqual(t.tiles(painter), {})                      # nothing changed: nothing new
        # a step further: only the line changes, the picture stays (you are drawn by the Navigon)
        put(os.path.join(self.shots, '2026-12-01[18-05]_84.00, 1.00, -84.00_0.00000, 0.70711, 0.00000, '
                                     '0.70711_0.00 (5).png'), 'w', '')
        t.step(1005.0, slow=False)
        nums = jline(t, 1005.0)[0]
        self.assertTrue(120 < nums[7] < 128 and 120 < nums[8] < 128, nums)
        self.assertNotIn('m', t.tiles(painter))
        head, body = t.panel_text(painter)
        self.assertEqual(head[0][0], '1. Checking')
        self.assertEqual(head[1][0], '22 m \u00b7 NW')
        self.assertIn('Find the watch', ' '.join(b[0] for b in body))
        self.assertIn('Crossroads', ' '.join(b[0] for b in body))
        # the buttons: zoom, done, undo (the done one is kept for the next start)
        t.command(1)
        t.command(1)
        t.command(1)
        self.assertEqual(t.zoom, 4)
        self.assertIn('m', t.tiles(painter))                         # zoomed: a new picture, you in its middle
        self.assertEqual(jline(t, 1010.0)[0][7:9], [128, 128])
        t.command(2)
        self.assertEqual(jline(t, 1010.0)[0][:7], [3, 4, 4, 5, 0, 1, 1])
        picks = n.load_picks(self.dir)
        self.assertEqual(picks['done'], ['o1'])
        # its last objective with a place: the quest is completed (listed apart in the settings)
        self.assertEqual((picks['quests'], picks['completed']), ([], ['t1']))
        self.assertIn('Quest completed: Checking', ' '.join(b[0] for b in t.panel_text(painter)[1]))
        self.assertIn('quest completed: Checking', out.text())
        t.command(3)
        picks = n.load_picks(self.dir)
        self.assertEqual((picks['done'], picks['quests'], picks['completed']), ([], ['t1'], []))
        self.assertEqual(jline(t, 1010.0)[0][4:6], [1, 0])
        # the extract chosen on the Navigon: the scav one (kept for the settings page too)
        t.command(4, 2)
        self.assertEqual(n.load_picks(self.dir)['extract'], {'customs': 'Scav exit'})
        self.assertEqual(t.lines(1010.0)['Z'], 'Z 2 2|P:Crossroads|S:Scav exit')
        self.assertIn('Extract: Scav exit (scav)', ' '.join(b[0] for b in t.panel_text(painter)[1]))
        t.command(4, 9)                                             # no such one: nothing
        t.command(4, 0)                                             # the shortest way again
        self.assertEqual(n.load_picks(self.dir)['extract'], {'customs': ''})
        # standing at it: done by itself
        open(os.path.join(self.shots, '2026-12-01[18-06]_98.00, 2.00, -96.00_0.00000, 0.70711, 0.00000, '
                                      '0.70711_0.00 (1).png'), 'w').close()
        t.step(1012.0)
        self.assertEqual(n.load_picks(self.dir)['done'], ['o1'])
        self.assertIn('Route done', t.panel_text(painter)[0][0][0])
        # the app's settings tick another quest / no quest: read again
        n.save_picks({'quests': [], 'done': [], 'extract': {'customs': 'Crossroads'}, 'map': 'customs'}, self.dir)
        os.utime(n.picks_path(self.dir), (2000, 2000))
        t.step(1013.0)
        self.assertIn('No quests here', t.panel_text(painter)[0][0][0])
        # the raid ends
        with open(self.log, 'a') as f:
            f.write('2026-12-01 18:30:00|1.0|Info|push-notifications|Got notification | UserMatchOver\n')
        t.step(1014.0)
        self.assertEqual(jline(t, 1014.0)[0][0], 1)
        # the map chosen on the Navigon (the list: from the game, then the maps by name) until the next raid
        f = t.lines(1014.0)['F']
        self.assertTrue(f.startswith('F 0 '), f)
        names = f.split('|')[1:]
        self.assertIn('Woods', names)
        t.command(5, names.index('Woods') + 1)
        self.assertEqual(jline(t, 1014.0)[1], 'Woods')
        self.assertEqual(t.lines(1014.0)['F'].split()[1], str(names.index('Woods') + 1))
        with open(self.log, 'a') as f:
            f.write('2026-12-01 18:40:00|1.0|Info|application|scene preset path:maps/shopping_mall.bundle\n')
        t.step(1014.5)
        self.assertEqual(jline(t, 1014.5)[1], 'Interchange')        # the next raid: the game says again
        self.assertTrue(t.lines(1014.5)['F'].startswith('F 0 '))
        with open(self.log, 'a') as f:
            f.write('2026-12-01 18:45:00|1.0|Info|application|scene preset path:maps/new_map_preset.bundle\n')
        t.step(1014.6)
        self.assertEqual(jline(t, 1014.6)[0][0], 1)                 # a map not known: not the last raid's
        # switched off in the settings
        put(self.settings, 'a', 'tarkov_map = off\n')
        os.utime(self.settings, (3000, 3000))
        t.step(1015.0)
        self.assertEqual(jline(t, 1015.0)[0][0], 0)

    def test_no_log(self):
        """no log of the game: the map chosen on the Tarkov page; tarkov.dev not reachable: said beside the map"""
        out = Out()
        put(self.settings, 'w', 'tarkov_screenshots = %s\ntarkov_logs = %s\n' % (
            self.shots, os.path.join(self.dir, 'nothing')))
        n.save_picks({'quests': ['t1'], 'done': [], 'extract': {}, 'map': 'woods'}, self.dir)

        def down(mode):
            raise OSError('offline')
        t = n.Tarkov(out, self.settings, self.dir, fetch=down, clock=lambda: 1000.0)
        t.step(1000.0)
        self.assertTrue(wait_until(lambda: not t.fetching and t.data_error))
        open(os.path.join(self.shots, '2026-12-01[18-05]_1, 2, 3_0, 0, 0, 1 (0).png'), 'w').close()
        t.step(1001.0)
        self.assertEqual(jline(t, 1001.0)[0][:7], [3, 2, 4, 0, 0, 0, 1])
        self.assertEqual(jline(t, 1001.0)[1], 'Woods')
        head, body = t.panel_text(n.Painter(out, plain=True))
        self.assertIn('tarkov.dev not reachable (offline)', ' '.join(b[0] for b in body))
        self.assertGreater(t.next_fetch, 1000.0 + 60)               # tried again later

    def test_only_when_tarkov_is_played(self):
        """no quests ticked, no Tarkov running: no MAP on the Navigon, nothing fetched from tarkov.dev"""
        fetched = []

        class Game(object):
            game = None
        game = Game()
        t = n.Tarkov(Out(), self.settings, self.dir, fetch=lambda mode: fetched.append(mode) or {'maps': {},
                                                                                                'tasks': []},
                     game=game, clock=lambda: 1000.0)
        t.step(1000.0)
        time.sleep(0.2)
        self.assertEqual(fetched, [])
        self.assertEqual(jline(t, 1000.0)[0][0], 0)
        game.game = {'exe': r'C:\Battlestate Games\EFT\EscapeFromTarkov.exe'}
        t.step(1001.0)
        self.assertTrue(wait_until(lambda: fetched == ['regular']))
        self.assertEqual(jline(t, 1001.0)[0][0], 1)

    def test_sleep(self):
        """2.5: after the PC slept the port is opened again; also when the Navigon answered and then stopped"""
        import navilink.link as linkmod
        out = Out()
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)

        class Clock(object):
            def __init__(self, times):
                self.times = list(times)

            def time(self):
                return self.times.pop(0) if len(self.times) > 1 else self.times[0]

            def sleep(self, s):
                pass

            def __getattr__(self, name):
                return getattr(real, name)
        real = linkmod.time
        was_stopped = n.STOP.is_set()
        n.STOP.clear()
        try:
            linkmod.time = Clock([100.0, 100.0, 100.5, 101.0, 140.0, 140.0])
            link = n.Link(out, Port(), 'COMX', Collector(), Keys(), media=media)
            self.assertIn('asleep', link.run(FakeSerial, 0.0))
            clock = [100.0 + i * 0.5 for i in range(200)]
            linkmod.time = Clock(clock)
            link = n.Link(out, Port(), 'COMX', Collector(), Keys(), media=media)
            link.handle('H NaviLink 2.5 np=1 md=9', 100.0)
            link.answered, link.answering, link.last_answer = True, False, 100.0
            self.assertIn('no answer for 25 s', link.run(FakeSerial, 0.0))
        finally:
            linkmod.time = real
            if was_stopped:
                n.STOP.set()

    def test_mode_from_the_page(self):
        """PvE ticked on the settings page: its quests are fetched at once, before Save"""
        asked = []
        out, t = self.make()
        t.fetch = lambda mode: asked.append(mode) or {'maps': {}, 'tasks': []}
        t.step(1000.0)
        self.assertTrue(wait_until(lambda: asked == ['regular'] and not t.fetching))
        n.TARKOV_REQUESTS.put(('mode', 'pve'))
        t.step(1001.0)
        self.assertTrue(wait_until(lambda: asked == ['regular', 'pve'] and not t.fetching))
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'tarkov_data_pve.json')))
        self.assertEqual(t.status()['mode'], 'pve')

    def test_link(self):
        out = Out()
        tk = n.DemoTarkov(out, self.settings, self.dir, clock=lambda: 1000.0)
        panels = n.Panels(out, None, None, None, None, plain=True)
        panels.add_tarkov(tk)
        tk.step(1000.0)
        tk.step(1016.0)
        panels.update()
        self.assertEqual(sorted(k for k in panels.tiles if k in ('m', 'p10')), ['m', 'p10'])
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        hello = ('H NaviLink 2.5 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=9 ' +
                 ' '.join('p%d=0' % i for i in range(1, 11)) + ' ' + ' '.join('a%d=0' % i for i in range(12)) +
                 ' m=0 hb=1 mn=1 gm=1 ob=1 gr=1')
        for extra, want in (('', False), (' tk=1', True)):
            port = Port()
            link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
            link.handle(hello + extra, 100.0)
            for i in range(20):
                link.step(FakeSerial, 100.0 + i * 0.1)
                if link.sender.busy:
                    link.handle('A %d %d 2' % (link.sender.job['id'], link.sender.job['count']), 100.0 + i * 0.1)
            sent = port.data.decode()
            self.assertEqual('\nJ 3 2 4 ' in '\n' + sent, want)
            self.assertNotIn(' m 256 256', sent)                    # the map only while it is shown
        link.handle('M 24', 103.0)
        for i in range(400):
            link.step(FakeSerial, 103.0 + i * 0.01)
            if link.sender.busy:
                link.handle('A %d %d %d' % (link.sender.job['id'], link.sender.job['count'],
                                            2 if link.sender.job['pos'] >= len(link.sender.job['tile'].rows) else 1),
                            103.0 + i * 0.01)
        sent = port.data.decode()
        self.assertIn(' m 256 256 256 ', sent)
        self.assertIn(' p 10 180 144 ', sent)
        self.assertEqual(link.sender.shown['m'], panels.tiles['m'].key)
        link.handle('C tk 1', 105.0)
        self.assertEqual(tk.zoom, 3)
        link.handle('C tk x', 105.0)                                # nonsense: nothing
        self.assertEqual(tk.zoom, 3)
        tk.stop()


class TasksTest(unittest.TestCase):
    def make(self, wait=0.0):
        out = Out()
        return out, n.Tasks(out, n.DemoApps(), clock=lambda: 1000.0, wait=wait)

    def test_line(self):
        out, tasks = self.make()
        line = tasks.lines(1000.0)['K']
        # the stuck one first, then the most memory; the PC: CPU 35.4 %, 21800 of 32691 MB
        self.assertTrue(line.startswith('K 7||354 21800 32691 0 0 7|4120:fh:6120:21:1:Grand Theft Auto V|'
                                        '7712:x:11240:182:1:Escape from Tarkov|2004:-:1634:43:14:Vivaldi|'), line)
        tasks.command(3, 3)                         # background, by CPU
        line = tasks.lines(1000.5)['K']
        self.assertTrue(line.startswith('K 5||354 21800 32691 1 1 5|9300:-:2480:874:1:XMRig miner|'
                                        '9120:xw:640:12:71:svchost|'), line)
        tasks.command(3, 9)                         # nonsense: kept
        self.assertEqual(tasks.view, (1, 1))
        # many, long and odd names: at most fifteen, ascii, and a line the Navigon takes
        apps = [dict(pid=100000 + i, name='\u00c9l\u00e8ve | app: ' + 'x' * 60, mb=123456, cpu=1000, count=999)
                for i in range(40)]
        line = n.tasks_line2({'apps': apps, 'cpu': 1000, 'used': 65536, 'total': 65536}, (0, 0), 'm\u00e9|ssage')
        self.assertTrue(line.startswith('K 15|m'), line[:30])
        self.assertLess(len(line), 1000)
        self.assertEqual(line.split('|')[2], '1000 65536 65536 0 0 40')
        line.encode('ascii')
        for part in line.split('|')[3:]:
            pid, flags, mb, cpu, count, name = part.split(':', 5)
            self.assertNotIn(':', name)
            self.assertLessEqual(len(name), 26)
        self.assertEqual(n.tasks_line2({}, (1, 0), ''), 'K 0||0 0 0 1 0 0|')

    def test_old_navigon(self):
        out, tasks = self.make()
        tasks.form = 1                              # 2.6's Navigon: the apps, its own line
        line = tasks.lines(1000.0)['K']
        self.assertTrue(line.startswith('K 7||4120:fh:6120:2:Grand Theft Auto V|3310:-:512:1:Discord|'), line)
        self.assertIn('|7712:x:11240:18:Escape from Tarkov|', line)
        self.assertEqual(n.tasks_line([], ''), 'K 0||')

    def test_group(self):
        def P(name, parent, created, mb, session=1):
            return {'name': name, 'parent': parent, 'created': created, 'mb': mb, 'cpu': 10, 'session': session}
        procs = {4: P('System', 0, 0, 0, 0), 700: P('services.exe', 4, 1, 5, 0),
                 800: P('svchost.exe', 700, 2, 30, 0), 801: P('svchost.exe', 700, 3, 40, 0),
                 1000: P('explorer.exe', 999, 5, 90),
                 2000: P('vivaldi.exe', 1000, 10, 300), 2001: P('vivaldi.exe', 2000, 11, 400),
                 2002: P('vivaldi.exe', 2000, 12, 500), 2003: P('vivaldi.exe', 2001, 13, 400),
                 3000: P('steam.exe', 1000, 20, 200), 3001: P('steamwebhelper.exe', 3000, 21, 100),
                 3100: P('GTA5.exe', 3000, 30, 6000), 3101: P('crashhandler.exe', 3100, 31, 5),
                 5000: P('xmrig.exe', 1000, 40, 2000), 5001: P('xmrig.exe', 1, 41, 10),
                 6000: P('NaviLink.exe', 1000, 50, 80),
                 7000: P('child.exe', 8000, 5, 1), 8000: P('vivaldi.exe', 2000, 60, 1)}   # 8000: a pid used again
        apps, bgs = n.group(procs, {2002: [1], 3000: [1], 3100: [1], 1000: [1], 6000: [1]}, me=6000)
        apps = {g['pid']: g for g in apps}
        bgs = {g['exe']: g for g in bgs}
        self.assertEqual(sorted(apps), [2000, 3000, 3100])
        self.assertEqual((apps[2000]['mb'], apps[2000]['count'], apps[2000]['windows']), (1601, 5, [2002]))
        self.assertEqual(apps[2000]['pids'][0], 2000)                   # the first ended first
        self.assertEqual((apps[3000]['mb'], apps[3000]['count']), (300, 2))    # not the game Steam started
        self.assertEqual((apps[3100]['mb'], apps[3100]['cpu']), (6005, 20))
        self.assertEqual((bgs['svchost.exe']['pid'], bgs['svchost.exe']['count'], bgs['svchost.exe']['mb']),
                         (800, 2, 70))
        self.assertEqual((bgs['xmrig.exe']['count'], bgs['xmrig.exe']['mb']), (2, 2010))
        self.assertTrue(n.is_windows_own(bgs['svchost.exe']) and n.is_windows_own(bgs['explorer.exe']))
        self.assertFalse(n.is_windows_own(bgs['xmrig.exe']))
        self.assertNotIn('NaviLink.exe', bgs)
        self.assertIn('child.exe', bgs)                                 # its "parent" is newer than it
        self.assertNotIn(4, [g['pid'] for g in bgs.values()])

    def test_cpu(self):
        meter = n.CpuMeter(4)
        procs = {10: {'created': 1, 'time': 0}, 11: {'created': 1, 'time': 0}}
        meter.take(procs, 100.0)
        self.assertEqual(procs[10]['cpu'], 0)
        procs = {10: {'created': 1, 'time': 2 * 10 ** 7}, 11: {'created': 9, 'time': 5 * 10 ** 7}}
        meter.take(procs, 102.0)
        self.assertEqual(procs[10]['cpu'], 250)     # 2 s of 4 x 2 s: 25.0 %
        self.assertEqual(procs[11]['cpu'], 0)       # a new process with the same pid: nothing to compare

    def test_end_closes_by_itself(self):
        out, tasks = self.make()
        tasks.lines(1000.0)
        tasks.command(1, 3310)
        self.assertTrue(wait_until(lambda: tasks.message == 'Discord closed'))
        self.assertEqual(tasks.backend.done, [('close', 3310)])
        self.assertNotIn('|3310:', tasks.lines(1001.0)['K'])

    def test_end_by_force(self):
        out, tasks = self.make()
        tasks.backend.closes = False                # stuck: it does not close when asked
        tasks.lines(1000.0)
        tasks.command(1, 4120)
        self.assertTrue(wait_until(lambda: tasks.message == 'Grand Theft Auto V ended'))
        self.assertEqual(tasks.backend.done, [('close', 4120), ('end', 4120)])
        self.assertIn('Grand Theft Auto V ended', out.text())

    def test_end_refused(self):
        out, tasks = self.make()
        tasks.backend.closes = False
        tasks.lines(1000.0)
        tasks.command(1, 7712)
        self.assertTrue(wait_until(lambda: 'refused' in tasks.message))
        self.assertTrue(tasks.lines(1001.0)['K'].startswith('K 7|Escape from Tarkov: Windows refused'))

    def test_background(self):
        out, tasks = self.make()
        tasks.command(3, 1)
        tasks.lines(1000.0)
        tasks.command(1, 9300)                      # no window: ended at once
        self.assertTrue(wait_until(lambda: tasks.message == 'XMRig miner ended'))
        self.assertEqual(tasks.backend.done, [('end', 9300)])
        tasks.lines(1001.0)
        tasks.command(1, 9120)                      # Windows' own: never
        self.assertEqual(tasks.message, 'svchost is part of Windows: not ended')
        tasks.command(2, 9500)
        self.assertEqual(tasks.message, 'NVIDIA Container has no window to minimise')
        self.assertEqual(tasks.backend.done, [('end', 9300), ('min', 9500)])

    def test_minimise_and_nonsense(self):
        out, tasks = self.make()
        tasks.lines(1000.0)
        tasks.command(2, 5550)
        self.assertEqual(tasks.message, 'Steam minimised')
        tasks.command(2, 99999)                     # not in the list: nothing
        tasks.command(1, 4)                         # the system: never
        tasks.command(1, 0)
        tasks.command(4, 5550)
        self.assertEqual(tasks.backend.done, [('min', 5550)])

    def test_link(self):
        out, tasks = self.make()
        panels = n.Panels(out, None, None, None, None, plain=True)
        panels.add_tasks(tasks)
        panels.update()
        self.assertNotIn('K', panels.lines)                      # only while the screen is shown
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        hello = ('H NaviLink 2.7 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=12 ' +
                 ' '.join('p%d=0' % i for i in range(1, 11)) + ' ' + ' '.join('a%d=0' % i for i in range(12)) +
                 ' m=0 hb=1 mn=1 gm=1 ob=1 gr=1 tk=1')
        for extra, want in (('', None), (' ts=1', '\nK 7||4120:fh:6120:2:'), (' ts=2', '\nK 7||354 21800 ')):
            port = Port()
            link = n.Link(out, port, 'COMX', Collector(), Keys(), media=media, panels=panels)
            link.handle(hello + extra, 100.0)
            link.handle('M 12', 100.0)
            for i in range(20):
                panels.update()
                link.step(FakeSerial, 100.0 + i * 0.1)
                if link.sender.busy:
                    link.handle('A %d %d 2' % (link.sender.job['id'], link.sender.job['count']), 100.0 + i * 0.1)
            sent = '\n' + port.data.decode()
            if want is None:
                self.assertNotIn('\nK ', sent)
            else:
                self.assertIn(want, sent, sent[-300:])
        link.handle('M 1', 103.0)                                # another screen: no more K lines
        panels.update()
        port.data = b''
        for i in range(30):
            link.step(FakeSerial, 103.0 + i * 0.1)
        self.assertNotIn('\nK ', '\n' + port.data.decode())
        link.handle('C ts 2 5550', 106.0)
        self.assertEqual(tasks.message, 'Steam minimised')
        link.handle('C ts 3 3', 106.0)
        self.assertEqual(tasks.view, (1, 1))
        link.handle('C ts 1 x', 106.0)                           # nonsense: nothing
        link.handle('C ts', 106.0)
        self.assertEqual(tasks.backend.done, [('min', 5550)])


if __name__ == '__main__':
    unittest.main(verbosity=1)
