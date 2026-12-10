"""
NaviLink - the PC side as an app: a window that hides into the
notification area (the "hidden icons" next to the clock), without a
console window.

Started by NaviLink.pyw (or NaviLink.exe, installed by NaviLink-Setup.exe).
Everything the console version does is done the same way, by
navilink/main.py, in a second thread; this file only shows it.

  NaviLink.pyw              open the window
  NaviLink.pyw --hidden     start in the notification area only (used when
                            starting with Windows)
  NaviLink.pyw --setup      make the shortcuts in the Start menu and on the
                            desktop, then start
  NaviLink.pyw --autostart  also switch "Start with Windows" on (with --setup)
  any other options are passed on to main.py (e.g. --demo)

The icon needs the Python packages "pystray" and "pillow"; without them
the window works as a normal window and offers to install them.
"""
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import traceback

from . import main as nl

APP = 'NaviLink'
INSTANCE_PORT = 6285            # 127.0.0.1 only: "show yourself" from a second start
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
NO_WINDOW = 0x08000000          # CREATE_NO_WINDOW
NEEDED = ['pyserial', 'pystray', 'pillow']
MIXER = ['pycaw', 'comtypes', 'psutil']

COLOURS = {                     # the icon and the dot in the window
    'app': (45, 108, 223),
    'linked': (38, 166, 91),
    'port': (230, 145, 30),
    'silent': (230, 145, 30),
    'waiting': (128, 136, 150),
    'stopped': (200, 60, 60),
}


def state_text(state):
    """('linked COM4') -> what the window and the icon's tooltip say"""
    word, _, port = (state or 'waiting').partition(' ')
    return {
        'linked': 'Connected to the Navigon on %s' % port,
        'port': 'Navigon found on %s, waiting for it to answer' % port,
        'silent': 'The Navigon stopped answering (%s)' % port,
        'waiting': 'Waiting for the Navigon',
        'stopped': 'Stopped',
    }.get(word, word)


def state_colour(state):
    return COLOURS.get((state or 'waiting').split(' ')[0], COLOURS['waiting'])


# ---------------------------------------------------------------------------
# the icon, drawn (pillow)
# ---------------------------------------------------------------------------

def icon_image(colour, size=64):
    """a rounded square in the colour of the state, with a white 'N' that
    ends in a small link: readable at 16 pixels"""
    from PIL import Image, ImageDraw
    big = 256
    img = Image.new('RGBA', (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, big - 8, big - 8), radius=56, fill=tuple(colour) + (255,))
    w = 34
    white = (255, 255, 255, 255)
    left, right, top, bottom = 70, 186, 66, 190
    d.line((left, bottom, left, top), fill=white, width=w)
    d.line((left, top, right, bottom), fill=white, width=w)
    d.line((right, bottom, right, top), fill=white, width=w)
    for x, y in ((left, bottom), (left, top), (right, bottom), (right, top)):
        d.ellipse((x - w // 2, y - w // 2, x + w // 2, y + w // 2), fill=white)
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path):
    img = icon_image(COLOURS['app'], 256)
    img.save(path, sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128),
                          (256, 256)])


# ---------------------------------------------------------------------------
# Windows: start with Windows, shortcuts, how this program is started
# ---------------------------------------------------------------------------

def frozen():
    return bool(getattr(sys, 'frozen', False))


def windowless_python():
    """pythonw.exe next to the running Python (no console window), if there is one"""
    exe = sys.executable or 'python'
    folder, name = os.path.split(exe)
    if name.lower() == 'python.exe':
        w = os.path.join(folder, 'pythonw.exe')
        if os.path.exists(w):
            return w
    return exe


def console_python():
    """python.exe for pip (pythonw.exe works too, but has nowhere to write)"""
    exe = sys.executable or 'python'
    folder, name = os.path.split(exe)
    if name.lower() == 'pythonw.exe':
        p = os.path.join(folder, 'python.exe')
        if os.path.exists(p):
            return p
    return exe


def launch_command(extra=()):
    """the command line that starts this app again (2.5: NaviLink.exe, when the installer put it there)"""
    if frozen():
        return [sys.executable] + list(extra)
    exe = os.path.join(nl.HERE, 'NaviLink.exe')
    if nl.IS_WINDOWS and os.path.isfile(exe) and os.path.isfile(os.path.join(nl.HERE, 'env', 'pyvenv.cfg')):
        return [exe] + list(extra)
    return [windowless_python(), os.path.join(nl.HERE, 'NaviLink.pyw')] + list(extra)


def quote_command(cmd):
    return ' '.join('"%s"' % c if (' ' in c or not c) else c for c in cmd)


def autostart_get():
    """None: not possible here; '' off; otherwise the command that is registered"""
    if not nl.IS_WINDOWS:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, APP)[0] or ''
    except FileNotFoundError:
        return ''
    except Exception:
        return None


def autostart_set(on, args=()):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, quote_command(launch_command(['--hidden'] + list(args))))
        else:
            try:
                winreg.DeleteValue(k, APP)
            except FileNotFoundError:
                pass


def make_shortcuts(out_lines):
    """Start menu and desktop: NaviLink.lnk (through PowerShell, which every Windows has)"""
    ico = os.path.join(nl.HERE, 'navilink.ico')
    if not os.path.exists(ico):
        try:
            write_ico(ico)
        except Exception:
            ico = ''
    cmd = launch_command()
    target, args = cmd[0], quote_command(cmd[1:])

    def ps(s):
        return "'" + s.replace("'", "''") + "'"
    script = (
        "$w = New-Object -ComObject WScript.Shell; "
        "foreach ($dir in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) { "
        "$s = $w.CreateShortcut((Join-Path $dir 'NaviLink.lnk')); "
        "$s.TargetPath = %s; $s.Arguments = %s; $s.WorkingDirectory = %s; "
        "$s.Description = 'NaviLink: the Navigon as a display for this PC'; "
        "%s"
        "$s.Save(); Write-Output (Join-Path $dir 'NaviLink.lnk') }"
    ) % (ps(target), ps(args), ps(nl.HERE), ('$s.IconLocation = %s; ' % ps(ico + ',0')) if ico else '')
    try:
        text = subprocess.check_output(
            ['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script],
            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=60, creationflags=NO_WINDOW)
        for line in text.decode('utf-8', 'replace').splitlines():
            if line.strip():
                out_lines.append('Shortcut made: %s' % line.strip())
        return True
    except Exception as e:
        out_lines.append('The shortcuts could not be made: %s' % e)
        return False


def missing_media_packages():
    """Windows: the packages for Windows' media controls (YouTube Music, Spotify ... on the music
    screen), if they are not there"""
    if not nl.IS_WINDOWS:
        return []
    try:
        __import__('winrt.windows.media.control')
        __import__('winrt.windows.storage.streams')
        return []
    except Exception:
        return nl.WIN_PACKAGES.split()


def missing_packages():
    missing = []
    for name, module in (('pyserial', 'serial'), ('pystray', 'pystray'), ('pillow', 'PIL')):
        try:
            __import__(module)
        except Exception:
            missing.append(name)
    return missing


# ---------------------------------------------------------------------------
# the output of main.py, into the window
# ---------------------------------------------------------------------------

class GuiOutput(nl.Output):
    def __init__(self, log_path, inbox):
        nl.Output.__init__(self, log_path)
        self.gui = True
        self.tty = False
        self.listeners.append(lambda *what: inbox.put(what))

    def _write(self, text):
        pass                    # no console


# ---------------------------------------------------------------------------
# one copy only: a second start shows the first one's window
# ---------------------------------------------------------------------------

class Instance(object):
    def __init__(self, inbox):
        self.inbox = inbox
        self.sock = None

    def claim(self):
        """True: this is the only copy. False: another one runs (and was told to show itself)."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if nl.IS_WINDOWS:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(('127.0.0.1', INSTANCE_PORT))
            s.listen(4)
        except OSError:
            s.close()
            try:
                c = socket.create_connection(('127.0.0.1', INSTANCE_PORT), timeout=2)
                c.sendall(b'show\n')
                c.close()
                return False
            except OSError:
                return True     # the port is someone else's: go on without the check
        self.sock = s
        threading.Thread(target=self._serve, name='instance', daemon=True).start()
        return True

    def _serve(self):
        while self.sock is not None:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            try:
                c.settimeout(2)
                what = c.recv(16)
                if what.startswith(b'show'):
                    self.inbox.put(('cmd', 'show'))
                elif what.startswith(b'quit'):          # from the installer, before it replaces NaviLink.exe
                    self.inbox.put(('cmd', 'quit'))
                # the other side closes first, so that the port is not left
                # waiting (TIME_WAIT) on this side, where it would keep the
                # next start of NaviLink from taking it
                while c.recv(16):
                    pass
            except OSError:
                pass
            finally:
                c.close()

    def release(self):
        s, self.sock = self.sock, None
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# the app
# ---------------------------------------------------------------------------

class App(object):
    MAX_LINES = 3000

    def __init__(self, argv):
        self.hidden = '--hidden' in argv
        self.setup = '--setup' in argv
        self.autostart = '--autostart' in argv
        self.nl_args = [a for a in argv if a not in ('--hidden', '--setup', '--autostart')]
        self.inbox = queue.Queue()
        self.state = 'waiting'
        self.status = ''
        self.worker = None
        self.running = False
        self.quitting = False
        self.restart_after = False
        self.icon = None
        self.tray_thread = None
        self.told_hidden = False
        self.root = None
        self.reload_after = False
        self.live = None
        self.dialog = None
        self.menu = None                # 2.2: the Navigon's menu as it reported it ({'order', 'hidden'})
        self.game = None                # 2.4: the program taken for the game ({'name', 'exe', 'file'})

    # ---- start ----
    def run(self):
        self.instance = Instance(self.inbox)
        if not self.instance.claim():
            return 0
        if nl.IS_WINDOWS:
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('NaviLink.PC')
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.build()
        if self.setup and nl.IS_WINDOWS:
            lines = []
            make_shortcuts(lines)
            for line in lines:
                self.add_line(time.strftime('%H:%M:%S'), line)
        if self.autostart and autostart_get() is not None:
            self.set_autostart(True)
        else:
            # 2.5: "Start with Windows" of an older NaviLink (pythonw.exe) starts NaviLink.exe from now on
            try:
                registered = autostart_get()
                cmd = launch_command()
                if registered and cmd[0].lower().endswith('navilink.exe') and \
                        'navilink.exe' not in registered.lower():
                    autostart_set(True, [a for a in self.nl_args if a == '--demo'])
            except Exception:
                pass
        self.start_tray()
        if self.hidden:
            if self.icon is not None:
                self.root.withdraw()
            else:
                self.root.iconify()
        self.start_worker()
        self.root.after(100, self.poll)
        self.root.mainloop()
        # the icon's own thread ends after icon.stop(); waited for, so that
        # nothing of this copy is still running when the next one starts
        if self.tray_thread is not None:
            self.tray_thread.join(3.0)
        if self.worker is not None:
            self.worker.join(3.0)
        self.instance.release()
        if self.restart_after:
            try:
                subprocess.Popen(launch_command(self.nl_args), cwd=nl.HERE,
                                 creationflags=NO_WINDOW if nl.IS_WINDOWS else 0)
            except OSError:
                pass
        return 0

    def build(self):
        tk = self.tk
        from tkinter import ttk
        from . import ui
        self.ui = ui
        root = self.root
        ui.fields_take_focus(root)
        root.title('NaviLink')
        root.geometry('940x640')
        root.minsize(760, 520)
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        root.bind('<Unmap>', self.on_unmap)
        self._icon_photo = None
        try:
            from PIL import ImageTk
            self._icon_photo = ImageTk.PhotoImage(icon_image(COLOURS['app'], 64))
            self._head_photo = ImageTk.PhotoImage(icon_image(COLOURS['app'], 40))
        except Exception:
            self._head_photo = None
        try:
            ico = os.path.join(nl.HERE, 'navilink.ico')
            if nl.IS_WINDOWS and os.path.exists(ico):
                root.iconbitmap(default=ico)
            elif self._icon_photo is not None:
                root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        F = self.F = ui.apply_theme(root)
        ui.dark_title_bar(root)

        # ---- header: the name, and the state as a pill
        head = self.header = ttk.Frame(root, padding=(24, 20, 24, 14))
        head.pack(fill='x')
        if self._head_photo is not None:
            ttk.Label(head, image=self._head_photo).pack(side='left', padx=(0, 12))
        names = ttk.Frame(head)
        names.pack(side='left')
        ttk.Label(names, text='NaviLink', style='H1.TLabel').pack(anchor='w')
        ttk.Label(names, text='PC %s  ·  your Navigon as a second screen' % nl.VERSION,
                  style='Muted.TLabel', font=F['small']).pack(anchor='w')
        # 2.4: the window's own top: no title bar of Windows, minimise and close in the app's colours
        self.frameless = ui.frameless_wanted()
        self.window_buttons = None
        if self.frameless:
            self.window_buttons = ui.WindowButtons(head, self.minimise, self.on_close)
            self.window_buttons.pack(side='right', anchor='n', padx=(12, 0))
            ui.drag_window_by(root, head, names, *names.winfo_children())
            root.bind('<Map>', self.on_map, add='+')
            root.after(50, lambda: ui.take_off_title_bar(root))
            grip = ttk.Sizegrip(root)          # no frame to pull: this corner makes it larger or smaller
            grip.place(relx=1.0, rely=1.0, anchor='se')
            root.after(200, grip.lift)
        self.pill = ui.Pill(head, F['ui'])
        self.pill.pack(side='right')

        # ---- missing packages (shown only when needed)
        self.banner = ttk.Frame(root, style='Banner.TFrame', padding=(14, 10))
        self.banner_text = ttk.Label(self.banner, text='', style='Banner.TLabel', wraplength=640, justify='left')
        self.banner_text.pack(side='left', fill='x', expand=True)
        self.banner_button = ttk.Button(self.banner, text='Install', style='Accent.TButton', command=self.install)
        self.banner_button.pack(side='right')

        self.tabs = ui.Tabs(root, ('Overview', 'About'), self.show_tab, F['bold'])
        self.tabs.pack(fill='x', padx=24, pady=(0, 16))
        body = self.home_page = ttk.Frame(root, padding=(24, 0, 24, 0))
        body.pack(fill='both', expand=True)
        self.about = None

        # ---- three cards
        cards = ttk.Frame(body)
        cards.pack(fill='x')
        for i in range(3):
            cards.columnconfigure(i, weight=1, uniform='cards')

        o, c = ui.card(cards)
        o.grid(row=0, column=0, sticky='nsew', padx=(0, 8))
        ttk.Label(c, text='NAVIGON', style='Caps.TLabel').pack(anchor='w')
        self.nv_word = ttk.Label(c, text='Waiting', style='Big.TLabel')
        self.nv_word.pack(anchor='w', pady=(6, 2))
        self.nv_line1 = ui.FitLabel(c, text='', style='Card.Muted.TLabel')
        self.nv_line1.pack(anchor='w', fill='x')
        self.nv_line2 = ui.FitLabel(c, text='', style='Card.Faint.TLabel')
        self.nv_line2.pack(anchor='w', fill='x', pady=(2, 0))

        o, c = ui.card(cards)
        o.grid(row=0, column=1, sticky='nsew', padx=4)
        ttk.Label(c, text='NOW PLAYING', style='Caps.TLabel').pack(anchor='w')
        self.mu_title = ui.FitLabel(c, text='Nothing playing', style='Big.TLabel')
        self.mu_title.pack(anchor='w', fill='x', pady=(6, 2))
        self.mu_artist = ui.FitLabel(c, text='', style='Card.Muted.TLabel')
        self.mu_artist.pack(anchor='w', fill='x')
        self.mu_source = ui.FitLabel(c, text='', style='Card.Faint.TLabel')
        self.mu_source.pack(anchor='w', fill='x', pady=(2, 0))

        o, c = ui.card(cards)
        o.grid(row=0, column=2, sticky='nsew', padx=(8, 0))
        ttk.Label(c, text='THIS PC', style='Caps.TLabel').grid(row=0, column=0, columnspan=3, sticky='w')
        c.columnconfigure(1, weight=1)
        self.meters = {}
        for row, (key, name) in enumerate((('cpu', 'CPU'), ('gpu', 'GPU'), ('ram', 'RAM')), 1):
            ttk.Label(c, text=name, style='Card.Muted.TLabel', width=5).grid(row=row, column=0, sticky='w',
                                                                         pady=(8 if row == 1 else 6, 0))
            m = ui.Meter(c)
            m.grid(row=row, column=1, sticky='we', padx=(0, 10), pady=(8 if row == 1 else 6, 0))
            v = ttk.Label(c, text='-', style='Card.TLabel', width=12, anchor='e')
            v.grid(row=row, column=2, sticky='e', pady=(8 if row == 1 else 6, 0))
            self.meters[key] = (m, v)

        # ---- what can be done
        acts = ttk.Frame(body, padding=(0, 16, 0, 12))
        acts.pack(fill='x')
        ttk.Button(acts, text='Buttons…', style='Accent.TButton', command=self.open_buttons).pack(side='left')
        ttk.Button(acts, text='Settings…', command=self.open_settings).pack(side='left', padx=(8, 0))
        ttk.Button(acts, text='Open folder', command=self.open_folder).pack(side='left', padx=(8, 0))
        self.again_button = ttk.Button(acts, text='Restart', command=self.restart)
        self.again_button.pack(side='right')

        # ---- what happened
        o, c = ui.card(body, padding=(16, 12, 6, 8))
        o.pack(fill='both', expand=True)
        top = ttk.Frame(c, style='Card.TFrame')
        top.pack(fill='x', padx=(0, 10))
        ttk.Label(top, text='ACTIVITY', style='Caps.TLabel').pack(side='left')
        ttk.Button(top, text='Clear', style='Link.TButton', command=self.clear_log).pack(side='right')
        ttk.Button(top, text='Log file', style='Link.TButton',
                   command=lambda: self.open_path(os.path.join(nl.HERE, 'navilink_pc_log.txt'))).pack(
            side='right', padx=(0, 14))
        mid = ttk.Frame(c, style='Card.TFrame')
        mid.pack(fill='both', expand=True, pady=(6, 0))
        self.text = tk.Text(mid, wrap='word', font=F['log'], relief='flat', borderwidth=0, height=8,
                            background=ui.CARD, foreground=ui.TEXT, padx=2, pady=2, insertbackground=ui.TEXT,
                            selectbackground='#24406e', highlightthickness=0, spacing1=1, spacing3=1)
        bar = ttk.Scrollbar(mid, orient='vertical', command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set, state='disabled')
        self.text.tag_configure('time', foreground=ui.FAINT)
        self.text.tag_configure('warn', foreground=ui.AMBER)
        self.text.tag_configure('good', foreground='#6fd39b')
        try:
            import tkinter.font as tkfont
            indent = tkfont.Font(root=root, font=F['log']).measure('0' * 10)
        except Exception:
            indent = 70
        self.text.tag_configure('line', lmargin2=indent)
        bar.pack(side='right', fill='y')
        self.text.pack(side='left', fill='both', expand=True)

        # ---- bottom
        bottom = self.bottom = ttk.Frame(root, padding=(24, 12, 24, 16))
        bottom.pack(fill='x')
        self.auto_var = tk.IntVar(value=1 if autostart_get() else 0)
        self.auto_check = ttk.Checkbutton(bottom, text='Start with Windows', variable=self.auto_var,
                                          command=self.on_autostart)
        self.auto_check.pack(side='left')
        if autostart_get() is None:
            self.auto_check.state(['disabled'])
        self.status_label = ttk.Label(bottom, text='', style='Faint.TLabel')
        self.quit_button = ttk.Button(bottom, text='Quit', style='Danger.TButton', command=self.quit)
        self.quit_button.pack(side='right')
        self.hide_button = ttk.Button(bottom, text='Hide', command=self.hide)
        self.hide_button.pack(side='right', padx=(0, 8))
        ttk.Label(bottom, text='Closing the window keeps NaviLink running among the hidden icons.'
                  if nl.IS_WINDOWS else '', style='Faint.TLabel').pack(side='right', padx=(0, 16))

        self.dialog = None
        self.show_state()
        self.show_live(None)
        missing = missing_packages()
        if 'pyserial' in missing:
            self.show_banner('The Python package "pyserial" is missing; NaviLink cannot talk to the Navigon '
                             'without it.', missing)
        elif missing:
            self.show_banner('For the icon among the hidden icons (next to the clock), the Python packages %s '
                             'are missing.' % ' and '.join('"%s"' % m for m in missing), missing)
        elif missing_media_packages():
            self.show_banner('YouTube Music, Spotify and other music apps can show on the Navigon once the '
                             'packages for Windows\' media controls are installed.', missing_media_packages())

    def show_tab(self, name):
        """Overview (the cards and the activity) or About (who made NaviLink, and with what)"""
        if name == 'About':
            if self.about is None:
                navigon = ((self.live or {}).get('navigon') or '') if self.live else ''
                self.about = ttk_frame = self.ui.about_page(self.root, self, self.F, navigon)
                ttk_frame.configure(padding=(24, 0, 24, 0))
            self.home_page.pack_forget()
            self.about.pack(fill='both', expand=True, before=self.bottom)
        else:
            if self.about is not None:
                self.about.pack_forget()
            self.home_page.pack(fill='both', expand=True, before=self.bottom)
        if self.tabs.current != name:
            self.tabs.current = name
            self.tabs.draw()

    def open_about(self):
        self.show()
        self.show_tab('About')

    def show_banner(self, text, packages):
        self.banner_packages = packages
        self.banner_text.configure(text=text)
        if frozen():
            self.banner_button.pack_forget()
        self.banner.pack(fill='x', padx=24, pady=(0, 14), after=self.header)

    # ---- the cards
    def show_live(self, live):
        self.live = live
        ui = self.ui
        word = (self.state or 'waiting').split(' ')[0]
        port = self.state.partition(' ')[2]
        answering = bool(live and live.get('answering'))
        nv_word = {'linked': 'Connected', 'port': 'Found', 'silent': 'Not answering', 'waiting': 'Not found',
                   'stopped': 'Stopped'}.get(word, word)
        self.nv_word.configure(text=nv_word, foreground=ui.STATE_COLOURS.get(word, ui.TEXT) if word != 'waiting'
                               else ui.TEXT)
        if word == 'linked' or answering:
            name = (live or {}).get('navigon') or ''
            self.nv_line1.set('on %s' % port if port else '')
            self.nv_line2.set(name)
        elif word == 'port':
            self.nv_line1.set('on %s' % port)
            self.nv_line2.set('Start NaviLink on the Navigon.')
        elif word == 'silent':
            self.nv_line1.set('on %s' % port)
            self.nv_line2.set('Is NaviLink still on its screen?')
        elif word == 'stopped':
            self.nv_line1.set('NaviLink PC is not running.')
            self.nv_line2.set('"Start" starts it again.')
        else:
            self.nv_line1.set('Plug the Navigon in with its USB cable.')
            self.nv_line2.set('Looking every few seconds ...')

        music = (live or {}).get('music')
        if music and (music.get('title') or music.get('artist')):
            self.mu_title.set(music.get('title') or '(no title)')
            self.mu_title.configure(foreground=ui.TEXT)
            self.mu_artist.set(music.get('artist') or '')
            src = music.get('source') or ''
            state = music.get('word') or ''
            self.mu_source.set(' · '.join(x for x in (src, state) if x))
        else:
            self.mu_title.set('Nothing playing')
            self.mu_title.configure(foreground=ui.FAINT)
            self.mu_artist.set('')
            self.mu_source.set('')

        def val(v, unit):
            return '-' if v is None else ('%d%s' % (round(v), unit))
        live = live or {}
        for key, load, temp in (('cpu', 'cl', 'ct'), ('gpu', 'gl', 'gt'), ('ram', 'rm', None)):
            meter, label = self.meters[key]
            l = live.get(load)
            t = live.get(temp) if temp else None
            colour = ui.ACCENT if l is None or l < 70 else (ui.AMBER if l < 90 else ui.RED)
            meter.set(l, colour)
            parts = [p for p in (val(l, '%') if l is not None else None, val(t, '°C') if t is not None else None)
                     if p]
            label.configure(text='   '.join(parts) if parts else '-')

    # ---- pop-up windows
    def autostart_on(self):
        return autostart_get()

    def note(self, text):
        self.add_line(time.strftime('%H:%M:%S'), text)

    def dialog_closed(self, d):
        if self.dialog is d:
            self.dialog = None

    def open_dialog(self, kind):
        self.show()
        if self.dialog is not None:
            try:
                if self.dialog.winfo_exists():
                    self.ui.bring_back(self.dialog)
                    return
            except Exception:
                pass
            self.dialog = None
        try:
            if kind == 'settings':
                self.dialog = self.ui.SettingsDialog(self, self.arg_path('--settings', nl.SETTINGS_NAME))
            else:
                path = self.arg_path('--buttons', nl.BUTTONS_NAME)
                if not os.path.exists(path):
                    nl.ButtonPanel(nl.Output(None), path).check()
                self.dialog = self.ui.ButtonsEditor(self, path)
        except Exception as e:
            self.dialog = None
            self.note('That window could not be opened (%s); the file opens instead.' % e)
            self.edit(self.arg_path('--settings' if kind == 'settings' else '--buttons',
                                    nl.SETTINGS_NAME if kind == 'settings' else nl.BUTTONS_NAME))

    def arg_path(self, option, name):
        args = self.nl_args
        for i, a in enumerate(args):
            if a == option and i + 1 < len(args):
                return os.path.abspath(args[i + 1])
            if a.startswith(option + '='):
                return os.path.abspath(a.split('=', 1)[1])
        return os.path.join(nl.HERE, name)

    def settings_changed(self):
        """the settings count from the start of the PC program: it starts again (the window stays)"""
        if not self.running:
            self.start_worker()
            return
        self.note('NaviLink PC starts again with the new settings ...')
        self.reload_after = True
        nl.STOP.set()

    def clear_log(self):
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        self.text.configure(state='disabled')

    # ---- the tray icon ----
    def start_tray(self):
        try:
            import pystray
            from pystray import Menu, MenuItem as Item
        except Exception as e:
            self.inbox.put(('note', 'No icon in the notification area (%s).' % e))
            return

        def cmd(name):
            return lambda icon, item: self.inbox.put(('cmd', name))
        menu = Menu(
            Item('Open NaviLink', cmd('show'), default=True),
            Item(lambda item: state_text(self.state), None, enabled=False),
            Menu.SEPARATOR,
            Item('Start with Windows', cmd('autostart'), checked=lambda item: bool(autostart_get()),
                 visible=autostart_get() is not None),
            Item('Buttons...', cmd('buttons')),
            Item('Settings...', cmd('settings')),
            Item('Restart', cmd('restart')),
            Item('About NaviLink', cmd('about')),
            Item('Quit NaviLink', cmd('quit')),
        )
        try:
            self.icon = pystray.Icon(APP, icon_image(state_colour(self.state)), self.tooltip(), menu)
            self.tray_thread = threading.Thread(target=self.icon.run, name='tray', daemon=True)
            self.tray_thread.start()
        except Exception as e:
            self.icon = None
            self.inbox.put(('note', 'No icon in the notification area (%s).' % e))

    def tooltip(self):
        return ('NaviLink - %s' % state_text(self.state))[:120]

    def update_tray(self):
        if self.icon is None:
            return
        try:
            self.icon.icon = icon_image(state_colour(self.state))
            self.icon.title = self.tooltip()
            self.icon.update_menu()
        except Exception:
            pass

    # ---- the work, in a second thread ----
    def start_worker(self):
        nl.STOP.clear()
        self.running = True
        self.again_button.configure(text='Restart')

        def work():
            rc = 1
            try:
                rc = nl.main(self.nl_args, make_output=lambda path: GuiOutput(path, self.inbox))
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 1
            except BaseException:
                text = traceback.format_exc()
                self.inbox.put(('event', time.strftime('%H:%M:%S'), 'NaviLink PC stopped with an error:'))
                for line in text.rstrip().splitlines():
                    self.inbox.put(('event', '', line))
                try:
                    with open(os.path.join(nl.HERE, 'navilink_pc_log.txt'), 'a', encoding='utf-8') as f:
                        f.write(text)
                except OSError:
                    pass
            self.inbox.put(('ended', rc))
        self.worker = threading.Thread(target=work, name='navilink', daemon=True)
        self.worker.start()

    # ---- the window ----
    def poll(self):
        try:
            for _ in range(500):
                what = self.inbox.get_nowait()
                self.handle(what)
        except queue.Empty:
            pass
        if self.root is not None:
            self.root.after(100, self.poll)

    def handle(self, what):
        kind = what[0]
        if kind == 'event':
            self.add_line(what[1], what[2])
        elif kind == 'status':
            self.status = what[1]
            self.status_label.configure(text=self.status)
        elif kind == 'state' and what[1] == 'navigon':
            if what[2] != self.state:
                self.state = what[2]
                self.show_state()
            if not self.state.startswith('linked') and self.menu is not None:
                self.menu = None
                self.menu_changed()
        elif kind == 'state' and what[1] == 'menu':
            self.menu = what[2]
            self.menu_changed()
        elif kind == 'state' and what[1] == 'tarkov':
            self.tarkov = what[2]           # 2.5: shown by the settings page (it looks every second)
        elif kind == 'state' and what[1] == 'game':
            self.game = what[2]
            d = self.dialog
            if d is not None and hasattr(d, 'game_draw'):
                try:
                    d.game_draw()
                except Exception:
                    pass
        elif kind == 'state' and what[1] == 'live':
            self.show_live(what[2])
        elif kind == 'note':
            self.add_line(time.strftime('%H:%M:%S'), what[1])
        elif kind == 'ended':
            self.running = False
            if self.quitting:
                self.finish()
                return
            if self.reload_after:
                self.reload_after = False
                self.state = 'waiting'
                self.show_state()
                self.start_worker()
                return
            self.state = 'stopped'
            self.show_state()
            self.add_line(time.strftime('%H:%M:%S'), 'NaviLink PC has stopped. "Start" starts it again.')
            self.again_button.configure(text='Start')
            self.show()
        elif kind == 'cmd':
            {'show': self.show, 'quit': self.quit, 'restart': self.restart, 'settings': self.open_settings,
             'buttons': self.open_buttons, 'about': self.open_about,
             'autostart': self.toggle_autostart, 'installed-ok': lambda: self.installed(True),
             'installed-bad': lambda: self.installed(False)}.get(what[1], lambda: None)()

    def menu_changed(self):
        d = self.dialog
        if d is not None and hasattr(d, 'menu_draw'):
            try:
                d.menu_draw()
            except Exception:
                pass

    def game_request(self, kind, exe=None):
        """2.4: ('not', None): the program taken for the game is none; ('is', path): this one is a game"""
        nl.GAME_REQUESTS.put((kind, exe))
        if kind == 'not':
            self.game = None

    def send_menu(self, order, hidden):
        """2.2: the menu set in the Settings, to the Navigon (it answers with the menu it took)"""
        nl.LINK_REQUESTS.put(('menu', list(order), int(hidden)))
        self.menu = {'order': list(order), 'hidden': int(hidden)}

    def add_line(self, stamp, text):
        t = self.text
        t.configure(state='normal')
        at_end = t.yview()[1] > 0.999
        if stamp:
            t.insert('end', stamp + '  ', ('time', 'line'))
        else:
            t.insert('end', ' ' * 10, ('time', 'line'))
        low = text.lower()
        tag = ('line',)
        if any(w in low for w in ('error', 'could not', 'cannot', 'not taking', 'stopped', 'failed', 'missing',
                                  'traceback', 'problem')):
            tag = ('line', 'warn')
        elif low.startswith(('connected', 'the navigon answers', 'buttons saved', 'settings saved')):
            tag = ('line', 'good')
        t.insert('end', text + '\n', tag)
        lines = int(t.index('end-1c').split('.')[0])
        if lines > self.MAX_LINES:
            t.delete('1.0', '%d.0' % (lines - self.MAX_LINES))
        t.configure(state='disabled')
        if at_end:
            t.see('end')

    def show_state(self):
        r, g, b = state_colour(self.state)
        self.pill.set(state_text(self.state), '#%02x%02x%02x' % (r, g, b))
        self.root.title('NaviLink - %s' % state_text(self.state))
        self.show_live(self.live if self.state.startswith(('linked', 'silent')) else None)
        self.update_tray()

    def show(self):
        root = self.root
        root.deiconify()
        root.lift()
        try:
            root.attributes('-topmost', True)
            root.after(200, lambda: root.attributes('-topmost', False))
            root.focus_force()
        except Exception:
            pass

    def hide(self):
        if self.icon is None:
            self.ui.minimise_window(self.root)
            return
        self.root.withdraw()
        if not self.told_hidden:
            self.told_hidden = True
            try:
                if getattr(self.icon, 'HAS_NOTIFICATION', False):
                    self.icon.notify('NaviLink keeps running here. Click the icon to open it again.', 'NaviLink')
            except Exception:
                pass

    def on_unmap(self, event):
        # minimizing: into the notification area, when there is an icon
        if event.widget is self.root and self.icon is not None and not self.quitting:
            try:
                if self.root.state() == 'iconic':
                    self.root.after(10, self.hide)
            except Exception:
                pass

    def minimise(self):
        """2.4: the window's own minimise button (with the icon: into the hidden icons, as before)"""
        if self.icon is not None:
            self.hide()
        else:
            self.ui.minimise_window(self.root)

    def on_map(self, event):
        # shown again (from the hidden icons or the taskbar): still without Windows' title bar
        if event.widget is self.root and self.frameless:
            self.root.after(10, lambda: self.ui.take_off_title_bar(self.root))


    def on_close(self):
        if self.icon is not None and not self.quitting:
            self.hide()
        else:
            self.quit()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.pill.set('Stopping ...', '#808896')
        if self.dialog is not None:
            try:
                self.dialog.close()
            except Exception:
                pass
        for b in (self.quit_button, self.again_button, self.hide_button):
            b.state(['disabled'])
        nl.STOP.set()
        if not self.running:
            self.finish()
        else:
            # the link, the music server and the panels close in a moment;
            # should one of them hang, the program ends all the same
            self.root.after(8000, self.finish)

    def restart(self):
        if not self.running:
            self.start_worker()
            self.state = 'waiting'
            self.show_state()
            return
        self.restart_after = True
        self.quit()

    def finish(self):
        if self.root is None:
            return
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None
        root, self.root = self.root, None
        root.destroy()

    # ---- the buttons ----
    def on_autostart(self):
        self.set_autostart(bool(self.auto_var.get()))

    def toggle_autostart(self):
        self.set_autostart(not autostart_get())

    def set_autostart(self, on):
        try:
            autostart_set(on, [a for a in self.nl_args if a == '--demo'])
            self.add_line(time.strftime('%H:%M:%S'), 'NaviLink %s with Windows.' % (
                'now starts (into the hidden icons)' if on else 'no longer starts'))
        except Exception as e:
            self.add_line(time.strftime('%H:%M:%S'), 'Start with Windows could not be changed: %s' % e)
        self.auto_var.set(1 if autostart_get() else 0)
        self.update_tray()

    def open_path(self, path):
        try:
            if nl.IS_WINDOWS:
                os.startfile(path)
            else:
                subprocess.Popen(['xdg-open', path])
        except Exception as e:
            self.add_line(time.strftime('%H:%M:%S'), 'Could not open %s: %s' % (path, e))

    def open_settings(self):
        self.open_dialog('settings')

    def open_buttons(self):
        self.open_dialog('buttons')

    def edit(self, path):
        if nl.IS_WINDOWS:
            try:
                subprocess.Popen(['notepad.exe', path])
                return
            except OSError:
                pass
        self.open_path(path)

    def open_folder(self):
        self.open_path(nl.HERE)

    def install(self):
        packages = list(getattr(self, 'banner_packages', NEEDED))
        if nl.IS_WINDOWS:
            packages += [p for p in MIXER if p not in packages]
        self.banner_button.state(['disabled'])
        self.banner_text.configure(text='Installing %s ...' % ', '.join(packages))
        cmd = [console_python(), '-m', 'pip', 'install', '--upgrade'] + packages

        def work():
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW if nl.IS_WINDOWS else 0)
                for raw in p.stdout:
                    line = raw.decode('utf-8', 'replace').rstrip()
                    if line:
                        self.inbox.put(('event', '', 'pip: ' + line[:200]))
                rc = p.wait()
            except OSError as e:
                self.inbox.put(('note', 'pip could not be started: %s' % e))
                rc = 1
            self.inbox.put(('cmd', 'installed-ok' if rc == 0 else 'installed-bad'))
        threading.Thread(target=work, daemon=True).start()

    def installed(self, ok):
        if ok:
            self.banner_text.configure(text='Installed. NaviLink starts again to use it ...')
            self.root.after(1500, self.restart_full)
        else:
            self.banner_text.configure(text='The installation did not work (see the lines above).')
            self.banner_button.state(['!disabled'])

    def restart_full(self):
        self.restart_after = True
        self.quit()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--version' in argv or '--help' in argv or '-h' in argv or '--list-sensors' in argv:
        return nl.main(argv)
    rc = App(argv).run()
    # Ending here at once, without Python's own clean-up: on Windows a
    # background thread that has not quite finished (the icon's, Discord's)
    # can make that clean-up crash, and Windows then shows an error window
    # after NaviLink has closed - seen after "Restart". Everything that
    # matters (the port, the log, the next copy) is done by now.
    try:
        sys.stdout and sys.stdout.flush()
        sys.stderr and sys.stderr.flush()
    except Exception:
        pass
    os._exit(rc or 0)


if __name__ == '__main__':
    sys.exit(main())
