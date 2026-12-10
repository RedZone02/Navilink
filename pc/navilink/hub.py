"""
NaviLink PC - 2.0: the PC hub on the Navigon. Everything about the PC in one screen: CPU, GPU,
memory, network, disk and fans (Hub), and the fans at full speed for a while ("boost").

Temperatures, fans, clocks and power come from LibreHardwareMonitor (the same answers the
temperatures on the music screen use, see stats.Collector); network, disk and memory from
Windows (psutil). The boost asks LibreHardwareMonitor's web server to set a fan's control to
100 %, and afterwards to "null": that gives the fan back to the board or the card.
"""

import math
import os
import re
import threading
import time
from urllib.parse import quote

from .common import IS_WINDOWS, ProxyHandler, build_opener

# the numbers of a "G" line, in this order (navilink.c: HB_...)
G_FIELDS = ('cl', 'ct', 'cmhz', 'cw', 'gl', 'gt', 'gfan', 'gw', 'ram', 'ramt', 'vram', 'vramt',
            'down', 'up', 'dr', 'dw', 'dt', 'crpm', 'grpm', 'cb', 'gb', 'cbt', 'gbt',
            'game', 'fps', 'low', 'ft')       # 2.3: game mode (fps, 1 % low: tenths; ft: hundredths of ms)
BOOST_TIMES = (30, 60, 300)
FANS = ('CPU fan', 'GPU fans')


def _int(v):
    if v is None:
        return None
    try:
        if isinstance(v, float) and not math.isfinite(v):
            return None
        return int(round(v))
    except (TypeError, ValueError, OverflowError):
        return None


def g_line(values):
    """the "G" line from a dict of G_FIELDS (None or missing: "-")"""
    parts = ['G']
    for key in G_FIELDS:
        v = _int(values.get(key))
        parts.append('-' if v is None or not -999 <= v <= 9999999 else str(v))
    return ' '.join(parts)


def _ascii(text, limit=31):
    text = re.sub(r'[^ -~]', '', str(text or '')).replace('|', '/').strip()
    return text[:limit].strip()


def n_line(cpu, gpu, board, disk, game=''):
    return 'N ' + '|'.join(_ascii(x) for x in (cpu, gpu, board, disk, game))


# ---- names ---------------------------------------------------------------------------

_SHORTEN = (r'^Intel(?:\(R\))?\s+Core(?:\(TM\))?\s+', r'^Intel(?:\(R\))?\s+', r'^AMD\s+Ryzen\s+', r'^AMD\s+',
            r'^NVIDIA\s+GeForce\s+', r'^NVIDIA\s+', r'^AMD\s+Radeon\s+', r'\s+CPU\s+@.*$', r'\s+Processor$')


def short_name(name):
    """'Intel Core i5-7400' -> 'i5-7400', 'NVIDIA GeForce GTX 1650' -> 'GTX 1650'"""
    name = ' '.join(str(name or '').split())
    for pattern in _SHORTEN:
        name = re.sub(pattern, '', name, flags=re.I)
    return name


def hardware_names(tree):
    """{kind: name} of the hardware in a LibreHardwareMonitor tree: cpu, gpu, board"""
    found = {}

    def walk(node, depth):
        if not isinstance(node, dict) or depth > 6:
            return
        hid = str(node.get('HardwareId') or '').lower()
        text = str(node.get('Text') or '')
        kind = None
        if hid.startswith(('/intelcpu', '/amdcpu', '/cpu')):
            kind = 'cpu'
        elif hid.startswith(('/gpu-', '/nvidiagpu', '/atigpu', '/intelgpu')):
            kind = 'gpu-intel' if 'intel' in hid else 'gpu'
        elif hid.startswith('/motherboard'):
            kind = 'board'
        if kind and text and kind not in found:
            found[kind] = text
        for child in node.get('Children') or []:
            walk(child, depth + 1)
    walk(tree, 0)
    if 'gpu' not in found and 'gpu-intel' in found:
        found['gpu'] = found['gpu-intel']
    return found


def size_text(n):
    """bytes as the size printed on a drive: '1 TB', '480 GB'"""
    if not n:
        return ''
    if n >= 999.5e9:
        t = n / 1e12
        return ('%d TB' % round(t)) if abs(t - round(t)) < 0.1 else ('%.1f TB' % t)
    return '%d GB' % round(n / 1e9)


# ---- picking sensors -----------------------------------------------------------------

def _is_gpu(s):
    return s['kind'].startswith('gpu')


def _is_storage(s):
    return s['id'].lower().startswith(('/hdd', '/nvme', '/ssd', '/storage', '/ata', '/scsi'))


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def cpu_clock(sensors):
    return _mean([s['value'] for s in sensors if s['kind'] == 'cpu' and s['type'] == 'clock' and
                  re.search(r'core', s['name'], re.I) and not re.search(r'bus|effective', s['name'], re.I)])


def cpu_power(sensors):
    for s in sensors:
        if s['kind'] == 'cpu' and s['type'] == 'power' and re.search(r'package', s['name'], re.I):
            return s['value']
    return None


def gpu_power(sensors):
    powers = [s for s in sensors if _is_gpu(s) and s['type'] == 'power' and s['value'] is not None]
    for s in powers:
        if re.search(r'package|board|total|gpu power', s['name'], re.I):
            return s['value']
    return powers[0]['value'] if powers else None


def gpu_memory(sensors):
    """(used, total) in MB"""
    used = total = None
    for s in sensors:
        if not _is_gpu(s) or s['type'] not in ('data', 'smalldata'):
            continue
        name = s['name'].lower()
        if 'memory used' in name and 'shared' not in name and 'dedicated' not in name and used is None:
            used = s['value']
        elif 'memory total' in name and total is None:
            total = s['value']
    return used, total


def disk_temperature(sensors):
    for s in sensors:
        if _is_storage(s) and s['type'] == 'temperature' and s['value'] is not None and 0 < s['value'] < 90:
            return s['value']
    return None


def fan_sensors(sensors, cpu_fan_name=None):
    """
    ((CPU fan rpm, [control ids]), (GPU fans rpm, [control ids])). The CPU fan: the board's fan
    named in the settings, else the first one that turns; its control has the same name.
    """
    board_fans = [s for s in sensors if s['kind'] == 'board' and s['type'] == 'fan']
    board_ctrl = [s for s in sensors if s['kind'] == 'board' and s['type'] == 'control' and s['id']]
    cpu = None
    if cpu_fan_name:
        want = cpu_fan_name.strip().lower()
        cpu = next((s for s in board_fans if s['name'].lower() == want), None)
    if cpu is None:
        cpu = next((s for s in board_fans if re.search(r'cpu', s['name'], re.I) and (s['value'] or 0) > 0), None)
    if cpu is None:
        cpu = next((s for s in board_fans if (s['value'] or 0) > 0), None)
    cpu_ids = []
    if cpu is not None:
        cpu_ids = [s['id'] for s in board_ctrl if s['name'].lower() == cpu['name'].lower()]
    gpu_fans = [s for s in sensors if _is_gpu(s) and s['type'] == 'fan' and s['value'] is not None]
    gpu_ids = [s['id'] for s in sensors if _is_gpu(s) and s['type'] == 'control' and s['id']]
    gpu_pct = _mean([s['value'] for s in sensors if _is_gpu(s) and s['type'] == 'control'])
    return ((cpu['value'] if cpu else None, cpu_ids, cpu['name'] if cpu else None),
            (_mean([s['value'] for s in gpu_fans]), gpu_ids, gpu_pct))


# ---- the boost ---------------------------------------------------------------------------

class LhmControl(object):
    """sets a control of LibreHardwareMonitor through its web server"""

    def __init__(self, data_url):
        base = data_url.rsplit('/', 1)[0] if data_url else ''
        self.base = base

    def set(self, sensor_id, value):
        """
        value: a number (percent) or None (back to the board / card); raises OSError.
        Sent as POST: then LibreHardwareMonitor answers {"result": "ok"} or {"result": "fail",
        "message": ...}. (A GET does the same, but answers {} when it worked; that is taken as
        done too, for servers that only take GET.)
        """
        import json
        if not self.base:
            raise OSError('no sensor program')
        url = '%s/Sensor?action=Set&id=%s&value=%s' % (
            self.base, quote(sensor_id, safe=''), 'null' if value is None else ('%g' % value))
        opener = build_opener(ProxyHandler({}))
        raw = None
        for data in (b'', None):            # POST, then GET
            try:
                resp = opener.open(url, data=data, timeout=3.0)
                try:
                    raw = resp.read(65536)
                finally:
                    resp.close()
                break
            except Exception as e:
                code = getattr(e, 'code', None)
                if data is not None and code in (404, 405, 501):
                    continue                # no POST here: try GET
                raise OSError(str(getattr(e, 'reason', None) or e)[:160])
        try:
            answer = json.loads(raw.decode('utf-8-sig', 'replace') or '{}')
        except ValueError:
            raise OSError('unexpected answer: %r' % raw[:60])
        if not isinstance(answer, dict):
            raise OSError('unexpected answer: %r' % raw[:60])
        if answer.get('result', 'ok') != 'ok':
            message = str(answer.get('message') or 'refused').strip().splitlines()[0]
            raise OSError(message[:160])


class Booster(object):
    """the two boosts (CPU fan, GPU fans): when each ends, and setting the fans"""

    def __init__(self, out, control):
        self.out = out
        self.control = control
        self.lock = threading.Lock()
        self.running = {}           # fan -> (end time, length, [ids])

    def left(self, fan, now=None):
        now = time.time() if now is None else now
        with self.lock:
            r = self.running.get(fan)
        if not r:
            return 0, 0
        return max(int(math.ceil(r[0] - now)), 0), r[1]

    def _set_all(self, fan, ids, value):
        bad = []
        for sid in ids:
            try:
                self.control.set(sid, value)
            except OSError as e:
                bad.append(str(e))
        return bad

    def start(self, fan, seconds, ids):
        if not ids:
            self.out.event('Fan boost: no %s that LibreHardwareMonitor can control.' % FANS[fan].lower())
            return False
        with self.lock:
            self.running[fan] = (time.time() + seconds, seconds, list(ids))
        bad = self._set_all(fan, ids, 100)
        if bad and len(bad) == len(ids):
            with self.lock:
                self.running.pop(fan, None)
            self.out.event('Fan boost: LibreHardwareMonitor did not take it (%s).' % bad[0])
            self.out.event('  Is it running as administrator, with Options > Remote Web Server > Run?')
            # whatever it did: the fans go back to automatic, so none is left at full speed
            self._set_all(fan, ids, None)
            return False
        if bad:
            self.out.event('Fan boost: %d of %d %s controls did not take it (%s).' % (
                len(bad), len(ids), FANS[fan], bad[0]))
        self.out.event('Fan boost: %s at full speed for %s.' % (
            FANS[fan], '%d min' % (seconds // 60) if seconds % 60 == 0 else '%d s' % seconds))
        return True

    def stop(self, fan, why='stopped on the Navigon', ids=None):
        """the fan back to automatic; ids: also when no boost is known (to be sure)"""
        with self.lock:
            r = self.running.pop(fan, None)
        if not r and not ids:
            return
        bad = self._set_all(fan, r[2] if r else ids, None)
        self.out.event('Fan boost: %s back to automatic (%s)%s.' % (
            FANS[fan], why, '' if not bad else '; LibreHardwareMonitor said: %s' % bad[0]))

    def check(self, now=None):
        """ends the boosts whose time is up"""
        now = time.time() if now is None else now
        with self.lock:
            done = [fan for fan, r in self.running.items() if now >= r[0]]
        for fan in done:
            self.stop(fan, 'time is up')

    def stop_all(self, why='NaviLink stopped'):
        for fan in list(self.running):
            self.stop(fan, why)


# ---- the hub -------------------------------------------------------------------------------

class Counters(object):
    """bytes per second from counters that only grow (network, disk)"""

    def __init__(self):
        self.last = {}

    def rate(self, key, value, now):
        prev = self.last.get(key)
        self.last[key] = (value, now)
        if prev is None or value is None or now <= prev[1] or value < prev[0]:
            return None
        return (value - prev[0]) / (now - prev[1])


class History(object):
    """2.4: the last 30 minutes, a sample every 10 seconds, for the Navigon's graphs ("Y" line)"""

    EVERY = 10.0
    KEEP = 180
    FIELDS = ('ct', 'cl', 'gt', 'gl', 'crpm', 'grpm')

    def __init__(self):
        import collections
        self.samples = collections.deque(maxlen=self.KEEP)
        self.last = None

    def add(self, v, now):
        if self.last is not None and 0 <= now - self.last < self.EVERY:
            return
        self.last = now
        self.samples.append(tuple(v.get(k) for k in self.FIELDS))

    def series(self, field, span):
        """the values (None: not known) of one field, oldest first: 10 min: 60 of 10 s; 30 min: 90 of 20 s"""
        i = self.FIELDS.index(field)
        vals = [s[i] for s in self.samples]
        if span == 10:
            vals = vals[-60:]
            return [None] * (60 - len(vals)) + vals
        vals = [None] * (self.KEEP - len(vals)) + vals
        out = []
        for a, b in zip(vals[0::2], vals[1::2]):
            known = [x for x in (a, b) if x is not None]
            out.append(sum(known) / len(known) if known else None)
        return out

    @staticmethod
    def axis(vals, kind):
        known = [v for v in vals if v is not None]
        if kind == 'load':
            return 0, 100
        if kind == 'rpm':
            top = max(known) if known else 0
            return 0, max(1200, int(math.ceil(top * 1.1 / 600.0)) * 600)     # three steps of round numbers
        lo = min(known) if known else 30
        hi = max(known) if known else 60
        lo = max(0, int(math.floor((lo - 5) / 10.0)) * 10)
        hi = max(lo + 30, int(math.ceil((hi + 5) / 10.0)) * 10)
        return lo, lo + int(math.ceil((hi - lo) / 30.0)) * 30            # three steps of tens

    @staticmethod
    def letters(vals, lo, hi):
        out = []
        for v in vals:
            if v is None:
                out.append('"')
            else:
                q = int(round((v - lo) * 88.0 / (hi - lo)))
                out.append(chr(35 + max(0, min(88, q))))
        return ''.join(out)

    def line(self, which, span):
        """'Y which span lo1 hi1 lo2 hi2|...|...': CPU (temperature, load), GPU (the same), fans (CPU, GPU)"""
        span = 10 if span == 10 else 30
        which = which if which in (0, 1, 2) else 0
        if which == 2:
            a, b = self.series('crpm', span), self.series('grpm', span)
            lo, hi = self.axis(a + b, 'rpm')
            ax = ((lo, hi), (lo, hi))
        else:
            a = self.series('ct' if which == 0 else 'gt', span)
            b = self.series('cl' if which == 0 else 'gl', span)
            ax = (self.axis(a, 'temp'), (0, 100))
        return 'Y %d %d %d %d %d %d|%s|%s' % (which, span, ax[0][0], ax[0][1], ax[1][0], ax[1][1],
                                              self.letters(a, *ax[0]), self.letters(b, *ax[1]))


class Hub(object):
    """what the PC hub shows, as the lines "G" (every second) and "N" (the names)"""

    def __init__(self, out, collector=None, lhm_url=None, cpu_fan=None, demo=False, game=None):
        self.out = out
        self.game = game            # 2.3: GameWatch (or DemoGame)
        self.game_name = ''
        self.collector = collector
        self.demo = demo
        self.cpu_fan = cpu_fan
        self.counters = Counters()
        self.booster = Booster(out, DemoControl(out) if demo else LhmControl(lhm_url))
        self.fan_ids = ([], [])
        self.names = None
        self.psutil = None
        try:
            import psutil
            self.psutil = psutil
        except ImportError:
            pass
        self.announced = None
        self.history = History()    # 2.4

    # values
    def _system(self, v, now):
        ps = self.psutil
        if ps is None:
            return
        try:
            mem = ps.virtual_memory()
            v['ram'] = mem.used / 2 ** 30 * 10
            v['ramt'] = mem.total / 2 ** 30 * 10
        except Exception:
            pass
        try:
            nets = ps.net_io_counters(pernic=True)
            recv = sum(c.bytes_recv for name, c in nets.items() if not name.lower().startswith('loopback'))
            sent = sum(c.bytes_sent for name, c in nets.items() if not name.lower().startswith('loopback'))
            down, up = self.counters.rate('down', recv, now), self.counters.rate('up', sent, now)
            v['down'] = None if down is None else down / 1024
            v['up'] = None if up is None else up / 1024
        except Exception:
            pass
        try:
            d = ps.disk_io_counters()
            if d is not None:
                r, w = self.counters.rate('dr', d.read_bytes, now), self.counters.rate('dw', d.write_bytes, now)
                v['dr'] = None if r is None else r / 1024
                v['dw'] = None if w is None else w / 1024
        except Exception:
            pass

    def _disk_name(self):
        drive = os.environ.get('SystemDrive', 'C:') if IS_WINDOWS else '/'
        size = ''
        if self.psutil is not None:
            try:
                size = size_text(self.psutil.disk_usage(drive + ('\\' if IS_WINDOWS else '')).total)
            except Exception:
                pass
        return ('%s %s' % (drive, size)).strip() if IS_WINDOWS else size

    def values(self, now=None):
        now = time.time() if now is None else now
        if self.demo:
            return self.demo_values(now)
        v = {}
        self._system(v, now)
        if self.collector is not None:
            st = self.collector.get()
            v['cl'], v['ct'], v['gl'], v['gt'] = st.cl, st.ct, st.gl, st.gt
            last = getattr(self.collector, 'lhm_last', None)
            sensors = last[1] if last and now - last[0] < 8.0 else None
            if sensors:
                v['cmhz'] = cpu_clock(sensors)
                v['cw'] = cpu_power(sensors)
                v['gw'] = gpu_power(sensors)
                used, total = gpu_memory(sensors)
                v['vram'] = None if used is None else used / 102.4
                v['vramt'] = None if total is None else total / 102.4
                v['dt'] = disk_temperature(sensors)
                (crpm, cids, cname), (grpm, gids, gpct) = fan_sensors(sensors, self.cpu_fan)
                v['crpm'], v['grpm'], v['gfan'] = crpm, grpm, gpct
                self.fan_ids = (cids, gids)
                said = (cname, len(cids), len(gids))
                if said != self.announced:
                    self.announced = said
                    self.out.note('hub: CPU fan %s (%s), GPU fans: %d controls' % (
                        cname or 'not found', 'can boost' if cids else 'no control', len(gids)))
            tree = getattr(self.collector, 'lhm_tree', None)
            if tree is not None and self.names is None:
                hw = hardware_names(tree)
                self.names = (short_name(hw.get('cpu', '')), short_name(hw.get('gpu', '')),
                              hw.get('board', ''), self._disk_name())
        self._boost_fields(v, now)
        return v

    def _boost_fields(self, v, now):
        self.booster.check(now)
        for fan, key in ((0, 'cb'), (1, 'gb')):
            left, length = self.booster.left(fan, now)
            v[key] = left if self.fan_ids[fan] or left else -1
            v[key + 't'] = length

    def demo_values(self, now):
        t = now
        v = {'cl': 35 + 25 * math.sin(t / 5.0), 'ct': 50 + 8 * math.sin(t / 9.0), 'cmhz': 3300, 'cw': 28,
             'gl': 55 + 30 * math.sin(t / 7.0), 'gt': 61 + 5 * math.sin(t / 11.0), 'gfan': 24, 'gw': 52,
             'ram': 53, 'ramt': 80, 'vram': 7, 'vramt': 40,
             'down': max(0.0, 6000 + 7000 * math.sin(t / 6.0)), 'up': 800, 'dr': 46000, 'dw': 3000, 'dt': 28,
             'crpm': 1048, 'grpm': 1000}
        self.fan_ids = (['/lpc/demo/control/1'], ['/gpu-nvidia/0/control/1', '/gpu-nvidia/0/control/2'])
        for fan, key in ((0, 'crpm'), (1, 'grpm')):
            if self.booster.left(fan, now)[0]:
                v[key] = 2310 if fan == 0 else 3040
        if self.names is None:
            self.names = ('i5-7400', 'GTX 1650', 'MSI H110M PRO-D (MS-7996)', 'C: 1 TB')
        self._boost_fields(v, now)
        return v

    def lines(self, now=None):
        """at most once a second (speeds are measured between two calls)"""
        now = time.time() if now is None else now
        cached = getattr(self, '_cached', None)
        if cached is not None and 0 <= now - cached[0] < 0.9:
            return cached[1]
        v = self.values(now)
        if self.game is not None:
            g, self.game_name = self.game.values(now)
            v.update(g)
        out = {'G': g_line(v)}
        self.history.add(v, now)
        if self.names is not None:
            out['N'] = n_line(*(tuple(self.names) + (self.game_name,)))
        self._cached = (now, out)
        return out

    # the fan buttons
    def command(self, words):
        """['fb', fan, seconds]: seconds 0 stops"""
        if len(words) != 3 or words[0] != 'fb':
            return
        try:
            fan, secs = int(words[1]), int(words[2])
        except ValueError:
            return
        if fan not in (0, 1) or not 0 <= secs <= 3600:
            return
        if secs == 0:
            # back to automatic, even if this program has lost track of the boost
            threading.Thread(target=self.booster.stop, args=(fan, 'stopped on the Navigon', self.fan_ids[fan]),
                             name='fan boost', daemon=True).start()
        else:
            ids = self.fan_ids[fan]
            threading.Thread(target=self.booster.start, args=(fan, secs, ids), name='fan boost',
                             daemon=True).start()

    def stop(self):
        self.booster.stop_all()
        if self.game is not None:
            self.game.stop()


class DemoControl(object):
    def __init__(self, out):
        self.out = out

    def set(self, sensor_id, value):
        self.out.note('Demo: the fan control %s would be set to %s.' % (sensor_id, 'automatic' if value is None
                                                                          else '%g %%' % value))
