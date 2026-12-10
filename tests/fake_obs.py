"""2.4: a fake OBS remote control (obs-websocket 5) for the tests: a real socket, real WebSocket frames"""
import base64
import hashlib
import json
import socket
import struct
import threading

import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink.obs import auth_string  # noqa: E402


class FakeObs(object):
    def __init__(self, password='secret'):
        self.password = password
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.rec = False
        self.live = False
        self.muted = False
        self.scenes = ['Game', 'Just chatting', 'BRB']     # as OBS lists them on screen (top first)
        self.cur = 'Game'
        self.requests = []
        self.closed = False
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while not self.closed:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.client, args=(c,), daemon=True).start()

    def close(self):
        self.closed = True
        self.srv.close()

    def _recv(self, c, n):
        b = b''
        while len(b) < n:
            d = c.recv(n - len(b))
            if not d:
                raise EOFError
            b += d
        return b

    def read(self, c):
        while True:
            b0, obj = self._frame(c)
            if b0 & 0x0F == 0xA:
                self.pongs = getattr(self, 'pongs', 0) + 1       # the answer to our ping
                continue
            return json.loads(obj.decode())

    def _frame(self, c):
        b0, b1 = self._recv(c, 2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack('>H', self._recv(c, 2))[0]
        elif n == 127:
            n = struct.unpack('>Q', self._recv(c, 8))[0]
        assert b1 & 0x80, 'a client must mask'
        mask = self._recv(c, 4)
        data = bytes(x ^ mask[i % 4] for i, x in enumerate(self._recv(c, n)))
        return b0, data

    def send(self, c, obj, opcode=1):
        data = json.dumps(obj).encode() if opcode == 1 else obj
        n = len(data)
        head = bytes([0x80 | opcode]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack('>H', n))
        c.sendall(head + data)

    def client(self, c):
        try:
            req = b''
            while b'\r\n\r\n' not in req:
                req += c.recv(1024)
            key = [l.split(b':', 1)[1].strip() for l in req.split(b'\r\n') if l.lower().startswith(b'sec-websocket-key')][0]
            acc = base64.b64encode(hashlib.sha1(key + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
            c.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                      b'Sec-WebSocket-Accept: ' + acc + b'\r\nSec-WebSocket-Protocol: obswebsocket.json\r\n\r\n')
            salt, challenge = 'c2FsdA==', 'Y2hhbGxlbmdl'
            hello = {'obsWebSocketVersion': '5.5.0', 'rpcVersion': 1}
            if self.password:
                hello['authentication'] = {'salt': salt, 'challenge': challenge}
            self.send(c, {'op': 0, 'd': hello})
            ident = self.read(c)
            if self.password and ident['d'].get('authentication') != auth_string(self.password, salt, challenge):
                self.send(c, struct.pack('>H', 4009) + b'Authentication failed.', opcode=8)
                return
            self.send(c, {'op': 2, 'd': {'negotiatedRpcVersion': 1}})
            self.send(c, struct.pack('>H', 0) + b'ping', opcode=9)       # a ping: the client must go on
            while True:
                msg = self.read(c)
                d = msg['d']
                kind = d['requestType']
                self.requests.append(kind)
                out = self.answer(kind, d.get('requestData', {}))
                self.send(c, {'op': 5, 'd': {'eventType': 'Noise', 'eventData': {}}})    # an event between
                self.send(c, {'op': 7, 'd': {'requestType': kind, 'requestId': d['requestId'],
                                             'requestStatus': {'result': out is not None, 'code': 100},
                                             'responseData': out or {}}})
        except (EOFError, OSError):
            pass
        finally:
            c.close()

    def answer(self, kind, data):
        if kind == 'GetSpecialInputs':
            return {'desktop1': 'Desktop Audio', 'mic1': 'Mic/Aux'}
        if kind == 'GetRecordStatus':
            return {'outputActive': self.rec, 'outputDuration': 767000 if self.rec else 0}
        if kind == 'GetStreamStatus':
            return {'outputActive': self.live, 'outputDuration': 0}
        if kind == 'GetSceneList':
            n = len(self.scenes)
            return {'currentProgramSceneName': self.cur,
                    'scenes': [{'sceneName': s, 'sceneIndex': n - 1 - i} for i, s in enumerate(self.scenes)][::-1]}
        if kind == 'GetInputMute':
            return {'inputMuted': self.muted} if data.get('inputName') == 'Mic/Aux' else None
        if kind == 'ToggleRecord':
            self.rec = not self.rec
            return {}
        if kind == 'ToggleStream':
            self.live = not self.live
            return {}
        if kind == 'ToggleInputMute':
            self.muted = not self.muted
            return {}
        if kind == 'SetCurrentProgramScene':
            self.cur = data['sceneName']
            return {}
        return None
