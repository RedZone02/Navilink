"""
NaviLink PC (2.6, 2.7) - Tasks: what runs on the PC, on the Navigon, as Task Manager shows it, to end the
app that is stuck (a black or white screen that Alt+Tab does not get away from) or a process that uses the
PC when it should not.

Two lists, as Task Manager's "Processes" has them:
  - Apps: those with a window. An app is all of its processes (Vivaldi, Discord, Steam run as many): the
    one with the window, and every process it started (unless that has a window of its own: a game started
    by Steam is an app of its own).
  - Background: every other process, by its file (all its copies are one).
Memory is the private working set (Task Manager's "Memory" column); CPU the share of the whole PC in the
last two seconds. Windows' own processes, those of other users and those that run as administrator are
marked: NaviLink does not run as administrator and cannot (and will not) end them.

To the Navigon, only while it shows Tasks:
  2.7 (hello ts=2): "K <n>|<message>|<cpu> <used> <total> <list> <sort> <count>|<pid>:<flags>:<MB>:<cpu>:
      <processes>:<name>|..." cpu in tenths of a percent (the PC's, then each one's), used/total the PC's
      memory in MB; list 0 apps, 1 background; sort 0 memory, 1 CPU; count: how many the list has in all
      (the line has the first n). flags: f in front, h not responding, x NaviLink may not end it, w one of
      Windows' own.
  2.6 (ts=1): "K <n>|<message>|<pid>:<flags>:<MB>:<cpu>:<name>|..." the apps, cpu in percent.
From the Navigon: "C ts 1 <pid>" end it (an app is asked to close first, as Alt+F4, and ended with all its
processes after 3 s), "C ts 2 <pid>" minimise its windows, "C ts 3 <list + 2 * sort>" which list.
"""
import os
import threading
import time

from .common import IS_WINDOWS
from .gamemode import ascii_text

TASKS_SCREEN = 12               # the Navigon's Tasks screen
APPS_MAX = 12                   # 2.6's line
LIST_MAX = 15                   # 2.7's line: three pages of five
LINE_MAX = 980                  # 2.7's Navigon takes lines of 1023
REFRESH = 2.0                   # seconds between two looks
CLOSE_WAIT = 3.0                # seconds the app has to close by itself before it is ended
SHELL = {'explorer.exe', 'shellexperiencehost.exe', 'startmenuexperiencehost.exe', 'searchhost.exe',
         'searchapp.exe', 'lockapp.exe', 'textinputhost.exe', 'applicationframehost.exe', 'systemsettingsbroker.exe',
         'widgets.exe', 'gamebar.exe', 'gamebarftserver.exe', 'nvidia overlay.exe', 'dwm.exe', 'csrss.exe',
         'winlogon.exe', 'logonui.exe', 'navilink.exe'}
# Windows' own: never ended from the Navigon, even where Windows would let NaviLink (ending them logs you
# out, blanks the screen or stops the PC)
WINDOWS_OWN = SHELL - {'navilink.exe'} | {
    'system', 'registry', 'memory compression', 'secure system', 'system idle process', 'smss.exe',
    'wininit.exe', 'services.exe', 'lsass.exe', 'lsaiso.exe', 'svchost.exe', 'fontdrvhost.exe', 'sihost.exe',
    'ctfmon.exe', 'taskhostw.exe', 'runtimebroker.exe', 'dllhost.exe', 'conhost.exe', 'audiodg.exe',
    'spoolsv.exe', 'wudfhost.exe', 'userinit.exe', 'smartscreen.exe', 'securityhealthsystray.exe',
    'securityhealthservice.exe', 'msmpeng.exe', 'nissrv.exe', 'searchindexer.exe', 'wmiprvse.exe',
    'dashost.exe', 'crossdeviceresume.exe', 'phoneexperiencehost.exe', 'useroobebroker.exe', 'rundll32.exe'}
LISTS = ('apps', 'background')
SORTS = ('memory', 'cpu')


def clean_name(name, size):
    return ascii_text(name or '?', size).replace('|', ' ').replace(':', ' ').strip() or '?'


def flags_of(a):
    f = ('f' if a.get('front') else '') + ('h' if a.get('hung') else '') + \
        ('' if a.get('can_end', True) else 'x') + ('w' if a.get('windows_own') else '')
    return f or '-'


def tasks_line(apps, message=''):
    """2.6's line: the apps; apps: [{'pid', 'name', 'front', 'hung', 'can_end', 'mb', 'cpu' (tenths)}]"""
    parts = []
    room = 590 - len(message)
    for a in apps[:APPS_MAX]:
        part = '%d:%s:%d:%d:%s' % (a['pid'], flags_of(a).replace('w', '') or '-', a.get('mb', -1),
                                   int(round(a.get('cpu', 0) / 10.0)), clean_name(a.get('name'), 24))
        if room - len(part) - 1 < 0:
            break
        room -= len(part) + 1
        parts.append(part)
    msg = ascii_text(message, 60).replace('|', ' ')
    return 'K %d|%s|%s' % (len(parts), msg, '|'.join(parts))


def tasks_line2(snap, view, message=''):
    """2.7's line: snap {'apps', 'background', 'cpu', 'used', 'total'}; view (list, sort)"""
    which, sort = view
    items = order(snap.get(LISTS[which]) or [], sort, apps=which == 0)
    msg = ascii_text(message, 60).replace('|', ' ')
    head = '%d %d %d %d %d %d' % (snap.get('cpu', 0), snap.get('used', 0), snap.get('total', 0), which, sort,
                                  len(items))
    room = LINE_MAX - len(msg) - len(head) - 12
    parts = []
    for a in items[:LIST_MAX]:
        part = '%d:%s:%d:%d:%d:%s' % (a['pid'], flags_of(a), a.get('mb', -1), min(a.get('cpu', 0), 1000),
                                      min(a.get('count', 1), 999), clean_name(a.get('name'), 26))
        if room - len(part) - 1 < 0:
            break
        room -= len(part) + 1
        parts.append(part)
    return 'K %d|%s|%s|%s' % (len(parts), msg, head, '|'.join(parts))


def order(items, sort, apps=True):
    """apps: those not responding first; then the most memory (sort 0) or CPU (1) first, then by name"""
    key = 'cpu' if sort == 1 else 'mb'
    return sorted(items, key=lambda a: (apps and not a.get('hung'), -a.get(key, 0), -a.get('mb', 0),
                                        (a.get('name') or '').lower()))


def order_apps(apps):
    """2.6: the one in front first, those not responding next, then by name"""
    return sorted(apps, key=lambda a: (not a.get('front'), not a.get('hung'), (a.get('name') or '').lower()))


# ---- what Task Manager does, without Windows (so it can be tested) --------------------------------------

class CpuMeter(object):
    """CPU in tenths of a percent of the whole PC, from the processes' CPU times (100 ns units)"""

    def __init__(self, cpus):
        self.cpus = max(1, cpus)
        self.seen = {}              # (pid, created) -> (cpu time, when)

    def take(self, procs, now):
        """sets p['cpu'] of every process; procs: {pid: {'created', 'time', ...}}"""
        seen = {}
        for pid, p in procs.items():
            key = (pid, p.get('created', 0))
            before = self.seen.get(key)
            seen[key] = (p.get('time', 0), now)
            cpu = 0
            if before and now > before[1]:
                used = max(0, p.get('time', 0) - before[0]) / 1e7
                cpu = int(round(used / (now - before[1]) / self.cpus * 1000))
            p['cpu'] = min(cpu, 1000)
        self.seen = seen


def parent_of(procs, pid):
    """the process that started this one, if it is still there (a pid used again by a newer one is not)"""
    p = procs.get(pid)
    if p is None:
        return None
    par = p.get('parent')
    q = procs.get(par)
    if q is None or par == pid or q.get('created', 0) > p.get('created', 0):
        return None
    return par


def group(procs, windows, me=None):
    """
    procs {pid: {'name' (file), 'parent', 'created', 'mb', 'cpu', 'session'}}, windows {pid: [...]}: the
    processes with windows. Returns (apps, background): [{'pid' (the first of them), 'pids', 'exe', 'mb',
    'cpu', 'count', 'windows' (the pids with windows)}].
    """
    def low(pid):
        return (procs[pid].get('name') or '').lower()

    def root_of(pid):
        # the first of its copies: Vivaldi's tabs are vivaldi.exe started by vivaldi.exe
        seen = 0
        while seen < 64:
            par = parent_of(procs, pid)
            if par is None or low(par) != low(pid):
                return pid
            pid = par
            seen += 1
        return pid

    skip = {0, 4}
    if me is not None:
        skip.add(me)
    app_root = {}
    for pid in windows:
        if pid in procs and pid not in skip and low(pid) not in SHELL:
            app_root[pid] = root_of(pid)
    roots = set(app_root.values())
    owner = {}

    def owner_of(pid):
        # the app that started it (or started what started it ...), else None
        chain = []
        cur = pid
        found = None
        while cur is not None and len(chain) < 64:
            if cur in owner:
                found = owner[cur]
                break
            if cur in roots:
                found = cur
                break
            chain.append(cur)
            cur = parent_of(procs, cur)
        for c in chain:
            owner[c] = found
        return found

    apps, bgs, first = {}, {}, {}
    for pid in procs:
        if pid in skip or low(pid) == 'navilink.exe':
            continue
        o = owner_of(pid)
        if o is not None:
            g = apps.setdefault(o, {'pid': o, 'pids': [], 'exe': procs[o].get('name', ''), 'mb': 0, 'cpu': 0,
                                    'windows': []})
        else:
            # every copy of the same file is one (Task Manager's "Service Host" x 71 is one line here)
            r = first.setdefault(low(pid), pid)
            if procs[pid].get('created', 0) < procs[r].get('created', 0):
                g = bgs.pop(r, None)
                r = first[low(pid)] = pid
                if g is not None:
                    g['pid'], g['exe'], g['session'] = pid, procs[pid].get('name', ''), procs[pid].get('session', 1)
                    bgs[pid] = g
            g = bgs.setdefault(r, {'pid': r, 'pids': [], 'exe': procs[r].get('name', ''), 'mb': 0, 'cpu': 0,
                                   'windows': [], 'session': procs[r].get('session', 1)})
        g['pids'].append(pid)
        g['mb'] += max(0, procs[pid].get('mb', 0))
        g['cpu'] += procs[pid].get('cpu', 0)
        if pid in windows:
            g['windows'].append(pid)
    for g in list(apps.values()) + list(bgs.values()):
        g['count'] = len(g['pids'])
        g['cpu'] = min(g['cpu'], 1000)
        # the first of them first (ended first)
        g['pids'].sort(key=lambda p: (p != g['pid'], procs[p].get('created', 0)))
    return list(apps.values()), list(bgs.values())


def is_windows_own(g):
    return (g.get('exe') or '').lower() in WINDOWS_OWN or g.get('session', 1) == 0 or g['pid'] in (0, 4)


# ---- Windows ------------------------------------------------------------------------------------

class WindowsApps(object):
    """what runs, and ending or minimising it (ctypes; no administrator)"""

    PROCESS_TERMINATE = 0x0001
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    SYNCHRONIZE = 0x00100000

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        self.wt = wintypes
        self.user32 = ctypes.WinDLL('user32', use_last_error=True)
        self.kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        self.ntdll = ctypes.WinDLL('ntdll')
        try:
            self.dwm = ctypes.windll.dwmapi
        except Exception:
            self.dwm = None
        self.version = ctypes.windll.version
        self.names = {}             # exe path -> its name ("Grand Theft Auto V")
        self.meter = CpuMeter(os.cpu_count() or 1)
        self.pc_times = None
        self.me = os.getpid()
        self.buf = ctypes.create_string_buffer(1 << 20)
        self.groups = {}            # root pid -> its group, from the last look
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
        k.GetSystemTimes.argtypes = [ctypes.POINTER(wintypes.FILETIME)] * 3
        self.ntdll.NtQuerySystemInformation.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                                                        ctypes.POINTER(ctypes.c_ulong)]
        self.ntdll.NtQuerySystemInformation.restype = ctypes.c_ulong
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

        class UnicodeString(ctypes.Structure):
            _fields_ = [('Length', ctypes.c_ushort), ('MaximumLength', ctypes.c_ushort),
                        ('Buffer', ctypes.c_void_p)]

        class ProcessInfo(ctypes.Structure):        # SYSTEM_PROCESS_INFORMATION, its first part
            _fields_ = [('NextEntryOffset', ctypes.c_ulong), ('NumberOfThreads', ctypes.c_ulong),
                        ('WorkingSetPrivateSize', ctypes.c_longlong), ('HardFaultCount', ctypes.c_ulong),
                        ('NumberOfThreadsHighWatermark', ctypes.c_ulong), ('CycleTime', ctypes.c_ulonglong),
                        ('CreateTime', ctypes.c_longlong), ('UserTime', ctypes.c_longlong),
                        ('KernelTime', ctypes.c_longlong), ('ImageName', UnicodeString),
                        ('BasePriority', ctypes.c_long), ('UniqueProcessId', ctypes.c_void_p),
                        ('InheritedFromUniqueProcessId', ctypes.c_void_p), ('HandleCount', ctypes.c_ulong),
                        ('SessionId', ctypes.c_ulong)]
        self.ProcessInfo = ProcessInfo

        class MemoryStatus(ctypes.Structure):
            _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ('ullTotalPhys', 'ullAvailPhys', 'ullTotalPageFile',
                                                          'ullAvailPageFile', 'ullTotalVirtual', 'ullAvailVirtual',
                                                          'ullAvailExtendedVirtual')]
        self.MemoryStatus = MemoryStatus

    # -- looking: the processes
    def processes(self):
        """{pid: {'name', 'parent', 'created', 'time', 'mb', 'session'}}: every process, as Task Manager
        reads them (one call, which needs no administrator, also for those of Windows)"""
        ct = self.ctypes
        need = ct.c_ulong(0)
        for _ in range(6):
            status = self.ntdll.NtQuerySystemInformation(5, self.buf, len(self.buf), ct.byref(need))
            if status == 0:
                break
            if status == 0xC0000004:                # STATUS_INFO_LENGTH_MISMATCH: a bigger buffer
                self.buf = ct.create_string_buffer(max(need.value + (64 << 10), len(self.buf) * 2))
                continue
            raise OSError('NtQuerySystemInformation: 0x%08X' % status)
        else:
            raise OSError('NtQuerySystemInformation: the list keeps growing')
        procs = {}
        off = 0
        base = ct.addressof(self.buf)
        size = len(self.buf)
        while off + ct.sizeof(self.ProcessInfo) <= size:
            p = self.ProcessInfo.from_buffer(self.buf, off)
            pid = p.UniqueProcessId or 0
            if p.ImageName.Buffer and p.ImageName.Length and \
                    base <= p.ImageName.Buffer < base + size:
                name = ct.wstring_at(p.ImageName.Buffer, p.ImageName.Length // 2)
            else:
                name = 'System Idle Process' if pid == 0 else 'System'
            procs[pid] = {'name': name, 'parent': p.InheritedFromUniqueProcessId or 0, 'created': p.CreateTime,
                          'time': p.UserTime + p.KernelTime, 'mb': int(p.WorkingSetPrivateSize // (1 << 20)),
                          'session': p.SessionId}
            if not p.NextEntryOffset:
                break
            off += p.NextEntryOffset
        return procs

    def pc_usage(self):
        """(CPU in tenths of a percent, memory used MB, memory MB) of the whole PC"""
        ct, wt = self.ctypes, self.wt
        t = [wt.FILETIME() for _ in range(3)]
        cpu = 0
        if self.kernel32.GetSystemTimes(*[ct.byref(x) for x in t]):
            idle, kernel, user = [(x.dwHighDateTime << 32) | x.dwLowDateTime for x in t]
            before = self.pc_times
            self.pc_times = (idle, kernel + user)
            if before and self.pc_times[1] > before[1]:
                total = self.pc_times[1] - before[1]
                cpu = int(round(1000.0 * max(0, total - (idle - before[0])) / total))
        m = self.MemoryStatus()
        m.dwLength = ct.sizeof(m)
        used = total_mb = 0
        if self.kernel32.GlobalMemoryStatusEx(ct.byref(m)):
            total_mb = int(m.ullTotalPhys // (1 << 20))
            used = total_mb - int(m.ullAvailPhys // (1 << 20))
        return min(max(cpu, 0), 1000), used, total_mb

    # -- looking: the windows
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

    def name_of(self, exe, fallback):
        """the app's own name (its file's description), else the file's name"""
        if not exe:
            return os.path.splitext(fallback)[0] if fallback.lower().endswith('.exe') else fallback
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
            name = os.path.splitext(os.path.basename(exe))[0]
        self.names[exe] = name
        return name

    def can_end(self, pid):
        h = self.open(pid, self.PROCESS_TERMINATE)
        if h:
            self.kernel32.CloseHandle(h)
            return True
        return False

    def finish(self, g, shown):
        """name, and whether it may be ended: only for those the Navigon will show (it opens each process)"""
        if not shown:
            g.setdefault('name', os.path.splitext(g['exe'])[0] if g['exe'].lower().endswith('.exe') else g['exe'])
            g.setdefault('can_end', True)
            return
        g['windows_own'] = is_windows_own(g)
        g['name'] = self.name_of(self.exe_of(g['pid']), g['exe'])
        g['can_end'] = not g['windows_own'] and self.can_end(g['pid'])

    def snapshot(self, now=None, view=(0, 0)):
        now = time.time() if now is None else now
        procs = self.processes()
        self.meter.take(procs, now)
        wins = self.windows()
        apps, bgs = group(procs, wins, self.me)
        front = self.user32.GetForegroundWindow()
        for a in apps:
            hwnds = [h for p in a['windows'] for h in wins.get(p, [])]
            a['hwnds'] = hwnds
            a['front'] = any(h == front for h in hwnds)
            a['hung'] = any(self.user32.IsHungAppWindow(h) for h in hwnds)
        for which, items in enumerate((apps, bgs)):
            top = order(items, view[1], apps=which == 0)
            for i, g in enumerate(top):
                self.finish(g, which == 0 or (which == view[0] and i < LIST_MAX))
        cpu, used, total = self.pc_usage()
        self.groups = {g['pid']: g for g in apps + bgs}
        return {'apps': apps, 'background': bgs, 'cpu': cpu, 'used': used, 'total': total}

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

    def ask_to_close(self, g):
        """True if it has windows to ask"""
        hwnds = self.windows()
        asked = False
        for pid in g.get('windows') or []:
            for hwnd in hwnds.get(pid, []):
                self.user32.PostMessageW(hwnd, 0x0010, 0, 0)             # WM_CLOSE, as Alt+F4
                asked = True
        return asked

    def end_one(self, pid):
        h = self.open(pid, self.PROCESS_TERMINATE)
        if not h:
            return self.ctypes.get_last_error()
        try:
            return 0 if self.kernel32.TerminateProcess(h, 1) else self.ctypes.get_last_error()
        finally:
            self.kernel32.CloseHandle(h)

    def end(self, g):
        """True if it was ended (all of its processes that are still there); else why not"""
        if is_windows_own(g):
            return "it is part of Windows"
        err = self.end_one(g['pid'])
        if err and err != 87:
            return 'Windows refused (%s)' % ('needs administrator' if err == 5 else 'error %d' % err)
        for pid in g.get('pids', [])[1:]:
            self.end_one(pid)                   # some may have ended with the first
        return True

    def minimise(self, g):
        hwnds = self.windows()
        done = False
        for pid in g.get('windows') or []:
            for hwnd in hwnds.get(pid, []):
                self.user32.ShowWindowAsync(hwnd, 6)                    # SW_MINIMIZE; also when it hangs
                done = True
        return done


class DemoApps(object):
    """--demo, the tests and other systems: made-up apps and processes"""

    def __init__(self):
        def app(pid, name, exe, mb, cpu, count=1, front=False, hung=False, can_end=True):
            return {'pid': pid, 'name': name, 'exe': exe, 'front': front, 'hung': hung, 'can_end': can_end,
                    'mb': mb, 'cpu': cpu, 'count': count, 'windows': [pid], 'pids': list(range(pid, pid + count))}
        self.list = [
            app(4120, 'Grand Theft Auto V', 'GTA5.exe', 6120, 21, 1, front=True, hung=True),
            app(3310, 'Discord', 'Discord.exe', 512, 8, 6),
            app(2004, 'Vivaldi', 'vivaldi.exe', 1634, 43, 14),
            app(5550, 'Steam', 'steam.exe', 402, 2, 5),
            app(7712, 'Escape from Tarkov', 'EscapeFromTarkov.exe', 11240, 182, 1, can_end=False),
            app(6400, 'Spotify', 'Spotify.exe', 296, 6, 4),
            app(8008, 'Notepad', 'notepad.exe', 24, 0),
        ]
        self.background = [
            dict(app(9120, 'svchost', 'svchost.exe', 640, 12, 71, can_end=False), windows=[], windows_own=True),
            dict(app(9300, 'XMRig miner', 'xmrig.exe', 2480, 874, 1), windows=[]),
            dict(app(9400, 'Antimalware Service Executable', 'MsMpEng.exe', 310, 9, 1, can_end=False),
                 windows=[], windows_own=True),
            dict(app(9500, 'NVIDIA Container', 'nvcontainer.exe', 88, 3, 3), windows=[]),
            dict(app(9600, 'Steam Client WebHelper', 'steamwebhelper.exe', 120, 1, 2), windows=[]),
        ]
        self.closes = True          # the apps close when asked (the tests set it to False)
        self.done = []

    def snapshot(self, now=None, view=(0, 0)):
        return {'apps': [dict(a) for a in self.list], 'background': [dict(a) for a in self.background],
                'cpu': 354, 'used': 21800, 'total': 32691}

    def find(self, pid):
        return [x for x in self.list + self.background if x['pid'] == pid]

    def alive(self, pid):
        return bool(self.find(pid))

    def ask_to_close(self, g):
        if not g.get('windows'):
            return False
        self.done.append(('close', g['pid']))
        if self.closes:
            self.list = [a for a in self.list if a['pid'] != g['pid']]
        return True

    def end(self, g):
        self.done.append(('end', g['pid']))
        a = self.find(g['pid'])
        if a and a[0].get('windows_own'):
            return 'it is part of Windows'
        if a and not a[0]['can_end']:
            return 'Windows refused (needs administrator)'
        self.list = [x for x in self.list if x['pid'] != g['pid']]
        self.background = [x for x in self.background if x['pid'] != g['pid']]
        return True

    def minimise(self, g):
        self.done.append(('min', g['pid']))
        return bool(g.get('windows')) and self.alive(g['pid'])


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
        self.snap = {'apps': [], 'background': [], 'cpu': 0, 'used': 0, 'total': 0}
        self.looked = -1e9
        self.message = ''
        self.form = 2               # the line the Navigon takes: 1 (2.6) or 2 (2.7)
        self.view = (0, 0)          # (list, sort) the Navigon shows
        self.lock = threading.Lock()

    @property
    def list(self):
        with self.lock:
            return order_apps(self.snap['apps'])

    def refresh(self, now=None, force=False):
        now = self.clock() if now is None else now
        if force or now - self.looked >= REFRESH:
            self.looked = now
            try:
                got = self.backend.snapshot(now, self.view)
            except Exception as e:
                self.out.note('tasks: %r' % (e,))
                got = None
            if got is not None:
                with self.lock:
                    self.snap = got

    def lines(self, now=None):
        self.refresh(now)
        with self.lock:
            if self.form == 1:
                return {'K': tasks_line(order_apps(self.snap['apps']), self.message)}
            return {'K': tasks_line2(self.snap, self.view, self.message)}

    def find(self, pid):
        with self.lock:
            a = [x for x in self.snap['apps'] + self.snap['background'] if x['pid'] == pid]
        return a[0] if a else None

    def say(self, text):
        self.message = text
        self.out.event('Tasks: %s' % text)
        self.looked = -1e9
        if self.changed is not None:
            self.changed.set()

    def command(self, n, pid):
        """1: end it (asked first, then by force), 2: minimise it, 3: which list (pid: list + 2 * sort)"""
        if pid is None:
            return
        if n == 3:
            if 0 <= pid <= 3:
                self.view = (pid % 2, pid // 2)
                self.looked = -1e9
                if self.changed is not None:
                    self.changed.set()
            return
        if pid <= 4:
            return
        g = self.find(pid)
        if g is None:
            return
        name = g.get('name') or 'pid %d' % pid
        if n == 2:
            ok = self.backend.minimise(g)
            self.say(('%s minimised' % name) if ok else ('%s has no window to minimise' % name))
        elif n == 1:
            if g.get('windows_own'):
                self.say('%s is part of Windows: not ended' % name)
                return
            self.say('Closing %s...' % name)
            threading.Thread(target=self.end, args=(g, name), name='tasks end', daemon=True).start()

    def end(self, g, name):
        try:
            if self.backend.ask_to_close(g):
                stop = self.clock() + self.wait
                while True:
                    if not self.backend.alive(g['pid']):
                        self.say('%s closed' % name)
                        return
                    if self.clock() >= stop:
                        break
                    time.sleep(0.2)
            got = self.backend.end(g)
            if got is True:
                self.say('%s ended' % name)
            else:
                self.say('%s: %s' % (name, got))
        except Exception as e:
            self.say('%s: could not end it (%s)' % (name, e.__class__.__name__))
