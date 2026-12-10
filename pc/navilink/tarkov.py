"""
NaviLink PC (2.5) - the Tarkov map: where you are in a raid of Escape from Tarkov, the quests you have
there as a route, and the extracts, on the Navigon's map screen.

Where you are: Tarkov writes the position and the facing of the player into the name of every
screenshot taken in a raid ("2026-08-30[17-30]_388.36, 2.64, -114.48_0.00027, 0.98771, -0.00171,
0.15626_8.60 (0).png"). NaviLink reads only those names (and deletes the files if asked to); it never
presses the screenshot key itself, and never touches the game. Which map: the game's own log files.

The quests: from tarkov.dev (json.tarkov.dev: quests, where their objectives are, the extracts),
fetched twice a day and kept in tarkov_data_<pvp|pve>.json. Which quests you have is ticked in the
app's settings (page "Tarkov map") and kept in navilink_tarkov.json, with the objectives done.

The map pictures come with NaviLink (folder maps: tarkov-dev-svg-maps, CC BY-NC-SA 4.0). The PC
draws the part of the map to show, with the route, as a picture of 16 colours (kind 'm', 256 x 256),
and the text beside it (slot 10); the Navigon only shows them.

The line "J st zoom zmax age stops undo auto x y dir nx ny|map name|floor": st 0 off (settings, or
Tarkov not played here), 1 waiting for a raid, 2 in a raid, no screenshot yet, 3 position shown; zoom 0
(the whole map) .. zmax; age: seconds since the screenshot (-1: none); stops: objectives left on the
route; undo: 1 if Undo can be used; auto: 1 if the map should open by itself when a raid starts;
x y: you on the map picture, dir: the way you look (degrees, 0 up, clockwise), nx ny: the next
objective (-9999: none). The map picture is drawn again only when what it shows changes (zoom, floor,
route, or you near its edge): a screenshot moves you at once. "Z chosen n|P:name|S:name|B:name..."
the extracts (PMC, scav, both); chosen 0: the shortest way, i: the i-th. "F chosen n|name|name..." the
maps, for when the log gives the wrong one: chosen 0 from the game, i the i-th. The Navigon's buttons:
"C tk n", n = 0 zoom out, 1 zoom in, 2 next objective done, 3 undo, "C tk 4 i" this extract, "C tk 5 i"
this map (until the next raid).
"""
import glob
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request

from .common import HERE, IS_WINDOWS, STOP, TARKOV_REQUESTS, VERSION, load_settings
from .gamemode import ascii_text
from .messages import on_off
from .pictures import SLOT_SIZES, Tile, pack_text_rows, slot_tile

MAPS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'maps')
PICKS_NAME = 'navilink_tarkov.json'
DATA_URL = 'https://json.tarkov.dev/%s/%s'
TARKOV_AGENT = 'NaviLink %s (PC companion for a Navigon; https://github.com/RedZone02)' % VERSION
DATA_MAX_AGE = 12 * 3600        # the quests are fetched again after this
DATA_RETRY = 15 * 60            # ... or after this, when tarkov.dev was not reachable
VIEW = 256                      # the map picture: VIEW x VIEW
ZOOM_MAX = 4
NEAR = 10.0                     # metres: an objective this near a screenshot is done
EXTRACTS_MAX = 16               # the Navigon's list of extracts
NEAR_HEIGHT = 4.0
PANEL = 10                      # the slot of the text beside the map

# where the game says the map is: the map's id in the log -> tarkov.dev's name of it
NAME_IDS = {'bigmap': 'customs', 'factory4_day': 'factory', 'factory4_night': 'night-factory',
            'woods': 'woods', 'shoreline': 'shoreline', 'interchange': 'interchange', 'rezervbase': 'reserve',
            'laboratory': 'the-lab', 'lighthouse': 'lighthouse', 'tarkovstreets': 'streets-of-tarkov',
            'sandbox': 'ground-zero', 'sandbox_high': 'ground-zero-21', 'labyrinth': 'the-labyrinth',
            'terminal': 'terminal'}
# ... and the files of its scenes (the first that a path contains)
SCENE_WORDS = (('sandbox_high', 'ground-zero-21'), ('sandbox', 'ground-zero'), ('labyrinth', 'the-labyrinth'),
               ('laboratory', 'the-lab'), ('factory_night', 'night-factory'), ('factory', 'factory'),
               ('customs', 'customs'), ('bigmap', 'customs'), ('woods', 'woods'), ('shoreline', 'shoreline'),
               ('shopping_mall', 'interchange'), ('interchange', 'interchange'), ('rezerv', 'reserve'),
               ('reserve', 'reserve'), ('lighthouse', 'lighthouse'), ('city', 'streets-of-tarkov'),
               ('streets', 'streets-of-tarkov'), ('terminal', 'terminal'))

_SHOT = re.compile(r'\d{4}-\d{2}-\d{2}\[\d{2}-\d{2}\]_\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)_'
                   r'\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)'
                   r'(?:_[^()]*)?\s*\(\d+\)\.(?:png|jpg|bmp)$', re.I)

# colours of what the PC draws over the map (the map itself gets the other 11 of the 16); you, the way you
# look and the way to the next objective are drawn by the Navigon, so that a screenshot moves them at once
C_ROUTE = (240, 184, 106)
C_STOP = (91, 143, 234)
C_EXTRACT = (76, 196, 125)        # PMC and shared extracts
C_SCAV = (196, 128, 236)          # scav extracts
C_WHITE = (255, 255, 255)
OVERLAY = (C_ROUTE, C_STOP, C_EXTRACT, C_SCAV, C_WHITE)
NONE = -9999                      # "J": no such point
MAP_COLOURS = 16 - len(OVERLAY)
C_EDGE = (11, 15, 20)            # outside the map
WINDS = ('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW')


# ---- what the game writes ---------------------------------------------------------------------

def parse_shot(name):
    """a screenshot's file name -> {'x', 'y', 'z', 'yaw'} (yaw: degrees, 0 = +z, clockwise), or None"""
    m = _SHOT.search(os.path.basename(name or ''))
    if not m:
        return None
    x, y, z, qx, qy, qz, qw = (float(v) for v in m.groups())
    # the camera looks along +z turned by the quaternion; only its direction on the ground counts
    fx = 2.0 * (qx * qz + qw * qy)
    fz = 1.0 - 2.0 * (qx * qx + qy * qy)
    yaw = math.degrees(math.atan2(fx, fz)) % 360.0 if abs(fx) + abs(fz) > 1e-6 else 0.0
    return {'x': x, 'y': y, 'z': z, 'yaw': yaw}


def map_from_location(name_id):
    return NAME_IDS.get((name_id or '').strip().lower())


def map_from_scene(path):
    path = (path or '').lower()
    for word, key in SCENE_WORDS:
        if word in path:
            return key
    return None


_LOCATION = re.compile(r'Location: ([^,\s]+)')
_SCENE = re.compile(r'scene preset path:\s*(\S+)')


_STAMP = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?)')


def log_events(text, stamped=False):
    """[(kind, value)] in the order of the log: ('scene', path) when a map starts loading (a new raid),
    ('location', id) when the raid is made (the map's id: bigmap, ...), ('start', None) when it begins,
    ('end', None) when it is over or the search for one was given up. stamped: [(time, kind, value)]"""
    events = []
    for line in text.splitlines():
        ev = None
        if '|scene preset path:' in line:
            m = _SCENE.search(line)
            ev = ('scene', m.group(1) if m else '')
        elif 'NetworkGameCreate profileStatus' in line:
            m = _LOCATION.search(line)
            if m:
                ev = ('location', m.group(1))
        elif '|GameStarted' in line:
            ev = ('start', None)
        elif 'Got notification | UserMatchOver' in line or 'Network game matching aborted' in line or \
                'Network game matching cancelled' in line:
            ev = ('end', None)
        if ev is not None:
            if stamped:
                m = _STAMP.match(line)
                events.append((m.group(1) if m else '',) + ev)
            else:
                events.append(ev)
    return events


def documents_folder():
    if IS_WINDOWS:
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:   # CSIDL_PERSONAL
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser('~'), 'Documents')


def screenshots_folder(setting=''):
    if setting:
        return setting
    # "Escape From Tarkov" before, "Escape from Tarkov" now: the same folder on Windows
    for name in ('Escape from Tarkov', 'Escape From Tarkov'):
        path = os.path.join(documents_folder(), name, 'Screenshots')
        if os.path.isdir(path):
            return path
    return os.path.join(documents_folder(), 'Escape from Tarkov', 'Screenshots')


def _install_folders():
    """where Windows says Tarkov is installed (the launcher's and Steam's uninstall entries)"""
    if not IS_WINDOWS:
        return []
    found = []
    try:
        import winreg
    except ImportError:
        return []
    keys = (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\EscapeFromTarkov',
            r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\EscapeFromTarkov',
            r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 3932890',
            r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 3932890')
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key in keys:
            try:
                with winreg.OpenKey(hive, key) as k:
                    value = winreg.QueryValueEx(k, 'InstallLocation')[0]
                    if value and value not in found:
                        found.append(value)
            except OSError:
                pass
    return found


def logs_folder(setting='', game_exe=''):
    """the game's Logs folder: as set, next to the running game, or where it is installed"""
    if setting:
        return setting if os.path.isdir(setting) else None
    places = []
    if game_exe and 'escapefromtarkov' in os.path.basename(game_exe).lower():
        places.append(os.path.dirname(game_exe))
    places += _install_folders()
    for place in places:
        for sub in ('Logs', os.path.join('build', 'Logs')):
            path = os.path.join(place, sub)
            if os.path.isdir(path):
                return path
    return None


class LogWatch(object):
    """reads what the game adds to its newest logs: the application log (maps, raids starting) and the
    notifications log (a raid is over: "UserMatchOver" is written there, not in the application log)"""

    FIRST = 512 * 1024          # bytes read back from the end of each the first time
    KINDS = ('application', 'notifications')

    def __init__(self):
        self.run = None
        self.pos = {}           # file -> where reading goes on

    @staticmethod
    def runs(folder):
        return sorted(glob.glob(os.path.join(folder, 'log_*')), key=lambda p: os.path.basename(p))

    def files(self, run):
        got = []
        for kind in self.KINDS:
            logs = sorted(p for p in glob.glob(os.path.join(run, '*.log'))
                          if kind in os.path.basename(p).lower())
            if logs:
                got.append(logs[-1])
        return got

    def poll(self, folder):
        """the events since the last call ([] when nothing is new); ('restart', None) first when the game was
        started again (a new folder of logs)"""
        runs = self.runs(folder) if folder else []
        run = next((r for r in reversed(runs) if self.files(r)), None)
        if run is None:
            return []
        events = []
        if run != self.run:
            if self.run is not None:
                events.append(('', 'restart', None))
            self.run = run
            self.pos = {}
        for path in self.files(run):
            try:
                size = os.path.getsize(path)
                pos = self.pos.get(path)
                if pos is None or size < pos:
                    pos = max(0, size - self.FIRST)
                if size == pos:
                    self.pos[path] = pos
                    continue
                with open(path, 'rb') as f:
                    f.seek(pos)
                    data = f.read(min(size - pos, 4 * 1024 * 1024))
            except OSError:
                continue
            cut = data.rfind(b'\n')
            if cut < 0:
                self.pos[path] = pos
                continue
            self.pos[path] = pos + cut + 1
            events += log_events(data[:cut + 1].decode('utf-8', 'replace'), stamped=True)
        # the two logs, in the order things happened
        events.sort(key=lambda e: e[0])
        return [(kind, value) for _, kind, value in events]


class ShotWatch(object):
    """new screenshots with a position in their name; the ones there at the start are left alone"""

    def __init__(self):
        self.folder = None
        self.seen = set()

    def poll(self, folder, delete=False, out=None):
        try:
            names = os.listdir(folder)
        except OSError:
            names = []
        if folder != self.folder:
            self.folder = folder
            self.seen = set(names)
            return None
        newest = None
        for name in sorted(n for n in names if n not in self.seen):
            self.seen.add(name)
            shot = parse_shot(name)
            if shot is None:
                continue
            newest = shot
            if delete:
                try:
                    os.remove(os.path.join(folder, name))
                    self.seen.discard(name)
                except OSError as e:
                    if out is not None:
                        out.note('tarkov: %s could not be deleted (%s)' % (name, e))
        if len(self.seen) > 5000:
            self.seen = set(names)
        return newest


# ---- the maps that come with NaviLink ---------------------------------------------------------

class MapInfo(object):
    """one map: where it lies in the game's coordinates, its floors and its pictures"""

    def __init__(self, key, info):
        self.key = key
        self.info = info
        self.transform = info['transform']
        self.rotation = info.get('rotation', 180)
        self.layers = info.get('layers') or []
        if info.get('image'):
            self.box = info['box']
            self.size = info['size']
        else:
            # no picture: the same kind of space from the map's bounds, 2048 points on the longer side
            x, y, w, h = self.project_box(info['bounds'])
            scale = 2048.0 / max(w, h)
            self.box = [x, y, w, h]
            self.size = [int(round(w * scale)), int(round(h * scale))]
        self._images = {}

    def project(self, x, z):
        r = math.radians(self.rotation)
        rx = x * math.cos(r) - z * math.sin(r)
        ry = x * math.sin(r) + z * math.cos(r)
        sx, mx, sy, my = self.transform
        return sx * rx + mx, -sy * ry + my

    def project_box(self, bounds):
        (x1, z1), (x2, z2) = bounds[0][:2], bounds[1][:2]
        a = self.project(min(x1, x2), max(z1, z2))
        b = self.project(max(x1, x2), min(z1, z2))
        return min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])

    def pixel(self, x, z):
        """game coordinates -> a point of the map picture"""
        px, py = self.project(x, z)
        bx, by, bw, bh = self.box
        return (px - bx) * self.size[0] / bw, (py - by) * self.size[1] / bh

    def metres_per_pixel(self):
        a = self.pixel(0.0, 0.0)
        b = self.pixel(100.0, 0.0)
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        return 100.0 / d if d else 1.0

    def floor(self, x, y, z):
        """the floor someone at x, y, z is on: (index in layers, or -1 for the ground) """
        for i, layer in enumerate(self.layers):
            for ext in layer.get('extents') or []:
                lo, hi = ext.get('height', [-1e9, 1e9])
                if not lo <= y < hi:
                    continue
                boxes = ext.get('bounds')
                if not boxes:
                    return i
                for b in boxes:
                    (x1, z1), (x2, z2) = b[0][:2], b[1][:2]
                    if min(x1, x2) <= x <= max(x1, x2) and min(z1, z2) <= z <= max(z1, z2):
                        return i
        return -1

    def image(self, name, mode):
        from PIL import Image
        got = self._images.get(name)
        if got is None:
            got = Image.open(os.path.join(MAPS_DIR, name)).convert(mode)
            self._images[name] = got
        return got


class MapBook(object):
    def __init__(self, folder=MAPS_DIR):
        try:
            with open(os.path.join(folder, 'tarkov_maps.json'), encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {'maps': {}, 'aliases': {}}
        self.aliases = data.get('aliases') or {}
        self.maps = {key: MapInfo(key, info) for key, info in (data.get('maps') or {}).items()}

    def get(self, key):
        return self.maps.get(self.aliases.get(key, key))


# ---- quests and extracts from tarkov.dev ------------------------------------------------------

def _pos(p):
    try:
        return float(p['x']), float(p.get('y') or 0.0), float(p['z'])
    except (TypeError, KeyError, ValueError):
        return None


def _values(d):
    return list(d.values()) if isinstance(d, dict) else list(d or [])


def reduce_data(maps_raw, maps_locale, tasks_raw, tasks_locale):
    """tarkov.dev's files -> what the map needs: {'maps': {key: ...}, 'tasks': [...]}"""
    def tr(locale, key):
        return (locale or {}).get(key, key) if key else ''

    maps, ids = {}, {}
    for m in _values((maps_raw or {}).get('maps')):
        key = m.get('normalizedName')
        if not key:
            continue
        extracts = []
        for e in m.get('extracts') or []:
            p = _pos(e.get('position'))
            if p is not None:
                extracts.append({'name': tr(maps_locale, e.get('name')), 'faction': e.get('faction') or '',
                                 'pos': p})
        maps[key] = {'id': m.get('id'), 'name': tr(maps_locale, m.get('name')) or key,
                     'nameId': m.get('nameId') or '', 'scenePath': m.get('scenePath') or '', 'extracts': extracts}
        ids[m.get('id')] = key
    tasks = []
    for t in _values((tasks_raw or {}).get('tasks')):
        objectives = []
        for o in t.get('objectives') or []:
            spots = []
            for z in o.get('zones') or []:
                p = _pos(z.get('position'))
                if p is not None and z.get('map') in ids:
                    spots.append([ids[z['map']]] + list(p))
            for loc in o.get('possibleLocations') or []:
                for pp in loc.get('positions') or []:
                    p = _pos(pp)
                    if p is not None and loc.get('map') in ids:
                        spots.append([ids[loc['map']]] + list(p))
            if spots:
                objectives.append({'id': o.get('id'), 'text': tr(tasks_locale, o.get('description')),
                                   'optional': bool(o.get('optional')), 'spots': spots})
        if objectives:
            tasks.append({'id': t.get('id'), 'name': tr(tasks_locale, t.get('name')),
                          'level': t.get('minPlayerLevel') or 0, 'objectives': objectives})
    tasks.sort(key=lambda t: t['name'].lower())
    return {'maps': maps, 'tasks': tasks}


def tarkov_dev_fetch(mode, opener=urllib.request.urlopen):
    """the four files from json.tarkov.dev (mode 'regular' or 'pve'), reduced; raises OSError"""
    def get(name):
        req = urllib.request.Request(DATA_URL % (mode, name), headers={'User-Agent': TARKOV_AGENT})
        try:
            with opener(req, timeout=30) as r:
                body = json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            raise OSError('tarkov.dev answered %s for %s' % (e.code, name))
        except ValueError:
            raise OSError('tarkov.dev sent something that is not JSON (%s)' % name)
        return body.get('data', body) if isinstance(body, dict) else body
    return reduce_data(get('maps'), get('maps_en'), get('tasks'), get('tasks_en'))


def data_path(mode, folder=None):
    return os.path.join(folder or HERE, 'tarkov_data_%s.json' % ('pve' if mode == 'pve' else 'pvp'))


def load_data(mode, folder=None):
    try:
        with open(data_path(mode, folder), encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict) and 'tasks' in data and 'maps' in data:
            return data
    except (OSError, ValueError):
        pass
    return None


def quests_on(data, key):
    """the quests with objectives on that map: [(id, name, [objectives there])]"""
    out = []
    for t in (data or {}).get('tasks') or []:
        objs = [o for o in t['objectives'] if any(s[0] == key for s in o['spots'])]
        if objs:
            out.append((t['id'], t['name'], objs))
    return out


# ---- which quests you have (the app's settings write it, the map reads it) -----------------------

def picks_path(folder=None):
    return os.path.join(folder or HERE, PICKS_NAME)


def load_picks(folder=None):
    picks = {'quests': [], 'done': [], 'extract': {}, 'map': 'customs', 'completed': []}
    try:
        with open(picks_path(folder), encoding='utf-8') as f:
            got = json.load(f)
        if isinstance(got, dict):
            for k in picks:
                if isinstance(got.get(k), type(picks[k])):
                    picks[k] = got[k]
    except (OSError, ValueError):
        pass
    return picks


def complete_quest(picks, tid):
    """a quest moves to the completed ones (its route stops; the settings list it apart)"""
    picks['quests'] = [q for q in picks.get('quests') or [] if q != tid]
    if tid not in (picks.setdefault('completed', [])):
        picks['completed'].append(tid)


def reopen_quest(picks, tid):
    """back from the completed ones to your quests"""
    picks['completed'] = [q for q in picks.get('completed') or [] if q != tid]
    if tid not in (picks.setdefault('quests', [])):
        picks['quests'].append(tid)


def save_picks(picks, folder=None):
    path = picks_path(folder)
    tmp = path + '.new'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(picks, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


# ---- the route --------------------------------------------------------------------------------

def _d(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def plan_route(stops, start=None, end=None):
    """
    stops: [(stop, [positions])]; start, end: positions or None. Returns [(stop, position)] in the order
    to go: always to the nearest next one (as Tarkov Manager does), then made shorter by turning parts
    of it round (2-opt), the start and the end staying where they are.
    """
    left = [(s, ps) for s, ps in stops if ps]
    if not left:
        return []
    order = []
    cur = start
    if cur is None:
        first = 0
        if end is not None:
            far = [min(_d(end, p) for p in ps) for _, ps in left]
            first = far.index(max(far))
        s, ps = left.pop(first)
        order.append((s, ps[0]))
        cur = ps[0]
    while left:
        best, bi, bp = None, 0, None
        for i, (s, ps) in enumerate(left):
            p = min(ps, key=lambda q: _d(cur, q))
            d = _d(cur, p)
            if best is None or d < best:
                best, bi, bp = d, i, p
        s, _ = left.pop(bi)
        order.append((s, bp))
        cur = bp
    # 2-opt: points[0] and points[-1] are fixed when there is a start and an end
    pts = ([start] if start is not None else []) + [p for _, p in order] + ([end] if end is not None else [])
    lo = 1 if start is not None else 0
    hi = len(pts) - (1 if end is not None else 0)       # the stops are pts[lo:hi]
    improved = True
    rounds = 0
    while improved and rounds < 50:
        improved = False
        rounds += 1
        for i in range(lo, hi - 1):
            for j in range(i + 1, hi):
                a = pts[i - 1] if i > 0 else None
                b = pts[j + 1] if j + 1 < len(pts) else None
                before = (_d(a, pts[i]) if a else 0) + (_d(pts[j], b) if b else 0)
                after = (_d(a, pts[j]) if a else 0) + (_d(pts[i], b) if b else 0)
                if after < before - 0.01:
                    pts[i:j + 1] = pts[i:j + 1][::-1]
                    order[i - lo:j - lo + 1] = order[i - lo:j - lo + 1][::-1]
                    improved = True
    return order


def route_length(points):
    return sum(_d(a, b) for a, b in zip(points, points[1:]))


def wind(map_info, frm, to):
    """N, NE, ... as the map picture shows it (up is north)"""
    a = map_info.pixel(frm[0], frm[2])
    b = map_info.pixel(to[0], to[2])
    angle = math.degrees(math.atan2(b[0] - a[0], -(b[1] - a[1]))) % 360.0
    return WINDS[int((angle + 22.5) // 45) % 8]


# ---- the pictures for the Navigon -------------------------------------------------------------

def view_box(info, zoom, centre):
    """the square of the map picture to show: (x0, y0, side) in its pixels"""
    w, h = info.size
    full = max(w, h) * 1.04
    side = full / (2 ** zoom)
    side = max(side, 60.0 / info.metres_per_pixel())        # never less than 60 m across
    if centre is None or zoom == 0:
        cx, cy = w / 2.0, h / 2.0
    else:
        cx, cy = centre
    return cx - side / 2.0, cy - side / 2.0, side


def draw_map(info, floor, view, route, extracts, chosen):
    """the map picture: [(y, row of 4-bit colour numbers)] and the 16 colours. view: (x0, y0, side) from
    view_box; route: [(number, position)]; extracts: [(name, position, faction)]. You, the way you look and the
    way from you to the first objective are drawn by the Navigon."""
    from PIL import Image, ImageDraw, ImageFont
    x0, y0, side = view
    k = VIEW / side

    def at(pos):
        px, py = info.pixel(pos[0], pos[2])
        return (px - x0) * k, (py - y0) * k

    # the map: the ground, darker under a floor of its own
    canvas = Image.new('RGB', (VIEW, VIEW), C_EDGE)
    if info.info.get('image'):
        layer = info.layers[floor] if 0 <= floor < len(info.layers) else None
        box = (int(math.floor(x0)), int(math.floor(y0)), int(math.ceil(x0 + side)), int(math.ceil(y0 + side)))
        bilinear = getattr(Image, 'Resampling', Image).BILINEAR

        def part(name, mode, fill):
            im = info.image(name, mode)
            piece = Image.new(mode, (box[2] - box[0], box[3] - box[1]), fill)
            piece.paste(im, (-box[0], -box[1]))
            return piece.resize((VIEW, VIEW), bilinear)
        base = part(info.info['image'], 'RGB', C_EDGE)
        if layer is not None and layer.get('image'):
            base = base.point(lambda v: v * 45 // 100)
            over = part(layer['image'], 'RGBA', (0, 0, 0, 0))
            base.paste(over, (0, 0), over)
        canvas = base
    else:
        # no picture of this map: a grid every 50 m, so that distances can be seen
        dr = ImageDraw.Draw(canvas)
        step = 50.0 / info.metres_per_pixel() * k
        if step >= 6:
            ox, oy = at((0.0, 0.0, 0.0))
            for i in range(-200, 201):
                gx, gy = ox + i * step, oy + i * step
                if 0 <= gx < VIEW:
                    dr.line([(gx, 0), (gx, VIEW)], fill=(28, 34, 42))
                if 0 <= gy < VIEW:
                    dr.line([(0, gy), (VIEW, gy)], fill=(28, 34, 42))
    # the map in 11 colours chosen from what is shown; then what goes over it, in 5 colours of its own
    try:
        idx = canvas.quantize(MAP_COLOURS, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    except AttributeError:                      # an older Pillow
        idx = canvas.quantize(MAP_COLOURS)
    pal = idx.getpalette()[:3 * MAP_COLOURS]
    pal += [0] * (3 * MAP_COLOURS - len(pal))
    palette = pal + [v for c in OVERLAY for v in c]
    idx.putpalette(palette * 16)
    ROUTE, STOP, EXTRACT, SCAV, WHITE = range(MAP_COLOURS, 16)
    dr = ImageDraw.Draw(idx)
    dr.fontmode = '1'
    for name, pos, faction in extracts:
        x, y = at(pos)
        big = name == chosen
        r = 5 if big else 3
        dr.rectangle([x - r, y - r, x + r, y + r], fill=SCAV if faction == 'scav' else EXTRACT,
                     outline=WHITE if big else None)
    points = [at(p) for _, p in route]
    end = [e for e in extracts if e[0] == chosen]
    if end:
        points.append(at(end[0][1]))
    if len(points) > 1:
        dr.line(points, fill=ROUTE, width=2)
    try:
        font = ImageFont.load_default(size=10)
    except TypeError:
        font = ImageFont.load_default()
    for i, (n, pos) in reversed(list(enumerate(route))):
        x, y = at(pos)
        r = 8 if i == 0 else 6
        dr.ellipse([x - r, y - r, x + r, y + r], fill=STOP, outline=WHITE if i == 0 else None)
        text = str(n)
        try:
            tw = dr.textlength(text, font=font)
        except AttributeError:
            tw = 6 * len(text)
        dr.text((x - tw / 2.0, y - 6), text, fill=WHITE, font=font)
    data = idx.tobytes()
    rows = []
    for y in range(VIEW):
        line = data[y * VIEW:(y + 1) * VIEW]
        rows.append((y, bytes(((line[i] & 15) << 4) | (line[i + 1] & 15) for i in range(0, VIEW, 2))))
    colours = [tuple(palette[i * 3:i * 3 + 3]) for i in range(16)]
    return rows, colours


def map_tile(rows, colours):
    pal = ''.join('%02x%02x%02x' % c for c in colours)
    key = ('tmap', hashlib.md5(pal.encode('ascii') + b''.join(r for _, r in rows)).hexdigest())
    return Tile('m', key, rows, '%d %d %d %s' % (VIEW, VIEW, len(rows), pal))


def wrap(painter, text, style, width, most):
    """the text in lines no wider than width, at most `most` of them (the last one then ends with ...)"""
    lines, cur = [], ''
    for word in (text or '').split():
        trial = (cur + ' ' + word).strip()
        if cur and painter.width(trial, style) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    if len(lines) > most:
        last = lines[most - 1] + ' ' + lines[most]
        while last and painter.width(last + '\u2026', style) > width:
            last = last[:-1]
        lines = lines[:most - 1] + [last.rstrip() + '\u2026']
    return lines


def panel_tile(painter, head, body):
    """the text beside the map (slot 10): head lines white, body lines grey. head/body: [(text, size, bold)]"""
    w, h = SLOT_SIZES[PANEL]
    items, y = [], 0
    for text, size, bold in head:
        lh = size + 5
        if y + lh > h:
            break
        items.append((text, (size, bold), y, lh))
        y += lh
    y2 = y
    y += 4 if body else 0
    for text, size, bold in body:
        lh = size + 4
        if y + lh > h:
            break
        items.append((text, (size, bold), y, lh))
        y += lh
    key = ('tpanel', tuple(head), tuple(body))
    rows = painter.draw(w, h, items) if items else [bytearray(w) for _ in range(h)]
    return slot_tile(PANEL, key, pack_text_rows(rows, w), y2=min(y2, h))


# ---- all of it together -----------------------------------------------------------------------

class Tarkov(threading.Thread):
    """watches the screenshots and the game's log, keeps the route, makes the line and the pictures"""

    def __init__(self, out, settings_path=None, folder=None, fetch=tarkov_dev_fetch, book=None, game=None,
                 clock=time.time):
        threading.Thread.__init__(self, name='tarkov', daemon=True)
        self.out = out
        self.settings_path = settings_path
        # the quests ticked and tarkov.dev's data are kept next to the settings
        self.folder = folder or (os.path.dirname(os.path.abspath(settings_path)) if settings_path else HERE)
        self.fetch = fetch
        self.book = book or MapBook()
        self.game = game                    # the game mode's watcher: the running game's file
        self.clock = clock
        self.changed = None
        self.lock = threading.RLock()
        self.settings = {}
        self.settings_seen = None
        self.on = True
        self.mode = 'regular'
        self.data = None
        self.data_when = 0.0
        self.data_error = ''
        self.next_fetch = 0.0
        self.fetching = False
        self.picks = load_picks(self.folder)
        self.picks_seen = self._mtime(picks_path(self.folder))
        self.logs = LogWatch()
        self.shots = ShotWatch()
        self.logs_at = None
        self.logs_looked = (None, -1e9)    # (game file, when): the folder is looked for again after 30 s
        self.wanted = False                 # tarkov.dev's data is fetched only once Tarkov is in use here
        self.map_key = None                 # the raid's map (from the log)
        self.in_raid = False
        self.me = None                      # (x, y, z, yaw)
        self.me_when = 0.0
        self.zoom = 0
        self.centre = None                  # the middle of the map picture shown (its pixels), None: the map's
        self.route = []                     # [(stop, position)]: stop = (objective id, quest, text)
        self.extract = None                 # (name, position)
        self.undo = []                      # objective ids, the last done last
        self.plan_key = None
        self.drawn = {}                     # what the pictures were made of
        self.tiles_made = {}
        self.stop_flag = False
        self.no_pillow = False
        self.settings_changed = False
        self.logs_dir = None
        self.told = None
        self.manual = None                  # a map chosen on the Navigon (until the next raid)
        self.completed_now = None           # (quest, when): said beside the map for a minute

    # ---- settings, picks, data
    @staticmethod
    def _mtime(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return None

    def read_settings(self):
        path = self.settings_path or os.path.join(HERE, 'navilink_settings.txt')
        seen = self._mtime(path)
        if seen == self.settings_seen and self.settings:
            return
        self.settings_seen = seen
        self.settings_changed = True

        class Quiet(object):
            def note(self, *a):
                pass

            def event(self, *a):
                pass
        self.settings = load_settings(Quiet(), path)
        self.on = on_off(self.settings.get('tarkov_map'), True)
        mode = 'pve' if self.settings.get('tarkov_mode', '').strip().lower() == 'pve' else 'regular'
        if mode != self.mode:
            self.mode = mode
            self.data = None
            self.next_fetch = 0.0
            self.plan_key = None

    def read_picks(self):
        seen = self._mtime(picks_path(self.folder))
        if seen != self.picks_seen:
            self.picks_seen = seen
            with self.lock:
                self.picks = load_picks(self.folder)
                self.plan_key = None
            self._poke()

    def write_picks(self):
        try:
            save_picks(self.picks, self.folder)
            self.picks_seen = self._mtime(picks_path(self.folder))
        except OSError as e:
            self.out.note('tarkov: %s could not be written (%s)' % (PICKS_NAME, e))

    def load_cached(self):
        data = load_data(self.mode, self.folder)
        if data is not None:
            with self.lock:
                self.data = data
                self.data_when = float(data.get('when') or 0.0)
                self.plan_key = None
            self.next_fetch = self.data_when + DATA_MAX_AGE

    def refresh(self, now):
        if self.fetching or now < self.next_fetch:
            return
        self.fetching = True
        mode = self.mode

        def go():
            try:
                data = self.fetch(mode)
                data['when'] = self.clock()
                try:
                    tmp = data_path(mode, self.folder) + '.new'
                    with open(tmp, 'w', encoding='utf-8') as f:
                        json.dump(data, f)
                    os.replace(tmp, data_path(mode, self.folder))
                except OSError as e:
                    self.out.note('tarkov: the quests could not be kept on disk (%s)' % e)
                with self.lock:
                    if mode == self.mode:
                        self.data = data
                        self.data_when = data['when']
                        self.data_error = ''
                        self.plan_key = None
                self.next_fetch = self.clock() + DATA_MAX_AGE
                self.out.note('tarkov: quests and extracts from tarkov.dev (%d quests with places on maps)' %
                              len(data.get('tasks') or []))
            except Exception as e:
                self.data_error = str(e)[:120] or e.__class__.__name__
                self.next_fetch = self.clock() + DATA_RETRY
                self.out.note('tarkov: tarkov.dev not reachable (%s); tried again in 15 minutes' % self.data_error)
            finally:
                self.fetching = False
                self._poke()
        threading.Thread(target=go, name='tarkov.dev', daemon=True).start()

    def _poke(self):
        if self.changed is not None:
            self.changed.set()

    # ---- the game
    def game_exe(self):
        g = getattr(self.game, 'game', None)
        return (g or {}).get('exe') or ''

    def step(self, now=None, slow=True):
        """one look at the screenshots (4 times a second) and, when slow, at the settings and the log (every
        second)"""
        now = self.clock() if now is None else now
        if not slow:
            if self.on:
                self.look_for_shot(now)
            return
        self.read_settings()
        self.read_picks()
        while True:
            try:
                req = TARKOV_REQUESTS.get_nowait()
            except Exception:
                break
            if req and req[0] == 'refresh':
                self.next_fetch = 0.0
                self.wanted = True
            elif req and req[0] == 'mode' and len(req) > 1:
                # PvP / PvE chosen on the settings page: counts at once (Save keeps it)
                mode = 'pve' if req[1] == 'pve' else 'regular'
                if mode != self.mode:
                    self.mode = mode
                    self.data = None
                    self.data_when = 0.0
                    self.data_error = ''
                    self.next_fetch = 0.0
                    self.plan_key = None
                self.wanted = True
        if not self.on:
            self.tell_status(now)
            return
        if self.data is None and not self.fetching and self.data_when == 0.0:
            self.load_cached()
        if self.active():
            self.wanted = True
        if self.wanted:
            self.refresh(now)
        exe = self.game_exe()
        if exe != self.logs_looked[0] or now - self.logs_looked[1] >= 30.0 or self.settings_changed:
            self.logs_looked = (exe, now)
            self.settings_changed = False
            self.logs_dir = logs_folder(self.settings.get('tarkov_logs', ''), exe)
        folder = self.logs_dir
        if folder != self.logs_at:
            self.logs_at = folder
            self.out.note('tarkov: the game\'s logs: %s' % (folder or 'not found (the map comes from the '
                                                                       'Tarkov page of the settings)'))
        for kind, value in self.logs.poll(folder) if folder else []:
            self.on_event(kind, value, now)
        self.look_for_shot(now)
        self.tell_status(now)

    def look_for_shot(self, now):
        shot = self.shots.poll(screenshots_folder(self.settings.get('tarkov_screenshots', '')),
                               on_off(self.settings.get('tarkov_delete_screenshots'), False), self.out)
        if shot is not None:
            self.on_shot(shot, now)

    def tell_status(self, now):
        """what the settings page shows about the map now (when it changes)"""
        st = self.status()
        if st != self.told:
            self.told = st
            self.out.state('tarkov', st)

    def resolve(self, kind, value):
        """the map of a scene's file or a map's id in the log: tarkov.dev's own first, then NaviLink's list"""
        for key, m in ((self.data or {}).get('maps') or {}).items():
            if kind == 'scene' and m.get('scenePath') and m['scenePath'].lower() == (value or '').lower():
                return key
            if kind == 'location' and m.get('nameId') and m['nameId'].lower() == (value or '').lower():
                return key
        return map_from_scene(value) if kind == 'scene' else map_from_location(value)

    def set_map(self, key):
        if key != self.map_key and key:
            self.out.event('Tarkov map: %s is loading.' % self.map_name(key))
        self.map_key = key
        self.in_raid = key is not None
        self.me = None
        self.zoom = 0
        self.centre = None
        self.plan_key = None

    def on_event(self, kind, value, now):
        """what the game's logs say. A new raid always forgets the one before (even when its map is not known
        yet), so the map never stays on the last raid's"""
        with self.lock:
            if kind in ('scene', 'location', 'map'):
                key = value if kind == 'map' else self.resolve(kind, value)
                if kind == 'scene' or key:
                    self.manual = None
                    if key != self.map_key or kind == 'scene':
                        self.set_map(key)
            elif kind == 'start':
                self.in_raid = self.map_key is not None
            elif kind in ('end', 'restart'):
                self.manual = None
                self.set_map(None)
        self._poke()

    def on_shot(self, shot, now):
        with self.lock:
            if self.map_key is None:
                # no log to say which map: the one chosen on the Tarkov page
                self.set_map(self.picks.get('map') or 'customs')
                self.out.note('tarkov: no map from the game\'s log; %s (as chosen in the settings)' % self.map_key)
            first = self.me is None
            self.me = (shot['x'], shot['y'], shot['z'], shot['yaw'])
            self.me_when = now
            if first and self.zoom == 0:
                self.zoom = 2
            self.follow()
            # objectives you are standing at are done
            done = [s for s, p in self.route if _d(p, self.me) <= NEAR and abs(p[1] - self.me[1]) <= NEAR_HEIGHT]
            for s in done:
                self.mark_done(s[0])
            if first or done:
                self.plan_key = None
        self.out.note('tarkov: you are at %.0f, %.0f, %.0f, looking %s' % (shot['x'], shot['y'], shot['z'],
                                                                          int(shot['yaw'])))
        self._poke()

    def follow(self):
        """the picture moves with you only when you come near its edge (a new picture is 32 KB)"""
        info = self.book.get(self.map_key) if self.map_key else None
        if info is None or self.me is None:
            return
        here = info.pixel(self.me[0], self.me[2])
        if self.zoom == 0:
            self.centre = None
            return
        if self.centre is None:
            self.centre = here
            return
        x0, y0, side = view_box(info, self.zoom, self.centre)
        fx, fy = (here[0] - x0) / side, (here[1] - y0) / side
        if not (0.2 <= fx <= 0.8 and 0.2 <= fy <= 0.8):
            self.centre = here

    def view(self, info):
        return view_box(info, self.zoom, self.centre)

    def on_view(self, info, pos):
        """a place in the game -> a point of the map picture shown"""
        x0, y0, side = self.view(info)
        px, py = info.pixel(pos[0], pos[2])
        k = VIEW / side
        return (int(round(max(-9000.0, min(9000.0, (px - x0) * k)))),
                int(round(max(-9000.0, min(9000.0, (py - y0) * k)))))

    def heading(self, info):
        """the way you look on the picture: degrees, 0 up, clockwise"""
        here = info.pixel(self.me[0], self.me[2])
        r = math.radians(self.me[3])
        ahead = info.pixel(self.me[0] + math.sin(r), self.me[2] + math.cos(r))
        return int(round(math.degrees(math.atan2(ahead[0] - here[0], -(ahead[1] - here[1]))))) % 360

    def map_keys(self):
        """the maps the Navigon lists (that have quests data or a picture), by name"""
        keys = set(self.book.maps)
        keys |= {k for k in ((self.data or {}).get('maps') or {}) if self.book.get(k) is not None}
        return sorted(keys, key=lambda k: self.map_name(k).lower())[:EXTRACTS_MAX]

    def map_name(self, key):
        m = ((self.data or {}).get('maps') or {}).get(key)
        if m and m.get('name'):
            return m['name']
        return (key or '').replace('-', ' ').title()

    # ---- the route
    def mark_done(self, oid):
        """an objective done; when it was the last of its quest with a place on a map, the quest is completed"""
        if oid in self.picks['done']:
            return
        self.picks['done'].append(oid)
        finished = None
        for t in (self.data or {}).get('tasks') or []:
            ids = [o['id'] for o in t['objectives'] if not o['optional']]
            if oid in ids and t['id'] in (self.picks.get('quests') or []) and \
                    all(i in self.picks['done'] for i in ids):
                finished = t['id']
                complete_quest(self.picks, t['id'])
                self.completed_now = (t['name'], self.clock())
                self.out.event('Tarkov map: quest completed: %s.' % t['name'])
        self.undo.append((oid, finished))
        self.write_picks()

    def stops_here(self, key):
        """the objectives of your quests on this map not done yet: [((id, quest, text), [positions])]"""
        mine = set(self.picks.get('quests') or []) - set(self.picks.get('completed') or [])
        done = set(self.picks.get('done') or [])
        out = []
        for tid, name, objs in quests_on(self.data, key):
            if tid not in mine:
                continue
            for o in objs:
                if o['optional'] or o['id'] in done:
                    continue
                ps = [tuple(s[1:4]) for s in o['spots'] if s[0] == key]
                out.append(((o['id'], name, o['text']), ps))
        return out

    def extracts_here(self, key):
        """all of the map's extracts: [(name, position, faction)], PMC and shared first, then scav"""
        m = ((self.data or {}).get('maps') or {}).get(key) or {}
        got = [(e['name'], tuple(e['pos']), e.get('faction') or '') for e in m.get('extracts') or []]
        return sorted(got, key=lambda e: (e[2] == 'scav', e[0].lower()))

    def plan(self):
        key = self.map_key
        pk = (key, self.mode, self.data_when, tuple(self.picks.get('quests') or []),
              tuple(self.picks.get('completed') or []),
              tuple(self.picks.get('done') or []), json.dumps(self.picks.get('extract') or {}, sort_keys=True),
              self.me is None)
        if pk == self.plan_key:
            return
        self.plan_key = pk
        if key is None:
            self.route, self.extract = [], None
            return
        stops = self.stops_here(key)
        extracts = self.extracts_here(key)
        want = (self.picks.get('extract') or {}).get(key) or ''
        mine = [e for e in extracts if e[2] != 'scav']             # the shortest way: a PMC's
        chosen = [e for e in extracts if e[0] == want]
        start = self.me[:3] if self.me else None
        if chosen or not mine:
            self.extract = chosen[0] if chosen else None
            self.route = plan_route(stops, start, self.extract[1] if self.extract else None)
            return
        # none chosen: the extract that makes the whole way shortest
        best = None
        for e in mine:
            route = plan_route(stops, start, e[1])
            pts = ([start] if start else []) + [p for _, p in route] + [e[1]]
            length = route_length(pts) if len(pts) > 1 else 0.0
            if best is None or length < best[0]:
                best = (length, route, e)
        _, self.route, self.extract = best

    def command(self, n, arg=None):
        """a button of the Navigon's map screen"""
        with self.lock:
            if n in (0, 1):
                self.zoom = max(0, self.zoom - 1) if n == 0 else min(ZOOM_MAX, self.zoom + 1)
                info = self.book.get(self.map_key) if self.map_key else None
                self.centre = info.pixel(self.me[0], self.me[2]) if (info and self.me and self.zoom) else None
            elif n == 4 and arg is not None and self.map_key:
                names = [e[0] for e in self.extracts_here(self.map_key)]
                if 0 <= arg <= len(names):
                    self.picks.setdefault('extract', {})[self.map_key] = names[arg - 1] if arg else ''
                    self.write_picks()
                    self.plan_key = None
            elif n == 2 and self.route:
                self.mark_done(self.route[0][0][0])
                self.plan_key = None
            elif n == 3 and self.undo:
                oid, finished = self.undo.pop()
                if oid in self.picks['done']:
                    self.picks['done'].remove(oid)
                if finished:
                    reopen_quest(self.picks, finished)
                    self.completed_now = None
                self.write_picks()
                self.plan_key = None
            elif n == 5 and arg is not None:
                # the map chosen on the Navigon: until the next raid starts loading
                keys = self.map_keys()
                if arg == 0:
                    self.manual = None
                elif 1 <= arg <= len(keys):
                    if keys[arg - 1] != self.map_key:
                        self.set_map(keys[arg - 1])
                    self.manual = keys[arg - 1]
        self._poke()

    # ---- for the Navigon
    def active(self):
        """is Tarkov played on this PC? (running, in a raid, or quests ticked in the settings)"""
        return bool(self.map_key or 'escapefromtarkov' in os.path.basename(self.game_exe()).lower() or
                    self.picks_seen is not None)

    def state(self):
        if not self.on or not self.active():
            return 0
        if self.map_key is None:
            return 1
        return 3 if self.me else 2

    def lines(self, now=None):
        now = self.clock() if now is None else now
        with self.lock:
            self.plan()
            st = self.state()
            age = int(now - self.me_when) if self.me else -1
            info = self.book.get(self.map_key) if self.map_key else None
            floor = ''
            if info is not None and self.me:
                f = info.floor(*self.me[:3])
                floor = info.layers[f]['name'] if f >= 0 else ''
            name = ascii_text(self.map_name(self.map_key), 30) if self.map_key else ''
            x = y = nx = ny = NONE
            heading = 0
            if info is not None and self.me:
                x, y = self.on_view(info, self.me)
                heading = self.heading(info)
                if self.route:
                    nx, ny = self.on_view(info, self.route[0][1])
            out = {'J': 'J %d %d %d %d %d %d %d %d %d %d %d %d|%s|%s' % (
                st, self.zoom, ZOOM_MAX, age, len(self.route), 1 if self.undo else 0,
                1 if on_off(self.settings.get('tarkov_auto_open'), True) else 0, x, y, heading, nx, ny,
                name, ascii_text(floor, 20))}
            if st >= 1:
                keys = self.map_keys()
                at = keys.index(self.manual) + 1 if self.manual in keys else 0
                out['F'] = 'F %d %d|%s' % (at, len(keys), '|'.join(ascii_text(self.map_name(k), 22).replace('|', ' ')
                                                                    for k in keys))
            if st >= 2:
                extracts = self.extracts_here(self.map_key)[:EXTRACTS_MAX]
                want = (self.picks.get('extract') or {}).get(self.map_key) or ''
                at = [i + 1 for i, e in enumerate(extracts) if e[0] == want and want] or [0]
                out['Z'] = 'Z %d %d|%s' % (at[0], len(extracts), '|'.join(
                    '%s:%s' % ({'scav': 'S', 'shared': 'B'}.get(e[2], 'P'), ascii_text(e[0], 22).replace('|', ' '))
                    for e in extracts))
            return out

    def panel_text(self, painter):
        """what the text beside the map says: (head, body)"""
        w, _ = SLOT_SIZES[PANEL]
        if not self.on:
            return [('The Tarkov map is off', 15, True)], [
                (t, 12, False) for t in wrap(painter, 'Switch it on in NaviLink\'s settings on the PC, page '
                                                      '"Tarkov map".', (12, False), w, 4)]
        self.plan()
        body = []
        if self.data is None:
            text = ('No quests: tarkov.dev not reachable (%s).' % self.data_error) if self.data_error else \
                'No quests yet: NaviLink gets them from tarkov.dev.'
            body += [(t, 12, False) for t in wrap(painter, text, (12, False), w, 3)]
        if self.map_key is None:
            return [('Waiting for a raid', 15, True)], body + [(t, 12, False) for t in wrap(
                painter, 'The map opens when Tarkov loads one. Tick your quests in NaviLink\'s settings, '
                         'page "Tarkov map".', (12, False), w, 5)]
        if self.me is None:
            return [('No screenshot yet', 15, True)], body + [(t, 12, False) for t in wrap(
                painter, 'Take a screenshot in the raid to show where you are (Tarkov: Settings, Controls, '
                         'Screenshot).', (12, False), w, 5)]
        head = []
        if self.completed_now and self.clock() - self.completed_now[1] < 60:
            body += [(t, 12, True) for t in wrap(painter, '\u2713 Quest completed: %s' % self.completed_now[0],
                                                 (12, True), w, 2)]
        if self.route:
            (oid, quest, text), pos = self.route[0]
            head.append((wrap(painter, '1. ' + quest, (14, True), w, 1)[0], 14, True))
            head.append(('%d m · %s' % (_d(self.me, pos), wind(self.book.get(self.map_key), self.me, pos)),
                         13, False))
            body += [(t, 12, False) for t in wrap(painter, text, (12, False), w, 2 if len(self.route) > 1 else 3)]
            if len(self.route) > 1:
                nxt = ', '.join('%d. %s' % (i + 2, s[1]) for i, (s, _) in enumerate(self.route[1:4]))
                body += [(t, 11, False) for t in wrap(painter, 'Then: ' + nxt, (11, False), w, 1)]
        else:
            ticked = set(self.picks.get('quests') or []) | set(self.picks.get('completed') or [])
            mine = any(tid in ticked for tid, _, _ in quests_on(self.data, self.map_key))
            head.append(('Route done' if mine else 'No quests here', 14, True))
            if not mine:
                body += [(t, 12, False) for t in wrap(
                    painter, 'Tick the quests you have in NaviLink\'s settings, page "Tarkov map".', (12, False),
                    w, 3)]
        if self.extract is not None:
            info = self.book.get(self.map_key)
            body += [(t, 11, False) for t in wrap(painter, 'Extract: %s%s, %d m %s' % (
                self.extract[0], ' (scav)' if self.extract[2] == 'scav' else '', _d(self.me, self.extract[1]),
                wind(info, self.me, self.extract[1]) if info else ''), (11, False), w, 2)]
        return head, body

    def tiles(self, painter):
        """{'m': the map, 'p10': the text beside it} when they change"""
        with self.lock:
            self.plan()
            made = {}
            head, body = self.panel_text(painter)
            if self.drawn.get('p10') != (head, body):
                self.drawn['p10'] = (head, body)
                made['p10'] = panel_tile(painter, head, body)
            info = self.book.get(self.map_key) if (self.on and self.map_key) else None
            if info is None or self.no_pillow:
                return made
            floor = info.floor(*self.me[:3]) if self.me else -1
            route = [(i + 1, p) for i, (_, p) in enumerate(self.route)]
            extracts = self.extracts_here(self.map_key)
            chosen = self.extract[0] if self.extract else None
            view = self.view(info)
            key = (self.map_key, floor, view, tuple(route), tuple(extracts), chosen, self.me is not None)
            if self.drawn.get('m') != key:
                try:
                    rows, colours = draw_map(info, floor, view, route, extracts, chosen)
                except ImportError:
                    self.no_pillow = True
                    self.out.event('Tarkov map: the Python package "pillow" is missing; the map cannot be drawn.')
                    return made
                self.drawn['m'] = key
                made['m'] = map_tile(rows, colours)
            return made

    def status(self):
        """for the app's settings page"""
        with self.lock:
            return {'on': self.on, 'mode': 'pve' if self.mode == 'pve' else 'pvp', 'active': self.active(),
                    'running': 'escapefromtarkov' in os.path.basename(self.game_exe()).lower(),
                    'map': self.map_name(self.map_key) if self.map_key else '', 'me_when': self.me_when if self.me else 0,
                    'data_when': self.data_when, 'data_error': self.data_error, 'fetching': self.fetching,
                    'logs': self.logs_at or '', 'stops': len(self.route),
                    'extract': self.extract[0] if self.extract else ''}

    # ---- the thread
    def run(self):
        n = 0
        while not self.stop_flag and not STOP.is_set():
            try:
                self.step(slow=n % 4 == 0)
            except Exception as e:
                self.out.note('tarkov: %r' % (e,))
            n += 1
            time.sleep(0.25)
        self.out.note('tarkov: stopped')

    def stop(self):
        self.stop_flag = True


# ---- for --demo: a raid on Customs, a few steps along a road ------------------------------------------

DEMO_DATA = {
    'when': 1.0,
    'maps': {'customs': {'id': 'demo-customs', 'name': 'Customs', 'nameId': 'bigmap', 'extracts': [
        {'name': 'Crossroads', 'faction': 'pmc', 'pos': [-334.0, 0.0, -88.0]},
        {'name': 'ZB-1011', 'faction': 'pmc', 'pos': [627.0, 0.0, -130.0]},
        {'name': 'Old Gas Station', 'faction': 'pmc', 'pos': [306.0, 0.0, -178.0]},
        {'name': 'Railroad To Tarkov', 'faction': 'shared', 'pos': [480.0, 0.0, -224.0]},
        {'name': 'Old Road Gate', 'faction': 'scav', 'pos': [-20.0, 0.0, -230.0]},
        {'name': 'Scav Checkpoint', 'faction': 'scav', 'pos': [-30.0, 0.0, 120.0]}]}},
    'tasks': [
        {'id': 'demo-1', 'name': 'Debut', 'level': 1, 'objectives': [
            {'id': 'demo-1a', 'text': 'Find the stash in the dorms', 'optional': False,
             'spots': [['customs', 200.0, 1.0, 150.0]]}]},
        {'id': 'demo-2', 'name': 'Checking', 'level': 1, 'objectives': [
            {'id': 'demo-2a', 'text': 'Locate the bronze pocket watch on the tanker', 'optional': False,
             'spots': [['customs', 100.0, 1.0, -100.0], ['customs', 70.0, 1.0, -60.0]]}]},
        {'id': 'demo-3', 'name': 'Bad Rep Evidence', 'level': 3, 'objectives': [
            {'id': 'demo-3a', 'text': 'Find the secure folder in the warehouse', 'optional': False,
             'spots': [['customs', 330.0, 1.0, -60.0]]}]},
    ]}
DEMO_WALK = [(-20.0, 1.0, -40.0, 100.0), (66.0, 1.0, -57.0, 30.0), (150.0, 1.0, 80.0, 40.0), (196.0, 1.0, 146.0, 120.0)]


class DemoTarkov(Tarkov):
    """--demo: the Customs raid above, a new screenshot every 15 seconds"""

    def __init__(self, out, settings_path=None, folder=None, clock=time.time):
        Tarkov.__init__(self, out, settings_path, folder, fetch=lambda mode: json.loads(json.dumps(DEMO_DATA)),
                        clock=clock)
        self.started = None
        self.picks = {'quests': ['demo-1', 'demo-2', 'demo-3'], 'done': [], 'extract': {}, 'map': 'customs'}
        self.picks_seen = 'demo'

    def read_picks(self):
        pass

    def write_picks(self):
        pass

    def load_cached(self):
        self.data = json.loads(json.dumps(DEMO_DATA))
        self.data_when = 1.0
        self.next_fetch = float('inf')

    def step(self, now=None, slow=True):
        now = self.clock() if now is None else now
        if not slow:
            return
        self.read_settings()
        if not self.on:
            return
        if self.data is None:
            self.load_cached()
        if self.started is None:
            self.started = now
            self.on_event('map', 'customs', now)
        self.tell_status(now)
        k = int((now - self.started) // 15)
        if k >= 1 and (self.me is None or k - 1 != getattr(self, 'walked', -1)) and k - 1 < len(DEMO_WALK):
            self.walked = k - 1
            x, y, z, yaw = DEMO_WALK[k - 1]
            self.on_shot({'x': x, 'y': y, 'z': z, 'yaw': yaw}, now)
