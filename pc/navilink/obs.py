"""NaviLink: OBS on the Navigon - recording, the stream, the mic, the scenes.

OBS (28 and newer) has a remote control built in, "obs-websocket" (Tools > WebSocket Server
Settings). This talks to it with the standard library alone: a small WebSocket client, the
obs-websocket 5 messages, and a look every second at what OBS is doing.

The Navigon's line: "V st rec recsecs live livesecs mic cur n|scene|scene..."
  st: 0 OBS is not open, 1 it wants its password (or the one set is wrong), 2 connected,
      3 OBS runs but its remote control is off
  mic: -1 no mic in OBS, 0 on, 1 muted;  cur: the scene shown (-1: none of these)
"""
import base64
import hashlib
import json
import os
import queue
import socket
import struct
import subprocess
import threading
import time

from .common import IS_WINDOWS, STOP
from .gamemode import ascii_text

OBS_SCENES = 6          # the most the Navigon shows


class WsClosed(Exception):
    def __init__(self, code=None, why=''):
        Exception.__init__(self, 'closed %s %s' % (code, why))
        self.code = code


class WebSocket(object):
    """a WebSocket client: text messages, pings answered; enough for obs-websocket"""

    def __init__(self, host, port, timeout=3.0, protocol='obswebsocket.json'):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.buf = b''
        key = base64.b64encode(os.urandom(16)).decode()
        req = ('GET / HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
               'Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: %s\r\n\r\n'
               % (host, port, key, protocol))
        self.sock.sendall(req.encode())
        head = self._until(b'\r\n\r\n')
        status = head.split(b'\r\n', 1)[0]
        if b' 101 ' not in status + b' ':
            self.close()
            raise WsClosed(None, 'not a WebSocket: %r' % status[:60])
        want = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        if want.lower() not in head.lower():
            self.close()
            raise WsClosed(None, 'the WebSocket answer is wrong')

    def _until(self, mark):
        while mark not in self.buf:
            data = self.sock.recv(4096)
            if not data:
                raise WsClosed(None, 'the connection was closed')
            self.buf += data
            if len(self.buf) > 65536:
                raise WsClosed(None, 'the answer is too long')
        head, self.buf = self.buf.split(mark, 1)
        return head

    def _read(self, n):
        while len(self.buf) < n:
            data = self.sock.recv(65536)
            if not data:
                raise WsClosed(None, 'the connection was closed')
            self.buf += data
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, opcode, payload):
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack('>H', n)
        else:
            head += bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + body)

    def send(self, text):
        self._frame(0x1, text.encode('utf-8'))

    def recv(self):
        """the next text message"""
        parts = []
        while True:
            b0, b1 = self._read(2)
            opcode, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            if n > 16 * 1024 * 1024:
                raise WsClosed(None, 'a message is too long')
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                code = struct.unpack('>H', data[:2])[0] if len(data) >= 2 else None
                raise WsClosed(code, data[2:].decode('utf-8', 'replace'))
            if opcode == 0x9:
                self._frame(0xA, data)
                continue
            if opcode == 0xA:
                continue
            parts.append(data)
            if b0 & 0x80:
                return b''.join(parts).decode('utf-8', 'replace')

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def auth_string(password, salt, challenge):
    """obs-websocket 5: base64(sha256(base64(sha256(password + salt)) + challenge))"""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


def obs_running():
    """Windows: is OBS (obs64.exe or obs32.exe) running?"""
    if not IS_WINDOWS:
        return False
    try:
        out = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout.lower()
    except Exception:
        return False
    return '"obs64.exe"' in out or '"obs32.exe"' in out or '"obs.exe"' in out


class Obs(object):
    """OBS over its remote control; lines() for the Navigon, command() for its taps"""

    def __init__(self, out, settings=None, host='127.0.0.1', running=obs_running, connect=WebSocket):
        settings = settings or {}
        self.out = out
        self.host = host
        try:
            self.port = int(settings.get('obs_port') or 4455)
        except ValueError:
            self.port = 4455
        self.password = settings.get('obs_password', '') or ''
        self.mic_name = settings.get('obs_mic', '') or ''
        self.running = running
        self.connect = connect
        self.lock = threading.Lock()
        self.todo = queue.Queue()
        self.ws = None
        self.state = {'st': 0, 'rec': 0, 'recs': 0, 'live': 0, 'lives': 0, 'mic': -1, 'cur': -1, 'scenes': []}
        self.at = time.time()           # when the seconds were heard
        self.mic = None                 # the name of the mic input in OBS
        self.told = None
        self.next_id = 0
        self.thread = None

    # ---- for the Navigon
    def lines(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            s = dict(self.state)
            at = self.at
        extra = int(max(0, now - at))
        recs = s['recs'] + extra if s['rec'] else 0
        lives = s['lives'] + extra if s['live'] else 0
        names = [ascii_text(n, 22) or '?' for n in s['scenes'][:OBS_SCENES]]
        line = 'V %d %d %d %d %d %d %d %d' % (s['st'], s['rec'], recs, s['live'], lives, s['mic'],
                                               s['cur'] if s['cur'] < OBS_SCENES else -1, len(names))
        return {'V': line + ''.join('|' + n for n in names)}

    def command(self, words):
        """"ob 0" record, "ob 1" stream, "ob 2" mic, "ob 3 <n>" scene"""
        if len(words) < 2 or not words[1].isdigit():
            return
        what = int(words[1])
        if what == 3 and len(words) >= 3 and words[2].isdigit():
            self.todo.put(('scene', int(words[2])))
        elif what in (0, 1, 2):
            self.todo.put((('rec', 'live', 'mic')[what], None))

    # ---- the thread
    def start(self):
        self.thread = threading.Thread(target=self.run, name='OBS', daemon=True)
        self.thread.start()

    def _set(self, **kv):
        with self.lock:
            self.state.update(kv)

    def _tell(self, st, text):
        self._set(st=st)
        if self.told != text:
            self.told = text
            self.out.event('OBS: %s' % text)

    def run(self):
        wait = 0.0
        while not STOP.wait(wait):
            try:
                self.session()
                wait = 2.0
            except WsClosed as e:
                self.ws = None
                if e.code == 4009:
                    self._tell(1, 'the password is wrong (Settings > OBS).')
                    wait = 15.0
                else:
                    self._tell(0, 'the connection ended (%s).' % e)
                    wait = 3.0
            except NeedPassword:
                self.ws = None
                self._tell(1, 'OBS wants its password: copy it from OBS (Tools > WebSocket Server Settings) '
                              'to NaviLink (Settings > OBS).')
                wait = 15.0
            except (OSError, ValueError) as e:
                self.ws = None
                if self.running():
                    self._tell(3, 'OBS runs, but its remote control is off: in OBS, Tools > WebSocket Server '
                                  'Settings > Enable WebSocket server.')
                    wait = 10.0
                else:
                    self._tell(0, 'not open.' if isinstance(e, ConnectionRefusedError) else 'not reachable (%s).' % e)
                    wait = 10.0
        if self.ws is not None:
            self.ws.close()

    def session(self):
        ws = self.connect(self.host, self.port)
        self.ws = ws
        try:
            hello = json.loads(ws.recv())
            if hello.get('op') != 0:
                raise WsClosed(None, 'OBS said something else first')
            ident = {'rpcVersion': 1, 'eventSubscriptions': 0}
            auth = hello.get('d', {}).get('authentication')
            if auth:
                if not self.password:
                    raise NeedPassword()
                ident['authentication'] = auth_string(self.password, auth.get('salt', ''), auth.get('challenge', ''))
            ws.send(json.dumps({'op': 1, 'd': ident}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get('op') == 2:
                    break
            self.mic = self.mic_name or self._mic()
            self.poll()                 # all of it known before the Navigon hears "connected"
            self._tell(2, 'connected (OBS %s).' % hello.get('d', {}).get('obsWebSocketVersion', '?'))
            last = time.time()
            while not STOP.is_set():
                now = time.time()
                if now - last >= 1.0:
                    self.poll()
                    last = now
                try:
                    what, arg = self.todo.get(timeout=0.25)
                except queue.Empty:
                    continue
                self.act(what, arg)
                self.poll()
                last = time.time()
        finally:
            ws.close()
            self.ws = None

    def request(self, kind, data=None):
        self.next_id += 1
        rid = str(self.next_id)
        msg = {'op': 6, 'd': {'requestType': kind, 'requestId': rid}}
        if data:
            msg['d']['requestData'] = data
        self.ws.send(json.dumps(msg))
        while True:
            answer = json.loads(self.ws.recv())
            d = answer.get('d', {})
            if answer.get('op') == 7 and d.get('requestId') == rid:
                if not d.get('requestStatus', {}).get('result'):
                    return None
                return d.get('responseData') or {}

    def _mic(self):
        special = self.request('GetSpecialInputs') or {}
        return special.get('mic1') or special.get('mic2') or None

    def poll(self):
        rec = self.request('GetRecordStatus') or {}
        live = self.request('GetStreamStatus') or {}
        scenes = self.request('GetSceneList') or {}
        names = [s.get('sceneName', '') for s in sorted(scenes.get('scenes', []),
                                                         key=lambda s: -int(s.get('sceneIndex', 0)))]
        cur = scenes.get('currentProgramSceneName')
        mic = -1
        if self.mic:
            m = self.request('GetInputMute', {'inputName': self.mic})
            mic = -1 if m is None else (1 if m.get('inputMuted') else 0)
        with self.lock:
            self.state.update(st=2, rec=1 if rec.get('outputActive') else 0,
                              recs=int(rec.get('outputDuration', 0) or 0) // 1000,
                              live=1 if live.get('outputActive') else 0,
                              lives=int(live.get('outputDuration', 0) or 0) // 1000,
                              mic=mic, cur=names.index(cur) if cur in names else -1, scenes=names)
            self.at = time.time()

    def act(self, what, arg):
        if what == 'rec':
            self.request('ToggleRecord')
            self.out.event('OBS: recording %s (from the Navigon).' % ('stopped' if self.state['rec'] else 'started'))
        elif what == 'live':
            self.request('ToggleStream')
            self.out.event('OBS: stream %s (from the Navigon).' % ('stopped' if self.state['live'] else 'started'))
        elif what == 'mic' and self.mic:
            self.request('ToggleInputMute', {'inputName': self.mic})
        elif what == 'scene':
            names = self.state['scenes']
            if 0 <= arg < len(names):
                self.request('SetCurrentProgramScene', {'sceneName': names[arg]})


class NeedPassword(Exception):
    pass


class DemoObs(object):
    """for --demo: OBS recording, four scenes"""

    def __init__(self):
        self.t0 = time.time() - 767
        self.cur = 0
        self.muted = 1

    def start(self):
        pass

    def lines(self, now=None):
        now = time.time() if now is None else now
        return {'V': 'V 2 1 %d 0 0 %d %d 4|Game|Just chatting|Be right back|Starting soon'
                     % (int(now - self.t0), self.muted, self.cur)}

    def command(self, words):
        if len(words) >= 3 and words[1] == '3' and words[2].isdigit():
            self.cur = int(words[2]) % 4
        elif words[1:2] == ['2']:
            self.muted = 1 - self.muted
