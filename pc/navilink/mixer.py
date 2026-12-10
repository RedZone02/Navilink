"""
NaviLink PC - The volume mixer: Windows' audio sessions and sound outputs (PycawBackend), the mixer
thread (Mixer), and its demo.
"""

import collections
import random
import struct
import sys
import threading
import time

from .common import IS_WINDOWS
from .pictures import MX_ROWS


# ---- mixer -------------------------------------------------------------------------

MIXER_PACKAGES = 'pycaw comtypes psutil'


class PycawBackend(object):
    """Windows' volume mixer through the package pycaw (used in the mixer's own thread only)"""

    def __init__(self):
        import comtypes
        comtypes.CoInitialize()
        from pycaw.pycaw import AudioUtilities
        self.au = AudioUtilities
        self._endpoint = None
        self._endpoint_at = 0.0
        self._names = {}
        self._sessions = {}

    def _master(self):
        now = time.time()
        if self._endpoint is None or now - self._endpoint_at > 10.0:
            import ctypes
            dev = self.au.GetSpeakers()
            ev = getattr(dev, 'EndpointVolume', None)
            if ev is None:
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import IAudioEndpointVolume
                iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                ev = ctypes.cast(iface, ctypes.POINTER(IAudioEndpointVolume))
            self._endpoint = ev
            self._endpoint_at = now
        return self._endpoint

    def master(self):
        ev = self._master()
        return int(round(ev.GetMasterVolumeLevelScalar() * 100)), bool(ev.GetMute())

    def set_master(self, volume=None, mute=None):
        ev = self._master()
        if volume is not None:
            ev.SetMasterVolumeLevelScalar(max(0.0, min(1.0, volume / 100.0)), None)
        if mute is not None:
            ev.SetMute(1 if mute else 0, None)

    def _name(self, session):
        pid = getattr(session, 'ProcessId', 0)
        if not pid:
            return 'System sounds'
        name = self._names.get(pid)
        if name is None:
            name = ''
            proc = None
            try:
                proc = session.Process
                name = file_description(proc.exe()) if proc is not None else ''
            except Exception:
                pass            # a program running as administrator does not tell where it is
            if not name:
                try:
                    name = proc.name() if proc is not None else ''
                except Exception:
                    name = ''
            name = name or getattr(session, 'DisplayName', '') or 'Program %d' % pid
            if name.lower().endswith('.exe'):
                name = name[:-4]
            name = name[:1].upper() + name[1:]
            self._names[pid] = name
        return name

    def sessions(self):
        """[(key, name, volume, mute)], the programs that play or can play sound; key: the program"""
        groups = collections.OrderedDict()
        self._sessions = {}
        for s in self.au.GetAllSessions():
            try:
                if getattr(s, 'State', 1) == 2:        # expired
                    continue
                vol = s.SimpleAudioVolume
                if vol is None:
                    continue
                name = self._name(s)
                key = name.lower()
                level, mute = vol.GetMasterVolume(), vol.GetMute()
            except Exception:
                continue
            self._sessions.setdefault(key, []).append(vol)
            if key not in groups:
                groups[key] = (key, name, int(round(level * 100)), bool(mute))
        return list(groups.values())

    def set_session(self, key, volume=None, mute=None):
        for vol in self._sessions.get(key, []):
            try:
                if volume is not None:
                    vol.SetMasterVolume(max(0.0, min(1.0, volume / 100.0)), None)
                if mute is not None:
                    vol.SetMute(1 if mute else 0, None)
            except Exception:
                pass

    # ---- sound outputs (1.5) ----
    def _enumerator(self):
        import comtypes
        from pycaw.pycaw import IMMDeviceEnumerator
        clsid = comtypes.GUID('{BCDE0395-E52F-467C-8E3D-C4579291692E}')      # MMDeviceEnumerator
        return comtypes.CoCreateInstance(clsid, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)

    def outputs(self):
        """([(id, name)] of the sound outputs that are there, id of the one in use)"""
        enum = self._enumerator()
        found = []
        coll = enum.EnumAudioEndpoints(0, 1)        # eRender, DEVICE_STATE_ACTIVE
        for i in range(coll.GetCount()):
            dev = coll.Item(i)
            dev_id = dev.GetId()
            try:
                name = self.au.CreateDevice(dev).FriendlyName or dev_id
            except Exception:
                name = dev_id
            found.append((dev_id, name))
        try:
            default = enum.GetDefaultAudioEndpoint(0, 1).GetId()      # eRender, eMultimedia
        except Exception:
            default = None
        return found, default

    def set_output(self, dev_id):
        """makes it the sound output of Windows (for all three uses, as the sound settings do)"""
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
        from ctypes import c_int
        from ctypes.wintypes import LPCWSTR

        class IPolicyConfig(IUnknown):
            # not documented, but what Windows' own sound settings use (since Windows 7);
            # only SetDefaultEndpoint is called: the others are there for their places
            _iid_ = GUID('{f8679f50-850a-41cf-9c72-430f290290c8}')
            _methods_ = [COMMETHOD([], HRESULT, 'Unused%d' % i) for i in range(10)] + [
                COMMETHOD([], HRESULT, 'SetDefaultEndpoint', (['in'], LPCWSTR, 'device'), (['in'], c_int, 'role')),
                COMMETHOD([], HRESULT, 'SetEndpointVisibility', (['in'], LPCWSTR, 'device'), (['in'], c_int, 'on')),
            ]
        policy = comtypes.CoCreateInstance(GUID('{870af99c-171d-4f9e-af0d-e63df40c2bc9}'), IPolicyConfig,
                                           comtypes.CLSCTX_ALL)
        for role in (0, 1, 2):          # console, multimedia, communications
            policy.SetDefaultEndpoint(dev_id, role)
        self._endpoint = None           # the PC volume is that of the new output now


def file_description(path):
    """the name a Windows program gives itself ("Spotify", "Google Chrome"), or ''"""
    if not path or not IS_WINDOWS:
        return ''
    try:
        import ctypes
        from ctypes import wintypes
        ver = ctypes.WinDLL('version')
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ''
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return ''
        ptr, n = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, '\\VarFileInfo\\Translation', ctypes.byref(ptr), ctypes.byref(n)) or n.value < 4:
            return ''
        lang, page = struct.unpack('<HH', ctypes.string_at(ptr.value, 4))
        sub = '\\StringFileInfo\\%04x%04x\\FileDescription' % (lang, page)
        if not ver.VerQueryValueW(buf, sub, ctypes.byref(ptr), ctypes.byref(n)) or not n.value:
            return ''
        return ctypes.wstring_at(ptr.value, n.value).rstrip('\0').strip()
    except Exception:
        return ''


class Mixer(threading.Thread):
    """the volume of the PC and of its programs; looked at while the Navigon shows the mixer"""

    PER_PAGE = MX_ROWS - 1

    def __init__(self, out, backend_factory=None):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.factory = backend_factory or PycawBackend
        self.changed = threading.Event()
        self.wake = threading.Event()
        self.commands = collections.deque()
        self.shown = False          # the Navigon shows the mixer
        self.stop_flag = False
        self.available = None       # None: not tried yet; False: cannot work
        self.page = 0
        self.list_number = random.randint(1, 900)
        self._names = None
        self.state = None           # (list number, page, pages, rows: ((name, volume, mute), ...))
        self.apps = []              # [(key, name, volume, mute)]
        self.output = None          # name of the sound output in use (1.5); None: not known
        self.outputs_at = 0.0
        self.outputs_failed = False

    def stop(self):
        self.stop_flag = True
        self.wake.set()

    def show(self, on):
        if on != self.shown:
            self.shown = on
            self.wake.set()

    def command(self, words):
        self.commands.append(words)
        self.wake.set()

    def _rows(self, master):
        pages = max(1, (len(self.apps) + self.PER_PAGE - 1) // self.PER_PAGE)
        self.page = min(self.page, pages - 1)
        names = ('PC volume',) + tuple(a[1] for a in self.apps)
        if names != self._names:
            self._names = names
            self.list_number = self.list_number % 9000 + 1
        rows = [('PC volume', master[0], master[1])]
        for key, name, vol, mute in self.apps[self.page * self.PER_PAGE:(self.page + 1) * self.PER_PAGE]:
            rows.append((name, vol, mute))
        state = (self.list_number, self.page, pages, tuple(rows))
        if state != self.state:
            self.state = state
            self.changed.set()

    def _row_target(self, row):
        if row == 0:
            return None
        i = self.page * self.PER_PAGE + row - 1
        return self.apps[i][0] if 0 <= i < len(self.apps) else False

    def _outputs(self, backend):
        """looks at the sound outputs; returns (outputs, id in use) or None"""
        if not hasattr(backend, 'outputs') or self.outputs_failed:
            return None
        try:
            found, default = backend.outputs()
        except Exception as e:
            self.outputs_failed = True
            self.out.note('mixer: the sound outputs cannot be read (%r)' % (e,))
            return None
        name = next((n for i, n in found if i == default), None)
        if name != self.output:
            self.output = name
            self.changed.set()
        return found, default

    def _switch_output(self, backend, what):
        got = self._outputs(backend)
        if got is None:
            self.out.event('Sound output: cannot be switched here.')
            return
        found, default = got
        if not found:
            self.out.event('Sound output: Windows has none.')
            return
        if what.lower() == 'next':
            ids = [i for i, _ in found]
            target = found[(ids.index(default) + 1) % len(found) if default in ids else 0]
        else:
            matches = [f for f in found if what.lower() in f[1].lower()]
            if not matches:
                self.out.event('Sound output: none is called "%s" (there are: %s).' % (
                    what, ', '.join(n for _, n in found)))
                return
            target = matches[0]
        if target[0] == default and what.lower() == 'next':
            self.out.event('Sound output: %s is the only one.' % target[1])
            return
        try:
            backend.set_output(target[0])
            self.out.event('Sound output: %s.' % target[1])
        except Exception as e:
            self.out.event('Sound output: switching to %s did not work (%s).' % (target[1], str(e)[:120] or repr(e)))
        self.outputs_at = 0.0
        self._outputs(backend)

    def _do(self, backend, words):
        if words and words[0] == 'ao':
            self._switch_output(backend, ' '.join(words[1:]) or 'next')
            return
        try:
            number = int(words[1])
        except (IndexError, ValueError):
            return
        if self.state is None or number != self.state[0]:
            return                  # meant for rows that have changed since
        try:
            if words[0] == 'mp':
                self.page = max(0, int(words[2]))
                return
            row = int(words[2])
            if not 0 <= row < len(self.state[3]):
                return
            target = self._row_target(row)
            if target is False:
                return
            if words[0] == 'mx':
                vol = max(0, min(100, int(words[3])))
                if target is None:
                    backend.set_master(volume=vol)
                else:
                    backend.set_session(target, volume=vol)
            elif words[0] == 'mm':
                mute = not self.state[3][row][2]
                if target is None:
                    backend.set_master(mute=mute)
                else:
                    backend.set_session(target, mute=mute)
                self.out.event('Mixer: %s %s.' % (self.state[3][row][0], 'muted' if mute else 'unmuted'))
        except (IndexError, ValueError):
            pass

    def run(self):
        backend = None
        last = 0.0
        while not self.stop_flag:
            self.wake.wait(0.4 if self.shown else 5.0)
            self.wake.clear()
            if not self.shown and not self.commands:
                continue
            if backend is None:
                try:
                    backend = self.factory()
                    self.available = True
                except Exception as e:
                    if self.available is None:
                        self.out.event('Mixer: not available (%s).' % (str(e)[:100] or repr(e)))
                        if IS_WINDOWS:
                            self.out.event('  For the mixer: "%s" -m pip install %s' % (sys.executable,
                                                                                        MIXER_PACKAGES))
                    self.available = False
                    self.state = (0, 0, 1, ())
                    self.changed.set()
                    time.sleep(5.0)
                    continue
            try:
                worked = False
                while self.commands:
                    self._do(backend, self.commands.popleft())
                    worked = True
                now = time.time()
                if worked or now - last >= 0.35:
                    last = now
                    master = backend.master()
                    self.apps = sorted(backend.sessions(), key=lambda a: a[1].lower())
                    self._rows(master)
                if self.shown and now - self.outputs_at >= 3.0:
                    self.outputs_at = now
                    self._outputs(backend)
            except Exception as e:
                self.out.note('mixer: %r' % (e,))
                backend = None
                time.sleep(1.0)


class DemoMixerBackend(object):
    """made-up programs for the mixer (--demo)"""

    def __init__(self):
        self.vols = {'pc': [60, False], 'spotify': [80, False], 'vivaldi': [45, False], 'discord': [100, True],
                     'game': [70, False], 'obs': [30, False]}
        self.names = {'spotify': 'Spotify', 'vivaldi': 'Vivaldi', 'discord': 'Discord', 'game': 'Counter-Strike 2',
                      'obs': 'OBS Studio'}

    def master(self):
        return tuple(self.vols['pc'])

    def set_master(self, volume=None, mute=None):
        self.set_session('pc', volume, mute)

    def sessions(self):
        return [(k, self.names[k], v[0], v[1]) for k, v in self.vols.items() if k != 'pc']

    def set_session(self, key, volume=None, mute=None):
        if volume is not None:
            self.vols[key][0] = volume
        if mute is not None:
            self.vols[key][1] = mute

    OUTPUTS = [('spk', 'Speakers (Realtek Audio)'), ('hp', 'Headphones (USB Audio)'), ('tv', 'LG TV (HDMI)')]
    current = 'spk'

    def outputs(self):
        return list(self.OUTPUTS), DemoMixerBackend.current

    def set_output(self, dev_id):
        DemoMixerBackend.current = dev_id
