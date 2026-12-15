"""
NaviLink PC (2.6) - Tasks: the apps open on the PC (those with a window), on the Navigon, to end the one
that is stuck (a black or white screen that Alt+Tab does not get away from).

Only apps with a window of their own are listed (not Windows' background processes); Windows' own shell
(Explorer, the Start menu, ...) and NaviLink itself are left out. NaviLink does not run as administrator,
so an app that does (or that its anti-cheat protects) cannot be ended from here: it is shown, marked.

"K <n>|<message>|<pid>:<flags>:<MB>:<cpu>:<name>|..." to the Navigon (only while it shows Tasks): n apps,
the one in front first; flags: f in front, h not responding (Windows' own test), x cannot be ended by
NaviLink; MB: memory (-1 not known); cpu: percent of the whole PC. The message: what the last button did.
From the Navigon: "C ts 1 <pid>" end it (asked to close first, as Alt+F4; ended by force after 3 s),
"C ts 2 <pid>" minimise its windows.
"""
import os
import threading
import time

from .common import IS_WINDOWS
from .gamemode import ascii_text

TASKS_SCREEN = 12               # the Navigon's Tasks screen
APPS_MAX = 12
REFRESH = 2.0                   # seconds between two looks at the apps
CLOSE_WAIT = 3.0                # seconds the app has to close by itself before it is ended
SHELL = {'explorer.exe', 'shellexperiencehost.exe', 'startmenuexperiencehost.exe', 'searchhost.exe',
         'searchapp.exe', 'lockapp.exe', 'textinputhost.exe', 'applicationframehost.exe', 'systemsettingsbroker.exe',
         'widgets.exe', 'gamebar.exe', 'gamebarftserver.exe', 'nvidia overlay.exe', 'dwm.exe', 'csrss.exe',
         'winlogon.exe', 'logonui.exe', 'navilink.exe'}


def tasks_line(apps, message=''):
    """the line for the Navigon; apps: [{'pid', 'name', 'front', 'hung', 'can_end', 'mb', 'cpu'}]"""
    parts = []
    room = 590 - len(message)
    for a in apps[:APPS_MAX]:
        flags = ('f' if a.get('front') else '') + ('h' if a.get('hung') else '') + \
            ('' if a.get('can_end', True) else 'x')
        name = ascii_text(a.get('name') or '?', 24).replace('|', ' ').replace(':', ' ').strip() or '?'
        part = '%d:%s:%d:%d:%s' % (a['pid'], flags or '-', a.get('mb', -1), a.get('cpu', 0), name)
        if room - len(part) - 1 < 0:
            break
        room -= len(part) + 1
        parts.append(part)
    msg = ascii_text(message, 60).replace('|', ' ')
    return 'K %d|%s|%s' % (len(parts), msg, '|'.join(parts))


def order_apps(apps):
    """the one in front first, those not responding next, then by name"""
    return sorted(apps, key=lambda a: (not a.get('front'), not a.get('hung'), (a.get('name') or '').lower()))


# ---- Windows ------------------------------------------------------------------------------------

class WindowsApps(object):
    """the apps with windows, and ending or minimising one (ctypes; no administrator)"""

    PROCESS_TERMINATE = 0x0001
    PROCESS_VM_READ = 0x0010
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    SYNCHRONIZE = 0x00100000

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        self.wt = wintypes
        self.user32 = ctypes.WinDLL('user32', use_last_error=True)
        self.kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        self.psapi = ctypes.windll.psapi
        try:
            self.dwm = ctypes.windll.dwmapi
        except Exception:
            self.dwm = None
        self.version = ctypes.windll.version
        self.names = {}             # exe path -> its name ("Grand Theft Auto V")
        self.times = {}             # pid -> (cpu time, wall time) seen last
        self.cpus = os.cpu_count() or 1
        self.me = os.getpid()
        k, u = self.kernel32, self.user32
        H, D, B = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
        k.OpenProcess.restype = H
        k.OpenProcess.argtypes = [D, B, D]
        k.CloseHandle.argtypes = [H]
        k.TerminateProcess.argtypes = [H, wintypes.UINT]
        k.TerminateProcess.restype = B
        k.WaitForSingleObject.argtypes = [H, D]
        k.WaitForSingleObject.restype = D
        k.QueryFullProcessImageNameW.argtypes = [H, D, wintypes.LPWSTR, ctypes.POINTER(D)]
        k.GetProcessTimes.argtypes = [H] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        try:
            u.HungWindowFromGhostWindow.argtypes = [wintypes.HWND]     # user32 since Vista, not documented
            u.HungWindowFromGhostWindow.restype = wintypes.HWND
            self.unghost = u.HungWindowFromGhostWindow
        except AttributeError:
            self.unghost = None
        u.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        u.EnumChildWindows.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.LPARAM]
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(D)]
        u.IsHungAppWindow.argtypes = [wintypes.HWND]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetWindow.restype = wintypes.HWND
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetForegroundWindow.restype = wintypes.HWND

    # -- looking
    def title_of(self, hwnd):
        """the window's title; GetWindowTextW, which does not ask the app (GetWindowTextLength does: it
        would wait for ever on the one that hangs, which is the one Tasks is for)"""
        buf = self.ctypes.create_unicode_buffer(256)
        self.user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value

    def class_of(self, hwnd):
        buf = self.ctypes.create_unicode_buffer(64)
        self.user32.GetClassNameW(hwnd, buf, 64)
        return buf.value

    def pid_of(self, hwnd):
        pid = self.wt.DWORD(0)
        self.user32.GetWindowThreadProcessId(hwnd, self.ctypes.byref(pid))
        return pid.value

    def cloaked(self, hwnd):
        if self.dwm is None:
            return False
        v = self.ctypes.c_int(0)
        try:
            self.dwm.DwmGetWindowAttribute(self.wt.HWND(hwnd), 14, self.ctypes.byref(v), 4)   # DWMWA_CLOAKED
        except Exception:
            return False
        return v.value != 0

    def windows(self):
        """{pid: [hwnd, ...]} of the windows an app shows (as Alt+Tab would list them)"""
        found = {}
        ct = self.ctypes
        EnumProc = ct.WINFUNCTYPE(ct.c_bool, self.wt.HWND, self.wt.LPARAM)
        u = self.user32

        def each(hwnd, _):
            try:
                if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4) or not self.title_of(hwnd):
                    return True                     # GW_OWNER: an owned window (a dialog) is its app's
                if u.GetWindowLongW(hwnd, -20) & 0x80:
                    return True                     # WS_EX_TOOLWINDOW
                if self.cloaked(hwnd):
                    return True
                if self.unghost is not None and self.class_of(hwnd) == 'Ghost':
                    # an app that stopped responding: Windows shows a copy of its window ("... (Not
                    # Responding)") that belongs to Windows; the app is the one behind it
                    real = self.unghost(hwnd)
                    if real:
                        hwnd = real
                pid = self.pid_of(hwnd)
                if self.exe_of(pid).lower().endswith('applicationframehost.exe'):
                    pid = self.store_app_pid(hwnd, pid)
                if hwnd not in found.get(pid, []):
                    found.setdefault(pid, []).append(hwnd)
            except Exception:
                pass
            return True
        cb = EnumProc(each)
        u.EnumWindows(self.ctypes.cast(cb, self.ctypes.c_void_p), 0)
        return found

    def store_app_pid(self, hwnd, frame_pid):
        """a Store app's window belongs to ApplicationFrameHost; the app is the process of a window inside"""
        ct = self.ctypes
        got = [frame_pid]
        EnumProc = ct.WINFUNCTYPE(ct.c_bool, self.wt.HWND, self.wt.LPARAM)

        def each(child, _):
            pid = self.pid_of(child)
            if pid != frame_pid:
                got[0] = pid
                return False
            return True
        cb = EnumProc(each)
        self.user32.EnumChildWindows(hwnd, ct.cast(cb, ct.c_void_p), 0)
        return got[0]

    def open(self, pid, access):
        h = self.kernel32.OpenProcess(access, False, pid)
        return h or None

    def exe_of(self, pid):
        h = self.open(pid, self.PROCESS_QUERY_LIMITED_INFORMATION)
        if not h:
            return ''
        try:
            buf = self.ctypes.create_unicode_buffer(1024)
            n = self.wt.DWORD(1024)
            if self.kernel32.QueryFullProcessImageNameW(h, 0, buf, self.ctypes.byref(n)):
                return buf.value
            return ''
        finally:
            self.kernel32.CloseHandle(h)

    def name_of(self, exe, title):
        """the app's own name (its file's description), else the file's name"""
        if exe in self.names:
            return self.names[exe]
        name = ''
        try:
            ct = self.ctypes
            size = self.version.GetFileVersionInfoSizeW(exe, None)
            if size:
                data = ct.create_string_buffer(size)
                if self.version.GetFileVersionInfoW(exe, 0, size, data):
                    p, n = ct.c_void_p(), ct.c_uint()
                    lang = 0
                    if self.version.VerQueryValueW(data, '\\VarFileInfo\\Translation', ct.byref(p), ct.byref(n)) \
                            and n.value >= 4:
                        w = ct.cast(p, ct.POINTER(ct.c_ushort))
                        lang = (w[0] << 16) | w[1]
                    for code in ([lang] if lang else []) + [0x040904B0, 0x040904E4]:
                        key = '\\StringFileInfo\\%04x%04x\\FileDescription' % (code >> 16, code & 0xFFFF)
                        if self.version.VerQueryValueW(data, key, ct.byref(p), ct.byref(n)) and n.value > 1:
                            name = ct.wstring_at(p, n.value - 1).strip()
                            if name:
                                break
        except Exception:
            name = ''
        if not name:
            name = os.path.splitext(os.path.basename(exe))[0] if exe else title
        self.names[exe] = name
        return name

    def usage(self, pid, now):
        """(MB of memory, percent of the PC's processor) or (-1, 0)"""
        ct = self.ctypes
        mb, cpu = -1, 0
        h = self.open(pid, self.PROCESS_QUERY_LIMITED_INFORMATION | self.PROCESS_VM_READ) or \
            self.open(pid, self.PROCESS_QUERY_LIMITED_INFORMATION)
        if not h:
            return mb, cpu
        try:
            class Counters(ct.Structure):
                _fields_ = [('cb', ct.c_ulong), ('PageFaultCount', ct.c_ulong)] + \
                           [(n, ct.c_size_t) for n in ('PeakWorkingSetSize', 'WorkingSetSize',
                                                       'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage',
                                                       'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage',
                                                       'PagefileUsage', 'PeakPagefileUsage', 'PrivateUsage')]
            c = Counters()
            c.cb = ct.sizeof(c)
            if self.psapi.GetProcessMemoryInfo(h, ct.byref(c), c.cb):
                mb = int(c.PrivateUsage // (1024 * 1024))
            t = [self.wt.FILETIME() for _ in range(4)]
            if self.kernel32.GetProcessTimes(h, *[ct.byref(x) for x in t]):
                busy = sum(((x.dwHighDateTime << 32) | x.dwLowDateTime) for x in t[2:]) / 1e7
                before = self.times.get(pid)
                self.times[pid] = (busy, now)
                if before and now > before[1]:
                    cpu = int(round(max(0.0, busy - before[0]) / (now - before[1]) / self.cpus * 100))
        finally:
            self.kernel32.CloseHandle(h)
        return mb, min(cpu, 100)

    def can_end(self, pid):
        h = self.open(pid, self.PROCESS_TERMINATE)
        if h:
            self.kernel32.CloseHandle(h)
            return True
        return False

    def apps(self, now=None):
        now = time.time() if now is None else now
        front = self.user32.GetForegroundWindow()
        out = []
        for pid, hwnds in self.windows().items():
            if pid == self.me or pid in (0, 4):
                continue
            exe = self.exe_of(pid)
            if os.path.basename(exe).lower() in SHELL:
                continue
            try:
                title = self.title_of(hwnds[0])
            except Exception:
                title = ''
            mb, cpu = self.usage(pid, now)
            out.append({'pid': pid, 'name': self.name_of(exe, title), 'exe': os.path.basename(exe),
                        'front': any(h == front for h in hwnds), 'hung': any(self.user32.IsHungAppWindow(h)
                                                                             for h in hwnds),
                        'can_end': self.can_end(pid), 'mb': mb, 'cpu': cpu, 'windows': hwnds})
        alive = {a['pid'] for a in out}
        self.times = {p: t for p, t in self.times.items() if p in alive}
        return order_apps(out)

    # -- doing
    def alive(self, pid):
        h = self.open(pid, self.SYNCHRONIZE)
        if not h:
            # ERROR_INVALID_PARAMETER: no such process. Any other (access denied): it is there, not ours to see
            return self.ctypes.get_last_error() != 87
        try:
            return self.kernel32.WaitForSingleObject(h, 0) == 0x102     # WAIT_TIMEOUT: still running
        finally:
            self.kernel32.CloseHandle(h)

    def ask_to_close(self, pid):
        for hwnd in self.windows().get(pid, []):
            self.user32.PostMessageW(hwnd, 0x0010, 0, 0)                 # WM_CLOSE, as Alt+F4

    def end(self, pid):
        """True if it was ended; else why not"""
        h = self.open(pid, self.PROCESS_TERMINATE)
        if not h:
            err = self.ctypes.get_last_error()
            return 'Windows refused (%s)' % ('needs administrator' if err == 5 else 'error %d' % err)
        try:
            if self.kernel32.TerminateProcess(h, 1):
                return True
            err = self.ctypes.get_last_error()
            return 'Windows refused (%s)' % ('needs administrator' if err == 5 else 'error %d' % err)
        finally:
            self.kernel32.CloseHandle(h)

    def minimise(self, pid):
        hwnds = self.windows().get(pid, [])
        for hwnd in hwnds:
            self.user32.ShowWindowAsync(hwnd, 6)                        # SW_MINIMIZE; also when it hangs
        return bool(hwnds)


class DemoApps(object):
    """--demo, the tests and other systems: a few made-up apps"""

    def __init__(self):
        self.list = [
            {'pid': 4120, 'name': 'Grand Theft Auto V', 'exe': 'GTA5.exe', 'front': True, 'hung': True,
             'can_end': True, 'mb': 6120, 'cpu': 2},
            {'pid': 3310, 'name': 'Discord', 'exe': 'Discord.exe', 'front': False, 'hung': False, 'can_end': True,
             'mb': 512, 'cpu': 1},
            {'pid': 2004, 'name': 'Vivaldi', 'exe': 'vivaldi.exe', 'front': False, 'hung': False, 'can_end': True,
             'mb': 1834, 'cpu': 4},
            {'pid': 5550, 'name': 'Steam', 'exe': 'steam.exe', 'front': False, 'hung': False, 'can_end': True,
             'mb': 402, 'cpu': 0},
            {'pid': 7712, 'name': 'Escape from Tarkov', 'exe': 'EscapeFromTarkov.exe', 'front': False, 'hung': False,
             'can_end': False, 'mb': 11240, 'cpu': 18},
            {'pid': 6400, 'name': 'Spotify', 'exe': 'Spotify.exe', 'front': False, 'hung': False, 'can_end': True,
             'mb': 296, 'cpu': 1},
            {'pid': 8008, 'name': 'Notepad', 'exe': 'notepad.exe', 'front': False, 'hung': False, 'can_end': True,
             'mb': 24, 'cpu': 0},
        ]
        self.closes = True          # the apps close when asked (the tests set it to False)
        self.done = []

    def apps(self, now=None):
        return order_apps([dict(a) for a in self.list])

    def alive(self, pid):
        return any(a['pid'] == pid for a in self.list)

    def ask_to_close(self, pid):
        self.done.append(('close', pid))
        if self.closes:
            self.list = [a for a in self.list if a['pid'] != pid]

    def end(self, pid):
        self.done.append(('end', pid))
        a = [x for x in self.list if x['pid'] == pid]
        if a and not a[0]['can_end']:
            return 'Windows refused (needs administrator)'
        self.list = [x for x in self.list if x['pid'] != pid]
        return True

    def minimise(self, pid):
        self.done.append(('min', pid))
        return self.alive(pid)


class Tasks(object):
    """what the Tasks screen shows, and its buttons"""

    def __init__(self, out, backend=None, clock=time.time, wait=CLOSE_WAIT):
        self.out = out
        if backend is None:
            try:
                backend = WindowsApps() if IS_WINDOWS else DemoApps()
            except Exception as e:
                out.note('tasks: not available (%r)' % (e,))
                backend = DemoApps()
        self.backend = backend
        self.clock = clock
        self.wait = wait
        self.changed = None
        self.list = []
        self.looked = -1e9
        self.message = ''
        self.lock = threading.Lock()

    def refresh(self, now=None, force=False):
        now = self.clock() if now is None else now
        if force or now - self.looked >= REFRESH:
            self.looked = now
            try:
                got = self.backend.apps(now)
            except Exception as e:
                self.out.note('tasks: %r' % (e,))
                got = self.list
            with self.lock:
                self.list = got

    def lines(self, now=None):
        self.refresh(now)
        with self.lock:
            return {'K': tasks_line(self.list, self.message)}

    def name(self, pid):
        with self.lock:
            a = [x for x in self.list if x['pid'] == pid]
        return a[0]['name'] if a else 'pid %d' % pid

    def say(self, text):
        self.message = text
        self.out.event('Tasks: %s' % text)
        self.looked = -1e9
        if self.changed is not None:
            self.changed.set()

    def command(self, n, pid):
        """1: end it (asked first, then by force), 2: minimise it"""
        if pid is None or pid <= 4:
            return
        name = self.name(pid)
        if n == 2:
            ok = self.backend.minimise(pid)
            self.say(('%s minimised' % name) if ok else ('%s has no window to minimise' % name))
        elif n == 1:
            self.say('Closing %s...' % name)
            threading.Thread(target=self.end, args=(pid, name), name='tasks end', daemon=True).start()

    def end(self, pid, name):
        try:
            self.backend.ask_to_close(pid)
            stop = self.clock() + self.wait
            while True:
                if not self.backend.alive(pid):
                    self.say('%s closed' % name)
                    return
                if self.clock() >= stop:
                    break
                time.sleep(0.2)
            got = self.backend.end(pid)
            if got is True:
                self.say('%s ended' % name)
            else:
                self.say('%s: %s' % (name, got))
        except Exception as e:
            self.say('%s: could not end it (%s)' % (name, e.__class__.__name__))
