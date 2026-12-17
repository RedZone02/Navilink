"""
NaviLink PC - What every part of NaviLink PC uses: the version, where its files are, the log and the
window (Output), the settings file, and fetching from the internet.
"""

import base64
import collections
import queue
import re
import datetime
import json
import os
import sys
import threading

try:
    from urllib.request import ProxyHandler, build_opener  # noqa: F401 (also for the other files)
except ImportError:                                      # pragma: no cover
    sys.exit('This program needs Python 3.')

VERSION = '2.7'

IS_WINDOWS = sys.platform.startswith('win')
if getattr(sys, 'frozen', False):
    # made into one NaviLink.exe (PyInstaller): the settings and
    # the log stay next to the .exe, not in its temporary unpacking folder
    HERE = os.path.dirname(os.path.abspath(sys.executable))
else:
    # the folder with NaviLink.pyw, the settings and the log: the one above this package
    HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Set to stop the program from another thread (the tray app's "Quit").
STOP = threading.Event()

# 2.2: what the app asks of the link while it runs: ('menu', order, hidden) ...
LINK_REQUESTS = queue.Queue()
GAME_REQUESTS = queue.Queue()      # 2.4: from the app: ('not', None) the game is none; ('is', exe) it is one
TARKOV_REQUESTS = queue.Queue()    # 2.5: from the app: ('refresh',) get the quests from tarkov.dev again

# the screens of the Navigon's menu, by number (as the Navigon numbers them)
MODE_NAMES = {1: 'Music', 2: 'Discord', 3: 'Mixer', 4: 'Focus timer', 5: 'Clock', 6: 'Buttons', 7: 'Power',
              8: 'PC', 9: 'Game', 10: 'Messages', 11: 'OBS', 12: 'Tasks'}
MODES_FIRST = (1, 2, 3, 4, 5, 6, 7, 8)


def menu_first(n):
    """the order of a menu of n screens as at first (2.3: Messages after Discord; Game last)"""
    if n >= 10:
        return [1, 2, 10, 3, 4, 5, 6, 7, 8, 9] + list(range(11, n + 1))
    return list(range(1, n + 1))


def menu_line(order, hidden):
    """the "L" line: the screens in their order, then the hidden ones (bit 1 << screen)"""
    return 'L %s %d' % (' '.join(str(v) for v in order), hidden)


def menu_parse(words):
    """the words after "L" -> (order, hidden), or None"""
    try:
        nums = [int(w) for w in words]
    except ValueError:
        return None
    if len(nums) not in (9, 11, 12, 13):   # 8 screens (2.2), 10 (2.3), 11 (2.4), 12 (2.6), and the hidden ones
        return None
    order, hidden = nums[:-1], nums[-1]
    if sorted(order) != list(range(1, len(order) + 1)) or hidden < 0:
        return None
    every = sum(1 << v for v in order)
    hidden &= every
    if hidden == every:
        return None
    return order, hidden


# --------------------------------------------------------------------------
# Output: console and a small log file next to the program
# --------------------------------------------------------------------------

class Output(object):
    LOG_LIMIT = 400000          # bytes; a longer log is set aside as ..._old.txt

    def __init__(self, log_path=None, quiet=False):
        self.lock = threading.Lock()
        self.quiet = quiet
        self.status_len = 0
        self.file = None
        self.lines = 0
        self.listeners = []         # f(kind, *values): the tray app's window
        self.gui = False            # True in the tray app: no console
        self.tty = False
        try:
            self.tty = sys.stdout.isatty()
        except Exception:
            pass
        if log_path:
            # the log is kept from one start to the next: what happened in
            # an earlier try is often the interesting part
            try:
                if os.path.getsize(log_path) > self.LOG_LIMIT:
                    os.replace(log_path, log_path[:-4] + '_old.txt')
            except OSError:
                pass
            try:
                self.file = open(log_path, 'a', encoding='utf-8')
            except (IOError, OSError):
                self.file = None
            self.note('')
            self.note('==== started on %s ====' % datetime.datetime.now().strftime('%Y-%m-%d'))

    def _write(self, text):
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except UnicodeEncodeError:
            # a title in letters this window cannot show (output sent to a file, an old console)
            try:
                encoding = getattr(sys.stdout, 'encoding', None) or 'ascii'
                sys.stdout.write(text.encode(encoding, 'replace').decode(encoding, 'replace'))
                sys.stdout.flush()
            except Exception:
                pass
        except Exception:
            pass

    def _to_file(self, text):
        if self.file and self.lines < 20000:
            self.lines += 1
            stamp = datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3] if text else ''
            try:
                self.file.write(('%s  %s' % (stamp, text)).rstrip() + '\n')
                self.file.flush()
            except (IOError, OSError, ValueError):
                pass

    def _tell(self, *what):
        for f in self.listeners:
            try:
                f(*what)
            except Exception:
                pass

    def state(self, key, value):
        """for the tray app: e.g. ('navigon', 'linked')"""
        self._tell('state', key, value)

    def event(self, text):
        """a line that stays: printed and written to the log file"""
        stamp = datetime.datetime.now().strftime('%H:%M:%S')
        self._tell('event', stamp, text)
        with self.lock:
            if self.status_len:
                self._write('\r' + ' ' * self.status_len + '\r')
                self.status_len = 0
            if not self.quiet:
                self._write('%s  %s\n' % (stamp, text))
            self._to_file(text)

    def note(self, text):
        """a line for the log file only"""
        with self.lock:
            self._to_file(text)

    def status(self, text):
        """a line that is overwritten by the next one (only on a console)"""
        self._tell('status', text)
        if self.quiet or not self.tty:
            return
        with self.lock:
            text = text[:78]
            pad = max(self.status_len - len(text), 0)
            self._write('\r' + text + ' ' * pad + '\r')
            self.status_len = len(text)

    def close(self):
        with self.lock:
            if self.status_len:
                self._write('\r' + ' ' * self.status_len + '\r')
                self.status_len = 0
            if self.file:
                try:
                    self.file.close()
                except (IOError, OSError):
                    pass
                self.file = None


# --------------------------------------------------------------------------
# NaviLink 1.3: settings and the other modes of the Navigon
# --------------------------------------------------------------------------
#
# Since 1.3 the Navigon has a menu with more modes. The PC sends for them:
#   D ...   Discord: who is in the voice channel, who talks, mute, deafen
#   X ...   the mixer: volume of the PC and of its programs
#   W ...   the weather (from Open-Meteo, open-meteo.com)
#   T ...   the date and time
# and the text for them as pictures, like the text of the now-playing
# screen ("text slots"), and the pictures of the people in the voice
# channel. The Navigon sends "M <screen>" when its screen changes and
# "C ..." for its buttons. The full description is in navilink.c.

SETTINGS_NAME = 'navilink_settings.txt'
SETTINGS_TEMPLATE = '''\
# Settings of NaviLink PC. A line "name = value"; lines starting with # are notes.
# Changes count from the next start of NaviLink PC.

# Weather on the clock screen of the Navigon (from open-meteo.com, no account needed).
# The town; empty: found from the internet address of this PC (roughly).
weather_city =
# C or F
weather_units = C

# Discord voice panel. Discord only lets programs see the voice channel when
# they are registered as an "application" by you, the owner of the account.
# README.txt, part "Discord panel", says how (about two minutes). Then copy
# the two values here. Keep the secret to yourself.
discord_client_id =
discord_client_secret =

# Power screen of the Navigon: which of its buttons may be used.
# Any of: lock, sleep, restart, shutdown (empty: all of them); off: none.
# Restart and shut down give 5 seconds; "shutdown /a" in a command prompt stops them.
power_buttons = lock, sleep, restart, shutdown

# PC screen (2.0): the board's fan that the "CPU fan" button boosts, by its name
# in LibreHardwareMonitor (e.g. Fan #2). Empty: the first fan that turns.
hub_cpu_fan =

# Game mode (2.3): a game in front switches the Navigon to its Game screen.
# Games from Steam and Epic are found by themselves; more programs, by their
# file name, comma between them (e.g. minecraft.exe, javaw.exe):
game_programs =
# ... and programs that are never games (e.g. a launcher):
not_games =

# Discord messages (2.3): a banner over the Navigon's screen when one comes
# (on / off), and also while a game is running (on / off).
message_banners = on
banners_in_games = on

# Discord sends no notifications while you are on Do Not Disturb. With this on,
# NaviLink listens to the channels itself (2.3.1; Discord asks once for one more
# permission): direct messages and channels you had notifications from (all
# direct messages, mentions of you elsewhere), and these channels (all their
# messages; their IDs: Discord > Settings > Advanced > Developer Mode, then
# right-click a channel > Copy Channel ID; a comma between them).
discord_messages_in_dnd = on
discord_watch_channels =

# OBS (2.4): the Navigon's OBS screen uses OBS's own remote control. In OBS:
# (the password, like the Discord client secret, is kept protected by Windows'
# encryption once NaviLink has read it: "protected:..." is no mistake)
# Tools > WebSocket Server Settings > Enable WebSocket server; copy the password
# shown there (Show Connect Info) here. The port is 4455 unless changed there.
# The mic is OBS's "Mic/Aux" unless another input is named here.
obs_password =
obs_port = 4455
obs_mic =

# The window (2.4): NaviLink's own top, in its colours (off: Windows' title
# bar, as before 2.4). Counts from the next start of NaviLink.
own_title_bar = on

# Lyrics (2.4): tap the cover on the Navigon's music screen for the words of
# the song, from lrclib.net (the title and artist of the song are sent there).
lyrics = on
'''


# 2.4: passwords and secrets are not kept as plain text: Windows encrypts them for this Windows account
# (DPAPI, as it does for saved Wi-Fi passwords); another account or another PC cannot read them back
SECRET_KEYS = ('discord_client_secret', 'obs_password')
PROTECTED = 'protected:'
SECRET_CODEC = None         # for the tests: (protect bytes, unprotect bytes) in place of Windows'


def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes as w

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', w.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    def blob(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    src, keep1 = blob(data)
    extra, keep2 = blob(b'NaviLink')
    out = Blob()
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(src), 'NaviLink', ctypes.byref(extra), None, None, 1,
                                      ctypes.byref(out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(extra), None, None, 1,
                                        ctypes.byref(out))
    if not ok:
        raise OSError('Windows could not %s it' % ('protect' if protect else 'read'))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def can_protect():
    return SECRET_CODEC is not None or IS_WINDOWS


def protect_text(text):
    """'protected:...' (Windows' encryption, base64) or, where that is not there, the text as it is"""
    if not text or text.startswith(PROTECTED) or not can_protect():
        return text
    data = text.encode('utf-8')
    data = SECRET_CODEC[0](data) if SECRET_CODEC is not None else _dpapi(data, True)
    return PROTECTED + base64.b64encode(data).decode('ascii')


def unprotect_text(text):
    """the text of 'protected:...'; '' when it cannot be read (another Windows account or PC)"""
    if not text or not text.startswith(PROTECTED):
        return text
    try:
        data = base64.b64decode(text[len(PROTECTED):].strip())
        data = SECRET_CODEC[1](data) if SECRET_CODEC is not None else _dpapi(data, False)
        return data.decode('utf-8')
    except Exception:
        return ''


def write_protected_json(path, obj, out=None):
    """2.4: a JSON file, encrypted by Windows (made first: if that fails, the file is not left empty)"""
    text = json.dumps(obj)
    try:
        data = protect_text(text)
    except Exception as e:
        data = text
        if out is not None:
            out.note('%s: kept unprotected, Windows did not encrypt it (%s)' % (os.path.basename(path), e))
    tmp = path + '.new'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(data)
    os.replace(tmp, path)


def read_protected_json(path, out=None):
    """the JSON of a file written by write_protected_json; a plain one (before 2.4) is encrypted now"""
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read().strip()
    if text.startswith(PROTECTED):
        plain = unprotect_text(text)
        if not plain:
            raise ValueError('cannot be read on this Windows account')
        return json.loads(plain)
    obj = json.loads(text)
    if can_protect():
        try:
            write_protected_json(path, obj, out)
            if out is not None:
                out.note('%s: now kept protected (Windows encryption)' % os.path.basename(path))
        except Exception:
            pass
    return obj


def load_settings(out, path=None):
    """the settings as a dict; writes the file with notes if it is not there yet"""
    path = path or os.path.join(HERE, SETTINGS_NAME)
    settings = {}
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except FileNotFoundError:
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(SETTINGS_TEMPLATE)
            out.note('settings: %s written (with notes); it can be changed there' % SETTINGS_NAME)
        except OSError as e:
            out.note('settings: %s cannot be written (%s)' % (SETTINGS_NAME, e))
        text = SETTINGS_TEMPLATE
    except OSError as e:
        out.event('Settings: %s cannot be read (%s).' % (SETTINGS_NAME, e))
        text = ''
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, _, value = line.partition('=')
        settings[key.strip().lower()] = value.strip().strip('"').strip()
    plain = {}
    for key in SECRET_KEYS:
        value = settings.get(key, '')
        if value.startswith(PROTECTED):
            settings[key] = unprotect_text(value)
            if not settings[key]:
                out.event('Settings: the saved %s cannot be read on this Windows account; enter it again in '
                          'Settings.' % key.replace('_', ' '))
        elif value and can_protect():
            plain[key] = value          # written by hand, or by NaviLink before 2.4: protected now
    if plain:
        try:
            settings_write(plain, path)
            out.note('settings: %s now kept protected (Windows encryption)' % ', '.join(sorted(plain)))
        except OSError:
            pass
    return settings


def settings_write(values, path=None):
    """changes the values in the file, keeps everything else (notes, other lines) as it is"""
    path = path or os.path.join(HERE, SETTINGS_NAME)
    def keep(k, v):
        if k not in SECRET_KEYS:
            return v
        try:
            return protect_text(v)
        except Exception:
            return v                # Windows did not encrypt it: kept as it is, rather than lost
    values = dict((k, keep(k, v)) for k, v in values.items())
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            lines = f.read().splitlines()
    except OSError:
        lines = SETTINGS_TEMPLATE.splitlines()
    done = set()
    out = []
    for line in lines:
        m = re.match(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=', line)
        if m and not line.lstrip().startswith('#') and m.group(1).lower() in values:
            key = m.group(1).lower()
            if key in done:
                continue            # a second line for the same name: the first one counts
            out.append('%s = %s' % (key, values[key]))
            done.add(key)
        else:
            out.append(line)
    missing = [k for k in values if k not in done]
    if missing:
        out.append('')
        out += ['%s = %s' % (k, values[k]) for k in missing]
    tmp = path + '.new'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out).rstrip('\n') + '\n')
    os.replace(tmp, path)


class Fetcher(threading.Thread):
    """fetches small files from the internet one after another (pictures of people), and remembers them"""

    def __init__(self, out):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.queue = collections.deque()
        self.wake = threading.Event()
        self.done = {}              # url -> bytes, or None when it failed
        self.changed = None         # an Event to set when something arrived
        self.stop_flag = False
        self.failures = 0

    def get(self, url):
        """the file if it is there; otherwise asks for it and returns None"""
        if url in self.done:
            return self.done[url]
        if url not in self.queue:
            self.queue.append(url)
            self.wake.set()
        return None

    def stop(self):
        self.stop_flag = True
        self.wake.set()

    def run(self):
        while not self.stop_flag:
            self.wake.wait(2.0)
            self.wake.clear()
            while self.queue and not self.stop_flag:
                url = self.queue[0]
                data = None
                try:
                    data = http_get(url, timeout=10.0, limit=2 * 1024 * 1024)
                except Exception as e:
                    self.failures += 1
                    if self.failures <= 3:
                        self.out.note('modes: %s could not be fetched (%s)' % (url.split('?')[0], str(e)[:80]))
                self.done[url] = data
                try:
                    self.queue.popleft()
                except IndexError:
                    pass
                if len(self.done) > 200:
                    self.done.clear()
                if self.changed is not None:
                    self.changed.set()


def http_get(url, timeout=10.0, limit=1024 * 1024, data=None, headers=None):
    """the body of a web address (GET, or POST with data); raises on errors"""
    from urllib.request import Request, urlopen
    req = Request(url, data=data, headers=dict({'User-Agent': 'NaviLink/%s' % VERSION}, **(headers or {})))
    with urlopen(req, timeout=timeout) as resp:
        body = resp.read(limit + 1)
    if len(body) > limit:
        raise ValueError('answer too long')
    return body


def http_json(url, timeout=10.0, data=None, headers=None):
    return json.loads(http_get(url, timeout, 1024 * 1024, data, headers).decode('utf-8'))
