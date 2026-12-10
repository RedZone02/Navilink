"""
NaviLink PC - CPU, GPU and memory: temperatures from LibreHardwareMonitor, loads from Windows and
nvidia-smi (Collector), and "--sensors" (list_sensors).
"""

import json
import math
import re
import subprocess
import threading
import time

from .common import IS_WINDOWS, ProxyHandler, build_opener

DEFAULT_LHM_URL = 'http://127.0.0.1:8085/data.json'


# --------------------------------------------------------------------------
# LibreHardwareMonitor / OpenHardwareMonitor: reading the sensor tree
# --------------------------------------------------------------------------

_NUMBER = re.compile(r'[-+]?\d+(?:[.,]\d+)?')

GPU_KINDS = ('gpu-nvidia', 'gpu-amd', 'gpu-intel')      # in order of preference


def parse_number(text):
    """'55,5 degrees C' -> 55.5; None when there is no number"""
    if text is None:
        return None
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        value = float(text)
        return value if math.isfinite(value) else None
    m = _NUMBER.search(str(text))
    if not m:
        return None
    try:
        value = float(m.group(0).replace(',', '.'))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _image_name(node):
    img = str(node.get('ImageURL') or '').replace('\\', '/')
    return img.rsplit('/', 1)[-1].lower()


def _kind_from_id(ident):
    ident = ident.lower()
    if ident.startswith(('/intelcpu', '/amdcpu', '/cpu')):
        return 'cpu'
    if ident.startswith(('/gpu-nvidia', '/nvidiagpu')):
        return 'gpu-nvidia'
    if ident.startswith(('/gpu-amd', '/atigpu')):
        return 'gpu-amd'
    if ident.startswith(('/gpu-intel', '/intelgpu')):
        return 'gpu-intel'
    if ident.startswith('/ram'):
        return 'ram'
    if ident.startswith(('/motherboard', '/lpc')):
        return 'board'
    return ''


_KIND_FROM_IMAGE = {
    'cpu.png': 'cpu',
    'nvidia.png': 'gpu-nvidia',
    'amd.png': 'gpu-amd',
    'ati.png': 'gpu-amd',
    'intel.png': 'gpu-intel',
    'ram.png': 'ram',
    'mainboard.png': 'board',
    'chip.png': 'board',
}

# pictures that mark a group of sensors ("Temperatures", "Load", ...)
_GROUP_IMAGES = {
    'temperature.png': 'temperature',
    'load.png': 'load',
    'voltage.png': 'voltage',
    'clock.png': 'clock',
    'fan.png': 'fan',
    'power.png': 'power',
    'control.png': 'control',
    'level.png': 'level',
    'flow.png': 'flow',
    'data.png': 'data',
    'factor.png': 'factor',
    'throughput.png': 'throughput',
    'current.png': 'current',
    'energy.png': 'energy',
    'frequency.png': 'frequency',
    'time.png': 'time',
    'noise.png': 'noise',
    'humidity.png': 'humidity',
    'conductivity.png': 'conductivity',
}

_GROUP_NAMES = {
    'temperatures': 'temperature',
    'load': 'load',
}


def flatten_sensors(tree):
    """
    Turns the tree of data.json into a flat list of sensors:
    dicts with hw (hardware name), kind (cpu, gpu-nvidia, gpu-amd,
    gpu-intel, ram, board, other), type (temperature, load, ...), name,
    value (number or None) and id (SensorId or '').
    """
    out = []

    def walk(node, hw, kind, group_type, depth):
        if not isinstance(node, dict) or depth > 12:
            return
        text = str(node.get('Text') or '')
        children = node.get('Children')
        if not isinstance(children, list):
            children = []
        image = _image_name(node)
        sensor_id = str(node.get('SensorId') or '')
        if sensor_id or (not children and group_type is not None):
            # a sensor
            stype = str(node.get('Type') or '').lower() or (group_type or '')
            raw = node.get('Value')
            value = parse_number(raw)
            if value is not None and stype == 'temperature' and '\u00b0F' in str(raw):
                value = (value - 32.0) * 5.0 / 9.0
            if not stype and value is not None and '\u00b0C' in str(raw):
                stype = 'temperature'
            out.append({
                'hw': hw,
                'kind': _kind_from_id(sensor_id) or kind,
                'type': stype,
                'name': text,
                'value': value,
                'id': sensor_id,
            })
            return
        is_hardware = bool(node.get('HardwareId'))
        if not is_hardware and (image in _GROUP_IMAGES or text.lower() in _GROUP_NAMES):
            # a group of sensors; the name wins over the picture
            # (OpenHardwareMonitor uses the same picture for two groups)
            gtype = _GROUP_NAMES.get(text.lower()) or _GROUP_IMAGES.get(image) or ''
            if image == 'power.png' and text.lower() == 'data':
                gtype = 'data'
            for child in children:
                walk(child, hw, kind, gtype, depth + 1)
            return
        # hardware (or the computer itself)
        new_kind = (_kind_from_id(str(node.get('HardwareId') or '')) or
                    _KIND_FROM_IMAGE.get(image) or 'other')
        if new_kind == 'other' and kind == 'board':
            new_kind = 'board'
        for child in children:
            walk(child, text, new_kind, None, depth + 1)

    walk(tree, '', 'other', None, 0)
    return out


def _label(sensor):
    return '%s / %s' % (sensor['hw'], sensor['name'])


def _matches(sensor, wanted):
    wanted = wanted.lower()
    return wanted in _label(sensor).lower() or (sensor['id'] and wanted in sensor['id'].lower())


def _valid_temp(sensor):
    return (sensor['type'] == 'temperature' and sensor['value'] is not None and
            -30.0 <= sensor['value'] <= 150.0 and 'distance' not in sensor['name'].lower())


def pick_cpu_temp(sensors, wanted=None):
    """the sensor that best stands for 'the CPU temperature', or None"""
    temps = [s for s in sensors if _valid_temp(s)]
    if wanted:
        for s in temps:
            if _matches(s, wanted):
                return s
        return None
    cpu = [s for s in temps if s['kind'] == 'cpu']
    if cpu:
        first_hw = cpu[0]['hw']
        cpu = [s for s in cpu if s['hw'] == first_hw]
        names = [(s['name'].lower(), s) for s in cpu]
        for test in (lambda n: n == 'cpu package',
                     lambda n: 'tctl' in n,
                     lambda n: n.startswith('core') and 'tdie' in n,
                     lambda n: n == 'package',
                     lambda n: n == 'core max',
                     lambda n: n == 'core average'):
            for name, s in names:
                if test(name):
                    return s
        cores = [s for name, s in names if 'core #' in name or 'ccd' in name]
        if cores:
            return max(cores, key=lambda s: s['value'])
        return cpu[0]
    # no sensor inside the CPU: a mainboard sensor named after the CPU
    for s in temps:
        if s['kind'] == 'board' and s['name'].lower() in ('cpu', 'cpu core', 'cpu socket', 'cpu temperature'):
            return s
    return None


def _gpu_hardware(sensors):
    """sensors of the graphics card to show (a separate card before a built-in one)"""
    with_temp = None
    any_gpu = None
    for kind in GPU_KINDS:
        of_kind = [s for s in sensors if s['kind'] == kind]
        if not of_kind:
            continue
        # group by hardware name, keep the order of the tree
        seen = []
        for s in of_kind:
            if s['hw'] not in seen:
                seen.append(s['hw'])
        for hw in seen:
            group = [s for s in of_kind if s['hw'] == hw]
            if any_gpu is None:
                any_gpu = group
            if with_temp is None and any(_valid_temp(s) for s in group):
                with_temp = group
    return with_temp or any_gpu or []


def pick_gpu_temp(sensors, wanted=None):
    if wanted:
        for s in sensors:
            if _valid_temp(s) and _matches(s, wanted):
                return s
        return None
    temps = [s for s in _gpu_hardware(sensors) if _valid_temp(s)]
    if not temps:
        return None
    for test in (lambda n: n == 'gpu core',
                 lambda n: n == 'gpu',
                 lambda n: 'core' in n,
                 lambda n: 'hot' not in n and 'memory' not in n and 'vr' not in n):
        for s in temps:
            if test(s['name'].lower()):
                return s
    return temps[0]


def pick_gpu_load(sensors, temp_sensor=None):
    group = _gpu_hardware(sensors)
    if temp_sensor is not None and temp_sensor['kind'] in GPU_KINDS:
        group = [s for s in sensors if s['kind'] == temp_sensor['kind'] and s['hw'] == temp_sensor['hw']]
    loads = [s for s in group if s['type'] == 'load' and s['value'] is not None]
    if not loads:
        return None
    for test in (lambda n: n == 'gpu core', lambda n: n == 'd3d 3d', lambda n: n == 'gpu'):
        for s in loads:
            if test(s['name'].lower()):
                return s
    return loads[0]


def pick_cpu_load(sensors):
    for s in sensors:
        if s['kind'] == 'cpu' and s['type'] == 'load' and s['value'] is not None and \
                s['name'].lower() == 'cpu total':
            return s
    return None


def pick_ram_load(sensors):
    for s in sensors:
        if s['kind'] == 'ram' and s['type'] == 'load' and s['value'] is not None and \
                s['name'].lower() == 'memory':
            return s
    return None


class LhmError(Exception):
    pass


def fetch_lhm(url, timeout=3.0):
    """returns the decoded data.json; raises LhmError with a short reason"""
    opener = build_opener(ProxyHandler({}))       # never through a proxy
    try:
        resp = opener.open(url, timeout=timeout)
        try:
            raw = resp.read(8 * 1024 * 1024)
        finally:
            resp.close()
    except Exception as e:                        # URLError, timeout, reset, ...
        reason = getattr(e, 'reason', None) or e
        raise LhmError(str(reason) or e.__class__.__name__)
    try:
        tree = json.loads(raw.decode('utf-8-sig', 'replace'))
    except ValueError:
        raise LhmError('the answer is not JSON (wrong address or port?)')
    if not isinstance(tree, dict) or 'Children' not in tree:
        raise LhmError('the answer is not a sensor tree')
    return tree


# --------------------------------------------------------------------------
# Values that need no extra program: CPU load, memory, NVIDIA card
# --------------------------------------------------------------------------

class CpuLoad(object):
    """overall CPU load in percent since the previous call"""

    def __init__(self):
        self.prev = None

    def _times(self):
        """(busy, total) in arbitrary units, or None"""
        if IS_WINDOWS:
            import ctypes

            class FILETIME(ctypes.Structure):
                _fields_ = [('lo', ctypes.c_uint32), ('hi', ctypes.c_uint32)]

            idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
            ok = ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
            if not ok:
                return None
            def as_int(ft):
                return (ft.hi << 32) | ft.lo
            total = as_int(kernel) + as_int(user)       # kernel time includes idle time
            return total - as_int(idle), total
        try:
            with open('/proc/stat') as f:
                parts = f.readline().split()
            nums = [int(x) for x in parts[1:9]]
            total = sum(nums)
            return total - nums[3] - nums[4], total
        except Exception:
            return None

    def read(self):
        try:
            cur = self._times()
        except Exception:
            cur = None
        prev, self.prev = self.prev, cur
        if not cur or not prev:
            return None
        d_total = cur[1] - prev[1]
        d_busy = cur[0] - prev[0]
        if d_total <= 0:
            return None
        return max(0.0, min(100.0, 100.0 * d_busy / d_total))


def memory_load():
    """memory in use in percent, or None"""
    try:
        if IS_WINDOWS:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_uint32),
                            ('dwMemoryLoad', ctypes.c_uint32),
                            ('ullTotalPhys', ctypes.c_uint64),
                            ('ullAvailPhys', ctypes.c_uint64),
                            ('ullTotalPageFile', ctypes.c_uint64),
                            ('ullAvailPageFile', ctypes.c_uint64),
                            ('ullTotalVirtual', ctypes.c_uint64),
                            ('ullAvailVirtual', ctypes.c_uint64),
                            ('ullAvailExtendedVirtual', ctypes.c_uint64)]

            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(st)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return None
            return float(st.dwMemoryLoad)
        info = {}
        with open('/proc/meminfo') as f:
            for line in f:
                key, _, rest = line.partition(':')
                info[key] = int(rest.split()[0])
        total = info['MemTotal']
        avail = info.get('MemAvailable', info.get('MemFree', 0))
        return 100.0 * (total - avail) / total if total else None
    except Exception:
        return None


class NvidiaSmi(object):
    """temperature and load of the first NVIDIA card, from the driver's own tool"""

    def __init__(self):
        self.available = True
        self.failures = 0

    def read(self):
        """(temperature, load) or None"""
        if not self.available:
            return None
        kwargs = {}
        if IS_WINDOWS:
            kwargs['creationflags'] = 0x08000000        # no console window
        try:
            out = subprocess.check_output(
                ['nvidia-smi', '--query-gpu=temperature.gpu,utilization.gpu',
                 '--format=csv,noheader,nounits'],
                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=5, **kwargs)
        except (OSError, ValueError):
            self.available = False                      # not installed
            return None
        except Exception:                               # error code, timeout
            self.failures += 1
            if self.failures >= 3:
                self.available = False
            return None
        self.failures = 0
        try:
            first = out.decode('ascii', 'replace').strip().splitlines()[0]
            fields = [x.strip() for x in first.split(',')]
            temp = parse_number(fields[0])
            load = parse_number(fields[1]) if len(fields) > 1 else None
        except Exception:
            return None
        if temp is None:
            return None
        return temp, load


# --------------------------------------------------------------------------
# Collecting everything once per second, in the background
# --------------------------------------------------------------------------

class Stats(object):
    __slots__ = ('ct', 'gt', 'cl', 'gl', 'rm')

    def __init__(self, ct=None, gt=None, cl=None, gl=None, rm=None):
        self.ct, self.gt, self.cl, self.gl, self.rm = ct, gt, cl, gl, rm


class Collector(threading.Thread):
    def __init__(self, out, lhm_url, cpu_wanted=None, gpu_wanted=None, demo=False, interval=1.0):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.lhm_url = lhm_url
        self.cpu_wanted = cpu_wanted
        self.gpu_wanted = gpu_wanted
        self.demo = demo
        self.interval = interval
        self.lock = threading.Lock()
        self.stats = Stats()
        self.stop_flag = threading.Event()
        self.cpu_load = CpuLoad()
        self.smi = NvidiaSmi()
        self.smi_value = None
        self.smi_time = 0.0
        self.lhm_state = None           # 'ok' or the error text
        self.lhm_next_try = 0.0
        self.lhm_fails = 0
        self.lhm_last = None            # (time, sensors) of the last good answer
        self.lhm_tree = None            # 2.0: the last answer as it came (names of the hardware, for the hub)
        self.sources = {}               # what was announced last
        self.rounds = 0
        self.hinted = False

    def get(self):
        with self.lock:
            s = self.stats
            return Stats(s.ct, s.gt, s.cl, s.gl, s.rm)

    def stop(self):
        self.stop_flag.set()

    def run(self):
        while not self.stop_flag.is_set():
            started = time.time()
            try:
                stats = self.demo_values() if self.demo else self.collect()
                with self.lock:
                    self.stats = stats
            except Exception as e:                          # never die
                self._announce('error', 'sensor reading failed: %r' % (e,))
            self.rounds += 1
            spent = time.time() - started
            self.stop_flag.wait(max(self.interval - spent, 0.2))

    def demo_values(self):
        t = time.time()
        return Stats(ct=55 + 30 * math.sin(t / 7.0), gt=60 + 25 * math.sin(t / 11.0),
                     cl=50 + 50 * math.sin(t / 5.0), gl=50 + 50 * math.sin(t / 13.0),
                     rm=50 + 30 * math.sin(t / 17.0))

    def _announce(self, key, text):
        """reports a state once, and again only when it changes"""
        if self.sources.get(key) != text:
            self.sources[key] = text
            if text:
                self.out.event(text)

    def collect(self):
        stats = Stats()
        stats.cl = self.cpu_load.read()
        stats.rm = memory_load()

        sensors = None
        now = time.time()
        if self.lhm_url and now >= self.lhm_next_try:
            try:
                tree = fetch_lhm(self.lhm_url)
                sensors = flatten_sensors(tree)
                version = tree.get('Version')
                self._announce('lhm', 'Sensor program found at %s%s.' % (
                    self.lhm_url, ' (version %s)' % version if version else ''))
                self.lhm_state = 'ok'
                self.lhm_last = (now, sensors)
                self.lhm_tree = tree
                self.lhm_fails = 0
            except LhmError as e:
                # try again less and less often, so that a missing program costs nothing
                self.lhm_fails += 1
                self.lhm_next_try = now + (5.0 if self.lhm_fails <= 3 else
                                           20.0 if self.lhm_fails <= 12 else 60.0)
                if str(e) != self.lhm_state:
                    self.out.note('sensor program: %s' % e)
                self.lhm_state = str(e)
                self._announce('lhm', 'No sensor program at %s.' % self.lhm_url)
        if sensors is None and self.lhm_last and now - self.lhm_last[0] < 8.0:
            # one missed answer must not blank the display
            sensors = self.lhm_last[1]

        ct_src = gt_src = None
        if sensors is not None:
            s = pick_cpu_temp(sensors, self.cpu_wanted)
            if s:
                stats.ct, ct_src = s['value'], _label(s)
            g = pick_gpu_temp(sensors, self.gpu_wanted)
            if g:
                stats.gt, gt_src = g['value'], _label(g)
            load = pick_gpu_load(sensors, g)
            if load:
                stats.gl = load['value']
            if stats.cl is None:
                s = pick_cpu_load(sensors)
                if s:
                    stats.cl = s['value']
            if stats.rm is None:
                s = pick_ram_load(sensors)
                if s:
                    stats.rm = s['value']

        if stats.gt is None and not self.gpu_wanted:
            # NVIDIA cards can be read without a sensor program
            if now - self.smi_time >= 2.0:
                self.smi_time = now
                self.smi_value = self.smi.read()
            if self.smi_value:
                stats.gt = self.smi_value[0]
                if stats.gl is None:
                    stats.gl = self.smi_value[1]
                gt_src = 'NVIDIA driver (nvidia-smi)'

        if self.lhm_state == 'ok' or self.rounds >= 2:
            self._announce('ct', 'CPU temperature: %s' % (ct_src or 'not available'))
            self._announce('gt', 'GPU temperature: %s' % (gt_src or 'not available'))
            if not self.hinted and (ct_src is None or gt_src is None):
                self.hinted = True
                if self.lhm_state != 'ok':
                    self.out.event('  For temperatures: start LibreHardwareMonitor as administrator and')
                    self.out.event('  switch on Options > Remote Web Server > Run (see README.txt).')
                else:
                    self.out.event('  The sensor program does not offer this temperature. Run it as')
                    self.out.event('  administrator; for the CPU it also needs its driver (see README.txt).')
                    self.out.event('  "--list-sensors" shows everything it offers.')
        return stats


def list_sensors(out, url, cpu_wanted, gpu_wanted):
    try:
        tree = fetch_lhm(url, timeout=4.0)
    except LhmError as e:
        out.event('No sensor program at %s (%s).' % (url, e))
        out.event('Start LibreHardwareMonitor as administrator and switch on')
        out.event('Options > Remote Web Server > Run.')
        return 1
    sensors = flatten_sensors(tree)
    ct = pick_cpu_temp(sensors, cpu_wanted)
    gt = pick_gpu_temp(sensors, gpu_wanted)
    gl = pick_gpu_load(sensors, gt)
    out.event('Temperature and load sensors at %s:' % url)
    for s in sensors:
        if s['type'] not in ('temperature', 'load'):
            continue
        mark = ''
        if s is ct:
            mark = '   <== shown as CPU temperature'
        elif s is gt:
            mark = '   <== shown as GPU temperature'
        elif s is gl:
            mark = '   <== shown as GPU load'
        value = '-' if s['value'] is None else '%.1f' % s['value']
        out.event('  [%-11s] %s = %s  %s%s' % (s['type'], _label(s), value, s['id'], mark))
    if ct is None:
        out.event('No CPU temperature was found.')
    if gt is None:
        out.event('No GPU temperature was found.')
    out.event('To choose another one: --cpu-sensor "part of the name" / --gpu-sensor "part of the name"')
    return 0
