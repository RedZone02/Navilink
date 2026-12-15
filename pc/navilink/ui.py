"""
NaviLink - the look of the desktop app and its two pop-up windows:
Settings (navilink_settings.txt) and the Buttons editor
(navilink_buttons.txt). Used by navilink_tray.py.

Only tkinter (part of Python); the theme is drawn here, in the colours of
the Navigon's own screens.
"""
import os
import re
import subprocess
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, ttk

from . import main as nl

# ---------------------------------------------------------------------------
# colours and fonts
# ---------------------------------------------------------------------------

# 2.4: the colours of the Navigon's screens
BG = '#0e131a'          # the window (the Navigon's frame)
SIDE = '#000000'        # the side of the settings (the Navigon's panels)
TOPBAR = '#0a0d12'      # 2.4: the top of the app's windows (no title bar of Windows)
CARD = '#16181c'        # cards (its tiles)
CARD2 = '#23272e'       # buttons, fields on cards
CARD3 = '#2e333b'       # pressed / hover
BORDER = '#16181c'      # the cards have no line around them
TEXT = '#e6e8eb'
MUTED = '#9aa0a8'
FAINT = '#6a717c'
ACCENT = '#5b8fea'
ACCENT2 = '#4a7fda'
GREEN = '#26a65b'
AMBER = '#e6911e'
RED = '#e05252'

# the colours of the buttons on the Navigon (g_btPal in navilink.c), by name
BUTTON_PALETTE = [('', '#262b33'), ('blue', '#1e4f9c'), ('green', '#1d6b3f'), ('red', '#8e2428'),
                  ('orange', '#a05510'), ('purple', '#5b349e'), ('pink', '#9a2c6a'), ('teal', '#136b72'),
                  ('yellow', '#8a7410'), ('grey', '#4a505a')]

STATE_COLOURS = {'linked': GREEN, 'port': AMBER, 'silent': AMBER, 'waiting': '#808896', 'stopped': RED}


def family():
    return 'Segoe UI' if nl.IS_WINDOWS else 'DejaVu Sans'


def fonts():
    f = family()
    semi = 'Segoe UI Semibold' if nl.IS_WINDOWS else f
    return {
        'ui': (f, 10), 'small': (f, 9), 'bold': (semi, 10, 'bold') if not nl.IS_WINDOWS else (semi, 10),
        'h1': (semi, 17, 'bold') if not nl.IS_WINDOWS else (semi, 17),
        'h2': (semi, 12, 'bold') if not nl.IS_WINDOWS else (semi, 12),
        'big': (semi, 15, 'bold') if not nl.IS_WINDOWS else (semi, 15),
        'caps': (f, 8, 'bold'),
        'log': ('Consolas', 9) if nl.IS_WINDOWS else ('DejaVu Sans Mono', 9),
    }


def icon_font_family(root):
    """Windows' icon font, if tk can use it (for the pictures of the buttons)"""
    if not nl.IS_WINDOWS:
        return None
    have = set(tkfont.families(root))
    for name in ('Segoe Fluent Icons', 'Segoe MDL2 Assets'):
        if name in have:
            return name
    return None


def dark_title_bar(window):
    """Windows 10/11: the title bar dark too"""
    if not nl.IS_WINDOWS:
        return
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        on = ctypes.c_int(1)
        for attr in (20, 19):       # DWMWA_USE_IMMERSIVE_DARK_MODE (newer, older)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), 4) == 0:
                break
    except Exception:
        pass


def frameless_wanted():
    """2.4: the main window draws its own top (Windows); off in the settings (own_title_bar) or with
    NAVILINK_FRAMELESS=0: Windows' title bar"""
    want = os.environ.get('NAVILINK_FRAMELESS', '')
    if want == '1':
        return True
    try:
        own = nl.on_off(settings_read().get('own_title_bar'), True)
    except Exception:
        own = True
    return nl.IS_WINDOWS and want != '0' and own


def take_off_title_bar(window):
    """Windows: no title bar and no frame. Tk is told so itself (overrideredirect), so that moving and
    resizing keep the window where Tk thinks it is (2.4 first took the frame off behind Tk's back: the
    window's inside slid up and left when it was dragged). Such a window would have no taskbar button:
    WS_EX_APPWINDOW gives it one. The corners round on Windows 11. True when done"""
    if not nl.IS_WINDOWS:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        if window.state() not in ('normal', 'withdrawn'):
            return False            # minimised: done when it is shown again (<Map>)
        if not window.overrideredirect():
            window.overrideredirect(True)
        window.update_idletasks()
        hwnd = user32.GetParent(window.winfo_id())
        GWL_EXSTYLE, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW = -20, 0x00040000, 0x00000080
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        want = (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        if want != ex:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, want)
            if window.state() == 'normal':
                # the taskbar takes the button only when the window is shown again
                window.withdraw()
                window.after(10, window.deiconify)
        try:
            round_ = ctypes.c_int(2)            # DWMWA_WINDOW_CORNER_PREFERENCE: round (Windows 11)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_), 4)
        except Exception:
            pass
        return True
    except Exception:
        return False


def no_owner(window):
    """Windows: the window belongs to no other (Tk may have given it the main window as owner)"""
    if not nl.IS_WINDOWS:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(window.winfo_id())
        set_long = getattr(user32, 'SetWindowLongPtrW', user32.SetWindowLongW)
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        set_long(hwnd, -8, None)                    # GWL_HWNDPARENT: no owner
    except Exception:
        pass


def bring_back(window):
    """the window shown again and made the active one (also when Windows had minimised it)"""
    try:
        if nl.IS_WINDOWS:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(window.winfo_id())
            if user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        window.deiconify()
        window.lift()
        window.focus_force()
    except Exception:
        pass


def not_on_top(window):
    """Windows: the window is not kept over other programs"""
    try:
        window.attributes('-topmost', False)
        if nl.IS_WINDOWS:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            ctypes.windll.user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOTOPMOST,
            # NOSIZE | NOMOVE | NOACTIVATE
    except Exception:
        pass


def activate_on_click(window):
    """a click anywhere in the window makes it the active one (Windows does not always, for a window without
    its frame), so that typing goes to it; a click into a field gives that field the keys"""
    def go(e):
        try:
            if nl.IS_WINDOWS:
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(window.winfo_id())
                if user32.GetForegroundWindow() != hwnd:
                    user32.SetForegroundWindow(hwnd)
            w = e.widget
            if w.winfo_class() in ('Entry', 'TEntry', 'TCombobox', 'Spinbox', 'TSpinbox', 'Text'):
                w.focus_force()
            elif window.focus_get() is None:
                window.focus_force()
        except Exception:
            pass
    window.bind('<ButtonPress-1>', go, add='+')


def fields_take_focus(root):
    """2.5: in windows without Windows' frame, a click into a field did not always give it the keys (Windows
    had not made the window the active one): a click into a field now does that itself"""
    def take(e):
        try:
            e.widget.focus_force()
        except Exception:
            pass
    for cls in ('Entry', 'TEntry', 'TCombobox', 'Spinbox', 'TSpinbox', 'Text'):
        try:
            root.bind_class(cls, '<ButtonPress-1>', take, add='+')
        except Exception:
            pass


def minimise_window(window):
    """a window without a frame cannot be iconified by Tk: Windows does it (its taskbar button stays)"""
    if nl.IS_WINDOWS and window.overrideredirect():
        try:
            import ctypes
            ctypes.windll.user32.ShowWindow(ctypes.windll.user32.GetParent(window.winfo_id()), 6)   # SW_MINIMIZE
            return
        except Exception:
            pass
    window.iconify()


class WindowButtons(tk.Frame):
    """2.4: minimise and close, drawn in the app's colours (the window has no title bar)"""

    def __init__(self, master, on_min, on_close, bg=BG):
        tk.Frame.__init__(self, master, background=bg)
        self.buttons = {}
        for name, glyph, hover, command in (('min', '\u2013', CARD3, on_min), ('close', '\u2715', '#c42b1c',
                                                                                  on_close)):
            if command is None:
                continue                # a window of the app: close only
            b = tk.Label(self, text=glyph, background=bg, foreground=MUTED, width=4, height=1,
                         font=(family(), 12), cursor='hand2')
            b.pack(side='left', padx=(4, 0))
            b.bind('<Enter>', lambda e, b=b, h=hover: b.configure(background=h, foreground='#ffffff'))
            b.bind('<Leave>', lambda e, b=b, bg=bg: b.configure(background=bg, foreground=MUTED))
            b.bind('<ButtonRelease-1>', lambda e, c=command: c())
            self.buttons[name] = b


def drag_window_by(window, *widgets):
    """2.4: the window moves with the mouse held on these (its own top)"""
    start = {}

    def press(e):
        start['at'] = (e.x_root - window.winfo_x(), e.y_root - window.winfo_y())

    def move(e):
        if 'at' in start:
            window.geometry('+%d+%d' % (e.x_root - start['at'][0], e.y_root - start['at'][1]))
    for w in widgets:
        w.bind('<ButtonPress-1>', press, add='+')
        w.bind('<B1-Motion>', move, add='+')


def apply_theme(root):
    """the ttk styles of the app"""
    F = fonts()
    root.configure(background=BG)
    root.option_add('*TCombobox*Listbox.background', CARD2)
    root.option_add('*TCombobox*Listbox.foreground', TEXT)
    root.option_add('*TCombobox*Listbox.selectBackground', ACCENT)
    root.option_add('*TCombobox*Listbox.selectForeground', '#ffffff')
    root.option_add('*TCombobox*Listbox.font', F['ui'])
    root.option_add('*TCombobox*Listbox.borderWidth', 0)
    s = ttk.Style(root)
    s.theme_use('clam')
    s.configure('.', background=BG, foreground=TEXT, font=F['ui'], bordercolor=BORDER, darkcolor=BG,
                lightcolor=BG, troughcolor=CARD, focuscolor=ACCENT, selectbackground=ACCENT,
                selectforeground='#ffffff', insertcolor=TEXT)
    for name, bg in (('', BG), ('Card.', CARD)):
        s.configure(name + 'TFrame', background=bg)
        s.configure(name + 'TLabel', background=bg, foreground=TEXT)
        s.configure(name + 'Muted.TLabel', background=bg, foreground=MUTED)
        s.configure(name + 'Faint.TLabel', background=bg, foreground=FAINT, font=F['small'])
        s.configure(name + 'Bold.TLabel', background=bg, foreground=TEXT, font=F['bold'])
        s.configure(name + 'TCheckbutton', background=bg, foreground=TEXT, indicatorbackground=CARD2,
                    indicatorforeground='#ffffff', indicatormargin=(0, 0, 8, 0), padding=(0, 3),
                    focuscolor=bg)
        s.map(name + 'TCheckbutton', background=[('active', bg)],
              indicatorbackground=[('selected', ACCENT), ('active', CARD3)],
              indicatorforeground=[('selected', '#ffffff')])
        s.configure(name + 'TRadiobutton', background=bg, foreground=TEXT, indicatorbackground=CARD2,
                    indicatorforeground='#ffffff', indicatormargin=(0, 0, 8, 0), padding=(0, 3), focuscolor=bg)
        s.map(name + 'TRadiobutton', background=[('active', bg)],
              indicatorbackground=[('selected', ACCENT), ('active', CARD3)])
    s.configure('H1.TLabel', font=F['h1'], background=BG, foreground=TEXT)
    s.configure('H2.TLabel', font=F['h2'], background=BG, foreground=TEXT)
    s.configure('CardH2.TLabel', font=F['h2'], background=CARD, foreground=TEXT)
    s.configure('Caps.TLabel', font=F['caps'], background=CARD, foreground=MUTED)
    s.configure('Big.TLabel', font=F['big'], background=CARD, foreground=TEXT)
    s.configure('Warn.TLabel', background=CARD, foreground=AMBER)
    s.configure('Bad.TLabel', background=CARD, foreground=RED)
    s.configure('Banner.TFrame', background='#3a2a12')
    s.configure('Banner.TLabel', background='#3a2a12', foreground='#ffd9a0')
    s.configure('Sep.TFrame', background='#23272e')
    # 2.4: the pages of the settings, on the left
    s.configure('Nav.TButton', background=SIDE, foreground=MUTED, bordercolor=SIDE, lightcolor=SIDE, darkcolor=SIDE,
                focuscolor=SIDE, padding=(14, 8), anchor='w', font=F['ui'])
    s.map('Nav.TButton', background=[('pressed', CARD), ('active', '#0c0e11')], foreground=[('active', TEXT)],
          lightcolor=[('active', '#0c0e11')], darkcolor=[('active', '#0c0e11')], bordercolor=[('focus', SIDE)])
    s.configure('NavOn.TButton', background=CARD, foreground=TEXT, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD,
                focuscolor=CARD, padding=(14, 8), anchor='w', font=F['bold'])
    s.map('NavOn.TButton', background=[('active', CARD)], lightcolor=[('active', CARD)], darkcolor=[('active', CARD)],
          bordercolor=[('focus', CARD)])

    s.configure('TButton', background=CARD2, foreground=TEXT, bordercolor=BORDER, lightcolor=CARD2,
                darkcolor=CARD2, focuscolor=CARD2, padding=(14, 6), relief='flat', font=F['ui'])
    s.map('TButton', background=[('disabled', CARD), ('pressed', CARD3), ('active', CARD3)],
          foreground=[('disabled', FAINT)], lightcolor=[('active', CARD3)], darkcolor=[('active', CARD3)],
          bordercolor=[('focus', ACCENT)])
    s.configure('Accent.TButton', background=ACCENT, foreground='#ffffff', bordercolor=ACCENT, lightcolor=ACCENT,
                darkcolor=ACCENT, focuscolor=ACCENT)
    s.map('Accent.TButton', background=[('disabled', CARD2), ('pressed', ACCENT2), ('active', ACCENT2)],
          lightcolor=[('active', ACCENT2)], darkcolor=[('active', ACCENT2)], bordercolor=[('focus', '#9cc0ff')])
    s.configure('Danger.TButton', foreground='#ff9a9a')
    s.configure('Small.TButton', padding=(10, 3), font=F['small'])
    s.configure('Link.TButton', background=CARD, foreground='#7fb0ff', bordercolor=CARD, lightcolor=CARD,
                darkcolor=CARD, padding=(0, 2), font=F['small'], width=0, anchor='w')
    s.configure('Credit.TButton', background=CARD, foreground='#7fb0ff', bordercolor=CARD, lightcolor=CARD,
                darkcolor=CARD, padding=(0, 0), font=F['ui'], width=0, anchor='w')
    s.map('Credit.TButton', background=[('active', CARD)], foreground=[('active', '#a9c9ff')],
          lightcolor=[('active', CARD)], darkcolor=[('active', CARD)], bordercolor=[('focus', CARD)])
    s.map('Link.TButton', background=[('active', CARD)], foreground=[('active', '#a9c9ff'), ('disabled', FAINT)],
          lightcolor=[('active', CARD)], darkcolor=[('active', CARD)], bordercolor=[('focus', CARD)])

    for name in ('TEntry', 'TCombobox'):
        s.configure(name, fieldbackground=CARD2, foreground=TEXT, bordercolor=BORDER, lightcolor=CARD2,
                    darkcolor=CARD2, insertcolor=TEXT, padding=(8, 5), arrowcolor=MUTED, background=CARD2)
        s.map(name, bordercolor=[('focus', ACCENT)], lightcolor=[('focus', CARD2)],
              fieldbackground=[('readonly', CARD2), ('disabled', CARD)], foreground=[('disabled', FAINT)],
              selectbackground=[('readonly', CARD2)], selectforeground=[('readonly', TEXT)],
              background=[('active', CARD3)])
    s.configure('Treeview', background=CARD, fieldbackground=CARD, foreground=TEXT, bordercolor=CARD,
                lightcolor=CARD, darkcolor=CARD, rowheight=30, font=F['ui'])
    s.map('Treeview', background=[('selected', '#24406e')], foreground=[('selected', '#ffffff')])
    s.configure('Treeview.Heading', background=CARD, foreground=MUTED, bordercolor=CARD, lightcolor=CARD,
                darkcolor=CARD, font=F['caps'], relief='flat', padding=(6, 4))
    s.map('Treeview.Heading', background=[('active', CARD)])
    s.layout('Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    for orient in ('Vertical', 'Horizontal'):
        s.configure(orient + '.TScrollbar', background=CARD2, troughcolor=CARD, bordercolor=CARD,
                    lightcolor=CARD2, darkcolor=CARD2, arrowcolor=MUTED, relief='flat', gripcount=0)
        s.map(orient + '.TScrollbar', background=[('active', CARD3)])
    return F


# ---------------------------------------------------------------------------
# small drawn parts
# ---------------------------------------------------------------------------

def rounded(canvas, x0, y0, x1, y1, r, **kw):
    """a rounded rectangle on a canvas"""
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1,
           x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(pts, smooth=True, splinesteps=12, **kw)


class Pill(tk.Canvas):
    """the state of the link: a dot and a word or two in a rounded frame"""

    def __init__(self, master, font, bg=BG):
        tk.Canvas.__init__(self, master, height=32, width=260, background=bg, highlightthickness=0, bd=0)
        self.font = tkfont.Font(root=master, font=font)
        self.set('Waiting for the Navigon', STATE_COLOURS['waiting'])

    def set(self, text, colour):
        self.delete('all')
        w = self.font.measure(text) + 44
        self.configure(width=w)
        rounded(self, 1, 1, w - 1, 31, 15, fill=CARD, outline=BORDER)
        self.create_oval(14, 11, 24, 21, fill=colour, outline='')
        self.create_text(32, 16, text=text, anchor='w', fill=TEXT, font=self.font)


class Meter(tk.Canvas):
    """a thin bar, 0..100"""

    def __init__(self, master, width=120):
        tk.Canvas.__init__(self, master, height=6, width=width, background=CARD, highlightthickness=0, bd=0)
        self.value = None
        self.bind('<Configure>', lambda e: self.set(self.value))

    def set(self, value, colour=ACCENT):
        self.value = value
        self.delete('all')
        w = max(10, self.winfo_width())
        rounded(self, 0, 0, w, 6, 3, fill=CARD2, outline='')
        if value is not None:
            v = max(0.0, min(100.0, float(value)))
            if v > 0:
                rounded(self, 0, 0, max(6, w * v / 100.0), 6, 3, fill=colour, outline='')


def card(master, padding=16):
    """a card: a frame with a 1-pixel border"""
    outer = tk.Frame(master, background=BORDER, bd=0, highlightthickness=0)
    inner = ttk.Frame(outer, style='Card.TFrame', padding=padding)
    inner.pack(fill='both', expand=True, padx=1, pady=1)
    return outer, inner


def fit(text, font, width):
    """text shortened with ... to fit width pixels"""
    if not text or width <= 10 or font.measure(text) <= width:
        return text
    while text and font.measure(text + '...') > width:
        text = text[:-1]
    return text.rstrip() + '...'


class FitLabel(ttk.Label):
    """a label that shortens its text to its width"""

    def __init__(self, master, text='', **kw):
        ttk.Label.__init__(self, master, **kw)
        self.full = text
        self._font = tkfont.Font(root=master, font=kw.get('font') or ttk.Style(master).lookup(
            kw.get('style', 'TLabel'), 'font') or fonts()['ui'])
        self.bind('<Configure>', lambda e: self._show())
        self._show()

    def set(self, text):
        if text != self.full:
            self.full = text
            self._show()

    def _show(self):
        self.configure(text=fit(self.full, self._font, self.winfo_width() - 4 if self.winfo_width() > 20 else 400))


# ---------------------------------------------------------------------------
# tabs, and the About page
# ---------------------------------------------------------------------------

CREATOR = 'RedZone02'
CREATOR_URL = 'https://github.com/RedZone02'
NOTICES_NAME = 'THIRD-PARTY-NOTICES.txt'

# what NaviLink is built on, and the services it uses (licences: THIRD-PARTY-NOTICES.txt)
CREDITS = [
    ('Python', 'https://www.python.org/'),
    ('pyserial', 'https://github.com/pyserial/pyserial'),
    ('pystray', 'https://github.com/moses-palmer/pystray'),
    ('Pillow', 'https://python-pillow.org/'),
    ('pycaw', 'https://github.com/AndreMiras/pycaw'),
    ('comtypes', 'https://github.com/enthought/comtypes'),
    ('psutil', 'https://github.com/giampaolo/psutil'),
    ('Python/WinRT', 'https://github.com/pywinrt/pywinrt'),
    ('PresentMon by Intel', 'https://github.com/GameTechDev/PresentMon'),
    ('NSIS (the installer)', 'https://nsis.sourceforge.io/'),
]
# the projects NaviLink works with, made by others (not part of it): thank you
THANKS = [
    ('WebNowPlaying', 'by keifufu and Trevor Hamilton: what plays in the browser',
     'https://github.com/keifufu/WebNowPlaying'),
    ('LibreHardwareMonitor', 'temperatures, fans and the fan boost',
     'https://github.com/LibreHardwareMonitor/LibreHardwareMonitor'),
    ('obs-websocket', 'OBS\'s remote control, for the OBS screen', 'https://github.com/obsproject/obs-websocket'),
    ('tarkov-dev-svg-maps', 'by Shebuka and others: the Tarkov map pictures (CC BY-NC-SA 4.0)',
     'https://github.com/the-hideout/tarkov-dev-svg-maps'),
]
SERVICES = [
    ('Weather data by Open-Meteo.com', 'https://open-meteo.com/'),
    ('Town lookup by ip-api.com', 'https://ip-api.com/'),
    ('Lyrics by LRCLIB', 'https://lrclib.net/'),
    ('Tarkov quests and extracts by tarkov.dev', 'https://tarkov.dev/'),
    ('Discord: voice and messages', 'https://discord.com/developers/applications'),
]


class Tabs(tk.Canvas):
    """a row of tabs (words with a line under the chosen one)"""

    def __init__(self, master, names, command, font, bg=BG):
        tk.Canvas.__init__(self, master, height=36, background=bg, highlightthickness=0, bd=0, cursor='hand2')
        self.names, self.command, self.bg = list(names), command, bg
        self.font = tkfont.Font(root=master, font=font)
        self.current = self.names[0]
        self.spans = []
        self.bind('<Button-1>', self.on_click)
        self.bind('<Configure>', lambda e: self.draw())
        self.draw()

    def draw(self):
        self.delete('all')
        w = max(self.winfo_width(), 200)
        self.create_line(0, 35, w, 35, fill=BORDER)
        x = 0
        self.spans = []
        for name in self.names:
            tw = self.font.measure(name)
            now = name == self.current
            self.create_text(x + 4, 16, text=name, anchor='w', font=self.font, fill=TEXT if now else MUTED)
            if now:
                self.create_rectangle(x, 33, x + tw + 8, 36, fill=ACCENT, outline='')
            self.spans.append((x, x + tw + 8, name))
            x += tw + 34

    def on_click(self, event):
        for x0, x1, name in self.spans:
            if x0 <= event.x <= x1 + 10:
                self.select(name)
                return

    def select(self, name):
        if name in self.names and name != self.current:
            self.current = name
            self.draw()
            self.command(name)


def about_page(master, app, F, navigon=''):
    """who made NaviLink, its version, and what it is built on"""
    page = ttk.Frame(master)
    top_o, top = card(page, padding=(22, 16, 22, 16))
    top_o.pack(fill='x')
    head = ttk.Frame(top, style='Card.TFrame')
    head.pack(fill='x')
    if getattr(app, '_head_photo', None) is not None:
        ttk.Label(head, image=app._head_photo, style='Card.TLabel').pack(side='left', padx=(0, 14))
    names = ttk.Frame(head, style='Card.TFrame')
    names.pack(side='left')
    ttk.Label(names, text='NaviLink', style='Big.TLabel').pack(anchor='w')
    ttk.Label(names, text='PC %s' % nl.VERSION + ('   \u00b7   Navigon: %s' % navigon if navigon else ''),
              style='Card.Muted.TLabel').pack(anchor='w')
    ttk.Label(top, text='Turns a Navigon 40 Premium into a small touch screen for this PC: the music and its '
              'lyrics, Discord voice and messages, the volume mixer, the PC\'s temperatures and graphs, game mode '
              'with FPS, OBS, a focus timer, the clock and weather, your own buttons and power buttons.',
              style='Card.TLabel', wraplength=820, justify='left').pack(anchor='w', pady=(12, 12))
    by = ttk.Frame(top, style='Card.TFrame')
    by.pack(fill='x')
    ttk.Label(by, text='CREATED BY', style='Caps.TLabel').pack(anchor='w')
    row = ttk.Frame(by, style='Card.TFrame')
    row.pack(anchor='w', pady=(4, 0))
    ttk.Label(row, text=CREATOR, style='CardH2.TLabel').pack(side='left')
    ttk.Button(row, text=CREATOR_URL.replace('https://', ''), style='Link.TButton',
               command=lambda: app.open_path(CREATOR_URL)).pack(side='left', padx=(14, 0), pady=(3, 0))
    ttk.Label(by, text='\u00a9 2026 %s  \u00b7  open source, MIT licence' % CREATOR,
              style='Card.Faint.TLabel').pack(anchor='w', pady=(6, 0))

    lo_o, lo = card(page, padding=(22, 12, 22, 14))
    lo_o.pack(fill='both', expand=True, pady=(12, 0))
    for c in range(3):
        lo.columnconfigure(c, weight=1, uniform='a')
    built = ttk.Frame(lo, style='Card.TFrame')
    built.grid(row=0, column=0, sticky='nsew', padx=(0, 16))
    thanks = ttk.Frame(lo, style='Card.TFrame')
    thanks.grid(row=0, column=1, sticky='nsew', padx=(0, 16))
    right = ttk.Frame(lo, style='Card.TFrame')
    right.grid(row=0, column=2, sticky='nsew')

    def item(parent, name, url, **grid):
        b = ttk.Button(parent, text=name, style='Credit.TButton', cursor='hand2', command=lambda: app.open_path(url))
        if grid:
            b.grid(sticky='w', pady=(3, 0), **grid)
        else:
            b.pack(anchor='w', pady=(3, 0))

    ttk.Label(built, text='BUILT WITH', style='Caps.TLabel').grid(row=0, column=0, columnspan=2, sticky='w')
    half = (len(CREDITS) + 1) // 2
    for i, c in enumerate(CREDITS):           # two short columns: all of it fits the window
        item(built, *c, row=1 + i % half, column=i // half, padx=(0, 14))
    ttk.Label(thanks, text='THANKS TO', style='Caps.TLabel').pack(anchor='w')
    for name, what, url in THANKS:
        item(thanks, name, url)
        ttk.Label(thanks, text=what, style='Card.Faint.TLabel', wraplength=250, justify='left').pack(anchor='w')
    ttk.Label(right, text='DATA AND SERVICES', style='Caps.TLabel').pack(anchor='w')
    for c in SERVICES:
        item(right, *c)
    ttk.Label(right, text='Discord, Windows, OBS and Navigon are trademarks of their owners; NaviLink is not '
              'made or endorsed by them.', style='Card.Faint.TLabel', wraplength=250, justify='left').pack(
        anchor='w', pady=(12, 0))
    notices = os.path.join(nl.HERE, NOTICES_NAME)
    b = ttk.Button(right, text='Licences', style='Small.TButton', command=lambda: app.open_path(notices))
    b.pack(anchor='w', pady=(12, 0))
    if not os.path.exists(notices):
        b.state(['disabled'])
    return page


# ---------------------------------------------------------------------------
# the settings file: read and written back with its notes
# ---------------------------------------------------------------------------

SETTING_KEYS = ('weather_city', 'weather_units', 'discord_client_id', 'discord_client_secret', 'power_buttons',
                'game_programs', 'not_games', 'message_banners', 'banners_in_games',     # 2.3
                'discord_messages_in_dnd', 'discord_watch_channels',                    # 2.3.1
                'lyrics', 'obs_password', 'obs_port', 'obs_mic', 'own_title_bar',       # 2.4
                'tarkov_map', 'tarkov_mode', 'tarkov_auto_open', 'tarkov_delete_screenshots',   # 2.5
                'tarkov_screenshots', 'tarkov_logs')


def settings_path():
    return os.path.join(nl.HERE, nl.SETTINGS_NAME)


def settings_read(path=None):
    return nl.load_settings(nl.Output(None), path or settings_path())


def settings_write(values, path=None):
    """changes the values in the file, keeps everything else (notes, other lines) as it is"""
    nl.settings_write(values, path or settings_path())


# ---------------------------------------------------------------------------
# the buttons file
# ---------------------------------------------------------------------------

ACTION_WORDS = [            # (word in the file, what the editor calls it, what goes after it)
    ('run', 'Start a program', 'Program (and what to give it)'),
    ('focus', 'Switch to it, or start it', 'Program (and what to give it)'),
    ('open', 'Open a file, folder or web page', 'File, folder or web address'),
    ('keys', 'Press keys', 'Keys, e.g. ctrl+shift+esc'),
    ('type', 'Type text', 'Text'),
    ('audio', 'Switch the sound output', '"next", or part of the name of an output'),
    ('script', 'Run a script (no window)', 'Command or .bat file'),
    ('lock', 'Lock the PC', ''),
]
PICTURE_HINT = ('app: the program\'s own icon. Or a picture file (File...), a name from the list, '
                'one letter, or U+E700. Empty: the first letter.')
ACTION_HINTS = {
    'run': 'e.g.  notepad.exe   or   "C:\\Program Files\\App\\app.exe" --flag   (%APPDATA% and the like work)',
    'focus': 'Like the taskbar: its window comes to the front (restored if minimized); if it is not running, '
             'it starts. Tapped again: its next window, or it minimizes.  e.g.  vivaldi.exe',
    'open': 'e.g.  https://youtube.com   or   C:\\Users\\Me\\Downloads   or   a document',
    'keys': 'Together with +, one after another with spaces: ctrl+c ctrl+v.  Names: ctrl shift alt win, a-z, '
            '0-9, f1-f24, enter esc tab space, up down left right, play next prev mute volumeup ...',
    'type': 'Typed where the cursor is, as if from the keyboard.',
    'audio': '"next" goes round all outputs; a name picks one, e.g. Headphones',
    'script': 'Runs hidden, e.g.  C:\\Tools\\backup.bat',
    'lock': 'Locks the PC (like Win+L).',
}


def buttons_path():
    return os.path.join(nl.HERE, nl.BUTTONS_NAME)


class Entry(object):
    """one button in the editor"""
    __slots__ = ('name', 'icon', 'colour', 'action', 'arg')

    def __init__(self, name='', icon='', colour='', action='run', arg=''):
        self.name, self.icon, self.colour, self.action, self.arg = name, icon, colour, action, arg

    def line(self):
        name = self.name.replace('|', '/').strip()
        what = self.action if self.action == 'lock' else ('%s %s' % (self.action, self.arg.strip()))
        return '%-14s | %-10s | %-6s | %s' % (name, self.icon.replace('|', '').strip(), self.colour, what)

    def problem(self):
        """None, or what is wrong with it (the same check as when NaviLink reads the file)"""
        if not self.name.strip():
            return 'The button needs a name.'
        _, problems = nl.parse_buttons(self.line())
        if problems:
            text = problems[0][1]
            return text[:1].upper() + text[1:] + '.'
        return None


def buttons_read(path=None):
    """(header notes, entries, lines that could not be read)"""
    path = path or buttons_path()
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except OSError:
        text = nl.BUTTONS_TEMPLATE % {
            'icons': ', '.join(nl.ICON_GLYPHS),
            'colours': ', '.join(c for c in nl.BUTTON_COLOURS if c and c not in ('default', 'gray'))}
    header, entries, bad, started = [], [], [], False
    names = {v: k for k, v in nl.BUTTON_COLOURS.items() if k not in ('default', 'gray')}
    for number, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not started and (not stripped or stripped.startswith('#')):
            header.append(raw)
            continue
        if not stripped or stripped.startswith('#'):
            continue
        started = True
        got, problems = nl.parse_buttons(raw)
        if got:
            b = got[0]
            entries.append(Entry(b.name, b.icon, names.get(b.colour, ''), b.action, b.arg))
        else:
            bad.append(stripped)
    while header and not header[-1].strip():
        header.pop()
    return header, entries, bad


def buttons_write(header, entries, bad=(), path=None):
    path = path or buttons_path()
    lines = list(header) + ['']
    lines += [e.line().rstrip() for e in entries]
    if bad:
        lines += ['', '# Lines NaviLink could not read (kept here as notes):']
        lines += ['# ' + b for b in bad]
    tmp = path + '.new'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# pop-up windows
# ---------------------------------------------------------------------------

class Dialog(tk.Toplevel):
    """a pop-up window of the app, in front of the main window"""

    def __init__(self, app, title, size):
        tk.Toplevel.__init__(self, app.root, background=BG)
        self.app = app
        self.F = fonts()
        self.title(title)
        self.geometry(size)
        # 2.5: without Windows' frame, a window of its own (as the main window, which comes and goes with
        # Alt+Tab as it should); else in front of the main window, as before
        self.own_window = frameless_wanted() and nl.IS_WINDOWS
        if not self.own_window:
            self.transient(app.root)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda e: self.close())
        try:
            if getattr(app, '_icon_photo', None) is not None:
                self.iconphoto(False, app._icon_photo)
        except Exception:
            pass
        dark_title_bar(self)
        # 2.4: as the main window: no title bar of Windows, a top of its own (drag it there) with Close
        self.top_bar = None
        if frameless_wanted():
            bar = self.top_bar = tk.Frame(self, background=TOPBAR, height=36)
            bar.pack(side='top', fill='x')
            bar.pack_propagate(False)
            name = tk.Label(bar, text=title.replace('NaviLink - ', ''), background=TOPBAR, foreground=MUTED,
                            font=fonts()['small'])
            name.pack(side='left', padx=14)
            WindowButtons(bar, None, self.close, bg=TOPBAR).pack(side='right', fill='y')
            drag_window_by(self, bar, name)
            if nl.IS_WINDOWS:
                try:
                    self.overrideredirect(True)
                except tk.TclError:
                    pass
                # 2.5: Tk's window without a frame stayed over other programs after Alt+Tab, and Windows would
                # not give it the keys. Now made as the main window is: no owner, its own taskbar button and
                # place in Alt+Tab / Win+Tab, not over other programs, shown again (still without the frame)
                # when Windows brings it back, made the active one when clicked
                self.after(20, self.become_own_window)
                self.bind('<Map>', self.on_map, add='+')
                activate_on_click(self)
            grip = ttk.Sizegrip(self)
            grip.place(relx=1.0, rely=1.0, anchor='se')
            self.after(300, grip.lift)

    def become_own_window(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        no_owner(self)
        take_off_title_bar(self)
        self.after(80, lambda: (not_on_top(self), bring_back(self)))

    def on_map(self, event):
        if event.widget is self:
            self.after(10, lambda: take_off_title_bar(self))

    @staticmethod
    def screen_h(app):
        try:
            return app.root.winfo_screenheight()
        except Exception:
            return 900

    def centre(self):
        self.update_idletasks()
        root = self.app.root
        try:
            x = root.winfo_rootx() + (root.winfo_width() - self.winfo_width()) // 2
            y = root.winfo_rooty() + (root.winfo_height() - self.winfo_height()) // 3
            self.geometry('+%d+%d' % (max(0, x), max(0, y)))
        except Exception:
            pass

    def modal(self):
        self.centre()
        if self.own_window:
            # a window of its own is not modal: a grab would leave the main window dead when Alt+Tab'ed to
            return
        self.grab_again()
        # 2.5: once more after the window got its own place in Alt+Tab (it is hidden and shown for that)
        self.after(150, self.grab_again)

    def grab_again(self):
        try:
            if self.winfo_exists() and self.winfo_viewable():
                self.grab_set()
                self.focus_force()
        except tk.TclError:
            pass

    def footer(self, note=''):
        bar = ttk.Frame(self, padding=(20, 12, 20, 16))
        bar.pack(side='bottom', fill='x')
        ttk.Frame(self, style='Sep.TFrame', height=1).pack(side='bottom', fill='x')
        if note:
            ttk.Label(bar, text=note, style='Muted.TLabel', font=self.F['small']).pack(side='left')
        return bar

    def close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        self.app.dialog_closed(self)


def section(master, title, subtitle=''):
    outer, inner = card(master, padding=(18, 14, 18, 16))
    outer.pack(fill='x', pady=(0, 12))
    ttk.Label(inner, text=title, style='CardH2.TLabel').grid(row=0, column=0, columnspan=4, sticky='w')
    if subtitle:
        ttk.Label(inner, text=subtitle, style='Card.Muted.TLabel', font=fonts()['small'], wraplength=520,
                  justify='left').grid(row=1, column=0, columnspan=4, sticky='w', pady=(2, 8))
    else:
        ttk.Frame(inner, style='Card.TFrame', height=8).grid(row=1, column=0)
    return inner


# 2.4: the colours of the screens on the Navigon (the menu's tiles)
MODE_COLOURS = {1: '#E06C9F', 2: '#7C86F5', 3: '#4CC47D', 4: '#F07A5A', 5: '#6FD3C8', 6: '#F0B86A', 7: '#C9CDD3',
                8: '#7FA8F0', 9: '#A47BE0', 10: '#5B8FEA', 11: '#F0474F', 12: '#E0A458'}
MODE_SHORT = {4: 'Focus'}           # as the Navigon writes them on its tiles


class MenuEditor(tk.Canvas):
    """2.4: the Navigon's menu as two small Navigons (its two pages) and a tray of the hidden screens;
    the tiles are dragged where they should go (a right-click hides or shows one)"""

    PW, PH = 364, 206               # one page: the Navigon's 480 x 272, smaller
    GAP = 20
    TOP = 26                        # the pages' names above them
    TRAY_Y = 270
    TRAY_H = 90
    TW, TH = 80, 70                 # a tile
    PAD = 10

    def __init__(self, master, app, font, small, on_change):
        tk.Canvas.__init__(self, master, width=2 * self.PW + self.GAP, height=self.TRAY_Y + self.TRAY_H + 4,
                           background=CARD, highlightthickness=0, bd=0)
        self.app = app
        self.font = font
        self.small = small
        self.on_change = on_change
        self.drag = None            # (screen, ghost items, offset)
        self.target = None
        self.bind('<ButtonPress-1>', self.press)
        self.bind('<B1-Motion>', self.motion)
        self.bind('<ButtonRelease-1>', self.release)
        self.bind('<ButtonPress-3>', self.right)
        self.draw()

    # ---- the model: what the Navigon said
    def model(self):
        menu = getattr(self.app, 'menu', None)
        if not menu:
            return None
        order, hidden = list(menu['order']), int(menu['hidden'])
        shown = [v for v in order if not (hidden >> v) & 1]
        return order, hidden, shown, [v for v in order if (hidden >> v) & 1]

    # ---- where things are
    def page_x(self, page):
        return page * (self.PW + self.GAP)

    def cell(self, index):
        """the box of place index (0..15) on the pages"""
        page, c = divmod(index, 8)
        x0 = self.page_x(page) + self.PAD + (c % 4) * (self.TW + 6)
        y0 = self.TOP + self.PAD + (c // 4) * (self.TH + 6)
        return x0, y0, x0 + self.TW, y0 + self.TH

    def tray_cell(self, i):
        x0 = 10 + i * (self.TW + 8)
        y0 = self.TRAY_Y + (self.TRAY_H - self.TH) // 2
        return x0, y0, x0 + self.TW, y0 + self.TH

    def where(self, x, y):
        """('hide',) over the tray; ('place', index) over a page; None elsewhere"""
        if y >= self.TRAY_Y - 6:
            return ('hide',)
        for page in (0, 1):
            px = self.page_x(page)
            if px <= x < px + self.PW and self.TOP <= y < self.TOP + self.PH:
                col = max(0, min(3, int((x - px - self.PAD) // (self.TW + 6))))
                row = 0 if y - self.TOP - self.PAD < self.TH + 3 else 1
                return ('place', page * 8 + row * 4 + col)
        return None

    def tile_at(self, x, y):
        for item in self.find_overlapping(x, y, x, y):
            for tag in self.gettags(item):
                if tag.startswith('m') and tag[1:].isdigit():
                    return int(tag[1:])
        return None

    def centre_of(self, v):
        """for the tests: the middle of the tile of screen v"""
        box = self.bbox('m%d' % v)
        return None if box is None else ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)

    # ---- drawing
    def tile(self, v, box, tag, faded=False):
        x0, y0, x1, y1 = box
        col = MODE_COLOURS.get(v, ACCENT)
        rounded(self, x0, y0, x1, y1, 10, fill='#16181c' if not faded else '#101215', outline='', tags=tag)
        cx = (x0 + x1) // 2
        rounded(self, cx - 11, y0 + 12, cx + 11, y0 + 34, 7, fill=col if not faded else '#3a3f47', outline='',
                tags=tag)
        name = MODE_SHORT.get(v, nl.MODE_NAMES.get(v, str(v)))
        self.create_text(cx, y0 + 51, text=name, fill=TEXT if not faded else MUTED, font=self.small, tags=tag)

    def draw(self):
        self.delete('all')
        m = self.model()
        if m is None:
            self.create_text(10, 20, anchor='nw', fill=MUTED, font=self.font, width=2 * self.PW,
                             text='Connect the Navigon to see and change its menu.')
            self.configure(height=60)
            return
        self.configure(height=self.TRAY_Y + self.TRAY_H + 4)
        order, hidden, shown, off = m
        pages = 2 if len(shown) > 8 else 1
        for page in range(2):
            px = self.page_x(page)
            self.create_text(px + 2, 4, anchor='nw', text='Page %d' % (page + 1), fill=MUTED, font=self.small)
            rounded(self, px, self.TOP, px + self.PW, self.TOP + self.PH, 16, fill='#000000', outline='#23272e',
                    width=5)
            for c in range(8):
                i = page * 8 + c
                box = self.cell(i)
                if i < len(shown):
                    self.tile(shown[i], box, ('m%d' % shown[i], 'tile'))
                else:
                    rounded(self, box[0], box[1], box[2], box[3], 10, fill='', outline='#2a2e35', dash=(4, 3))
            by = self.TOP + self.PH - 30
            bar = '‹ %d/%d ›     Settings     Close' % (page + 1, pages) if page < pages else \
                '(an empty page is not shown)'
            self.create_text(px + 14, by + 8, anchor='nw', text=bar, fill=FAINT, font=self.small)
        rounded(self, 0, self.TRAY_Y, 2 * self.PW + self.GAP, self.TRAY_Y + self.TRAY_H, 14, fill='',
                outline='#2a2e35', dash=(6, 4), width=2)
        self.create_text(12, self.TRAY_Y - 20, anchor='nw', text='Hidden', fill=MUTED, font=self.small)
        for i, v in enumerate(off):
            self.tile(v, self.tray_cell(i), ('m%d' % v, 'tile'), faded=True)
        x = 10 + len(off) * (self.TW + 8) + 10
        self.create_text(x, self.TRAY_Y + self.TRAY_H // 2, anchor='w', fill=FAINT, font=self.small,
                         text='Drag a tile here to take it off the Navigon (right-click works too).' if not off
                         else 'Drag back up to show it again.')

    # ---- dragging
    def press(self, e):
        v = self.tile_at(e.x, e.y)
        if v is None or self.model() is None:
            return
        box = self.bbox('m%d' % v)
        ghost = [rounded(self, e.x - 40, e.y - 35, e.x + 40, e.y + 35, 10, fill='#1e2228', outline=ACCENT, width=2),
                 self.create_text(e.x, e.y + 17, text=MODE_SHORT.get(v, nl.MODE_NAMES.get(v, str(v))), fill=TEXT,
                                  font=self.small)]
        dot = MODE_COLOURS.get(v, ACCENT)
        ghost.append(rounded(self, e.x - 12, e.y - 25, e.x + 12, e.y - 1, 7, fill=dot, outline=''))
        self.itemconfigure('m%d' % v, state='hidden')
        self.drag = (v, ghost, (e.x, e.y), box)

    def motion(self, e):
        if self.drag is None:
            return
        v, ghost, (lx, ly), box = self.drag
        for item in ghost:
            self.move(item, e.x - lx, e.y - ly)
        self.drag = (v, ghost, (e.x, e.y), box)
        self.show_target(self.where(e.x, e.y))

    def show_target(self, target):
        self.delete('target')
        self.target = target
        if target is None:
            return
        if target[0] == 'hide':
            rounded(self, 0, self.TRAY_Y, 2 * self.PW + self.GAP, self.TRAY_Y + self.TRAY_H, 14, fill='',
                    outline=ACCENT, width=2, tags='target')
        else:
            m = self.model()
            index = min(target[1], len(m[2]) - (0 if self.drag[0] in m[3] else 1)) if m else target[1]
            x0, y0, x1, y1 = self.cell(index)
            rounded(self, x0 - 2, y0 - 2, x1 + 2, y1 + 2, 11, fill='', outline=ACCENT, width=3, tags='target')
        for item in self.drag[1]:
            self.tag_raise(item)

    def release(self, e):
        if self.drag is None:
            return
        v = self.drag[0]
        target = self.where(e.x, e.y)
        self.drag = None
        self.delete('target')
        if target is not None:
            self.apply(v, target)
        self.draw()

    def right(self, e):
        v = self.tile_at(e.x, e.y)
        m = self.model()
        if v is None or m is None:
            return
        self.apply(v, ('place', len(m[2])) if v in m[3] else ('hide',))
        self.draw()

    def apply(self, v, target):
        """the screen v moved: to place index, or into the tray"""
        m = self.model()
        if m is None:
            return
        order, hidden, shown, off = m
        shown = [x for x in shown if x != v]
        off = [x for x in off if x != v]
        if target[0] == 'hide':
            if not shown:
                return                  # one screen at least stays in the menu
            off.append(v)
        else:
            shown.insert(max(0, min(target[1], len(shown))), v)
        new_hidden = sum(1 << x for x in off)
        new_order = shown + off
        if (new_order, new_hidden) != (order, hidden):
            self.on_change(new_order, new_hidden)


class SettingsDialog(Dialog):
    """navilink_settings.txt as a window: 2.4, a page for each part, chosen on the left"""

    PAGES = ('General', 'Navigon menu', 'Game mode', 'Tarkov map', 'Messages', 'Music & lyrics', 'OBS', 'Discord',
             'Weather')

    def __init__(self, app, path=None):
        Dialog.__init__(self, app, 'NaviLink - Settings', '1060x%d' % min(760, self.screen_h(app) - 80))
        self.minsize(900, 560)
        self.path = path or settings_path()
        values = settings_read(self.path)
        self.before = dict((k, values.get(k, '')) for k in SETTING_KEYS)
        for k in ('message_banners', 'banners_in_games', 'discord_messages_in_dnd', 'lyrics', 'own_title_bar',
                  'tarkov_map', 'tarkov_auto_open'):
            self.before[k] = 'on' if nl.on_off(self.before[k], True) else 'off'
        self.before['tarkov_delete_screenshots'] = 'on' if nl.on_off(self.before['tarkov_delete_screenshots'],
                                                                       False) else 'off'
        self.before['tarkov_mode'] = 'pve' if self.before['tarkov_mode'].strip().lower() == 'pve' else 'pvp'
        if not self.before['obs_port'].strip():
            self.before['obs_port'] = '4455'
        F = self.F

        bar = self.footer('Saving restarts NaviLink so that the changes count. The menu, the games and the '
                          'Tarkov quests chosen here count at once.')
        self.save_button = ttk.Button(bar, text='Save', style='Accent.TButton', command=self.save)
        self.save_button.pack(side='right')
        ttk.Button(bar, text='Cancel', command=self.close).pack(side='right', padx=(0, 8))

        # the side: NaviLink, the link's state, the pages
        side = tk.Frame(self, background=SIDE, width=210)
        side.pack(side='left', fill='y')
        side.pack_propagate(False)
        tk.Label(side, text='NaviLink', background=SIDE, foreground=TEXT, font=F['h1'], anchor='w').pack(
            fill='x', padx=18, pady=(18, 2))
        linked = str(getattr(app, 'state', '')).startswith('linked')
        tk.Label(side, text='● Navigon connected' if linked else '○ Navigon not connected',
                 background=SIDE, foreground=GREEN if linked else MUTED, font=F['small'], anchor='w').pack(
            fill='x', padx=18, pady=(0, 14))
        self.nav = {}
        for name in self.PAGES:
            b = ttk.Button(side, text=name, style='Nav.TButton', command=lambda n=name: self.show_page(n))
            b.pack(fill='x', padx=10, pady=1)
            self.nav[name] = b
        tk.Label(side, text='%s · by %s' % (nl.VERSION, CREATOR), background=SIDE, foreground=FAINT,
                 font=F['small'], anchor='w').pack(side='bottom', fill='x', padx=18, pady=12)

        # a scrolling body, for small screens
        body_canvas = tk.Canvas(self, background=BG, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(self, orient='vertical', command=body_canvas.yview)
        body = ttk.Frame(body_canvas, padding=(26, 22, 18, 8))
        window = body_canvas.create_window(0, 0, window=body, anchor='nw')
        body.bind('<Configure>', lambda e: body_canvas.configure(scrollregion=body_canvas.bbox('all')))
        body_canvas.bind('<Configure>', lambda e: body_canvas.itemconfigure(window, width=e.width))
        body_canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y', padx=(0, 4))
        body_canvas.pack(fill='both', expand=True)
        self._wheel(body_canvas)
        self.body_canvas = body_canvas
        self.pages = {}
        for name in self.PAGES:
            page = ttk.Frame(body)
            ttk.Label(page, text=name, style='H1.TLabel').pack(anchor='w', pady=(0, 12))
            self.pages[name] = page

        # ---- General
        g = section(self.pages['General'], 'Start')
        self.auto = tk.IntVar(value=1 if app.autostart_on() else 0)
        c = ttk.Checkbutton(g, text='Start NaviLink with Windows (into the hidden icons)', variable=self.auto,
                            style='Card.TCheckbutton')
        c.grid(row=2, column=0, columnspan=4, sticky='w')
        if app.autostart_on() is None:
            c.state(['disabled'])
        self.own_top = tk.IntVar(value=1 if self.before['own_title_bar'] == 'on' else 0)
        ttk.Checkbutton(g, text='NaviLink\'s own window top (off: Windows\' title bar; from the next start of '
                        'NaviLink)', variable=self.own_top, style='Card.TCheckbutton').grid(
            row=3, column=0, columnspan=4, sticky='w', pady=(6, 0))
        p = section(self.pages['General'], 'Power screen',
                    'Which buttons of the Power screen may be used. Restart and Shut down give 5 seconds '
                    '("shutdown /a" stops them).')
        mask = nl.power_mask(self.before['power_buttons'])
        self.power = []
        for i, label in enumerate(('Lock', 'Sleep', 'Restart', 'Shut down')):
            v = tk.IntVar(value=(mask >> i) & 1)
            self.power.append(v)
            ttk.Checkbutton(p, text=label, variable=v, style='Card.TCheckbutton').grid(
                row=2, column=i, sticky='w', padx=(0, 28))

        # ---- Navigon menu: live, kept on the Navigon
        m = section(self.pages['Navigon menu'], 'The menu of the Navigon',
                    'Drag a tile to move it, also from one page to the other. Drag it to Hidden to take it off '
                    'the Navigon. Changes go to the Navigon at once, and it keeps them.')
        self.menu_editor = MenuEditor(m, app, F['ui'], F['small'], self.menu_send)
        self.menu_editor.grid(row=2, column=0, columnspan=4, sticky='w')
        links = ttk.Frame(m, style='Card.TFrame')
        links.grid(row=3, column=0, columnspan=4, sticky='w', pady=(10, 0))
        self.menu_reset = ttk.Button(links, text='Back to the usual order', style='Small.TButton',
                                     command=self.menu_first)
        self.menu_reset.pack(side='left')
        self.menu_note = ttk.Label(links, text='', style='Card.Muted.TLabel', font=F['small'])
        self.menu_note.pack(side='left', padx=(12, 0))

        # ---- Game mode
        gp = self.pages['Game mode']
        self.game_box = section(gp, 'The game now')
        self.game_text = ttk.Label(self.game_box, text='', style='Card.TLabel', wraplength=600, justify='left')
        self.game_text.grid(row=2, column=0, sticky='w')
        self.not_game_button = ttk.Button(self.game_box, text='Not a game', style='Small.TButton',
                                          command=self.not_a_game)
        self.not_game_button.grid(row=2, column=1, sticky='e', padx=(12, 0))
        self.game_box.columnconfigure(0, weight=1)
        pk = section(gp, 'Pick the game',
                     'A game in front switches the Navigon to its Game screen. Games from Steam and Epic are '
                     'found by themselves; launchers and anti-cheat programs (BattlEye, Easy Anti-Cheat) are not '
                     'taken for the game. Something wrong or missing: pick it here, it counts at once.')
        self.programs = ttk.Frame(pk, style='Card.TFrame')
        self.programs.grid(row=2, column=0, columnspan=3, sticky='we')
        ttk.Button(pk, text='Look again', style='Small.TButton', command=self.programs_draw).grid(
            row=3, column=0, sticky='w', pady=(8, 0))
        pk.columnconfigure(0, weight=1)
        lists = section(gp, 'Always and never')
        ttk.Label(lists, text='Always a game', style='Card.Muted.TLabel').grid(row=2, column=0, sticky='nw',
                                                                                  padx=(0, 12), pady=(4, 0))
        self.always_box = ttk.Frame(lists, style='Card.TFrame')
        self.always_box.grid(row=2, column=1, sticky='we')
        ttk.Label(lists, text='Never a game', style='Card.Muted.TLabel').grid(row=3, column=0, sticky='nw',
                                                                                 padx=(0, 12), pady=(10, 0))
        self.never_box = ttk.Frame(lists, style='Card.TFrame')
        self.never_box.grid(row=3, column=1, sticky='we', pady=(6, 0))
        add = ttk.Frame(lists, style='Card.TFrame')
        add.grid(row=4, column=1, sticky='w', pady=(12, 0))
        self.add_name = tk.StringVar()
        ttk.Entry(add, textvariable=self.add_name, width=26).pack(side='left')
        ttk.Button(add, text='Add as a game', style='Small.TButton',
                   command=lambda: self.game_lists_add('always')).pack(side='left', padx=(8, 0))
        ttk.Button(add, text='Add as never', style='Small.TButton',
                   command=lambda: self.game_lists_add('never')).pack(side='left', padx=(6, 0))
        ttk.Label(lists, text='A file name, e.g. minecraft.exe or javaw.exe.', style='Card.Faint.TLabel',
                  font=F['small']).grid(row=5, column=1, sticky='w', pady=(4, 0))
        lists.columnconfigure(1, weight=1)
        pm = nl.find_presentmon()
        f = section(gp, 'FPS counter')
        ttk.Label(f, text=('Installed (PresentMon by Intel).' if pm else
                           'Not installed. Run NaviLink-Setup.exe again and tick "FPS counter".'),
                  style='Card.Muted.TLabel' if pm else 'Warn.TLabel', font=F['small']).grid(row=2, column=0,
                                                                                         sticky='w')

        # ---- Tarkov map (2.5)
        self.tarkov_page(self.pages['Tarkov map'])

        # ---- Messages
        g = section(self.pages['Messages'], 'Discord messages',
                    'Mentions and direct messages on the Navigon\'s Messages screen, and as a banner over any '
                    'screen for six seconds.')
        self.mb = tk.IntVar(value=1 if self.before['message_banners'] == 'on' else 0)
        self.mg = tk.IntVar(value=1 if self.before['banners_in_games'] == 'on' else 0)
        ttk.Checkbutton(g, text='Discord messages as a banner on the Navigon', variable=self.mb,
                        style='Card.TCheckbutton', command=self.check).grid(row=2, column=0, columnspan=3, sticky='w')
        self.mg_box = ttk.Checkbutton(g, text='... also while a game runs', variable=self.mg,
                                      style='Card.TCheckbutton')
        self.mg_box.grid(row=3, column=0, columnspan=3, sticky='w', padx=(22, 0), pady=(2, 8))
        self.dnd = tk.IntVar(value=1 if self.before['discord_messages_in_dnd'] == 'on' else 0)
        ttk.Checkbutton(g, text='Also while Discord is on Do Not Disturb (Discord asks once)',
                        variable=self.dnd, style='Card.TCheckbutton').grid(row=4, column=0, columnspan=3,
                                                                           sticky='w', pady=(6, 0))
        ttk.Label(g, text='Channels', style='Card.TLabel').grid(row=5, column=0, sticky='w', padx=(0, 12),
                                                               pady=(10, 0))
        self.watch = tk.StringVar(value=self.before['discord_watch_channels'])
        ttk.Entry(g, textvariable=self.watch).grid(row=5, column=1, columnspan=2, sticky='we', pady=(10, 0))
        ttk.Label(g, text='All messages of these channels too: their IDs (Discord: Developer Mode on, then '
                  'right-click a channel > Copy Channel ID). Direct messages need nothing here.',
                  style='Card.Faint.TLabel', font=F['small'], wraplength=560, justify='left').grid(
            row=6, column=1, columnspan=2, sticky='w', pady=(4, 0))
        g.columnconfigure(1, weight=1)

        # ---- Music & lyrics
        ly = section(self.pages['Music & lyrics'], 'Lyrics',
                     'Tap the cover on the Navigon\'s music screen: the words of the song, in time, five lines at '
                     'a time. They come from lrclib.net (free); the title and the artist of the song are sent '
                     'there. Not every song has them.')
        self.lyrics = tk.IntVar(value=1 if self.before['lyrics'] == 'on' else 0)
        ttk.Checkbutton(ly, text='Lyrics on the Navigon', variable=self.lyrics,
                        style='Card.TCheckbutton').grid(row=2, column=0, sticky='w')

        # ---- OBS
        o = section(self.pages['OBS'], 'OBS',
                    'The Navigon\'s OBS screen: record, stream, the mic and the scenes. In OBS: Tools > '
                    'WebSocket Server Settings > Enable WebSocket server, then Show Connect Info for the password.')
        ttk.Label(o, text='Password', style='Card.TLabel').grid(row=2, column=0, sticky='w', padx=(0, 12))
        self.obs_password = tk.StringVar(value=self.before['obs_password'])
        self.obs_entry = ttk.Entry(o, textvariable=self.obs_password, show='•')
        self.obs_entry.grid(row=2, column=1, sticky='we')
        self.obs_show = ttk.Button(o, text='Show', style='Small.TButton',
                                   command=lambda: self.toggle_hidden(self.obs_entry, self.obs_show))
        self.obs_show.grid(row=2, column=2, sticky='e', padx=(8, 0))
        ttk.Label(o, text='Port', style='Card.TLabel').grid(row=3, column=0, sticky='w', padx=(0, 12), pady=(8, 0))
        self.obs_port = tk.StringVar(value=self.before['obs_port'])
        ttk.Entry(o, textvariable=self.obs_port, width=8).grid(row=3, column=1, sticky='w', pady=(8, 0))
        ttk.Label(o, text='Mic', style='Card.TLabel').grid(row=4, column=0, sticky='w', padx=(0, 12), pady=(8, 0))
        self.obs_mic = tk.StringVar(value=self.before['obs_mic'])
        ttk.Entry(o, textvariable=self.obs_mic).grid(row=4, column=1, sticky='we', pady=(8, 0))
        ttk.Label(o, text='Empty: OBS\'s own "Mic/Aux". Else the name of the input in OBS.',
                  style='Card.Faint.TLabel', font=F['small']).grid(row=5, column=1, sticky='w', pady=(4, 0))
        self.obs_note = ttk.Label(o, text='', style='Warn.TLabel', font=F['small'])
        self.obs_note.grid(row=6, column=1, sticky='w', pady=(4, 0))
        o.columnconfigure(1, weight=1)
        self.obs_port.trace_add('write', lambda *a: self.check())

        # ---- Discord
        d = section(self.pages['Discord'], 'Discord voice panel',
                    'Discord only shows your voice channel to an application you registered yourself '
                    '(about two minutes, once). Paste its two values here.')
        ttk.Label(d, text='Client ID', style='Card.TLabel').grid(row=2, column=0, sticky='w', padx=(0, 12))
        self.client_id = tk.StringVar(value=self.before['discord_client_id'])
        ttk.Entry(d, textvariable=self.client_id).grid(row=2, column=1, columnspan=2, sticky='we')
        ttk.Label(d, text='Client secret', style='Card.TLabel').grid(row=3, column=0, sticky='w', padx=(0, 12),
                                                                    pady=(8, 0))
        self.secret = tk.StringVar(value=self.before['discord_client_secret'])
        self.secret_entry = ttk.Entry(d, textvariable=self.secret, show='•')
        self.secret_entry.grid(row=3, column=1, sticky='we', pady=(8, 0))
        self.show_secret = ttk.Button(d, text='Show', style='Small.TButton', command=self.toggle_secret)
        self.show_secret.grid(row=3, column=2, sticky='e', padx=(8, 0), pady=(8, 0))
        self.discord_note = ttk.Label(d, text='', style='Warn.TLabel', font=F['small'])
        self.discord_note.grid(row=4, column=1, columnspan=2, sticky='w', pady=(4, 0))
        links = ttk.Frame(d, style='Card.TFrame')
        links.grid(row=5, column=0, columnspan=3, sticky='w', pady=(10, 0))
        ttk.Button(links, text='Open the Discord developer page', style='Link.TButton',
                   command=lambda: app.open_path('https://discord.com/developers/applications')).pack(side='left')
        ttk.Label(links, text='   ·   ', style='Card.Faint.TLabel').pack(side='left')
        readmes = [p for p in (os.path.join(nl.HERE, 'README.txt'), os.path.join(os.path.dirname(nl.HERE),
                                                                                   'README.txt')) if os.path.exists(p)]
        ttk.Button(links, text='How to (README)', style='Link.TButton',
                   command=lambda: app.open_path(readmes[0] if readmes else nl.HERE)).pack(side='left')
        token = os.path.join(nl.HERE, nl.DISCORD_TOKEN_NAME)
        self.reset_button = ttk.Button(d, text='Forget the Discord permission (Discord asks again)',
                                       style='Link.TButton', command=self.forget_discord)
        self.reset_button.grid(row=6, column=0, columnspan=3, sticky='w', pady=(2, 0))
        if not os.path.exists(token):
            self.reset_button.state(['disabled'])
        d.columnconfigure(1, weight=1)
        self.client_id.trace_add('write', lambda *a: self.check())

        # ---- Weather
        w = section(self.pages['Weather'], 'Weather', 'For the clock screen of the Navigon, from open-meteo.com.')
        ttk.Label(w, text='Town', style='Card.TLabel').grid(row=2, column=0, sticky='w', padx=(0, 12))
        self.city = tk.StringVar(value=self.before['weather_city'])
        ttk.Entry(w, textvariable=self.city, width=32).grid(row=2, column=1, columnspan=3, sticky='we')
        ttk.Label(w, text='Empty: found from the internet address of this PC (roughly).',
                  style='Card.Faint.TLabel').grid(row=3, column=1, columnspan=3, sticky='w', pady=(4, 8))
        ttk.Label(w, text='Units', style='Card.TLabel').grid(row=4, column=0, sticky='w', padx=(0, 12))
        self.units = tk.StringVar(value='F' if self.before['weather_units'].strip().upper() == 'F' else 'C')
        units = ttk.Frame(w, style='Card.TFrame')
        units.grid(row=4, column=1, columnspan=3, sticky='w')
        ttk.Radiobutton(units, text='Celsius', value='C', variable=self.units,
                        style='Card.TRadiobutton').pack(side='left', padx=(0, 18))
        ttk.Radiobutton(units, text='Fahrenheit', value='F', variable=self.units,
                        style='Card.TRadiobutton').pack(side='left')
        w.columnconfigure(1, weight=1)

        self.page = None
        self.show_page('Navigon menu' if getattr(app, 'menu', None) else 'General')
        self.game_draw()
        self.programs_draw()
        self.check()
        self.modal()

    # ---- the pages
    def show_page(self, name):
        if name == self.page:
            return
        for n, page in self.pages.items():
            page.pack_forget()
            self.nav[n].configure(style='NavOn.TButton' if n == name else 'Nav.TButton')
        self.pages[name].pack(fill='x')
        self.page = name
        try:
            self.body_canvas.yview_moveto(0.0)
        except tk.TclError:
            pass

    # ---- the Navigon's menu
    def menu_draw(self):
        """from what the Navigon reported (app.menu)"""
        if not self.winfo_exists():
            return
        self.menu_editor.draw()
        menu = getattr(self.app, 'menu', None)
        self.menu_reset.state(['!disabled'] if menu else ['disabled'])

    def menu_send(self, order, hidden):
        if nl.menu_parse([str(v) for v in order] + [str(hidden)]) is None:
            return
        self.app.send_menu(order, hidden)
        self.menu_note.configure(text='✓ Sent to the Navigon')
        self.menu_draw()

    def menu_first(self):
        menu = getattr(self.app, 'menu', None)
        if menu:
            self.menu_send(nl.menu_first(len(menu['order'])), 0)

    # ---- the game
    def game_draw(self):
        if not self.winfo_exists():
            return
        game = getattr(self.app, 'game', None)
        if game:
            self.game_text.configure(text='Taken for the game now: %s (%s). Not right? It is never taken again.'
                                     % (game.get('name', '?'), game.get('file', '?')), style='Warn.TLabel')
            self.not_game_button.state(['!disabled'])
        else:
            self.game_text.configure(text='No game running now.', style='Card.Muted.TLabel')
            self.not_game_button.state(['disabled'])
        self.lists_draw()

    def not_a_game(self):
        game = getattr(self.app, 'game', None)
        if not game:
            return
        name = game.get('file', '').lower()
        self.app.game_request('not', None)
        self.lists_change(never_add=name)
        self.game_draw()

    def programs_draw(self):
        for w in self.programs.winfo_children():
            w.destroy()
        try:
            progs = nl.window_programs()
        except Exception:
            progs = []
        if not progs:
            ttk.Label(self.programs, text='No programs with a window found (on Windows, the programs open now '
                      'are listed here).', style='Card.Faint.TLabel', font=self.F['small']).grid(row=0, column=0,
                                                                                               sticky='w')
            return
        always = self.names('game_programs')
        font = tkfont.Font(root=self, font=self.F['ui'])        # fit() measures with a Font, not its name
        for i, (name, exe, title) in enumerate(progs[:12]):
            ttk.Label(self.programs, text=fit(title, font, 380), style='Card.TLabel').grid(
                row=i, column=0, sticky='w', pady=2)
            ttk.Label(self.programs, text=name, style='Card.Faint.TLabel', font=self.F['small']).grid(
                row=i, column=1, sticky='w', padx=(12, 12))
            if name in always:
                ttk.Label(self.programs, text='✓ a game', style='Card.Muted.TLabel').grid(row=i, column=2,
                                                                                             sticky='e')
            else:
                ttk.Button(self.programs, text='This is the game', style='Small.TButton',
                           command=lambda e=exe, n=name: self.is_a_game(e, n)).grid(row=i, column=2, sticky='e',
                                                                                    pady=1)
        self.programs.columnconfigure(0, weight=1)

    def is_a_game(self, exe, name):
        self.app.game_request('is', exe)
        self.lists_change(always_add=name.lower())
        self.programs_draw()

    def names(self, key):
        return [n.strip().lower() for n in re.split(r'[,;]', self.before.get(key, '')) if n.strip()]

    def lists_change(self, always_add=None, never_add=None, remove=None):
        """the two lists of programs: changed here, saved at once (no restart), told to the game watch"""
        always, never = self.names('game_programs'), self.names('not_games')
        if always_add:
            never = [n for n in never if n != always_add]
            if always_add not in always:
                always.append(always_add)
        if never_add:
            always = [n for n in always if n != never_add]
            if never_add not in never:
                never.append(never_add)
        if remove:
            always = [n for n in always if n != remove]
            never = [n for n in never if n != remove]
            self.app.game_request('forget', remove)
        values = {'game_programs': ', '.join(always), 'not_games': ', '.join(never)}
        try:
            settings_write(values, self.path)
            self.before.update(values)
        except OSError as e:
            self.app.note('Game mode: not saved (%s)' % e)
        self.lists_draw()

    def game_lists_add(self, which):
        name = self.add_name.get().strip().lower()
        if not name:
            return
        if not name.endswith('.exe'):
            name += '.exe'
        if which == 'always':
            self.app.game_request('is', name)
            self.lists_change(always_add=name)
        else:
            self.lists_change(never_add=name)
            self.app.game_request('never', name)
        self.add_name.set('')

    def lists_draw(self):
        for box, key in ((self.always_box, 'game_programs'), (self.never_box, 'not_games')):
            for w in box.winfo_children():
                w.destroy()
            names = self.names(key)
            if not names:
                ttk.Label(box, text='none yet', style='Card.Faint.TLabel', font=self.F['small']).pack(side='left')
            for n in names:
                chip = tk.Frame(box, background=CARD2)
                chip.pack(side='left', padx=(0, 6), pady=2)
                tk.Label(chip, text=n, background=CARD2, foreground=TEXT, font=self.F['small']).pack(
                    side='left', padx=(10, 4), pady=3)
                b = tk.Label(chip, text='✕', background=CARD2, foreground=MUTED, font=self.F['small'],
                             cursor='hand2')
                b.pack(side='left', padx=(0, 8))
                b.bind('<Button-1>', lambda e, n=n: self.lists_change(remove=n))

    # ---- the rest
    def _wheel(self, canvas):
        def wheel(event):
            delta = -1 if (getattr(event, 'delta', 0) > 0 or getattr(event, 'num', 0) == 4) else 1
            canvas.yview_scroll(delta, 'units')
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self.bind_all(seq, wheel, add='+')

    @staticmethod
    def toggle_hidden(entry, button):
        hidden = entry.cget('show') != ''
        entry.configure(show='' if hidden else '•')
        button.configure(text='Hide' if hidden else 'Show')

    def toggle_secret(self):
        self.toggle_hidden(self.secret_entry, self.show_secret)

    def check(self):
        if hasattr(self, 'mg_box'):
            self.mg_box.state(['!disabled'] if self.mb.get() else ['disabled'])
        v = self.client_id.get().strip()
        self.discord_note.configure(text='' if (not v or v.isdigit()) else 'A client ID is only digits.')
        port = self.obs_port.get().strip()
        ok = port.isdigit() and 1 <= int(port) <= 65535
        self.obs_note.configure(text='' if ok else 'A port is a number (OBS: 4455).')

    def forget_discord(self):
        token = os.path.join(nl.HERE, nl.DISCORD_TOKEN_NAME)
        try:
            os.remove(token)
            self.app.note('Discord permission forgotten: Discord asks again after the next start.')
        except OSError as e:
            self.app.note('The Discord permission could not be removed: %s' % e)
        self.reset_button.state(['disabled'])

    def values(self):
        mask = sum(v.get() << i for i, v in enumerate(self.power))
        words = [w for i, w in enumerate(('lock', 'sleep', 'restart', 'shutdown')) if (mask >> i) & 1]
        port = self.obs_port.get().strip()
        return {
            'weather_city': self.city.get().strip(),
            'weather_units': self.units.get(),
            'discord_client_id': self.client_id.get().strip(),
            'discord_client_secret': self.secret.get().strip(),
            'power_buttons': ', '.join(words) if words else 'off',
            'game_programs': self.before.get('game_programs', ''),
            'not_games': self.before.get('not_games', ''),
            'message_banners': 'on' if self.mb.get() else 'off',
            'banners_in_games': 'on' if self.mg.get() else 'off',
            'discord_messages_in_dnd': 'on' if self.dnd.get() else 'off',
            'discord_watch_channels': self.watch.get().strip(),
            'lyrics': 'on' if self.lyrics.get() else 'off',
            'own_title_bar': 'on' if self.own_top.get() else 'off',
            'obs_password': self.obs_password.get().strip(),
            'obs_port': port if port.isdigit() and 1 <= int(port) <= 65535 else '4455',
            'obs_mic': self.obs_mic.get().strip(),
            'tarkov_map': 'on' if self.tk_on.get() else 'off',
            'tarkov_mode': self.tk_mode.get(),
            'tarkov_auto_open': 'on' if self.tk_auto.get() else 'off',
            'tarkov_delete_screenshots': 'on' if self.tk_delete.get() else 'off',
            'tarkov_screenshots': self.tk_shots.get().strip(),
            'tarkov_logs': self.tk_logs.get().strip(),
        }

    # ---- the Tarkov map (2.5): bigger, in steps: what is going on, the map, your quests, the extract;
    # the options below. The quests and the extract count at once (navilink_tarkov.json); the options with Save
    def tarkov_page(self, page):
        F = self.F
        big = (F['h2'][0], 12) if nl.IS_WINDOWS else F['h2']
        self.tk_big = big
        self.tk_folder = os.path.dirname(os.path.abspath(self.path))     # next to the settings
        self.tk_picks = nl.load_picks(self.tk_folder)
        self.tk_mode = tk.StringVar(value=self.before['tarkov_mode'])
        self.tk_vars = {}
        self.tk_rows = {}

        # what is going on now, PvP or PvE
        outer, top = card(page, padding=(18, 16, 18, 16))
        outer.pack(fill='x', pady=(0, 12))
        head = tk.Frame(top, background=CARD)
        head.pack(fill='x')
        self.tk_light = tk.Canvas(head, width=14, height=14, background=CARD, highlightthickness=0)
        self.tk_light.pack(side='left', padx=(0, 10))
        self.tk_headline = tk.Label(head, text='', background=CARD, foreground=TEXT, font=F['big'], anchor='w')
        self.tk_headline.pack(side='left', fill='x', expand=True)
        self.tk_modes = tk.Frame(head, background=CARD2)
        self.tk_modes.pack(side='right')
        self.tk_mode_chips = {}
        for value, label in (('pvp', 'PvP'), ('pve', 'PvE')):
            b = tk.Label(self.tk_modes, text=label, font=F['bold'], padx=16, pady=6, cursor='hand2')
            b.pack(side='left', padx=2, pady=2)
            b.bind('<Button-1>', lambda e, v=value: self.tarkov_set_mode(v))
            self.tk_mode_chips[value] = b
        self.tk_detail = tk.Label(top, text='', background=CARD, foreground=MUTED, font=F['ui'], anchor='w',
                                  justify='left', wraplength=640)
        self.tk_detail.pack(fill='x', pady=(8, 0))
        how = tk.Label(top, text='How: in a raid, press Tarkov\'s screenshot key (Settings > Controls > '
                                 'Screenshot). Tarkov writes where you are into the file\'s name; NaviLink reads it '
                                 'and the Navigon shows you on the map at once.', background=CARD, foreground=FAINT,
                       font=F['small'], anchor='w', justify='left', wraplength=640)
        how.pack(fill='x', pady=(8, 0))
        data = tk.Frame(top, background=CARD)
        data.pack(fill='x', pady=(10, 0))
        self.tk_data_note = tk.Label(data, text='', background=CARD, foreground=MUTED, font=F['small'], anchor='w')
        self.tk_data_note.pack(side='left')
        again = tk.Label(data, text='Get the quests again', background=CARD, foreground=ACCENT, font=F['small'],
                         cursor='hand2')
        again.pack(side='right')
        again.bind('<Button-1>', lambda e: self.tarkov_refresh())

        # 1. the map
        outer, box = card(page, padding=(18, 14, 18, 16))
        outer.pack(fill='x', pady=(0, 12))
        tk.Label(box, text='1   Map', background=CARD, foreground=TEXT, font=F['h2'], anchor='w').pack(fill='x')
        tk.Label(box, text='The map you plan for. In a raid, the Navigon shows the map you are on.', background=CARD,
                 foreground=MUTED, font=F['small'], anchor='w').pack(fill='x', pady=(2, 10))
        self.tk_maps_box = tk.Frame(box, background=CARD)
        self.tk_maps_box.pack(fill='x')

        # 2. the quests
        outer, box = card(page, padding=(18, 14, 18, 16))
        outer.pack(fill='x', pady=(0, 12))
        self.tk_quests_title = tk.Label(box, text='2   Your quests', background=CARD, foreground=TEXT, font=F['h2'],
                                        anchor='w')
        self.tk_quests_title.pack(fill='x')
        tk.Label(box, text='Click the quests you have. Their objectives make the route on the Navigon, nearest first.',
                 background=CARD, foreground=MUTED, font=F['small'], anchor='w').pack(fill='x', pady=(2, 10))
        bar = tk.Frame(box, background=CARD)
        bar.pack(fill='x', pady=(0, 8))
        find = tk.Frame(bar, background=CARD2)
        find.pack(side='left', fill='x', expand=True)
        tk.Label(find, text='⌕' if nl.IS_WINDOWS else 'Find', background=CARD2, foreground=FAINT,
                 font=F['ui']).pack(side='left', padx=(10, 4))
        self.tk_find = tk.StringVar()
        self.tk_find_entry = tk.Entry(find, textvariable=self.tk_find, background=CARD2, foreground=TEXT,
                                      insertbackground=TEXT, relief='flat', font=big, highlightthickness=0, bd=0)
        self.tk_find_entry.pack(side='left', fill='x', expand=True, ipady=7, padx=(0, 8))
        self.tk_show = 'all'
        self.tk_show_chips = {}
        shows = tk.Frame(bar, background=CARD2)
        shows.pack(side='right', padx=(10, 0))
        for value, label in (('all', 'All'), ('mine', 'Ticked'), ('completed', 'Completed')):
            b = tk.Label(shows, text=label, font=F['bold'], padx=14, pady=6, cursor='hand2')
            b.pack(side='left', padx=2, pady=2)
            b.bind('<Button-1>', lambda e, v=value: self.tarkov_set_show(v))
            self.tk_show_chips[value] = b
        self.tk_quests = tk.Frame(box, background=CARD)
        self.tk_quests.pack(fill='x')
        foot = tk.Frame(box, background=CARD)
        foot.pack(fill='x', pady=(8, 0))
        self.tk_count = tk.Label(foot, text='', background=CARD, foreground=FAINT, font=F['small'])
        self.tk_count.pack(side='left')
        reset = tk.Label(foot, text='Objectives on this map: not done again', background=CARD, foreground=ACCENT,
                         font=F['small'], cursor='hand2')
        reset.pack(side='right')
        reset.bind('<Button-1>', lambda e: self.tarkov_reset_done())

        # 3. the extract
        outer, box = card(page, padding=(18, 14, 18, 16))
        outer.pack(fill='x', pady=(0, 12))
        tk.Label(box, text='3   Extract', background=CARD, foreground=TEXT, font=F['h2'], anchor='w').pack(fill='x')
        tk.Label(box, text='Where the route ends. The Navigon can change it too (Extract, beside the map).',
                 background=CARD, foreground=MUTED, font=F['small'], anchor='w').pack(fill='x', pady=(2, 10))
        self.tk_extracts_box = tk.Frame(box, background=CARD)
        self.tk_extracts_box.pack(fill='x')

        # the options (with Save)
        t = section(page, 'Options', 'These count when you Save.')
        self.tk_on = tk.IntVar(value=1 if self.before['tarkov_map'] == 'on' else 0)
        self.tk_auto = tk.IntVar(value=1 if self.before['tarkov_auto_open'] == 'on' else 0)
        self.tk_delete = tk.IntVar(value=1 if self.before['tarkov_delete_screenshots'] == 'on' else 0)
        ttk.Checkbutton(t, text='Tarkov map on the Navigon', variable=self.tk_on,
                        style='Card.TCheckbutton').grid(row=2, column=0, columnspan=3, sticky='w')
        ttk.Checkbutton(t, text='Open it by itself when a raid starts (on the Game screen)', variable=self.tk_auto,
                        style='Card.TCheckbutton').grid(row=3, column=0, columnspan=3, sticky='w', pady=(4, 0))
        ttk.Checkbutton(t, text='Delete each screenshot once its place is read', variable=self.tk_delete,
                        style='Card.TCheckbutton').grid(row=4, column=0, columnspan=3, sticky='w', pady=(4, 0))
        ttk.Label(t, text='Screenshots', style='Card.TLabel').grid(row=6, column=0, sticky='w', padx=(0, 12),
                                                                  pady=(12, 0))
        self.tk_shots = tk.StringVar(value=self.before['tarkov_screenshots'])
        ttk.Entry(t, textvariable=self.tk_shots).grid(row=6, column=1, columnspan=2, sticky='we', pady=(12, 0))
        ttk.Label(t, text='Empty: %s' % nl.screenshots_folder(), style='Card.Faint.TLabel', font=F['small'],
                  wraplength=560, justify='left').grid(row=7, column=1, columnspan=2, sticky='w', pady=(2, 0))
        ttk.Label(t, text='Game logs', style='Card.TLabel').grid(row=8, column=0, sticky='w', padx=(0, 12),
                                                                pady=(8, 0))
        self.tk_logs = tk.StringVar(value=self.before['tarkov_logs'])
        ttk.Entry(t, textvariable=self.tk_logs).grid(row=8, column=1, columnspan=2, sticky='we', pady=(8, 0))
        ttk.Label(t, text='Which map you are on comes from the game\'s Logs folder. Empty: found from the running '
                  'game or where it is installed.', style='Card.Faint.TLabel', font=F['small'], wraplength=560,
                  justify='left').grid(row=9, column=1, columnspan=2, sticky='w', pady=(2, 0))
        t.columnconfigure(1, weight=1)

        self.tarkov_draw()
        self.tk_find.trace_add('write', lambda *a: self.tarkov_quests_draw())
        self.tarkov_status()

    @staticmethod
    def tk_hover(widgets, normal, over):
        for w in widgets:
            w.bind('<Enter>', lambda e: [x.configure(background=over) for x in widgets], add='+')
            w.bind('<Leave>', lambda e: [x.configure(background=normal) for x in widgets], add='+')

    def tk_chip(self, parent, text, on, command, dot=None, badge=''):
        """a big button that is on or off: a dot of colour, the text, a number on the right"""
        bg = ACCENT2 if on else CARD2
        chip = tk.Frame(parent, background=bg, cursor='hand2')
        parts = [chip]
        if dot:
            d = tk.Canvas(chip, width=10, height=10, background=bg, highlightthickness=0)
            d.create_rectangle(1, 1, 9, 9, fill=dot, outline='')
            d.pack(side='left', padx=(12, 0))
            parts.append(d)
        name = tk.Label(chip, text=text, background=bg, foreground='#ffffff' if on else TEXT, font=self.F['bold'],
                        padx=10, pady=8, anchor='w')
        name.pack(side='left', fill='x', expand=True)
        parts.append(name)
        if badge:
            b = tk.Label(chip, text=badge, background=bg, foreground='#ffffff' if on else ACCENT, font=self.F['bold'],
                         padx=10)
            b.pack(side='right')
            parts.append(b)
        for w in parts:
            w.bind('<Button-1>', lambda e: command())
        if not on:
            self.tk_hover(parts, CARD2, CARD3)
        return chip

    def tarkov_set_mode(self, value):
        self.tk_mode.set(value)
        nl.TARKOV_REQUESTS.put(('mode', 'pve' if value == 'pve' else 'regular'))
        self.tarkov_draw()

    def tarkov_set_show(self, value):
        self.tk_show = value
        self.tarkov_quests_draw()

    def tarkov_draw(self):
        """everything that comes from tarkov.dev's data of the game chosen (PvP / PvE)"""
        mode = 'pve' if self.tk_mode.get() == 'pve' else 'regular'
        for value, b in self.tk_mode_chips.items():
            on = value == self.tk_mode.get()
            b.configure(background=ACCENT2 if on else CARD2, foreground='#ffffff' if on else MUTED)
        self.tk_data = nl.load_data(mode, self.tk_folder)
        book = nl.MapBook()
        maps = (self.tk_data or {}).get('maps') or {}
        keys = [k for k in maps if book.get(k) is not None] or sorted(book.maps)
        self.tk_keys = sorted(keys, key=lambda k: ((maps.get(k) or {}).get('name') or k).lower())
        self.tk_names = {k: (maps.get(k) or {}).get('name') or k.replace('-', ' ').title() for k in self.tk_keys}
        if self.tk_picks.get('map') not in self.tk_keys:
            self.tk_picks['map'] = 'customs' if 'customs' in self.tk_keys else (self.tk_keys[0] if self.tk_keys else '')
        if self.tk_data is None:
            self.tk_waiting = 30                    # looked for again every second, for half a minute
            nl.TARKOV_REQUESTS.put(('refresh',))
            self.tk_data_note.configure(text='Getting the quests from tarkov.dev… (the PC needs to be online)')
            self.after(1000, self.tarkov_wait_data)
        else:
            when = float(self.tk_data.get('when') or 0)
            hours = max(0.0, (time.time() - when) / 3600.0)
            self.tk_data_note.configure(text='%s quests from tarkov.dev%s.' % (
                'PvE' if mode == 'pve' else 'PvP', '' if when < 1e9 else ', just now' if hours < 1 else
                ', %d hours ago' % hours if hours < 48 else ', %d days ago' % (hours / 24)))
        self.tarkov_maps_draw()
        self.tarkov_quests_draw()
        self.tarkov_extracts_draw()

    def tarkov_wait_data(self):
        if not self.winfo_exists() or self.tk_data is not None:
            return
        mode = 'pve' if self.tk_mode.get() == 'pve' else 'regular'
        if nl.load_data(mode, self.tk_folder) is not None:
            self.tarkov_draw()
            return
        self.tk_waiting -= 1
        if self.tk_waiting > 0:
            self.after(1000, self.tarkov_wait_data)
        else:
            self.tk_data_note.configure(text='No quests yet: tarkov.dev did not answer. Is the PC online?')

    def tarkov_key(self):
        return self.tk_picks.get('map') or None

    def tarkov_save_picks(self):
        try:
            nl.save_picks(self.tk_picks, self.tk_folder)
        except OSError as e:
            self.app.note('Tarkov map: not saved (%s)' % e)

    def tarkov_ticked_on(self, key):
        mine = set(self.tk_picks.get('quests') or [])
        return sum(1 for tid, _, _ in nl.quests_on(self.tk_data, key) if tid in mine)

    def tarkov_maps_draw(self):
        for w in self.tk_maps_box.winfo_children():
            w.destroy()
        for i, key in enumerate(self.tk_keys):
            n = self.tarkov_ticked_on(key) if self.tk_data else 0
            chip = self.tk_chip(self.tk_maps_box, self.tk_names[key], key == self.tarkov_key(),
                                lambda k=key: self.tarkov_pick_map(k), badge=str(n) if n else '')
            chip.grid(row=i // 4, column=i % 4, sticky='we', padx=(0, 8), pady=(0, 8))
        for c in range(4):
            self.tk_maps_box.columnconfigure(c, weight=1, uniform='maps')

    def tarkov_pick_map(self, key):
        if key != self.tk_picks.get('map'):
            self.tk_picks['map'] = key
            self.tarkov_save_picks()
        self.tarkov_maps_draw()
        self.tarkov_quests_draw()
        self.tarkov_extracts_draw()

    def tarkov_quests_draw(self):
        if not hasattr(self, 'tk_quests'):
            return
        for w in self.tk_quests.winfo_children():
            w.destroy()
        key = self.tarkov_key()
        quests = nl.quests_on(self.tk_data, key) if key else []
        mine = set(self.tk_picks.get('quests') or [])
        completed = set(self.tk_picks.get('completed') or [])
        done = set(self.tk_picks.get('done') or [])
        here_completed = sum(1 for tid, _, _ in quests if tid in completed)
        for value, b in self.tk_show_chips.items():
            on = value == self.tk_show
            b.configure(background=ACCENT2 if on else CARD2, foreground='#ffffff' if on else MUTED,
                        text={'all': 'All', 'mine': 'Ticked',
                              'completed': 'Completed%s' % (' (%d)' % here_completed if here_completed else '')}[value])
        self.tk_quests_title.configure(text='2   Your quests on %s' % self.tk_names.get(key, '?') if key else
                                       '2   Your quests')
        find = self.tk_find.get().strip().lower()
        if self.tk_show == 'completed':
            shown = [q for q in quests if q[0] in completed]
        else:
            shown = [q for q in quests if q[0] not in completed and (q[0] in mine or self.tk_show == 'all')]
        shown = [q for q in shown if not find or find in q[1].lower()]
        self.tk_vars, self.tk_rows = {}, {}
        ticked = sum(1 for tid, _, _ in quests if tid in mine)
        self.tk_count.configure(text=('%d of %d ticked on this map%s' % (
            ticked, len(quests), ', %d completed' % here_completed if here_completed else '')) if quests else '')
        if not shown:
            text = 'No quests yet (tarkov.dev).' if self.tk_data is None else \
                'No quests with places on this map.' if not quests else \
                'None completed here yet. A quest moves here when its last objective is done (or with its ' \
                '"Completed" button).' if self.tk_show == 'completed' else \
                'None ticked here yet: click "All" and tick yours.' if self.tk_show == 'mine' else 'None found.'
            tk.Label(self.tk_quests, text=text, background=CARD, foreground=FAINT, font=self.F['ui'], anchor='w',
                     justify='left', wraplength=640).pack(fill='x', pady=6)
            return
        for tid, name, objs in shown[:150]:
            finished = tid in completed
            on = tid in mine or finished
            total = [o for o in objs if not o['optional']]
            left = [o for o in total if o['id'] not in done]
            if finished:
                note = 'completed'
            elif not total:
                note = 'optional only'
            elif len(left) == len(total):
                note = '%d objective%s here' % (len(total), '' if len(total) == 1 else 's')
            else:
                note = 'all done here' if not left else '%d of %d done' % (len(total) - len(left), len(total))
            bg = CARD3 if on and not finished else CARD2
            row = tk.Frame(self.tk_quests, background=bg, cursor='hand2')
            row.pack(fill='x', pady=(0, 4))
            bar = tk.Frame(row, background=GREEN if finished else ACCENT if on else bg, width=4)
            bar.pack(side='left', fill='y')
            box = tk.Label(row, text='\u2713' if finished else '\u2611' if on else '\u2610', background=bg,
                           foreground=GREEN if finished else ACCENT if on else FAINT, font=(self.tk_big[0], 15))
            box.pack(side='left', padx=(10, 6))
            label = tk.Label(row, text=name, background=bg, foreground=TEXT if on else MUTED, font=self.tk_big,
                             anchor='w', pady=9)
            label.pack(side='left', fill='x', expand=True)
            parts = [row, box, label]
            # the button on the right: completed / back to my quests
            if finished or on:
                act = tk.Label(row, text='Not completed' if finished else 'Completed \u2713', background=CARD,
                               foreground=ACCENT if finished else GREEN, font=self.F['bold'], padx=10, pady=4,
                               cursor='hand2')
                act.pack(side='right', padx=(6, 10))
                act.bind('<Button-1>', lambda e, t=tid, f=finished: self.tarkov_complete(t, not f) or 'break')
            info = tk.Label(row, text=note, background=bg, foreground=GREEN if note in ('all done here', 'completed')
                            else FAINT, font=self.F['small'], padx=6)
            info.pack(side='right')
            parts.append(info)
            if not finished:
                for w in parts:
                    w.bind('<Button-1>', lambda e, t=tid: self.tarkov_toggle(t))
                self.tk_hover(parts, bg, CARD3 if not on else '#353b45')
            self.tk_rows[tid] = row
            self.tk_vars[tid] = on

    def tarkov_toggle(self, tid):
        quests = [q for q in self.tk_picks.get('quests') or [] if q != tid]
        if tid not in (self.tk_picks.get('quests') or []):
            quests.append(tid)
        self.tk_picks['quests'] = quests
        self.tarkov_save_picks()
        self.tarkov_quests_draw()
        self.tarkov_maps_draw()

    def tarkov_complete(self, tid, completed):
        """a quest to the completed ones (its objectives leave the route), or back"""
        if completed:
            nl.complete_quest(self.tk_picks, tid)
        else:
            nl.reopen_quest(self.tk_picks, tid)
        self.tarkov_save_picks()
        self.tarkov_quests_draw()
        self.tarkov_maps_draw()

    def tarkov_extracts_draw(self):
        for w in self.tk_extracts_box.winfo_children():
            w.destroy()
        key = self.tarkov_key()
        maps = (self.tk_data or {}).get('maps') or {}
        ex = (maps.get(key) or {}).get('extracts') or []
        chosen = (self.tk_picks.get('extract') or {}).get(key) or ''
        names = [e['name'] for e in ex]
        if chosen not in names:
            chosen = ''
        groups = [('', [('The shortest way', '', '#f0b86a')]),
                  ('PMC (and the ones for both)', [(e['name'], e['name'], '#4cc47d') for e in ex
                                                   if e.get('faction') != 'scav']),
                  ('Scav', [(e['name'], e['name'], '#c480ec') for e in ex if e.get('faction') == 'scav'])]
        for title, items in groups:
            if not items:
                continue
            if title:
                tk.Label(self.tk_extracts_box, text=title, background=CARD, foreground=FAINT, font=self.F['small'],
                         anchor='w').pack(fill='x', pady=(8, 4))
            grid = tk.Frame(self.tk_extracts_box, background=CARD)
            grid.pack(fill='x')
            for i, (label, value, colour) in enumerate(sorted(items, key=lambda x: (x[1] != '', x[0].lower()))):
                chip = self.tk_chip(grid, label, value == chosen, lambda v=value: self.tarkov_choose_extract(v),
                                    dot=colour)
                chip.grid(row=i // 3, column=i % 3, sticky='we', padx=(0, 8), pady=(0, 8))
            for c in range(3):
                grid.columnconfigure(c, weight=1, uniform='ex')
        if not ex:
            tk.Label(self.tk_extracts_box, text='The extracts come with the quests from tarkov.dev.', background=CARD,
                     foreground=FAINT, font=self.F['small'], anchor='w').pack(fill='x', pady=(6, 0))

    def tarkov_choose_extract(self, name):
        key = self.tarkov_key()
        if not key:
            return
        self.tk_picks.setdefault('extract', {})[key] = name
        self.tarkov_save_picks()
        self.tarkov_extracts_draw()

    def tarkov_reset_done(self):
        key = self.tarkov_key()
        here = {o['id'] for _, _, objs in nl.quests_on(self.tk_data, key) for o in objs} if key else set()
        self.tk_picks['done'] = [d for d in self.tk_picks.get('done') or [] if d not in here]
        self.tarkov_save_picks()
        self.tarkov_quests_draw()

    def tarkov_refresh(self):
        nl.TARKOV_REQUESTS.put(('refresh',))
        self.tk_data = None
        self.tk_waiting = 60
        self.tk_data_note.configure(text='Getting the quests from tarkov.dev…')
        self.after(2000, self.tarkov_wait_data)

    def tarkov_status(self, loop=True):
        """the top of the page: what the map does now (from the Tarkov watcher, every second)"""
        if not self.winfo_exists():
            return
        st = getattr(self.app, 'tarkov', None) or {}
        if not self.tk_on.get():
            colour, text = FAINT, 'The Tarkov map is off'
            detail = 'Tick "Tarkov map on the Navigon" below and Save.'
        elif st.get('map') and st.get('me_when'):
            ago = max(0, int(time.time() - st['me_when']))
            colour, text = GREEN, 'In a raid on %s' % st['map']
            detail = 'Last screenshot %s ago. Route: %d objective%s%s.' % (
                '%d s' % ago if ago < 120 else '%d min' % (ago // 60), st.get('stops', 0),
                '' if st.get('stops', 0) == 1 else 's', (', then ' + st['extract']) if st.get('extract') else '')
        elif st.get('map'):
            colour, text = AMBER, 'In a raid on %s' % st['map']
            detail = 'No screenshot yet: press Tarkov\'s screenshot key to show where you are.'
        elif st.get('running'):
            colour, text = AMBER, 'Tarkov is running'
            detail = 'Waiting for a raid. The map opens on the Navigon when one loads.'
        else:
            colour, text = '#808896', 'Waiting for Tarkov'
            detail = 'Start the game; NaviLink sees the raid from its logs%s.' % (
                '' if st.get('logs') or not st else ' (not found yet; set "Game logs" below if it never is)')
        self.tk_light.delete('all')
        self.tk_light.create_oval(2, 2, 12, 12, fill=colour, outline='')
        self.tk_headline.configure(text=text)
        self.tk_detail.configure(text=detail)
        if loop:
            self.after(1000, self.tarkov_status)

    def save(self):
        values = self.values()
        changed = any(values[k] != self.before.get(k, '') for k in values)
        # the same in other words is no change (e.g. "" and all four power buttons)
        if values['power_buttons'] != 'off' and nl.power_mask(values['power_buttons']) == \
                nl.power_mask(self.before['power_buttons']) and all(
                    values[k] == self.before.get(k, '') for k in values if k != 'power_buttons'):
            changed = False
        auto = bool(self.auto.get())
        if self.app.autostart_on() is not None and auto != bool(self.app.autostart_on()):
            self.app.set_autostart(auto)
        if changed:
            try:
                settings_write(values, self.path)
            except OSError as e:
                self.discord_note.configure(text='Not saved: %s' % e)
                return
            self.app.note('Settings saved.')
        self.close()
        if changed:
            self.app.settings_changed()


class ButtonsEditor(Dialog):
    """navilink_buttons.txt as a window: a list on the left, the button chosen on the right"""

    def __init__(self, app, path=None):
        Dialog.__init__(self, app, 'NaviLink - Buttons', '1040x660')
        self.minsize(880, 560)
        self.path = path or buttons_path()
        self.header, self.entries, self.bad = buttons_read(self.path)
        self.icon_family = icon_font_family(self)
        self.sel = None
        self.loading = False
        self.dirty = False
        F = self.F

        bar = self.footer('The Navigon shows the changes a few seconds after saving.')
        self.save_button = ttk.Button(bar, text='Save', style='Accent.TButton', command=self.save)
        self.save_button.pack(side='right')
        ttk.Button(bar, text='Cancel', command=self.close).pack(side='right', padx=(0, 8))
        self.problem_label = ttk.Label(bar, text='', foreground=RED, font=F['small'])
        self.problem_label.pack(side='right', padx=(0, 16))

        head = ttk.Frame(self, padding=(22, 18, 22, 10))
        head.pack(fill='x')
        ttk.Label(head, text='Buttons', style='H1.TLabel').pack(side='left')
        ttk.Label(head, text='   8 to a page on the Navigon, in this order', style='Muted.TLabel').pack(
            side='left', pady=(6, 0))
        if self.bad:
            ttk.Label(head, text='%d line%s of the file could not be read; saving keeps them as notes.' % (
                len(self.bad), '' if len(self.bad) == 1 else 's'), foreground=AMBER).pack(side='right')

        main = ttk.Frame(self, padding=(22, 0, 22, 14))
        main.pack(fill='both', expand=True)
        main.columnconfigure(0, weight=1, uniform='c')
        main.columnconfigure(1, weight=1, uniform='c')
        main.rowconfigure(0, weight=1)

        # ---- the list
        lo, left = card(main, padding=(0, 0, 0, 0))
        lo.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
        self.swatches = {}
        for name, colour in BUTTON_PALETTE:
            img = tk.PhotoImage(master=self, width=14, height=14)
            img.put(colour, to=(0, 0, 14, 14))
            self.swatches[name] = img
        tv_frame = ttk.Frame(left, style='Card.TFrame', padding=(8, 8, 0, 0))
        tv_frame.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(tv_frame, columns=('what', 'page'), show='tree headings', selectmode='browse')
        self.tree.heading('#0', text='  BUTTON', anchor='w')
        self.tree.heading('what', text='WHAT IT DOES', anchor='w')
        self.tree.heading('page', text='PAGE', anchor='center')
        self.tree.column('#0', width=170, stretch=True)
        self.tree.column('what', width=170, stretch=True)
        self.tree.column('page', width=48, stretch=False, anchor='center')
        sb = ttk.Scrollbar(tv_frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.on_select())
        tools = ttk.Frame(left, style='Card.TFrame', padding=(10, 8, 10, 10))
        tools.pack(fill='x')
        s = ttk.Style(self)
        s.configure('Tool.TButton', padding=(8, 5))
        s.configure('Tool.Danger.TButton', padding=(8, 5))
        s.configure('Tool.Accent.TButton', padding=(8, 5))
        ttk.Button(tools, text='\u2193', width=2, style='Tool.TButton',
                   command=lambda: self.move(1)).pack(side='right')
        ttk.Button(tools, text='\u2191', width=2, style='Tool.TButton',
                   command=lambda: self.move(-1)).pack(side='right', padx=(0, 4))
        ttk.Button(tools, text='+ Add', style='Tool.Accent.TButton', command=self.add).pack(side='left')
        ttk.Button(tools, text='Duplicate', style='Tool.TButton', command=self.duplicate).pack(side='left',
                                                                                             padx=(4, 0))
        self.delete_button = ttk.Button(tools, text='Delete', style='Tool.Danger.TButton', command=self.delete)
        self.delete_button.pack(side='left', padx=(4, 0))

        # ---- the button chosen
        ro, right = card(main, padding=(20, 16, 20, 16))
        ro.grid(row=0, column=1, sticky='nsew')
        right.columnconfigure(1, weight=1)
        top = ttk.Frame(right, style='Card.TFrame')
        top.grid(row=0, column=0, columnspan=3, sticky='we', pady=(0, 12))
        self.preview = tk.Canvas(top, width=160, height=134, background=CARD, highlightthickness=0, bd=0)
        self.preview.pack(side='left')
        info = ttk.Frame(top, style='Card.TFrame', padding=(16, 6, 0, 0))
        info.pack(side='left', fill='both', expand=True)
        ttk.Label(info, text='PREVIEW', style='Caps.TLabel').pack(anchor='w')
        ttk.Label(info, text='As on the Navigon. On this PC the pictures come from Windows\' icon font.'
                  if self.icon_family else 'As on the Navigon (here with a letter: the icon font is on Windows).',
                  style='Card.Muted.TLabel', font=F['small'], wraplength=230, justify='left').pack(anchor='w',
                                                                                                   pady=(4, 0))

        row = 1
        ttk.Label(right, text='Name', style='Card.TLabel').grid(row=row, column=0, sticky='w', padx=(0, 12))
        self.v_name = tk.StringVar()
        self.name_entry = ttk.Entry(right, textvariable=self.v_name)
        self.name_entry.grid(row=row, column=1, columnspan=2, sticky='we')
        row += 1
        ttk.Label(right, text='Two short lines fit; it breaks at a space by itself.',
                  style='Card.Faint.TLabel').grid(row=row, column=1, columnspan=2, sticky='w', pady=(3, 10))
        row += 1
        ttk.Label(right, text='Picture', style='Card.TLabel').grid(row=row, column=0, sticky='w', padx=(0, 12))
        self.v_icon = tk.StringVar()
        self.icon_box = ttk.Combobox(right, textvariable=self.v_icon, values=['', 'app'] + list(nl.ICON_GLYPHS),
                                     height=16)
        self.icon_box.grid(row=row, column=1, sticky='we')
        self.picture_file = ttk.Button(right, text='File...', style='Small.TButton', command=self.on_picture_file)
        self.picture_file.grid(row=row, column=2, sticky='e', padx=(8, 0))
        row += 1
        self.picture_hint = ttk.Label(right, text=PICTURE_HINT, style='Card.Faint.TLabel', justify='left')
        self.picture_hint.grid(row=row, column=1, columnspan=2, sticky='w', pady=(3, 10))
        row += 1
        ttk.Label(right, text='Colour', style='Card.TLabel').grid(row=row, column=0, sticky='w', padx=(0, 12))
        self.colours = tk.Canvas(right, height=30, background=CARD, highlightthickness=0, bd=0)
        self.colours.grid(row=row, column=1, columnspan=2, sticky='we', pady=(0, 12))
        self.colours.bind('<Button-1>', self.on_colour_click)
        self.colours.bind('<Configure>', lambda e: self.draw_colours())
        row += 1
        ttk.Label(right, text='What it does', style='Card.TLabel').grid(row=row, column=0, sticky='w',
                                                                       padx=(0, 12))
        self.v_action = tk.StringVar()
        self.action_box = ttk.Combobox(right, textvariable=self.v_action, state='readonly',
                                       values=[a[1] for a in ACTION_WORDS])
        self.action_box.grid(row=row, column=1, columnspan=2, sticky='we')
        row += 1
        self.arg_label = ttk.Label(right, text='', style='Card.TLabel')
        self.arg_label.grid(row=row, column=0, sticky='nw', padx=(0, 12), pady=(12, 0))
        self.v_arg = tk.StringVar()
        self.arg_entry = ttk.Entry(right, textvariable=self.v_arg)
        self.arg_entry.grid(row=row, column=1, sticky='we', pady=(12, 0))
        self.browse = ttk.Button(right, text='Browse...', style='Small.TButton', command=self.on_browse)
        self.browse.grid(row=row, column=2, sticky='e', padx=(8, 0), pady=(12, 0))
        row += 1
        self.hint = ttk.Label(right, text='', style='Card.Faint.TLabel', wraplength=400, justify='left')
        self.hint.grid(row=row, column=1, columnspan=2, sticky='w', pady=(4, 0))
        row += 1
        self.problem = ttk.Label(right, text='', style='Bad.TLabel', font=F['small'], wraplength=400,
                                 justify='left')
        self.problem.grid(row=row, column=1, columnspan=2, sticky='w', pady=(8, 0))
        right.rowconfigure(row + 1, weight=1)
        wraps = [w for w in right.grid_slaves(column=1) if isinstance(w, ttk.Label)]

        def rewrap(event):
            room = max(200, event.width - 150)
            for w in wraps:
                w.configure(wraplength=room, justify='left')
        right.bind('<Configure>', rewrap, add='+')
        self.form = [self.name_entry, self.icon_box, self.picture_file, self.action_box, self.arg_entry, self.browse]

        for v in (self.v_name, self.v_icon, self.v_arg):
            v.trace_add('write', lambda *a: self.from_form())
        self.action_box.bind('<<ComboboxSelected>>', lambda e: self.from_form())
        self.icon_box.bind('<<ComboboxSelected>>', lambda e: self.from_form())

        self.fill_tree()
        if self.entries:
            self.select(0)
        else:
            self.to_form()
        self.modal()

    # ---- the list
    def summary(self, e):
        word = dict((a[0], a[1]) for a in ACTION_WORDS).get(e.action, e.action)
        if e.action == 'lock':
            return word
        short = {'run': 'Start', 'focus': 'Switch to', 'open': 'Open', 'keys': 'Keys', 'type': 'Type',
                 'audio': 'Sound', 'script': 'Script'}.get(e.action, word)
        return '%s: %s' % (short, e.arg)

    def fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for i, e in enumerate(self.entries):
            self.tree.insert('', 'end', iid=str(i), text='  ' + (e.name or '(no name)'),
                             image=self.swatches.get(e.colour, self.swatches['']),
                             values=(self.summary(e), i // nl.BT_PER_PAGE + 1))
        self.update_problems()

    def refresh_row(self, i):
        e = self.entries[i]
        self.tree.item(str(i), text='  ' + (e.name or '(no name)'), image=self.swatches.get(e.colour,
                                                                                            self.swatches['']),
                       values=(self.summary(e), i // nl.BT_PER_PAGE + 1))

    def select(self, i):
        if 0 <= i < len(self.entries):
            self.tree.selection_set(str(i))
            self.tree.see(str(i))
            self.sel = i
            self.to_form()

    def on_select(self):
        s = self.tree.selection()
        self.sel = int(s[0]) if s else None
        self.to_form()

    def add(self):
        self.entries.append(Entry('New button', 'star', 'blue', 'run', ''))
        self.dirty = True
        self.fill_tree()
        self.select(len(self.entries) - 1)
        self.name_entry.focus_set()
        self.name_entry.select_range(0, 'end')

    def duplicate(self):
        if self.sel is None:
            return
        e = self.entries[self.sel]
        self.entries.insert(self.sel + 1, Entry(e.name, e.icon, e.colour, e.action, e.arg))
        self.dirty = True
        self.fill_tree()
        self.select(self.sel + 1)

    def delete(self):
        if self.sel is None:
            return
        del self.entries[self.sel]
        self.dirty = True
        i = min(self.sel, len(self.entries) - 1)
        self.fill_tree()
        if i >= 0:
            self.select(i)
        else:
            self.sel = None
            self.to_form()

    def move(self, step):
        if self.sel is None:
            return
        j = self.sel + step
        if not 0 <= j < len(self.entries):
            return
        self.entries[self.sel], self.entries[j] = self.entries[j], self.entries[self.sel]
        self.dirty = True
        self.fill_tree()
        self.select(j)

    # ---- the form
    def to_form(self):
        self.loading = True
        e = self.entries[self.sel] if self.sel is not None else None
        for w in self.form:
            w.state(['!disabled'] if e else ['disabled'])
        if e is None:
            for v in (self.v_name, self.v_icon, self.v_arg, self.v_action):
                v.set('')
        else:
            self.v_name.set(e.name)
            self.v_icon.set(e.icon)
            self.v_action.set(dict((a[0], a[1]) for a in ACTION_WORDS).get(e.action, ACTION_WORDS[0][1]))
            self.v_arg.set(e.arg)
        self.loading = False
        self.show_action()
        self.draw_colours()
        self.draw_preview()
        self.show_problem()

    def from_form(self):
        if self.loading or self.sel is None:
            return
        e = self.entries[self.sel]
        e.name = self.v_name.get()
        e.icon = self.v_icon.get().strip()
        words = dict((a[1], a[0]) for a in ACTION_WORDS)
        e.action = words.get(self.v_action.get(), 'run')
        e.arg = self.v_arg.get()
        self.dirty = True
        self.refresh_row(self.sel)
        self.show_action()
        self.draw_preview()
        self.show_problem()
        self.update_problems()

    def show_action(self):
        e = self.entries[self.sel] if self.sel is not None else None
        action = e.action if e else 'run'
        what = dict((a[0], a[2]) for a in ACTION_WORDS).get(action, '')
        self.arg_label.configure(text='Value' if what else '')
        if e is not None:
            if action == 'lock':
                self.arg_entry.grid_remove()
                self.browse.grid_remove()
            else:
                self.arg_entry.grid()
                if action in ('run', 'focus', 'open', 'script'):
                    self.browse.grid()
                else:
                    self.browse.grid_remove()
        hint = (what + '. ' if what else '') + ACTION_HINTS.get(action, '')
        self.hint.configure(text=hint if e else '')

    def show_problem(self):
        e = self.entries[self.sel] if self.sel is not None else None
        self.problem.configure(text=(e.problem() or '') if e else '')

    def update_problems(self):
        bad = sum(1 for e in self.entries if e.problem())
        self.problem_label.configure(text=('%d button%s cannot be saved like this' % (
            bad, '' if bad == 1 else 's')) if bad else '')
        self.save_button.state(['disabled'] if bad else ['!disabled'])

    def on_browse(self):
        e = self.entries[self.sel] if self.sel is not None else None
        if e is None:
            return
        if e.action == 'open':
            path = filedialog.askopenfilename(parent=self, title='A file to open')
        elif e.action == 'script':
            path = filedialog.askopenfilename(parent=self, title='A script',
                                              filetypes=[('Scripts', '*.bat *.cmd *.ps1 *.py *.vbs'),
                                                         ('All files', '*.*')])
        else:
            path = filedialog.askopenfilename(parent=self, title='A program',
                                              filetypes=[('Programs', '*.exe *.lnk *.bat *.cmd'),
                                                         ('All files', '*.*')])
        if path:
            path = os.path.normpath(path)
            self.v_arg.set('"%s"' % path if ' ' in path and e.action in ('run', 'focus') else path)
            if not e.name.strip() or e.name == 'New button':
                self.v_name.set(os.path.splitext(os.path.basename(path))[0][:24])

    # ---- colours
    def draw_colours(self):
        c = self.colours
        c.delete('all')
        e = self.entries[self.sel] if self.sel is not None else None
        for i, (name, colour) in enumerate(BUTTON_PALETTE):
            x = 4 + i * 32
            chosen = e is not None and (e.colour or '') == name
            if chosen:
                c.create_oval(x - 3, 0, x + 27, 30, outline='#ffffff', width=2)
            c.create_oval(x + 1, 4, x + 23, 26, fill=colour, outline=BORDER if name == '' else colour)

    def on_colour_click(self, event):
        if self.sel is None:
            return
        i = (event.x - 4) // 32
        if 0 <= i < len(BUTTON_PALETTE):
            self.entries[self.sel].colour = BUTTON_PALETTE[i][0]
            self.dirty = True
            self.refresh_row(self.sel)
            self.draw_colours()
            self.draw_preview()

    # ---- the preview: one button as the Navigon draws it (a little larger)
    def on_picture_file(self):
        e = self.entries[self.sel] if self.sel is not None else None
        if e is None:
            return
        path = filedialog.askopenfilename(parent=self, title='A picture for the button', filetypes=[
            ('Pictures', ' '.join('*' + x for x in nl.PICTURE_FILES)), ('All files', '*.*')])
        if path:
            self.v_icon.set(os.path.normpath(path))
            self.from_form()

    def picture_photo(self, e, colour):
        """the button's own picture (program icon or file) as the Navigon shows it, or None"""
        if not nl.picture_source(nl.Button(e.name, e.icon, 0, e.action, e.arg, 0)):
            self.picture_hint.configure(text=PICTURE_HINT)
            return None
        rows = nl.button_picture(nl.Button(e.name, e.icon, 0, e.action, e.arg, 0), 54)
        if rows is None:
            self.picture_hint.configure(text='No picture found there: the Navigon shows the first letter.')
            return None
        self.picture_hint.configure(text=PICTURE_HINT)
        try:
            from PIL import Image, ImageTk
            mask = Image.frombytes("L", (54, 54), b"".join(rows))
            img = Image.new("RGB", (54, 54), colour)
            img.paste((255, 255, 255), (0, 0), mask)
            return ImageTk.PhotoImage(img, master=self)
        except Exception:
            return None

    def draw_preview(self):
        c = self.preview
        c.delete('all')
        e = self.entries[self.sel] if self.sel is not None else None
        if e is None:
            rounded(c, 4, 4, 156, 130, 20, fill=CARD2, outline='')
            return
        colour = dict(BUTTON_PALETTE).get(e.colour or '', BUTTON_PALETTE[0][1])
        rounded(c, 4, 4, 156, 130, 20, fill=colour, outline='')
        sign, from_font = nl.icon_char(e.icon, e.name)
        self._photo = self.picture_photo(e, colour)
        if self._photo is not None:
            c.create_image(80, 42, image=self._photo)
        elif from_font and self.icon_family:
            c.create_text(80, 42, text=sign, fill='#ffffff', font=(self.icon_family, 26))
        else:
            if from_font:
                sign = (e.name.strip()[:1] or '?').upper()
            c.create_text(80, 42, text=sign, fill='#ffffff', font=(family(), 24, 'bold'))
        font = tkfont.Font(root=self, family=family(), size=10, weight='bold')
        lines = nl.split_label(font.measure, e.name.strip(), 140)[:2]
        lines = [fit(t, font, 140) for t in lines]
        y = 88 if len(lines) == 2 else 98
        for t in lines:
            c.create_text(80, y, text=t, fill='#ffffff', font=font)
            y += 19

    # ---- save
    def save(self):
        if any(e.problem() for e in self.entries):
            return
        try:
            buttons_write(self.header, self.entries, self.bad, self.path)
        except OSError as err:
            self.problem_label.configure(text='Not saved: %s' % err)
            return
        self.app.note('Buttons saved (%d). The Navigon shows them in a few seconds.' % len(self.entries))
        self.dirty = False
        self.close()


def open_with(path):
    if nl.IS_WINDOWS:
        os.startfile(path)
    else:
        subprocess.Popen(['xdg-open', path])
