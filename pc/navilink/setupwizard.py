"""
NaviLink - the installer's own window, and its helpers.

NaviLink-Setup.exe (made with NSIS from installer/navilink.nsi, with all
of NaviLink inside) installs the files, Python's packages, the shortcuts
and the uninstaller, and calls this program for:

  --stop               a running NaviLink quits (exit code 1: it did not)
  --bring-settings DIR settings, buttons, Discord permission of an older
                       NaviLink (the pc folder of 1.6 and before) into DIR
  --restore-navigon    (uninstalling) puts the Navigon back as it was, if
                       it is plugged in as a drive and the person agrees
  --after-install      the window: NaviLink onto the Navigon, the driver,
                       then NaviLink starts

Without these, the window installs from a folder of its own ("payload";
used by a NaviLink-Setup.exe made with PyInstaller, and by the tests). Installs for the person who runs it, without
administrator rights:

  %LOCALAPPDATA%\\Programs\\NaviLink\\
      NaviLink.exe, navilink.ico, README.txt, navigon\\ManualReader.exe,
      Uninstall NaviLink.exe (this program again)
  Start menu (and desktop) shortcut, "Start with Windows" if wanted,
  an entry in Settings > Apps for removing it.

Settings, buttons and the Discord permission are never overwritten; those
of an older NaviLink (the pc folder of 1.6 and before) are brought along.
Then it copies NaviLink to the Navigon and helps with the driver.

  NaviLink-Setup.exe               the installer
  NaviLink-Setup.exe --uninstall   removing it (what "Uninstall" runs)
For tests: --payload DIR  --dir DIR  --no-system  --navigon DIR  --usb STATE
"""
import glob
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time

from . import main as nl

APP = 'NaviLink'
EXE = 'NaviLink.exe'
UNINSTALLER = 'Uninstall NaviLink.exe'
INSTANCE_PORT = 6285
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
UNINSTALL_KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\NaviLink'
NO_WINDOW = 0x08000000
# what the user made: never replaced by an installation
USER_FILES = ('navilink_settings.txt', 'navilink_buttons.txt', 'navilink_discord_token.json')
# the program: replaced by every installation (and removed by the uninstaller)
PROGRAM_FILES = (EXE, 'navilink.ico', 'README.txt', os.path.join('navigon', 'ManualReader.exe'))
NAVIGON_DIR = 'ManualReader'
NAVIGON_EXE = 'ManualReader.exe'
NAVIGON_OLD = 'ManualReader_old.exe'
NAVILINK_MARK = 'navilink_log'.encode('utf-16-le')      # in NaviLink's ManualReader.exe, not in Navigon's


# ---------------------------------------------------------------------------
# where things are
# ---------------------------------------------------------------------------

def frozen():
    return bool(getattr(sys, 'frozen', False))


def payload_dir(argv):
    """the files that get installed"""
    for i, a in enumerate(argv):
        if a == '--payload' and i + 1 < len(argv):
            return os.path.abspath(argv[i + 1])
    if frozen():
        return os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(sys.executable)), 'payload')
    return os.path.join(nl.HERE, 'payload')


def default_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), '.local', 'share')
    return os.path.join(base, 'Programs', APP)


def arg_value(argv, name, default=None):
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
    return default


# ---------------------------------------------------------------------------
# a NaviLink that is running
# ---------------------------------------------------------------------------

def running():
    """True when a NaviLink app holds its "only one copy" port"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if nl.IS_WINDOWS and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif not nl.IS_WINDOWS:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('127.0.0.1', INSTANCE_PORT))
        return False
    except OSError:
        try:
            socket.create_connection(('127.0.0.1', INSTANCE_PORT), timeout=1).close()
            return True
        except OSError:
            return False        # someone else's port
    finally:
        s.close()


def stop_running(wait=10.0):
    """asks a running NaviLink to quit (1.6.1 and newer understand it); True when none runs any more"""
    if not running():
        return True
    try:
        c = socket.create_connection(('127.0.0.1', INSTANCE_PORT), timeout=2)
        c.sendall(b'quit\n')
        c.close()
    except OSError:
        pass
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.3)
        if not running():
            time.sleep(0.7)     # the program itself ends a moment after its port
            return True
    return False


# ---------------------------------------------------------------------------
# an older NaviLink (the pc folder, started with Python)
# ---------------------------------------------------------------------------

def run_value():
    if not nl.IS_WINDOWS:
        return ''
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, APP)[0] or ''
    except OSError:
        return ''


def split_command(cmd):
    """a Windows command line into its parts (quotes as Windows uses them)"""
    parts, cur, quoted, had = [], '', False, False
    for ch in cmd:
        if ch == '"':
            quoted = not quoted
            had = True
        elif ch in ' \t' and not quoted:
            if cur or had:
                parts.append(cur)
            cur, had = '', False
        else:
            cur += ch
    if cur or had:
        parts.append(cur)
    return parts


def old_folders(run_cmd, setup_path):
    """folders that may hold the settings of an older NaviLink, most likely first"""
    found = []
    for part in split_command(run_cmd or ''):
        if part.lower().endswith(('navilink.pyw', 'navilink.exe', 'navilink_tray.py')):   # .py: before 1.7.1
            found.append(os.path.dirname(part))
    if setup_path:
        here = os.path.dirname(os.path.abspath(setup_path))
        found += [here, os.path.dirname(here)]
    out = []
    for f in found:
        f = os.path.normpath(f)
        if f and f not in out and os.path.isfile(os.path.join(f, 'navilink_settings.txt')):
            out.append(f)
    return out


def bring_settings(src, dst, log):
    """copies the user's own files from an older NaviLink, where the new folder has none yet"""
    n = 0
    names = set(USER_FILES)
    for pattern in ('navilink_*.txt', 'navilink_*.json'):
        for path in glob.glob(os.path.join(src, pattern)):
            name = os.path.basename(path)
            if 'log' in name or name.endswith('.new'):
                continue
            names.add(name)
    for name in sorted(names):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if os.path.isfile(s) and not os.path.exists(d):
            shutil.copy2(s, d)
            n += 1
    if n:
        log('Brought along from %s: %d file%s (settings, buttons ...)' % (src, n, '' if n == 1 else 's'))
    return n


# ---------------------------------------------------------------------------
# installing
# ---------------------------------------------------------------------------

def copy_program(payload, target, log, setup_exe=None):
    os.makedirs(target, exist_ok=True)
    for name in PROGRAM_FILES:
        src = os.path.join(payload, name)
        if not os.path.isfile(src):
            if name == EXE:
                raise RuntimeError('%s is missing from the installer' % EXE)
            continue
        dst = os.path.join(target, name)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + '.new'
        shutil.copy2(src, tmp)
        try:
            os.replace(tmp, dst)
        except PermissionError:
            os.remove(tmp)
            raise RuntimeError('%s is in use. Quit NaviLink (right-click its icon > Quit) and try again.'
                               % dst)
        log('Copied %s' % name)
    if setup_exe and os.path.isfile(setup_exe):
        dst = os.path.join(target, UNINSTALLER)
        if os.path.normcase(os.path.abspath(setup_exe)) != os.path.normcase(os.path.abspath(dst)):
            shutil.copy2(setup_exe, dst)
            log('Copied %s' % UNINSTALLER)


def powershell(script, timeout=60):
    return subprocess.check_output(
        ['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script],
        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=timeout,
        creationflags=NO_WINDOW).decode('utf-8', 'replace')


def ps_text(s):
    return "'" + s.replace("'", "''") + "'"


def make_shortcuts(target, desktop, log):
    exe = os.path.join(target, EXE)
    folders = "[Environment]::GetFolderPath('Programs')"
    if desktop:
        folders += ", [Environment]::GetFolderPath('Desktop')"
    script = (
        "$w = New-Object -ComObject WScript.Shell; "
        "foreach ($dir in @(%s)) { "
        "$s = $w.CreateShortcut((Join-Path $dir 'NaviLink.lnk')); "
        "$s.TargetPath = %s; $s.Arguments = ''; $s.WorkingDirectory = %s; "
        "$s.Description = 'NaviLink: the Navigon as a display for this PC'; "
        "$s.IconLocation = %s; $s.Save(); Write-Output (Join-Path $dir 'NaviLink.lnk') }"
    ) % (folders, ps_text(exe), ps_text(target), ps_text(exe + ',0'))
    for line in powershell(script).splitlines():
        if line.strip():
            log('Shortcut: %s' % line.strip())
    if not desktop:
        remove_shortcuts(log, only_desktop=True)


def remove_shortcuts(log, only_desktop=False):
    folders = "[Environment]::GetFolderPath('Desktop')"
    if not only_desktop:
        folders = "[Environment]::GetFolderPath('Programs'), " + folders
    script = ("foreach ($dir in @(%s)) { $p = Join-Path $dir 'NaviLink.lnk'; "
              "if (Test-Path $p) { Remove-Item $p; Write-Output $p } }") % folders
    for line in powershell(script).splitlines():
        if line.strip():
            log('Removed %s' % line.strip())


def set_autostart(target, on, log):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, '"%s" --hidden' % os.path.join(target, EXE))
            log('Starts with Windows')
        else:
            try:
                winreg.DeleteValue(k, APP)
                log('No longer starts with Windows')
            except FileNotFoundError:
                pass


def folder_size_kb(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total // 1024


def register_uninstall(target, log):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
        un = os.path.join(target, UNINSTALLER)
        for name, value in (('DisplayName', 'NaviLink'), ('DisplayVersion', nl.VERSION),
                            ('Publisher', 'NaviLink'), ('DisplayIcon', os.path.join(target, EXE)),
                            ('InstallLocation', target), ('UninstallString', '"%s" --uninstall' % un),
                            ('QuietUninstallString', '"%s" --uninstall --quiet' % un)):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        for name, value in (('NoModify', 1), ('NoRepair', 1), ('EstimatedSize', folder_size_kb(target))):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)
    log('Listed under Settings > Apps (for removing it)')


def unregister_uninstall(log):
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
        log('Removed from Settings > Apps')
    except FileNotFoundError:
        pass


def install(payload, target, options, log, system=True, setup_exe=None):
    """options: desktop, autostart (bools); returns the folder settings were brought from, or None"""
    copy_program(payload, target, log, setup_exe)
    brought = None
    for folder in options.get('old_folders') or []:
        if os.path.normcase(folder) != os.path.normcase(target):
            if bring_settings(folder, target, log):
                brought = folder
            break
    if system and nl.IS_WINDOWS:
        try:
            make_shortcuts(target, options.get('desktop', True), log)
        except Exception as e:
            log('The shortcuts could not be made (%s)' % e)
        set_autostart(target, options.get('autostart', False), log)
        register_uninstall(target, log)
    return brought


def uninstall(target, keep_settings, log, system=True):
    if system and nl.IS_WINDOWS:
        if 'navilink' in run_value().lower():
            set_autostart(target, False, log)
        try:
            remove_shortcuts(log)
        except Exception as e:
            log('The shortcuts could not be removed (%s)' % e)
        unregister_uninstall(log)
    names = list(PROGRAM_FILES) + ['navilink_pc_log.txt', 'navilink_pc_log_old.txt']
    if not keep_settings:
        names += [os.path.basename(p) for p in glob.glob(os.path.join(target, 'navilink_*'))]
    for name in names:
        p = os.path.join(target, name)
        if os.path.isfile(p):
            try:
                os.remove(p)
            except OSError as e:
                log('Could not remove %s (%s)' % (name, e))
    try:
        os.rmdir(os.path.join(target, 'navigon'))
    except OSError:
        pass
    log('Removed NaviLink from %s' % target + (' (your settings and buttons are still there)'
                                              if keep_settings else ''))


def remove_later(target):
    """the uninstaller cannot delete itself while it runs: a hidden command does it a moment later"""
    un = os.path.join(target, UNINSTALLER)
    cmd = ('ping -n 3 127.0.0.1 >nul & del /f /q "%s" & rmdir "%s"' % (un, target))
    subprocess.Popen(['cmd', '/c', cmd], creationflags=NO_WINDOW, close_fds=True, cwd=os.environ.get('TEMP'))


# ---------------------------------------------------------------------------
# the Navigon as a drive
# ---------------------------------------------------------------------------

def drive_roots():
    if not nl.IS_WINDOWS:
        return []
    import ctypes
    k = ctypes.windll.kernel32
    mask = k.GetLogicalDrives()
    roots = []
    for i in range(2, 26):                      # C: .. Z:
        if mask & (1 << i):
            root = '%s:\\' % chr(65 + i)
            if k.GetDriveTypeW(root) in (2, 3):  # removable, fixed
                roots.append(root)
    return roots


def find_navigons(roots):
    """folders "ManualReader" with the Navigon's ManualReader.exe in them"""
    found = []
    for root in roots:
        for d in (os.path.join(root, NAVIGON_DIR),):
            try:
                if os.path.isfile(os.path.join(d, NAVIGON_EXE)):
                    found.append(d)
            except OSError:
                pass
    return found


def is_navilink(path):
    try:
        with open(path, 'rb') as f:
            return NAVILINK_MARK in f.read()
    except OSError:
        return False


def navigon_state(folder):
    """'navilink' (already there), 'original' (Navigon's own) or 'none'"""
    exe = os.path.join(folder, NAVIGON_EXE)
    if not os.path.isfile(exe):
        return 'none'
    return 'navilink' if is_navilink(exe) else 'original'


def copy_to_navigon(src, folder, log):
    """puts NaviLink on the Navigon; its own ManualReader.exe is kept as ManualReader_old.exe"""
    exe = os.path.join(folder, NAVIGON_EXE)
    old = os.path.join(folder, NAVIGON_OLD)
    if os.path.isfile(exe) and not is_navilink(exe):
        if not os.path.exists(old):
            os.replace(exe, old)
            log("The Navigon's own %s is kept as %s" % (NAVIGON_EXE, NAVIGON_OLD))
    tmp = exe + '.new'
    shutil.copyfile(src, tmp)
    os.replace(tmp, exe)
    log('NaviLink copied to the Navigon (%s)' % folder)


def restore_navigon(folder, log):
    exe = os.path.join(folder, NAVIGON_EXE)
    old = os.path.join(folder, NAVIGON_OLD)
    if os.path.isfile(old) and is_navilink(exe):
        os.remove(exe)
        os.replace(old, exe)
        log("The Navigon has its own %s again" % NAVIGON_EXE)
        return True
    return False


def eject(folder):
    """asks Windows to eject the drive (like "Eject" in Explorer)"""
    drive = os.path.splitdrive(folder)[0]
    if not (nl.IS_WINDOWS and drive):
        return False
    try:
        powershell("(New-Object -ComObject Shell.Application).Namespace(17).ParseName(%s).InvokeVerb('Eject')"
                   % ps_text(drive), timeout=20)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# the Navigon over USB: the driver
# ---------------------------------------------------------------------------

def usb_state(devices, port):
    """
    ('ready', port) the driver works; ('driver', '') NaviLink runs on the Navigon but Windows
    has no driver for it; ('problem', code); ('drive', '') plugged in as a drive; ('none', '')
    """
    if port:
        return 'ready', port
    serial = [d for d in devices if nl.is_serial(d)]
    for d in serial:
        if d['status'].upper() == 'OK':
            return 'ready', ''
    for d in serial:
        if d['problem'] == '28' or not d.get('service'):
            return 'driver', ''
    if serial:
        return 'problem', serial[0]['problem'] or '?'
    if any(nl.is_drive(d) for d in devices):
        return 'drive', ''
    return 'none', ''


def look_usb():
    """the state of the Navigon right now (Windows only)"""
    port = None
    try:
        import serial.tools.list_ports      # noqa: F401
        import serial
        port = nl.find_port(serial)
    except Exception:
        pass
    devices = []
    try:
        devices = nl.SetupApi().snapshot()
    except Exception:
        devices = nl.query_windows_devices() or []
    return usb_state(devices, port)


# ---------------------------------------------------------------------------
# the window
# ---------------------------------------------------------------------------

class Wizard(object):
    STEPS = ('Install', 'Navigon', 'Driver', 'Done')

    def __init__(self, argv):
        import tkinter as tk
        from tkinter import ttk
        from . import ui
        self.tk, self.ttk, self.ui = tk, ttk, ui
        self.argv = argv
        self.uninstalling = '--uninstall' in argv
        self.after = '--after-install' in argv
        self.system = '--no-system' not in argv
        self.payload = payload_dir(argv)
        if self.after:
            # NaviLink is installed already (by NaviLink-Setup.exe): this program is in its folder
            here = nl.HERE
            self.payload = os.path.abspath(arg_value(argv, '--dir', here))
            self.STEPS = ('Navigon', 'Driver', 'Done')
        self.navigon_test = arg_value(argv, '--navigon')
        self.setup_exe = sys.executable if frozen() else None
        if self.uninstalling and frozen():
            self.target = os.path.dirname(os.path.abspath(sys.executable))
        elif self.after:
            self.target = self.payload
        else:
            self.target = os.path.abspath(arg_value(argv, '--dir', default_dir()))
        self.root = tk.Tk()
        self.root.withdraw()
        self.F = ui.apply_theme(self.root)
        self.root.title('NaviLink Setup' if not self.uninstalling else 'Remove NaviLink')
        self.root.geometry('760x560')
        self.root.minsize(700, 520)
        self.root.configure(background=ui.BG)
        self._photo = None
        try:
            from PIL import Image, ImageDraw, ImageTk
            img = Image.new('RGBA', (88, 88), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((0, 0, 87, 87), 20, fill=(45, 108, 223))
            d.rounded_rectangle((16, 22, 71, 58), 6, outline=(255, 255, 255), width=5)
            d.rectangle((38, 58, 49, 66), fill=(255, 255, 255))
            d.rounded_rectangle((26, 66, 61, 72), 3, fill=(255, 255, 255))
            self._photo = ImageTk.PhotoImage(img.resize((44, 44), Image.LANCZOS))
            self.root.iconphoto(True, ImageTk.PhotoImage(img))
        except Exception:
            pass
        try:
            ico = os.path.join(self.payload, 'navilink.ico')
            if nl.IS_WINDOWS and os.path.exists(ico):
                self.root.iconbitmap(default=ico)
        except Exception:
            pass
        self.lines = []
        self.q = queue.Queue()      # from the worker threads: only the window's own thread touches tk
        self.closing = False
        self.page = None
        self.after_ids = []
        self.build_frame()
        if self.uninstalling:
            self.page_remove()
        elif self.after:
            self.page_navigon()
        else:
            self.page_welcome()
        self.root.deiconify()
        ui.dark_title_bar(self.root)
        self.poll()
        self.root.protocol('WM_DELETE_WINDOW', self.close)

    # ---- frame: header with the steps, body, buttons
    def build_frame(self):
        ttk, ui = self.ttk, self.ui
        head = ttk.Frame(self.root, padding=(26, 20, 26, 12))
        head.pack(fill='x')
        if self._photo is not None:
            ttk.Label(head, image=self._photo).pack(side='left', padx=(0, 12))
        names = ttk.Frame(head)
        names.pack(side='left')
        ttk.Label(names, text='NaviLink', style='H1.TLabel').pack(anchor='w')
        ttk.Label(names, text=('Setup, version %s' if not self.uninstalling else 'Removing version %s')
                  % nl.VERSION, style='Muted.TLabel', font=self.F['small']).pack(anchor='w')
        self.steps = self.tk.Canvas(head, height=30, width=360, background=ui.BG, highlightthickness=0, bd=0)
        if not self.uninstalling:
            self.steps.pack(side='right')
        ttk.Frame(self.root, style='Sep.TFrame', height=1).pack(fill='x')
        self.bar = ttk.Frame(self.root, padding=(26, 14, 26, 18))
        self.bar.pack(side='bottom', fill='x')
        ttk.Frame(self.root, style='Sep.TFrame', height=1).pack(side='bottom', fill='x')
        self.body = ttk.Frame(self.root, padding=(30, 22, 30, 10))
        self.body.pack(fill='both', expand=True)

    def show_step(self, n):
        if self.after:
            n -= 1
        c, ui = self.steps, self.ui
        c.delete('all')
        x = 4
        font = self.F['small']
        for i, name in enumerate(self.STEPS):
            done, now = i < n, i == n
            colour = ui.ACCENT if now else (ui.GREEN if done else ui.CARD2)
            c.create_oval(x, 6, x + 18, 24, fill=colour, outline='')
            c.create_text(x + 9, 15, text='\u2713' if done else str(i + 1), fill='#ffffff', font=font)
            c.create_text(x + 24, 15, text=name, anchor='w', fill=ui.TEXT if now else ui.MUTED, font=font)
            x += 24 + 8 * len(name) + 22
        c.configure(width=x)

    def call(self, fn):
        """fn runs in the window's thread (from any thread)"""
        self.q.put(fn)

    def poll(self):
        try:
            while True:
                fn = self.q.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        if not self.closing:
            self.poll_id = self.root.after(80, self.poll)

    def clear(self):
        for a in self.after_ids:
            try:
                self.root.after_cancel(a)
            except Exception:
                pass
        self.after_ids = []
        for w in self.body.winfo_children() + self.bar.winfo_children():
            w.destroy()

    def later(self, ms, fn):
        self.after_ids.append(self.root.after(ms, fn))

    def buttons(self, right=(), left=()):
        ttk = self.ttk
        made = {}
        for text, style, fn in reversed(right):
            b = ttk.Button(self.bar, text=text, style=style, command=fn)
            b.pack(side='right', padx=(8, 0))
            made[text] = b
        for text, style, fn in left:
            b = ttk.Button(self.bar, text=text, style=style, command=fn)
            b.pack(side='left', padx=(0, 8))
            made[text] = b
        return made

    def title(self, text, sub=''):
        ttk = self.ttk
        ttk.Label(self.body, text=text, style='H2.TLabel').pack(anchor='w')
        if sub:
            ttk.Label(self.body, text=sub, style='Muted.TLabel', wraplength=680, justify='left').pack(
                anchor='w', pady=(4, 14))

    def logbox(self, height=9):
        tk, ui = self.tk, self.ui
        o, c = ui.card(self.body, padding=(12, 10, 12, 10))
        o.pack(fill='both', expand=True, pady=(8, 0))
        t = tk.Text(c, height=height, wrap='word', font=self.F['log'], relief='flat', borderwidth=0,
                    background=ui.CARD, foreground=ui.TEXT, highlightthickness=0)
        t.pack(fill='both', expand=True)
        t.tag_configure('bad', foreground=ui.AMBER)
        t.tag_configure('good', foreground='#6fd39b')
        t.configure(state='disabled')
        return t

    def log_to(self, box):
        def log(text, tag=None):
            self.lines.append(text)

            def put():
                try:
                    box.configure(state='normal')
                    box.insert('end', text + '\n', (tag,) if tag else ())
                    box.see('end')
                    box.configure(state='disabled')
                except Exception:
                    pass
            self.call(put)
        return log

    # ---- 1: where, and what
    def page_welcome(self):
        tk, ttk, ui = self.tk, self.ttk, self.ui
        self.clear()
        self.show_step(0)
        self.title('Install NaviLink on this PC',
                   'NaviLink turns a Navigon 40 Premium into a small touch screen for this PC: music, '
                   'Discord, the volume mixer, a focus timer, the clock and weather, your own buttons '
                   'and power buttons. Nothing else needs to be installed for it.')
        o, c = ui.card(self.body, padding=(18, 14, 18, 16))
        o.pack(fill='x')
        ttk.Label(c, text='Install into', style='Card.TLabel').grid(row=0, column=0, sticky='w', padx=(0, 12))
        self.v_dir = tk.StringVar(value=self.target)
        ttk.Entry(c, textvariable=self.v_dir).grid(row=0, column=1, sticky='we')
        ttk.Button(c, text='Change...', style='Small.TButton', command=self.choose_dir).grid(
            row=0, column=2, padx=(8, 0))
        c.columnconfigure(1, weight=1)
        ttk.Label(c, text='Only for you; no administrator rights needed.', style='Card.Faint.TLabel').grid(
            row=1, column=1, sticky='w', pady=(4, 10))
        self.v_desktop = tk.IntVar(value=1)
        self.v_auto = tk.IntVar(value=1 if run_value() or not nl.IS_WINDOWS else 0)
        ttk.Checkbutton(c, text='A shortcut on the desktop (one in the Start menu is always made)',
                        variable=self.v_desktop, style='Card.TCheckbutton').grid(row=2, column=0, columnspan=3,
                                                                                 sticky='w')
        ttk.Checkbutton(c, text='Start NaviLink with Windows (it waits among the hidden icons)',
                        variable=self.v_auto, style='Card.TCheckbutton').grid(row=3, column=0, columnspan=3,
                                                                              sticky='w')
        self.old = old_folders(run_value(), self.setup_exe)
        test_old = arg_value(self.argv, '--old')
        if test_old and os.path.isfile(os.path.join(test_old, 'navilink_settings.txt')):
            self.old.insert(0, test_old)
        if self.old:
            ttk.Label(c, text='Your settings and buttons from the earlier NaviLink (%s) come along.'
                      % self.old[0], style='Card.Muted.TLabel', wraplength=640, justify='left').grid(
                row=4, column=0, columnspan=3, sticky='w', pady=(10, 0))
        if os.path.isfile(os.path.join(self.target, EXE)):
            ttk.Label(c, text='NaviLink is already installed there: it is updated, your settings and '
                      'buttons stay.', style='Card.Muted.TLabel', wraplength=640, justify='left').grid(
                row=5, column=0, columnspan=3, sticky='w', pady=(6, 0))
        missing = not os.path.isfile(os.path.join(self.payload, EXE))
        b = self.buttons(right=[('Cancel', 'TButton', self.close), ('Install', 'Accent.TButton', self.do_install)])
        if missing:
            b['Install'].state(['disabled'])
            ttk.Label(self.body, text='This installer is incomplete (%s is missing in it). Make it again with '
                      'PyInstaller.' % EXE, foreground=ui.RED, wraplength=680).pack(anchor='w', pady=10)

    def choose_dir(self):
        from tkinter import filedialog
        d = filedialog.askdirectory(parent=self.root, initialdir=os.path.dirname(self.v_dir.get()))
        if d:
            d = os.path.normpath(d)
            if os.path.basename(d).lower() != APP.lower():
                d = os.path.join(d, APP)
            self.v_dir.set(d)

    def do_install(self):
        self.target = os.path.abspath(self.v_dir.get().strip() or default_dir())
        options = {'desktop': bool(self.v_desktop.get()), 'autostart': bool(self.v_auto.get()),
                   'old_folders': self.old}
        self.clear()
        self.show_step(0)
        self.title('Installing ...')
        box = self.logbox()
        log = self.log_to(box)
        b = self.buttons(right=[('Next', 'Accent.TButton', self.page_navigon)])
        b['Next'].state(['disabled'])

        def work():
            ok = True
            try:
                if running():
                    log('NaviLink is running: asking it to quit ...')
                    if not stop_running():
                        raise RuntimeError('NaviLink is still running (an older version does not quit when '
                                           'asked). Right-click its icon next to the clock > "Quit NaviLink", '
                                           'then click Try again.')
                install(self.payload, self.target, options, log, self.system, self.setup_exe)
                log('Done.', 'good')
            except Exception as e:
                ok = False
                log(str(e), 'bad')

            def after():
                if ok:
                    b['Next'].state(['!disabled'])
                    b['Next'].focus_set()
                else:
                    b['Next'].configure(text='Try again', command=self.do_install_again)
                    b['Next'].state(['!disabled'])
            self.call(after)
        threading.Thread(target=work, daemon=True).start()

    def do_install_again(self):
        options_dir = self.target
        self.page_welcome()
        self.v_dir.set(options_dir)
        self.do_install()

    # ---- 2: the Navigon program
    def navigon_folders(self):
        if self.navigon_test:
            return [self.navigon_test] if os.path.isdir(self.navigon_test) else []
        return find_navigons(drive_roots())

    def page_navigon(self):
        ttk, ui = self.ttk, self.ui
        self.clear()
        self.show_step(1)
        self.title('NaviLink on the Navigon',
                   'Connect the Navigon to this PC with its USB cable, the normal way: it then shows up as a '
                   'drive. NaviLink goes into its folder ManualReader; the Navigon\'s own program there is '
                   'kept (as ManualReader_old.exe), so that everything can be put back.')
        o, c = ui.card(self.body, padding=(18, 16, 18, 16))
        o.pack(fill='x')
        self.nv_dot = self.tk.Canvas(c, width=14, height=14, background=ui.CARD, highlightthickness=0)
        self.nv_dot.grid(row=0, column=0, sticky='n', pady=(4, 0), padx=(0, 10))
        self.nv_text = ttk.Label(c, text='Looking for the Navigon ...', style='Card.TLabel', font=self.F['bold'])
        self.nv_text.grid(row=0, column=1, sticky='w')
        self.nv_sub = ttk.Label(c, text='', style='Card.Muted.TLabel', wraplength=600, justify='left')
        self.nv_sub.grid(row=1, column=1, sticky='w', pady=(4, 0))
        row = ttk.Frame(c, style='Card.TFrame')
        row.grid(row=2, column=1, sticky='w', pady=(12, 0))
        self.nv_copy = ttk.Button(row, text='Copy NaviLink to the Navigon', style='Accent.TButton',
                                  command=self.do_copy)
        self.nv_copy.pack(side='left')
        ttk.Button(row, text='Choose the folder myself...', command=self.choose_navigon).pack(side='left',
                                                                                                padx=(8, 0))
        self.nv_folder = None
        self.nv_done = False
        self.nv_log = self.log_to(self.logbox(height=5))
        self.buttons(right=[('Next', 'Accent.TButton', self.page_driver)],
                     left=[('Skip this', 'TButton', self.page_driver)] +
                     ([] if not self.after else [('Close', 'TButton', self.close)]))
        self.watch_navigon()

    def set_dot(self, dot, colour):
        dot.delete('all')
        dot.create_oval(1, 1, 13, 13, fill=colour, outline='')

    def watch_navigon(self):
        ui = self.ui
        if self.nv_done:
            return
        found = self.navigon_folders() if not self.nv_folder or not os.path.isdir(self.nv_folder) else \
            [self.nv_folder]
        if found:
            self.nv_folder = found[0]
            state = navigon_state(self.nv_folder)
            self.set_dot(self.nv_dot, ui.GREEN)
            self.nv_text.configure(text='Navigon found: %s' % self.nv_folder)
            self.nv_sub.configure(text='NaviLink is already on it; copying again brings it up to date.'
                                  if state == 'navilink' else 'Its own program is there; NaviLink goes next to it.')
            self.nv_copy.state(['!disabled'])
        else:
            self.nv_folder = None
            self.set_dot(self.nv_dot, ui.AMBER)
            self.nv_text.configure(text='Waiting for the Navigon as a drive ...')
            self.nv_sub.configure(text='Plug it in and wait until Explorer shows it. If NaviLink is on its '
                                  'screen, close NaviLink there first (X, then the X on the menu).')
            self.nv_copy.state(['disabled'])
        self.later(1500, self.watch_navigon)

    def choose_navigon(self):
        from tkinter import filedialog
        d = filedialog.askdirectory(parent=self.root, title='The folder ManualReader on the Navigon')
        if d:
            d = os.path.normpath(d)
            if os.path.isdir(os.path.join(d, NAVIGON_DIR)):
                d = os.path.join(d, NAVIGON_DIR)
            self.nv_folder = d

    def do_copy(self):
        if not self.nv_folder:
            return
        src = os.path.join(self.payload, 'navigon', NAVIGON_EXE)
        try:
            copy_to_navigon(src, self.nv_folder, self.nv_log)
            self.nv_done = True
            self.nv_copy.state(['disabled'])
            self.nv_text.configure(text='NaviLink is on the Navigon.')
            if eject(self.nv_folder):
                self.nv_log('The Navigon was ejected: unplug it now.', 'good')
                self.nv_sub.configure(text='Unplug it, then start NaviLink on it: in its main menu, where the '
                                      'manual used to open.')
            else:
                self.nv_sub.configure(text='Eject it (in Explorer: right-click the drive > Eject) and unplug it. '
                                      'Then start NaviLink on it: in its main menu, where the manual used to open.')
        except Exception as e:
            self.nv_log('Copying did not work: %s' % e, 'bad')

    # ---- 3: the driver
    def page_driver(self):
        ttk, ui = self.ttk, self.ui
        self.clear()
        self.show_step(2)
        self.title('The driver (once)',
                   'Start NaviLink on the Navigon and plug the cable back in. Windows has the right driver, '
                   'but does not choose it by itself the first time; this page shows when it is needed.')
        o, c = ui.card(self.body, padding=(18, 16, 18, 16))
        o.pack(fill='x')
        self.dr_dot = self.tk.Canvas(c, width=14, height=14, background=ui.CARD, highlightthickness=0)
        self.dr_dot.grid(row=0, column=0, sticky='n', pady=(4, 0), padx=(0, 10))
        self.dr_text = ttk.Label(c, text='Looking ...', style='Card.TLabel', font=self.F['bold'])
        self.dr_text.grid(row=0, column=1, sticky='w')
        self.dr_sub = ttk.Label(c, text='', style='Card.Muted.TLabel', wraplength=600, justify='left')
        self.dr_sub.grid(row=1, column=1, sticky='w', pady=(4, 0))
        so, steps = ui.card(self.body, padding=(18, 14, 18, 16))
        self.dr_steps = so
        ttk.Label(steps, text='CHOOSING THE DRIVER', style='Caps.TLabel').pack(anchor='w')
        text = ('1.  Open Device Manager (the button below).\n'
                '2.  Under "Other devices", right-click the entry with the yellow mark > "Update driver".\n'
                '3.  "Browse my computer for drivers", then "Let me pick from a list of available drivers".\n'
                '4.  Choose "Ports (COM & LPT)", Next. (If "Show compatible hardware" is ticked, clear it.)\n'
                '5.  On the left "Microsoft", on the right "USB Serial Device". Next, and Yes to the warning.')
        ttk.Label(steps, text=text, style='Card.TLabel', justify='left').pack(anchor='w', pady=(8, 10))
        ttk.Button(steps, text='Open Device Manager', style='Accent.TButton', command=self.open_devmgr).pack(
            anchor='w')
        self.dr_ok = False
        b = self.buttons(right=[('Next', 'Accent.TButton', self.page_done)],
                         left=[('Back', 'TButton', self.page_navigon), ('Skip this', 'TButton', self.page_done)])
        self.dr_next = b['Next']
        self.dr_busy = False
        self.watch_driver()

    def open_devmgr(self):
        try:
            if nl.IS_WINDOWS:
                os.startfile('devmgmt.msc')
        except Exception:
            pass

    def watch_driver(self):
        if self.dr_busy:
            self.later(500, self.watch_driver)
            return
        self.dr_busy = True

        def work():
            try:
                state = look_usb() if nl.IS_WINDOWS else (arg_value(self.argv, '--usb', 'none'), 'COM4')
            except Exception:
                state = ('none', '')
            self.call(lambda: self.show_driver(state))
        threading.Thread(target=work, daemon=True).start()

    def show_driver(self, state):
        ui = self.ui
        self.dr_busy = False
        try:
            if not self.dr_text.winfo_exists():
                return
        except Exception:
            return
        what, extra = state
        steps = False
        if what == 'ready':
            self.set_dot(self.dr_dot, ui.GREEN)
            self.dr_text.configure(text='Working' + (': the Navigon is %s' % extra if extra else ''))
            self.dr_sub.configure(text='The driver is in place. In any USB socket from now on.')
        elif what == 'driver':
            self.set_dot(self.dr_dot, ui.AMBER)
            self.dr_text.configure(text='NaviLink runs on the Navigon; Windows needs the driver')
            self.dr_sub.configure(text='Do the steps below once. This page notices when it is done.')
            steps = True
        elif what == 'problem':
            self.set_dot(self.dr_dot, ui.RED)
            self.dr_text.configure(text='Windows reports a problem with the Navigon (code %s)' % extra)
            self.dr_sub.configure(text='Unplug it, wait five seconds, plug it in again. If it stays, choose the '
                                  'driver again with the steps below.')
            steps = True
        elif what == 'drive':
            self.set_dot(self.dr_dot, ui.AMBER)
            self.dr_text.configure(text='The Navigon is plugged in as a drive')
            self.dr_sub.configure(text='Eject and unplug it, start NaviLink on it (in its main menu, where the '
                                  'manual used to open), then plug the cable in again.')
        else:
            self.set_dot(self.dr_dot, ui.CARD3)
            self.dr_text.configure(text='Waiting for the Navigon ...')
            self.dr_sub.configure(text='Start NaviLink on the Navigon (in its main menu, where the manual used to '
                                  'open) and plug the cable in.')
        if steps:
            self.dr_steps.pack(fill='x', pady=(12, 0))
        else:
            self.dr_steps.pack_forget()
        self.later(2000, self.watch_driver)

    # ---- 4: done
    def page_done(self):
        tk, ttk, ui = self.tk, self.ttk, self.ui
        self.clear()
        self.show_step(3)
        self.title('NaviLink is installed',
                   'It is in the Start menu as "NaviLink". When it runs, its icon is among the hidden icons '
                   'next to the clock (the arrow ^); click it for the window, with Settings and your Buttons.')
        o, c = ui.card(self.body, padding=(18, 14, 18, 16))
        o.pack(fill='x')
        ttk.Label(c, text='GOOD TO KNOW', style='Caps.TLabel').pack(anchor='w')
        for t in ('Weather: set your town under Settings (otherwise it is guessed from the internet address).',
                  'Discord: needs two values from discord.com/developers; Settings shows where they go.',
                  'CPU temperature: LibreHardwareMonitor, see the README in %s.' % self.target,
                  'Removing it: Settings > Apps > NaviLink > Uninstall.'):
            ttk.Label(c, text='\u2022  ' + t, style='Card.TLabel', wraplength=640, justify='left').pack(
                anchor='w', pady=(6, 0))
        self.v_start = tk.IntVar(value=1)
        ttk.Checkbutton(self.body, text='Start NaviLink now', variable=self.v_start).pack(anchor='w', pady=(16, 0))
        self.buttons(right=[('Finish', 'Accent.TButton', self.finish)])

    def finish(self):
        if self.v_start.get() and self.system:
            cmd = start_command(self.target)
            if cmd:
                try:
                    subprocess.Popen(cmd, cwd=self.target, close_fds=True,
                                     creationflags=0x00000008 if nl.IS_WINDOWS else 0)   # DETACHED_PROCESS
                except Exception:
                    pass
        self.close()

    # ---- removing
    def page_remove(self):
        tk, ttk, ui = self.tk, self.ttk, self.ui
        self.clear()
        self.title('Remove NaviLink from this PC?', 'From %s, the Start menu, the desktop and "Start with '
                   'Windows".' % self.target)
        o, c = ui.card(self.body, padding=(18, 14, 18, 16))
        o.pack(fill='x')
        self.v_keep = tk.IntVar(value=1)
        ttk.Checkbutton(c, text='Keep my settings and buttons (for installing it again later)',
                        variable=self.v_keep, style='Card.TCheckbutton').pack(anchor='w')
        self.rm_navigon = [f for f in self.navigon_folders() if os.path.isfile(os.path.join(f, NAVIGON_OLD))]
        self.v_nav = tk.IntVar(value=1 if self.rm_navigon else 0)
        if self.rm_navigon:
            ttk.Checkbutton(c, text='Also put the Navigon back as it was (it is plugged in: %s)'
                            % self.rm_navigon[0], variable=self.v_nav, style='Card.TCheckbutton').pack(
                anchor='w', pady=(6, 0))
        else:
            ttk.Label(c, text='To put the Navigon back as well, plug it in as a drive now (or see the README).',
                      style='Card.Faint.TLabel').pack(anchor='w', pady=(6, 0))
        self.rm_box = None
        self.buttons(right=[('Cancel', 'TButton', self.close), ('Remove', 'Accent.TButton', self.do_remove)])

    def do_remove(self):
        self.clear()
        self.title('Removing ...')
        log = self.log_to(self.logbox())
        b = self.buttons(right=[('Close', 'Accent.TButton', self.close)])
        b['Close'].state(['disabled'])
        keep, nav = bool(self.v_keep.get()), (self.rm_navigon[0] if self.v_nav.get() and self.rm_navigon else None)

        def work():
            try:
                if running():
                    log('Asking NaviLink to quit ...')
                    if not stop_running():
                        log('NaviLink is still running; quit it from its icon and remove it again.', 'bad')
                        return
                if nav:
                    restore_navigon(nav, log)
                uninstall(self.target, keep, log, self.system)
                if frozen() and self.system and nl.IS_WINDOWS:
                    self.remove_self = True
                log('Done.', 'good')
            except Exception as e:
                log('Not everything could be removed: %s' % e, 'bad')
            finally:
                self.call(lambda: b['Close'].state(['!disabled']))
        threading.Thread(target=work, daemon=True).start()

    remove_self = False

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.remove_self:
            try:
                remove_later(self.target)
            except Exception:
                pass
        for a in self.after_ids + [getattr(self, 'poll_id', None)]:
            try:
                self.root.after_cancel(a)
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()
        return 0


def start_command(target):
    """how NaviLink in target is started: NaviLink.exe, or Python (without a window) with NaviLink.pyw"""
    exe = os.path.join(target, EXE)
    if os.path.isfile(exe):
        return [exe]
    pyw = os.path.join(target, 'NaviLink.pyw')
    if not os.path.isfile(pyw):
        return None
    for py in (os.path.join(target, 'env', 'Scripts', 'pythonw.exe'),
               os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'), sys.executable):
        if py and os.path.isfile(py):
            return [py, pyw]
    return None


def shortcut_commands():
    """what the NaviLink shortcuts (Start menu, desktop) start, as command lines"""
    if not nl.IS_WINDOWS:
        return ''
    script = ("$w = New-Object -ComObject WScript.Shell; "
              "foreach ($dir in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) { "
              "$p = Join-Path $dir 'NaviLink.lnk'; if (Test-Path $p) { $s = $w.CreateShortcut($p); "
              "Write-Output ('"' + $s.TargetPath + '" ' + $s.Arguments) } }")
    try:
        return ' '.join(powershell(script, timeout=30).splitlines())
    except Exception:
        return ''


def cli_bring_settings(target):
    folders = old_folders(run_value() + ' ' + shortcut_commands(), None)
    lines = []
    for f in folders:
        if os.path.normcase(os.path.abspath(f)) == os.path.normcase(os.path.abspath(target)):
            continue
        n = bring_settings(f, target, lines.append)
        if n:
            break
    for line in lines:
        print(line)
    if not lines:
        print('No settings of an older NaviLink to bring along.')
    return 0


def cli_restore_navigon(argv):
    test = arg_value(argv, '--navigon')
    folders = [test] if test else find_navigons(drive_roots())
    folders = [f for f in folders if os.path.isfile(os.path.join(f, NAVIGON_OLD)) and
               is_navilink(os.path.join(f, NAVIGON_EXE))]
    if not folders:
        return 0
    if '--yes' not in argv:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        ok = messagebox.askyesno('Remove NaviLink', 'The Navigon is plugged in (%s).\n\nPut it back as it was, '
                                 'with its own program instead of NaviLink?' % folders[0], parent=root)
        root.destroy()
        if not ok:
            return 0
    for f in folders:
        restore_navigon(f, print)
    return 0


def quiet_uninstall(argv):
    target = os.path.dirname(os.path.abspath(sys.executable)) if frozen() else arg_value(argv, '--dir', default_dir())
    stop_running()
    uninstall(target, True, lambda *a: None, '--no-system' not in argv)
    if frozen() and nl.IS_WINDOWS:
        remove_later(target)
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--stop' in argv:
        ok = stop_running()
        print('NaviLink is not running.' if ok else 'NaviLink is still running.')
        return 0 if ok else 1
    if '--bring-settings' in argv:
        return cli_bring_settings(os.path.abspath(arg_value(argv, '--bring-settings')))
    if '--restore-navigon' in argv:
        return cli_restore_navigon(argv)
    if '--uninstall' in argv and '--quiet' in argv:
        return quiet_uninstall(argv)
    return Wizard(argv).run()


if __name__ == '__main__':
    sys.exit(main())
