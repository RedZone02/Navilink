"""
NaviLink PC - 2.3: game mode. A game in front switches the Navigon to its Game screen; its frames
per second come from Intel's PresentMon (MIT licence), which the installer puts into tools\\.

What is a game: a program from a Steam or Epic library folder, or one named in game_programs
(navilink_settings.txt); never one named in not_games or a launcher. The game mode starts when
such a program has been in front for two seconds, and ends when it is closed (not when another
window comes to the front: the game is still running).

PresentMon reads Windows' own event trace of the frames, so it needs the right to start such a
trace: administrator, or (what the installer sets up) the group "Performance Log Users".
"""

import collections
import glob
import math
import os
import re
import subprocess
import threading
import time

from .common import GAME_REQUESTS, HERE, IS_WINDOWS, STOP

NOT_GAMES = {'steam.exe', 'steamwebhelper.exe', 'steamservice.exe', 'epicgameslauncher.exe',
             'epicwebhelper.exe', 'unitycrashhandler64.exe', 'unitycrashhandler32.exe', 'crashreportclient.exe',
             'easyanticheat.exe', 'easyanticheat_eos.exe', 'battleye.exe', 'beservice.exe', 'vc_redist.x64.exe',
             'dxsetup.exe', 'uninstall.exe', 'unins000.exe', 'setup.exe', 'launcher.exe',
             'playgtav.exe', 'rockstarservice.exe', 'socialclubhelper.exe', 'rockstarerrorhandler.exe'}
# 2.4: parts of a name that are launchers, anti-cheat and helpers, not the game (GTA V's BattlEye
# launcher is GTA5_BE.exe, which got stuck in front once and was taken for the game)
NOT_GAME_PARTS = ('launcher', 'anticheat', 'anti-cheat', 'battleye', 'crashhandler', 'crashreport',
                  'redist', 'installer', 'updater', 'bootstrap')
NOT_GAME_ENDS = ('_be.exe', '_eac.exe', '-be.exe', '_beservice.exe')


def _names(text):
    return {n.strip().lower() for n in (text or '').replace(';', ',').split(',') if n.strip()}


def is_game(exe, extra=(), never=()):
    """is the program at exe (a full path) a game?"""
    if not exe:
        return False
    path = exe.replace('/', '\\').lower()
    name = path.rsplit('\\', 1)[-1]
    if name in never:
        return False
    if name in extra:
        return True             # the user's choice comes first, launcher-like name or not
    if name in NOT_GAMES or name.endswith(NOT_GAME_ENDS) or any(p in name for p in NOT_GAME_PARTS):
        return False
    return '\\steamapps\\common\\' in path or '\\epic games\\' in path


def game_name(exe, title=''):
    """what to call the game: the window's title, else the file's name"""
    title = ' '.join((title or '').split())
    if title and len(title) <= 40:
        return title
    name = re.split(r'[\\/]', exe or '')[-1]
    name = re.sub(r'(?i)(-win64-shipping|-win64|_x64|\.x64)?\.exe$', '', name)
    return name or 'Game'


def ascii_text(text, limit=40):
    """for the Navigon's own letters: accents taken off, the rest left out"""
    import unicodedata
    text = str(text or '').replace('\u00b7', '-').replace('\u2014', '-').replace('\u2013', '-')
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r'[^ -~]', '', text).replace('|', '/')
    return ' '.join(text.split())[:limit]


def window_programs():
    """2.4, Windows: the programs with a window open now: [(file name, full path, title)], for the app's
    game picker; none elsewhere"""
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes as w
    from .buttons import _process_exe, _window_api
    user32, _ = _window_api()
    user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    out, seen = [], set()
    me = os.getpid()
    skip = {'explorer.exe', 'textinputhost.exe', 'applicationframehost.exe', 'systemsettings.exe',
            'shellexperiencehost.exe', 'searchhost.exe', 'startmenuexperiencehost.exe', 'pythonw.exe', 'navilink.exe',
            'python.exe', 'navilink.exe'}
    proc = (getattr(user32.EnumWindows, 'argtypes', None) or [ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)])[0]

    def each(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):     # 4: GW_OWNER
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            pid = w.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == me:
                return True
            exe = _process_exe(pid.value) or ''
            name = exe.replace('/', '\\').rsplit('\\', 1)[-1].lower()
            if name and name not in seen and name not in skip:
                seen.add(name)
                out.append((name, exe, buf.value))
        except Exception:
            pass
        return True
    user32.EnumWindows(proc(each), 0)
    out.sort(key=lambda x: x[2].lower())
    return out


def foreground_process():
    """Windows: (pid, exe path, window title) of the window in front, or None"""
    if not IS_WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes as w
    from .buttons import _process_exe, _window_api
    user32, _ = _window_api()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    ctypes.WinDLL('user32').GetWindowTextW(hwnd, buf, n + 1)
    return pid.value, _process_exe(pid.value), buf.value


def process_alive(pid):
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return True


def find_presentmon(setting=''):
    """PresentMon's console program: the one in the settings, else the newest in tools\\"""
    if setting and os.path.isfile(setting):
        return setting
    found = sorted(glob.glob(os.path.join(HERE, 'tools', 'PresentMon*.exe')))
    return found[-1] if found else None


class FrameTimes(object):
    """the frames of the last seconds: frames per second, the 1 % low, the time of a frame"""

    def __init__(self, keep=10.0):
        self.keep = keep
        self.frames = collections.deque()       # (when, milliseconds)
        self.lock = threading.Lock()

    def add(self, when, ms):
        if not 0 < ms < 5000:
            return
        with self.lock:
            self.frames.append((when, ms))
            while self.frames and when - self.frames[0][0] > self.keep:
                self.frames.popleft()

    def numbers(self, now):
        """(fps, 1 % low fps, ms a frame) or (None, None, None) without frames lately"""
        with self.lock:
            frames = list(self.frames)
        last = [ms for t, ms in frames if now - t <= 1.0]
        if not last or now - frames[-1][0] > 2.0:
            return None, None, None
        ms = sum(last) / len(last)
        every = sorted(ms_ for _, ms_ in frames)
        slow = every[min(len(every) - 1, int(math.ceil(len(every) * 0.99)) - 1)]
        return 1000.0 / ms, 1000.0 / slow, ms


class PresentMonReader(object):
    """runs PresentMon for one process and reads its frames"""

    def __init__(self, out, exe, pid, popen=subprocess.Popen):
        self.out = out
        self.frames = FrameTimes()
        self.proc = None
        self.problem = None
        args = [exe, '--process_id', str(pid), '--output_stdout', '--no_console_stats', '--stop_existing_session',
                '--session_name', 'NaviLink', '--terminate_on_proc_exit']
        try:
            self.proc = popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              creationflags=0x08000000 if IS_WINDOWS else 0)
        except OSError as e:
            self.problem = 'PresentMon did not start (%s)' % e
            return
        threading.Thread(target=self._read, name='presentmon', daemon=True).start()
        threading.Thread(target=self._errors, name='presentmon errors', daemon=True).start()

    def _read(self):
        col = None
        for raw in self.proc.stdout:
            line = raw.decode('utf-8', 'replace').strip()
            if not line:
                continue
            parts = line.split(',')
            if col is None:
                if 'MsBetweenPresents' in parts:
                    col = parts.index('MsBetweenPresents')
                continue
            if len(parts) > col:
                try:
                    self.frames.add(time.time(), float(parts[col]))
                except ValueError:
                    pass

    def _errors(self):
        for raw in self.proc.stderr:
            line = raw.decode('utf-8', 'replace').strip()
            if not line:
                continue
            if 'access denied' in line.lower():
                self.problem = 'Windows did not let PresentMon watch the game (access denied)'
                self.out.event('FPS: %s. Sign out of Windows and in again once after installing NaviLink '
                               '(it adds you to "Performance Log Users"); or start NaviLink as administrator.'
                               % self.problem)
            else:
                self.out.note('presentmon: %s' % line[:200])

    def stop(self):
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


class GameWatch(object):
    """the game in front and its frames; values() for the hub's line"""

    def __init__(self, out, settings=None, foreground=foreground_process, alive=process_alive,
                 presentmon=None, popen=subprocess.Popen):
        settings = settings or {}
        self.out = out
        self.extra = _names(settings.get('game_programs', ''))
        self.never = _names(settings.get('not_games', ''))
        self.foreground = foreground
        self.alive = alive
        self.presentmon = presentmon if presentmon is not None else find_presentmon(settings.get('presentmon', ''))
        self.popen = popen
        self.game = None            # {'pid', 'exe', 'name'}
        self.seen = None            # (pid, since): a game in front, not yet two seconds
        self.reader = None
        self.lock = threading.Lock()
        self.thread = None
        self.told_no_pm = False
        self.requests = GAME_REQUESTS

    def start(self):
        self.thread = threading.Thread(target=self.run, name='game mode', daemon=True)
        self.thread.start()

    def run(self):
        while not STOP.wait(1.0):
            try:
                self.poll(time.time())
            except Exception as e:
                self.out.note('game mode: %s' % e)
        self.stop()

    def poll(self, now):
        while True:
            try:
                kind, exe = self.requests.get_nowait()
            except Exception:
                break
            if kind == 'not':
                name = self.not_this()
                if name:
                    self.out.event('Game mode: %s is not a game (set in the app).' % name)
            elif kind == 'is' and exe:
                self.out.event('Game mode: %s is a game (set in the app).' % self.is_this(exe))
            elif kind == 'never' and exe:
                name = exe.lower()
                self.never.add(name)
                self.extra.discard(name)
                with self.lock:
                    game = self.game
                if game and game['exe'].replace('/', '\\').rsplit('\\', 1)[-1].lower() == name:
                    self._end('not a game')
            elif kind == 'forget' and exe:
                self.never.discard(exe.lower())
                self.extra.discard(exe.lower())
        with self.lock:
            game = self.game
        if game is not None and not self.alive(game['pid']):
            self._end('closed')
            game = None
        fg = self.foreground()
        if not fg or not is_game(fg[1], self.extra, self.never) or (game is not None and fg[0] == game['pid']):
            self.seen = None
            return
        # no game yet, or 2.4: another game two seconds in front (a launcher that got stuck is not
        # the game for good)
        if self.seen is None or self.seen[0] != fg[0]:
            self.seen = (fg[0], now)
            return
        if now - self.seen[1] >= 2.0:
            if game is not None:
                self._end('another game is in front')
            self._begin(fg[0], fg[1], fg[2])

    def not_this(self):
        """2.4: the program taken for the game is not one: never again (the not_games setting); the name"""
        with self.lock:
            game = self.game
        if game is None:
            return None
        name = game['exe'].replace('/', '\\').rsplit('\\', 1)[-1].lower()
        self.never.add(name)
        self.extra.discard(name)
        self._end('not a game')
        return name

    def is_this(self, exe):
        """2.4: this program is a game (the game_programs setting); it starts at once when it is in front"""
        name = exe.replace('/', '\\').rsplit('\\', 1)[-1].lower()
        self.extra.add(name)
        self.never.discard(name)
        return name

    def _begin(self, pid, exe, title):
        game = {'pid': pid, 'exe': exe, 'name': ascii_text(game_name(exe, title), 40) or 'Game'}
        with self.lock:
            self.game = game
        self.seen = None
        self.out.event('Game mode: %s.' % game['name'])
        self._state(game)
        if self.presentmon:
            self.reader = PresentMonReader(self.out, self.presentmon, pid, self.popen)
            if self.reader.problem:
                self.out.event('FPS: %s.' % self.reader.problem)
        elif not self.told_no_pm:
            self.told_no_pm = True
            self.out.event('FPS: PresentMon is not installed (the installer\'s "FPS counter" part).')

    def _end(self, why):
        with self.lock:
            game, self.game = self.game, None
        if self.reader is not None:
            self.reader.stop()
            self.reader = None
        if game:
            self.out.event('Game mode: over (%s %s).' % (game['name'], why))
            self._state(None)

    def _state(self, game):
        """2.4: for the app (Settings > Game mode)"""
        state = getattr(self.out, 'state', None)
        if state is not None:
            try:
                state('game', None if game is None else {
                    'name': game['name'], 'exe': game['exe'],
                    'file': game['exe'].replace('/', '\\').rsplit('\\', 1)[-1]})
            except Exception:
                pass

    def stop(self):
        self._end('NaviLink stopped')

    def values(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            game = self.game
        if game is None:
            return {'game': 0}, ''
        v = {'game': 1}
        if self.reader is not None:
            fps, low, ms = self.reader.frames.numbers(now)
            if fps is not None:
                v.update(fps=fps * 10, low=low * 10, ft=ms * 100)
        if 'fps' not in v:
            v['fps'] = None if self.presentmon else -1          # -1: no FPS counter installed
        return v, game['name']


class DemoGame(object):
    """for --demo: with NAVILINK_DEMO_GAME=1 in the environment, a game for 40 seconds of each minute"""

    def __init__(self):
        self.on = os.environ.get('NAVILINK_DEMO_GAME') == '1'

    def start(self):
        pass

    def stop(self):
        pass

    def values(self, now=None):
        now = time.time() if now is None else now
        if not self.on or int(now) % 60 >= 40:
            return {'game': 0}, ''
        fps = 140 + 6 * math.sin(now)
        return {'game': 1, 'fps': fps * 10, 'low': 98 * 10, 'ft': 100000 / fps}, 'Counter-Strike 2'
