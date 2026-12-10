"""
NaviLink PC - The Buttons screen: navilink_buttons.txt (parse_buttons), how a button is drawn
(ButtonPainter), and what it does when tapped (ButtonPanel).
"""

import collections
import os
import re
import subprocess
import threading
import time

from .common import HERE, IS_WINDOWS
from .keys import parse_keys, press_keys, type_text
from .pictures import GdiText, clean_text
from .power import lock_pc


# ---- buttons and power (1.5) ------------------------------------------------------
#
# The Buttons mode shows the buttons of navilink_buttons.txt, 8 to a page.
# This side draws their pictures and names (one picture for the page, slot 5)
# and does what a button says when it is tapped. The Power mode has four
# fixed buttons; navilink_settings.txt says which of them may be used.

BUTTONS_NAME = 'navilink_buttons.txt'
BT_COLS, BT_ROWS = 4, 2
BT_PER_PAGE = BT_COLS * BT_ROWS
BT_W, BT_H, BT_GAP = 102, 86, 8
BT_GRID = (BT_COLS * BT_W + (BT_COLS - 1) * BT_GAP, BT_ROWS * BT_H + (BT_ROWS - 1) * BT_GAP)   # 432 x 180

BUTTONS_TEMPLATE = '''\
# NaviLink buttons: the Buttons screen of the Navigon shows them, 8 to a page,
# in this order. One line per button:
#
#     name | picture | colour | what it does
#
# name      what the button says (two short lines fit, about 12 letters each)
# picture   one of: %(icons)s
#           or a single letter or sign, or U+E700 style for any sign of
#           Windows' icon font (Segoe Fluent Icons / Segoe MDL2 Assets),
#           or  app  for the own icon of the program the button starts
#           (works with run, script and open, also for steam:// and the
#           like), or  app:C:\\path\\to\\program.exe  for another one's icon,
#           or a picture file (.png, .ico, .jpg ...), e.g. C:\\Pictures\\x.png.
#           Pictures are shown in the button's one colour.
#           Empty: the first letter of the name.
# colour    one of: %(colours)s; empty: dark grey
# what it does, one of:
#     run <program>            starts a program, e.g.  run notepad.exe
#                              (with spaces in the path: run "C:\\Program Files\\x\\x.exe")
#     focus <program>          like the taskbar: its window comes to the front (restored
#                              if minimized); not running: it starts. Tapped again: its
#                              next window, or it minimizes. e.g.  focus vivaldi.exe
#     open <file, folder or web address>   e.g.  open https://youtube.com
#     keys <keys>              presses keys together, e.g.  keys ctrl+shift+esc
#                              several one after another: keys ctrl+c ctrl+v
#     type <text>              types the text
#     audio next               the next sound output (speakers, headphones ...)
#     audio <part of a name>   that sound output, e.g.  audio Headphones
#     script <command>         runs a command without a window, e.g. a .bat file
#     lock                     locks the PC
#
# Changes count at once (NaviLink looks at this file every few seconds).
# Lines starting with # are notes.

Calculator    | calculator | blue   | run calc.exe
Files         | folder     | orange | run explorer.exe
Task Manager  | apps       | grey   | keys ctrl+shift+esc
Screenshot    | camera     | purple | keys win+shift+s
Play / Pause  | play       | green  | keys play
Next track    | next       | green  | keys next
Speakers / Headphones | headphones | teal | audio next
Desktop       | desktop    |        | keys win+d
'''

# signs of Windows' icon font (the same codes in Segoe Fluent Icons and Segoe MDL2 Assets)
ICON_GLYPHS = collections.OrderedDict([
    ('add', 0xE710), ('apps', 0xE71D), ('bluetooth', 0xE702), ('brightness', 0xE706), ('calculator', 0xE8EF),
    ('calendar', 0xE787), ('camera', 0xE722), ('chat', 0xE8BD), ('cloud', 0xE753), ('code', 0xE943),
    ('copy', 0xE8C8), ('cut', 0xE8C6), ('delete', 0xE74D), ('desktop', 0xE7F4), ('document', 0xE8A5),
    ('download', 0xE896), ('edit', 0xE70F), ('emoji', 0xE76E), ('flash', 0xE945), ('folder', 0xE8B7),
    ('game', 0xE7FC), ('globe', 0xE774), ('headphones', 0xE7F6), ('heart', 0xEB51), ('home', 0xE80F),
    ('keyboard', 0xE765), ('link', 0xE71B), ('lock', 0xE72E), ('mail', 0xE715), ('mic', 0xE720),
    ('micoff', 0xEC54), ('moon', 0xE708), ('mouse', 0xE962), ('music', 0xE8D6), ('mute', 0xE74F),
    ('next', 0xE893), ('paste', 0xE77F), ('pause', 0xE769), ('person', 0xE77B), ('phone', 0xE717),
    ('pin', 0xE718), ('play', 0xE768), ('power', 0xE7E8), ('previous', 0xE892), ('print', 0xE749),
    ('refresh', 0xE72C), ('save', 0xE74E), ('search', 0xE721), ('settings', 0xE713), ('share', 0xE72D),
    ('shop', 0xE719), ('speakers', 0xE7F5), ('star', 0xE734), ('terminal', 0xE756), ('undo', 0xE7A7),
    ('upload', 0xE898), ('video', 0xE714), ('volume', 0xE767), ('wifi', 0xE701),
])

BUTTON_COLOURS = {'': 0, 'default': 0, 'blue': 1, 'green': 2, 'red': 3, 'orange': 4, 'purple': 5, 'pink': 6,
                  'teal': 7, 'yellow': 8, 'grey': 9, 'gray': 9}

BUTTON_ACTIONS = ('run', 'focus', 'open', 'keys', 'type', 'audio', 'script', 'lock')


class Button(object):
    __slots__ = ('name', 'icon', 'colour', 'action', 'arg', 'line')

    def __init__(self, name, icon, colour, action, arg, line):
        self.name, self.icon, self.colour, self.action, self.arg, self.line = name, icon, colour, action, arg, line

    def key(self):
        return (self.name, self.icon, self.colour)


def parse_buttons(text):
    """the buttons of the file, and the problems found ([(line number, text)])"""
    buttons, problems = [], []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        parts = [p.strip() for p in line.split('|', 3)]
        if len(parts) < 4:
            problems.append((number, 'it needs four parts: name | picture | colour | what it does'))
            continue
        name, icon, colour, what = parts
        action, _, arg = what.partition(' ')
        action, arg = action.lower(), arg.strip()
        if not name:
            problems.append((number, 'the button has no name'))
            continue
        if colour.lower() not in BUTTON_COLOURS:
            problems.append((number, 'colour "%s" is not one of: %s' % (
                colour, ', '.join(c for c in BUTTON_COLOURS if c and c != 'gray'))))
            colour = ''
        if action not in BUTTON_ACTIONS:
            problems.append((number, '"%s" is not something a button can do (%s)' % (
                action, ', '.join(BUTTON_ACTIONS))))
            continue
        if action == 'keys':
            try:
                parse_keys(arg)
            except ValueError as e:
                problems.append((number, str(e)))
                continue
        elif action != 'lock' and not arg:
            problems.append((number, '"%s" needs to be followed by what to %s' % (action, action)))
            continue
        buttons.append(Button(name[:60], icon, BUTTON_COLOURS[colour.lower()], action, arg, number))
    return buttons, problems


def icon_char(icon, name):
    """(sign, from the icon font?) for a button (an "app" or picture file that cannot be had:
    the first letter of the name)"""
    word = icon.strip().lower()
    if word == 'app' or word.startswith('app:') or word.endswith(PICTURE_FILES):
        return (name.strip()[:1] or '?').upper(), False
    if word in ICON_GLYPHS:
        return chr(ICON_GLYPHS[word]), True
    m = re.match(r'^u\+([0-9a-f]{4,5})$', word)
    if m:
        return chr(int(m.group(1), 16)), True
    if len(icon.strip()) == 1:
        return icon.strip(), False
    return (name.strip()[:1] or '?').upper(), False


# --------------------------------------------------------------------------
# 1.8: pictures that are not from the icon font: the program's own icon
# ("app"), or a picture file (.png, .ico, ...), in the buttons' one colour
# --------------------------------------------------------------------------

PICTURE_FILES = ('.png', '.ico', '.jpg', '.jpeg', '.bmp', '.gif')
PICTURE_SIZE = 36               # pixels, in the 40 lines above the name
_URL = re.compile(r'^([a-z][a-z0-9+.-]+):', re.I)       # steam://..., https://... (not C:\...)


def app_path(name):
    """Windows: a program registered under "App Paths" (what Win+R finds: vivaldi.exe, chrome.exe ...)"""
    if not IS_WINDOWS:
        return None
    import winreg
    if not name.lower().endswith('.exe'):
        name += '.exe'
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            value = winreg.QueryValue(root, r'Software\Microsoft\Windows\CurrentVersion\App Paths\%s' % name)
        except OSError:
            continue
        value = os.path.expandvars((value or '').strip().strip('"'))
        if value and os.path.isfile(value):
            return value
    return None


def _which_or_registered(name):
    import shutil
    return shutil.which(name) or app_path(name)


def split_command(command):
    """(program, the rest) of a command line: "quoted" or up to the first space"""
    command = command.strip()
    if command.startswith('"'):
        end = command.find('"', 1)
        if end > 0:
            return command[1:end], command[end + 1:].strip()
        return command[1:], ''
    first, _, rest = command.partition(' ')
    return first, rest.strip()


def command_program(command, which=None, exists=None):
    """the program a command line starts, as Windows finds it: "quoted path" args, or a path
    with spaces and no quotes (the shortest beginning that is a file), or a name on PATH or
    registered with Windows (App Paths)"""
    which = which or _which_or_registered
    exists = exists or os.path.isfile
    command = os.path.expandvars(command.strip())
    if not command:
        return None
    if command.startswith('"'):
        end = command.find('"', 1)
        first = command[1:end] if end > 0 else command[1:]
        return first if exists(first) else which(first)
    words = command.split(' ')
    for i in range(1, len(words) + 1):
        candidate = ' '.join(words[:i])
        for c in (candidate, candidate + '.exe'):
            if exists(c):
                return c
    return which(words[0])


def url_program(scheme):
    """Windows: the program that opens scheme://... links (steam, discord, spotify ...), or None"""
    if not IS_WINDOWS:
        return None
    import winreg
    for sub, pick in (('DefaultIcon', lambda v: v), (r'shell\open\command', lambda v: command_program(v))):
        try:
            value = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, '%s\\%s' % (scheme, sub))
        except OSError:
            continue
        value = os.path.expandvars((value or '').strip())
        if not value:
            continue
        if sub == 'DefaultIcon':
            path, _, index = value.strip('"').rpartition(',') if ',' in value else (value, '', '')
            path = path.strip().strip('"') or value.strip('"')
            if os.path.exists(path):
                return path + (',' + index.strip() if index.strip().lstrip('-').isdigit() else '')
            continue
        found = pick(value)
        if found:
            return found
    return None


def picture_source(button, url_lookup=url_program, which=None, exists=None):
    """(kind, where) of a button's picture when it is not a sign of the icon font, else None:
    ('app', program path[,icon number]) or ('file', picture file)"""
    icon = (button.icon or '').strip()
    low = icon.lower()
    if low.startswith('app:'):
        return ('app', os.path.expandvars(icon[4:].strip().strip('"')))
    if low.endswith(PICTURE_FILES):
        return ('file', os.path.expandvars(icon.strip('"')))
    if low != 'app':
        return None
    arg = (button.arg or '').strip()
    if button.action in ('run', 'script', 'focus'):
        path = command_program(arg, which, exists)
    elif button.action == 'open':
        arg = os.path.expandvars(arg.strip('"'))
        m = _URL.match(arg)
        path = url_lookup(m.group(1).lower()) if m and not re.match(r'^[a-z]:[\\/]', arg, re.I) else arg
    else:
        path = None
    return ('app', path) if path else None


def one_colour(img, size=PICTURE_SIZE):
    """a colour picture (Pillow, with transparency) as the buttons' one colour: size x size,
    one byte per pixel. The shape comes from the transparency; inside it, the lighter parts
    are drawn fully and the darker ones fainter, so a light sign on a dark disc (or the other
    way round) stays readable. None if the picture is empty."""
    from PIL import Image
    img = img.convert('RGBA')
    box = img.getchannel('A').point(lambda a: 255 if a > 24 else 0).getbbox()
    if not box:
        return None
    img = img.crop(box)
    w, h = img.size
    k = float(size) / max(w, h)
    nw, nh = max(1, int(round(w * k))), max(1, int(round(h * k)))
    img = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    canvas.paste(img, ((size - nw) // 2, (size - nh) // 2))
    raw = canvas.tobytes()
    px = [tuple(raw[i:i + 4]) for i in range(0, len(raw), 4)]
    lums = sorted(int(0.299 * r + 0.587 * g + 0.114 * b) for r, g, b, a in px if a > 128)
    if not lums:
        return None
    lo, hi = lums[len(lums) // 20], lums[(len(lums) * 19) // 20]
    flat = hi - lo < 24
    out = bytearray(size * size)
    for i, (r, g, b, a) in enumerate(px):
        if not a:
            continue
        if flat:
            v = a
        else:
            t = (0.299 * r + 0.587 * g + 0.114 * b - lo) / float(hi - lo)
            t = 0.0 if t < 0 else 1.0 if t > 1 else t
            v = a * (0.38 + 0.62 * t)
        out[i] = int(v + 0.5)
    return [bytes(out[y * size:(y + 1) * size]) for y in range(size)]


def _icon_api():
    """Windows' functions for icons, with their types declared, in copies of their own
    (declaring types on ctypes.windll's shared ones would change them for the rest of NaviLink)"""
    import ctypes
    from ctypes import wintypes as w
    user32, gdi32, shell32 = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32'), ctypes.WinDLL('shell32')
    vp, ci = ctypes.c_void_p, ctypes.c_int
    user32.PrivateExtractIconsW.argtypes = [w.LPCWSTR, ci, ci, ci, ctypes.POINTER(w.HICON), ctypes.POINTER(w.UINT),
                                            w.UINT, w.UINT]
    user32.PrivateExtractIconsW.restype = w.UINT
    user32.DrawIconEx.argtypes = [w.HDC, ci, ci, w.HICON, ci, ci, w.UINT, w.HBRUSH, w.UINT]
    user32.DrawIconEx.restype = w.BOOL
    user32.DestroyIcon.argtypes = [w.HICON]
    user32.DestroyIcon.restype = w.BOOL
    shell32.SHGetFileInfoW.argtypes = [w.LPCWSTR, w.DWORD, vp, w.UINT, w.UINT]
    shell32.SHGetFileInfoW.restype = ctypes.c_size_t
    gdi32.CreateCompatibleDC.argtypes = [w.HDC]
    gdi32.CreateCompatibleDC.restype = w.HDC
    gdi32.CreateDIBSection.argtypes = [w.HDC, vp, w.UINT, ctypes.POINTER(vp), w.HANDLE, w.DWORD]
    gdi32.CreateDIBSection.restype = w.HBITMAP
    gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
    gdi32.SelectObject.restype = w.HGDIOBJ
    gdi32.DeleteObject.argtypes = [w.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [w.HDC]
    gdi32.GdiFlush.argtypes = []
    return user32, gdi32, shell32


def windows_icon(where, size=48):
    """Windows: the icon of a program, a file or a folder ("path" or "path,number"), as a
    Pillow picture with transparency; None if there is none"""
    if not IS_WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes
    user32, gdi32, shell32 = _icon_api()
    path, index = where, 0
    m = re.match(r'^(.*),\s*(-?\d+)$', where)
    if m and not os.path.exists(where):
        path, index = m.group(1).strip().strip('"'), int(m.group(2))
    hicon = wintypes.HICON()
    got = 0
    if index >= 0:
        icon_id = wintypes.UINT()
        got = user32.PrivateExtractIconsW(path, index, size, size, ctypes.byref(hicon), ctypes.byref(icon_id), 1, 0)
        if got in (0, 0xFFFFFFFF) or not hicon.value:
            got = 0
    if not got:
        # not a program or icon file (a document, a folder): the icon Explorer shows for it
        class SHFILEINFO(ctypes.Structure):
            _fields_ = [('hIcon', wintypes.HICON), ('iIcon', ctypes.c_int), ('dwAttributes', wintypes.DWORD),
                        ('szDisplayName', wintypes.WCHAR * 260), ('szTypeName', wintypes.WCHAR * 80)]
        info = SHFILEINFO()
        SHGFI_ICON, SHGFI_LARGEICON = 0x100, 0x0
        if not shell32.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info), SHGFI_ICON | SHGFI_LARGEICON):
            return None
        if not info.hIcon:
            return None
        hicon = wintypes.HICON(info.hIcon)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', wintypes.DWORD), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
                    ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', ctypes.c_long),
                    ('biYPelsPerMeter', ctypes.c_long), ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)]

    bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)  # top-down
    bits = ctypes.c_void_p()
    dc = gdi32.CreateCompatibleDC(None)
    bmp = gdi32.CreateDIBSection(dc, ctypes.byref(bih), 0, ctypes.byref(bits), None, 0) if dc else None
    n = size * size * 4
    try:
        if not dc or not bmp or not bits.value:
            return None
        old = gdi32.SelectObject(dc, bmp)
        buf = (ctypes.c_ubyte * n).from_address(bits.value)
        # drawn on white and on black: the difference is the transparency
        ctypes.memset(bits.value, 255, n)
        user32.DrawIconEx(dc, 0, 0, hicon, size, size, 0, None, 3)        # DI_NORMAL
        gdi32.GdiFlush()
        on_white = bytes(buf)
        ctypes.memset(bits.value, 0, n)
        user32.DrawIconEx(dc, 0, 0, hicon, size, size, 0, None, 3)
        gdi32.GdiFlush()
        on_black = bytes(buf)
        gdi32.SelectObject(dc, old)
    finally:
        if bmp:
            gdi32.DeleteObject(bmp)
        if dc:
            gdi32.DeleteDC(dc)
        user32.DestroyIcon(hicon)
    return icon_from_two(on_white, on_black, size)


def icon_from_two(on_white, on_black, size):
    """a picture with transparency from the same icon drawn on white and on black (BGRA bytes)"""
    from PIL import Image
    n = size * size * 4
    out = bytearray(n)
    for i in range(0, n, 4):
        diff = max(on_white[i + c] - on_black[i + c] for c in range(3))
        a = 255 - diff
        if a <= 0:
            continue
        for c in range(3):                    # B, G, R in the bitmap; R, G, B in the picture
            out[i + 2 - c] = min(255, on_black[i + c] * 255 // a)
        out[i + 3] = a
    return Image.frombytes('RGBA', (size, size), bytes(out))


_PICTURES = {}


def button_picture(button, size=PICTURE_SIZE):
    """the button's own picture as size x size rows (cached), or None: the sign of the icon
    font or the first letter is used then"""
    src = picture_source(button)
    if not src or not src[1]:
        return None
    kind, where = src
    try:
        stamp = os.path.getmtime(re.sub(r',\s*-?\d+$', '', where))
    except OSError:
        stamp = None
    key = (kind, where, size, stamp)
    if key not in _PICTURES:
        rows = None
        try:
            if kind == 'file':
                from PIL import Image
                with Image.open(where) as img:
                    img.load()
                    rows = one_colour(img, size)
            else:
                img = windows_icon(where, 64)
                rows = one_colour(img, size) if img is not None else None
        except Exception:
            rows = None
        _PICTURES[key] = rows
    return _PICTURES[key]


# --------------------------------------------------------------------------
# 1.10: "focus": like the taskbar - the program's window to the front, or the program started
# --------------------------------------------------------------------------

def same_program(exe, program):
    """does the window's program (its .exe path) belong to program (a path or a name, .exe or not)?"""
    a = re.split(r'[\\/]', exe or '')[-1].lower()
    b = re.split(r'[\\/]', (program or '').strip().strip('"'))[-1].lower()
    if b and not b.endswith('.exe'):
        b += '.exe'
    return bool(a) and a == b


def window_choice(windows, program, foreground):
    """what "focus" does. windows: [(window, exe path, minimized)] of the windows on the screen,
    front first (as Windows lists them); foreground: the window in front.
    ('start', None): not running; ('show', w): bring w to the front; ('minimize', w)"""
    mine = [w for w in windows if same_program(w[1], program)]
    if not mine:
        return ('start', None)
    if foreground is not None and any(w[0] == foreground for w in mine):
        others = [w for w in mine if w[0] != foreground]
        if others:
            return ('show', others[-1][0])      # the one used longest ago: tapping again goes round them all
        return ('minimize', foreground)
    return ('show', mine[0][0])                 # the one used last


def _window_api():
    """Windows' window functions with their types, in copies of their own (see _icon_api)"""
    import ctypes
    from ctypes import wintypes as w
    user32, dwm = ctypes.WinDLL('user32'), None
    try:
        dwm = ctypes.WinDLL('dwmapi')
        dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
    except OSError:
        pass
    user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM), w.LPARAM]
    for name, args, res in (('IsWindowVisible', [w.HWND], w.BOOL), ('IsIconic', [w.HWND], w.BOOL),
                            ('GetWindow', [w.HWND, w.UINT], w.HWND),
                            ('GetWindowTextLengthW', [w.HWND], ctypes.c_int),
                            ('GetWindowLongW', [w.HWND, ctypes.c_int], ctypes.c_long),
                            ('GetWindowThreadProcessId', [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
                            ('GetForegroundWindow', [], w.HWND), ('SetForegroundWindow', [w.HWND], w.BOOL),
                            ('BringWindowToTop', [w.HWND], w.BOOL), ('ShowWindow', [w.HWND, ctypes.c_int], w.BOOL),
                            ('AttachThreadInput', [w.DWORD, w.DWORD, w.BOOL], w.BOOL),
                            ('keybd_event', [w.BYTE, w.BYTE, w.DWORD, ctypes.c_void_p], None)):
        f = getattr(user32, name)
        f.argtypes, f.restype = args, res
    return user32, dwm


def _process_exe(pid):
    try:
        import psutil
        return psutil.Process(pid).exe()
    except Exception:
        pass
    import ctypes
    from ctypes import wintypes as w
    k32 = ctypes.WinDLL('kernel32')
    k32.OpenProcess.argtypes, k32.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    k32.CloseHandle.argtypes = [w.HANDLE]
    h = k32.OpenProcess(0x1000, False, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(1024)
        return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ''
    finally:
        k32.CloseHandle(h)


def list_windows():
    """Windows: the windows the taskbar would show, front first: [(window, exe path, minimized)]"""
    import ctypes
    from ctypes import wintypes as w
    user32, dwm = _window_api()
    found, pids = [], {}

    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):        # GW_OWNER: not a main window
            return True
        if not user32.GetWindowTextLengthW(hwnd):
            return True
        if user32.GetWindowLongW(hwnd, -20) & 0x80:                              # WS_EX_TOOLWINDOW
            return True
        if dwm is not None:
            cloaked = w.DWORD()
            if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
                return True                                                      # hidden (another desktop ...)
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            pids[pid.value] = _process_exe(pid.value)
        found.append((hwnd, pids[pid.value], bool(user32.IsIconic(hwnd))))
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)(each), 0)
    return found


def foreground_window():
    if not IS_WINDOWS:
        return None
    user32, _ = _window_api()
    return user32.GetForegroundWindow()


def bring_to_front(hwnd):
    """Windows: the window to the front, restored if minimized. Windows lets a program in the
    background do that only in some ways: the input of the window in front is borrowed for a
    moment, and if that is not enough, a tap of the Alt key (as the system's own switchers do)."""
    import ctypes
    user32, _ = _window_api()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                  # SW_RESTORE
    front = user32.GetForegroundWindow()
    mine = ctypes.WinDLL('kernel32').GetCurrentThreadId()
    theirs = user32.GetWindowThreadProcessId(front, None) if front else 0
    attached = bool(theirs and theirs != mine and user32.AttachThreadInput(mine, theirs, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(mine, theirs, False)
    if user32.GetForegroundWindow() != hwnd:
        user32.keybd_event(0x12, 0, 0, None)       # Alt down, up
        user32.keybd_event(0x12, 0, 2, None)
        user32.SetForegroundWindow(hwnd)


def start_program(command):
    """starts a command line; a program Windows knows by name only (vivaldi.exe) too"""
    try:
        subprocess.Popen(command, cwd=os.path.expanduser('~'))
    except OSError:
        program, rest = split_command(command)
        found = command_program(command)
        if found:
            subprocess.Popen('"%s" %s' % (found, rest), cwd=os.path.expanduser('~'))
        else:
            os.startfile(program, arguments=rest) if rest else os.startfile(program)


def focus_program(command):
    """the "focus" action: (what was done, the window or None)"""
    program = command_program(command) or split_command(command)[0]
    what, hwnd = window_choice(list_windows(), program, foreground_window())
    if what == 'start':
        start_program(command)
    elif what == 'show':
        bring_to_front(hwnd)
    else:
        user32, _ = _window_api()
        user32.ShowWindow(hwnd, 6)                  # SW_MINIMIZE
    return what, hwnd


def icon_font_face():
    """the icon font of this Windows (Segoe Fluent Icons on 11, Segoe MDL2 Assets on 10), or None"""
    if not IS_WINDOWS:
        return None
    fonts = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    for face, files in (('Segoe Fluent Icons', ('SegoeIcons.ttf',)), ('Segoe MDL2 Assets', ('segmdl2.ttf',))):
        if any(os.path.exists(os.path.join(fonts, f)) for f in files):
            return face
    return None


def _trim_centre(rows, width):
    """rows of one line drawn from the left: moved to the middle of width"""
    left = right = None
    for row in rows:
        for x, v in enumerate(row):
            if v:
                if left is None or x < left:
                    left = x
                break
        for x in range(len(row) - 1, -1, -1):
            if row[x]:
                if right is None or x > right:
                    right = x
                break
    if left is None:
        return rows
    used = right - left + 1
    start = max(0, (width - used) // 2)
    out = []
    for row in rows:
        part = row[left:right + 1]
        line = bytearray(width)
        line[start:start + len(part)] = part[:width - start]
        out.append(bytes(line))
    return out


def split_label(width_of, name, room):
    """the name on one or two lines that fit room pixels"""
    if width_of(name) <= room:
        return [name]
    words = name.split()
    for i in range(len(words) - 1, 0, -1):
        first, second = ' '.join(words[:i]), ' '.join(words[i:])
        if width_of(first) <= room:
            return [first, second]
    return [name]           # one long word: shortened with "..." when drawn


class ButtonPainter(object):
    """draws a page of buttons: the sign and the name of each, white, in the middle of its cell"""

    def __init__(self, painter):
        self.painter = painter
        self.icons = None
        self.icons_tried = False

    def _icon_engine(self):
        if not self.icons_tried:
            self.icons_tried = True
            face = icon_font_face()
            if face and not self.painter.plain:
                try:
                    self.icons = GdiText(face)
                except Exception as e:
                    self.painter.out.note('buttons: the icon font cannot be used (%r)' % (e,))
        return self.icons

    def cell(self, button):
        """BT_W x BT_H rows (one byte per pixel)"""
        w, h = BT_W, BT_H
        sign, from_font = icon_char(button.icon, button.name)
        engine = self._icon_engine() if from_font else None
        picture = button_picture(button)
        if picture is not None:
            # 1.8: the program's own icon or a picture file, in the middle of the 40 lines
            pad = (w - PICTURE_SIZE) // 2
            icon_rows = [bytes(w)] * 2 + [bytes(pad) + r + bytes(w - pad - PICTURE_SIZE) for r in picture]
            icon_rows += [bytes(w)] * (40 - len(icon_rows))
        elif engine is not None:
            icon_rows = engine.draw(w, 40, [(sign, (30, False), 0, 40)])
        else:
            if from_font:       # no icon font here: the first letter of the name
                sign = (button.name.strip()[:1] or '?').upper()
            icon_rows = self.painter.draw(w, 40, [(sign, (28, True), 0, 40)])
        if picture is None:
            icon_rows = _trim_centre(icon_rows, w)
        lines = split_label(lambda t: self.painter.width(t, (13, True)), clean_text(button.name, 60), w - 10)[:2]
        label = []
        for t in lines:
            label += _trim_centre(self.painter.draw(w - 8, 17, [(t, (13, True), 0, 17)]), w - 8)
        rows = [bytes(w)] * 6 + icon_rows
        top = 50 if len(lines) == 2 else 58
        rows += [bytes(w)] * (top - len(rows))
        rows += [b'\0' * 4 + r + b'\0' * 4 for r in label]
        rows += [bytes(w)] * (h - len(rows))
        return rows[:h]

    def page(self, buttons):
        gw, gh = BT_GRID
        grid = [bytearray(gw) for _ in range(gh)]
        for i, b in enumerate(buttons[:BT_PER_PAGE]):
            x0 = (i % BT_COLS) * (BT_W + BT_GAP)
            y0 = (i // BT_COLS) * (BT_H + BT_GAP)
            for j, row in enumerate(self.cell(b)):
                grid[y0 + j][x0:x0 + BT_W] = row
        return [bytes(r) for r in grid]


class ButtonPanel(object):
    """the buttons of navilink_buttons.txt: read (again when the file changes), and done when tapped"""

    def __init__(self, out, path=None, mixer=None, runner=None):
        self.out = out
        self.path = path or os.path.join(HERE, BUTTONS_NAME)
        self.mixer = mixer
        self.runner = runner or self._run_windows       # tests replace it
        self.buttons = []
        self.page = 0
        self.mtime = None
        self.checked = 0.0
        self.changed = None
        self.version = 0                # +1 whenever the buttons change

    @property
    def pages(self):
        return max(1, (len(self.buttons) + BT_PER_PAGE - 1) // BT_PER_PAGE)

    def shown(self):
        """the buttons of the page shown"""
        self.page = max(0, min(self.page, self.pages - 1))
        return self.buttons[self.page * BT_PER_PAGE:(self.page + 1) * BT_PER_PAGE]

    def check(self, now=None):
        """reads the file when it is new or has changed (looked at every 2 s)"""
        now = time.time() if now is None else now
        if self.mtime is not None and now - self.checked < 2.0:
            return False
        self.checked = now
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            if self.mtime is None:
                self._write_template()
                try:
                    mtime = os.path.getmtime(self.path)
                except OSError:
                    self.mtime = -1
                    return False
            else:
                return False
        if mtime == self.mtime:
            return False
        self.mtime = mtime
        try:
            with open(self.path, 'r', encoding='utf-8-sig') as f:
                text = f.read()
        except OSError as e:
            self.out.event('Buttons: %s cannot be read (%s).' % (BUTTONS_NAME, e))
            return False
        buttons, problems = parse_buttons(text)
        for number, why in problems[:12]:
            self.out.event('Buttons: line %d of %s left out: %s.' % (number, BUTTONS_NAME, why))
        if len(problems) > 12:
            self.out.event('Buttons: %d more lines left out.' % (len(problems) - 12))
        if [b.key() + (b.action, b.arg) for b in buttons] != [b.key() + (b.action, b.arg) for b in self.buttons]:
            self.buttons = buttons
            self.version += 1
            self.out.event('Buttons: %d button%s from %s.' % (len(buttons), '' if len(buttons) == 1 else 's',
                                                              BUTTONS_NAME))
            return True
        return False

    def _write_template(self):
        try:
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(BUTTONS_TEMPLATE % {
                    'icons': ', '.join(ICON_GLYPHS),
                    'colours': ', '.join(c for c in BUTTON_COLOURS if c and c not in ('default', 'gray'))})
            self.out.event('Buttons: %s written with a few to start with; change them there.' % BUTTONS_NAME)
        except OSError as e:
            self.out.event('Buttons: %s cannot be written (%s).' % (BUTTONS_NAME, e))

    def set_page(self, page):
        page = max(0, min(int(page), self.pages - 1))
        if page != self.page:
            self.page = page
            if self.changed is not None:
                self.changed.set()

    def press(self, page, index):
        try:
            page, index = int(page), int(index)
        except (TypeError, ValueError):
            return
        i = page * BT_PER_PAGE + index
        if page != self.page or not 0 <= index < BT_PER_PAGE or i >= len(self.buttons):
            return              # the page has changed since
        button = self.buttons[i]
        threading.Thread(target=self._do, args=(button,), name='button', daemon=True).start()

    def _do(self, button):
        try:
            if button.action == 'audio':
                if self.mixer is None:
                    raise OSError('the mixer is switched off (--no-mixer)')
                self.mixer.command(['ao', button.arg])
            else:
                self.runner(button)
            self.out.event('Button "%s": %s %s' % (button.name, button.action, button.arg))
        except Exception as e:
            self.out.event('Button "%s" (line %d): did not work: %s' % (button.name, button.line,
                                                                          str(e)[:160] or repr(e)))

    def _run_windows(self, button):
        if not IS_WINDOWS:
            raise OSError('buttons only work on Windows')
        a, arg = button.action, button.arg
        if a in ('run', 'focus', 'open', 'script'):
            arg = os.path.expandvars(arg)       # %APPDATA%, %USERPROFILE% ...
        if a == 'run':
            start_program(arg)
        elif a == 'focus':
            what, _ = focus_program(arg)
            self.out.note('button "%s": %s' % (button.name, {'start': 'not running: started',
                                                             'show': 'its window to the front',
                                                             'minimize': 'minimized'}[what]))
        elif a == 'open':
            os.startfile(arg)
        elif a == 'keys':
            press_keys(parse_keys(arg))
        elif a == 'type':
            type_text(arg)
        elif a == 'script':
            subprocess.Popen(['cmd', '/c', arg], cwd=os.path.expanduser('~'), creationflags=0x08000000,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif a == 'lock':
            lock_pc()
