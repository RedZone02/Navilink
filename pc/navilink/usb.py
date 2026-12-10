"""
NaviLink PC - Finding the Navigon: serial ports, Windows' device list (SetupApi, UsbWatch), what is
missing (explain_state), the driver hints, and opening the port (open_port).
"""

import datetime
import json
import os
import re
import subprocess
import sys
import time

from .common import IS_WINDOWS

# how the Navigon identifies itself while NaviLink runs on it
USB_VID = 0x045E
USB_PID = 0x0079


# --------------------------------------------------------------------------
# Finding and using the serial port
# --------------------------------------------------------------------------

def load_pyserial(out, allow_install=True):
    """imports pyserial, offering to install it; returns the module or None"""
    try:
        import serial
        import serial.tools.list_ports          # noqa: F401
        return serial
    except ImportError:
        pass
    out.event('The Python package "pyserial" is needed and is not installed.')
    cmd = [sys.executable, '-m', 'pip', 'install', 'pyserial']
    answer = 'n'
    if os.environ.get('NAVILINK_PIP_DONE'):
        allow_install = False       # it was installed a moment ago and still cannot be loaded
    if allow_install:
        try:
            answer = input('Install it now? [Y/n] ').strip().lower() or 'y'
        except (Exception, KeyboardInterrupt):      # no keyboard to ask on
            answer = 'n'
    if answer.startswith('y'):
        try:
            rc = subprocess.call(cmd)
        except OSError as e:
            out.event('pip could not be started: %s' % e)
            rc = 1
        if rc == 0:
            # a fresh interpreter sees the new package for certain
            out.close()
            env = dict(os.environ)
            env['NAVILINK_PIP_DONE'] = '1'
            try:
                sys.exit(subprocess.call([sys.executable] + sys.argv, env=env))
            except KeyboardInterrupt:
                sys.exit(0)
        out.event('The installation did not work.')
    out.event('Install it yourself with:   "%s" -m pip install pyserial' % sys.executable)
    return None


def describe_ports(serial):
    lines = []
    try:
        ports = list(serial.tools.list_ports.comports())
    except Exception as e:
        return ['  (the list of serial ports could not be read: %r)' % (e,)]
    for p in ports:
        lines.append('  %s  %s  [%s]' % (p.device, p.description, p.hwid))
    if not lines:
        lines.append('  (this PC has no serial ports at the moment)')
    return lines


def find_port(serial):
    """the port of the Navigon, or None"""
    try:
        ports = list(serial.tools.list_ports.comports())
    except Exception:
        return None
    for p in ports:
        if p.vid == USB_VID and p.pid == USB_PID:
            return p.device
    for p in ports:
        if 'VID:PID=%04X:%04X' % (USB_VID, USB_PID) in (p.hwid or '').upper():
            return p.device
    return None


# --------------------------------------------------------------------------
# What Windows knows about its USB devices
# --------------------------------------------------------------------------
#
# The Navigon shows up there in one of three ways: as a serial device while
# NaviLink runs on it (VID 045E, PID 0079), as a drive otherwise (PID FFFF),
# or - if something goes wrong on the way - as a device that Windows could
# not make sense of. All USB devices are watched, and every change goes to
# the log file, so that the log shows what Windows saw and when.
#
# A device is a dict: id (instance id), name, class, status ('OK', 'Error',
# 'Unknown'), problem (code as text, '0' or '' for none), hwids, compat
# (lists), location, service.

SERIAL_MARK = 'VID_%04X&PID_%04X' % (USB_VID, USB_PID)
DRIVE_MARK = 'VID_045E&PID_FFFF'
FAILED_MARKS = ('_FAILURE', 'USB\\UNKNOWN', 'VID_0000&PID_00')
# what is looked up in Windows' memory of earlier devices: the Navigon in
# each of its USB modes, and devices that could not be identified
MEMORY_MARKS = (SERIAL_MARK, DRIVE_MARK, 'VID_045E&PID_00CE', 'VID_0000&PID_00', 'USB\\UNKNOWN')


def filetime_text(value):
    """a Windows time stamp (100 ns steps since 1601, UTC) as local date and time; '' for none"""
    try:
        value = int(value)
        if not 116444736000000000 < value < 2 ** 62:        # before 1970 or absurd: not a date
            return ''
        seconds = (value - 116444736000000000) / 1e7
        return datetime.datetime.fromtimestamp(seconds).strftime('%Y-%m-%d %H:%M:%S')
    except (OverflowError, OSError, ValueError, TypeError):
        return ''


def is_serial(dev):
    return SERIAL_MARK in dev['id'].upper()


def is_drive(dev):
    return DRIVE_MARK in dev['id'].upper()


def is_failed(dev):
    """a device that Windows noticed but could not identify"""
    texts = [dev['id']] + list(dev.get('hwids') or [])
    if any(mark in t.upper() for t in texts for mark in FAILED_MARKS):
        return True
    return dev['name'].lower().startswith('unknown usb device')


def new_device(dev_id, name='', cls='', status='Unknown', problem='', hwids=None, compat=None,
               location='', service=''):
    return {'id': dev_id, 'name': name or '', 'class': cls or '', 'status': status or 'Unknown',
            'problem': problem or '', 'hwids': list(hwids or []), 'compat': list(compat or []),
            'location': location or '', 'service': service or ''}


class SetupApi(object):
    """lists the USB devices that are present, with the Windows setup functions"""

    DIGCF_PRESENT = 0x02
    DIGCF_ALLCLASSES = 0x04
    DN_STARTED = 0x00000008
    DN_HAS_PROBLEM = 0x00000400
    P_DESC, P_HWIDS, P_COMPAT, P_SERVICE, P_CLASS, P_FRIENDLY, P_LOCATION = 0, 1, 2, 4, 7, 12, 13

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes

        class GUID(ctypes.Structure):
            _fields_ = [('a', wintypes.DWORD), ('b', wintypes.WORD), ('c', wintypes.WORD),
                        ('d', ctypes.c_ubyte * 8)]

        class DEVINFO(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('ClassGuid', GUID), ('DevInst', wintypes.DWORD),
                        ('Reserved', ctypes.c_void_p)]

        class DEVPROPKEY(ctypes.Structure):
            _fields_ = [('fmtid', GUID), ('pid', wintypes.ULONG)]

        self.DEVINFO = DEVINFO
        self.GUID = GUID
        self.DEVPROPKEY = DEVPROPKEY
        setup = ctypes.WinDLL('setupapi', use_last_error=True)
        setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        setup.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p,
                                               wintypes.DWORD]
        setup.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
        setup.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DEVINFO)]
        setup.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
        setup.SetupDiGetDeviceInstanceIdW.argtypes = [ctypes.c_void_p, ctypes.POINTER(DEVINFO),
                                                      ctypes.c_wchar_p, wintypes.DWORD,
                                                      ctypes.POINTER(wintypes.DWORD)]
        setup.SetupDiGetDeviceRegistryPropertyW.restype = wintypes.BOOL
        setup.SetupDiGetDeviceRegistryPropertyW.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(DEVINFO), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        setup.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
        setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
        self.setup = setup
        # dates of a device (first seen, last plugged in, last removed); not on every system
        self.devprop = None
        try:
            fn = setup.SetupDiGetDevicePropertyW
            fn.restype = wintypes.BOOL
            fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(DEVINFO), ctypes.POINTER(DEVPROPKEY),
                           ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
            self.devprop = fn
        except AttributeError:
            pass
        cfg = ctypes.WinDLL('cfgmgr32', use_last_error=True)
        cfg.CM_Get_DevNode_Status.restype = wintypes.DWORD
        cfg.CM_Get_DevNode_Status.argtypes = [ctypes.POINTER(wintypes.ULONG), ctypes.POINTER(wintypes.ULONG),
                                              wintypes.DWORD, wintypes.ULONG]
        self.cfg = cfg
        self.invalid = ctypes.c_void_p(-1).value

    def _prop(self, handle, info, prop):
        """one property as text (parts of a list are separated by \\0); '' if it is not there"""
        ct = self.ct
        size = 8192
        buf = ct.create_string_buffer(size)
        needed = ct.c_ulong(0)
        if not self.setup.SetupDiGetDeviceRegistryPropertyW(handle, ct.byref(info), prop, None, buf, size,
                                                            ct.byref(needed)):
            return ''
        used = min(needed.value, size) & ~1
        return buf.raw[:used].decode('utf-16-le', 'replace')

    def _text(self, handle, info, prop):
        return self._prop(handle, info, prop).split('\0')[0].strip()

    def _list(self, handle, info, prop):
        return [x for x in self._prop(handle, info, prop).split('\0') if x]

    DATES = ((101, 'first seen'), (102, 'last plugged in'), (103, 'last removed'))

    def _date(self, handle, info, pid):
        """one of the dates Windows keeps for a device, as text; '' if it is not there"""
        ct = self.ct
        if self.devprop is None:
            return ''
        key = self.DEVPROPKEY()
        key.fmtid = self.GUID(0x83DA6326, 0x97A6, 0x4088,
                              (ct.c_ubyte * 8)(0x94, 0x53, 0xA1, 0x92, 0x3F, 0x57, 0x3B, 0x29))
        key.pid = pid
        kind = ct.c_ulong(0)
        value = ct.c_uint64(0)
        needed = ct.c_ulong(0)
        if not self.devprop(handle, ct.byref(info), ct.byref(key), ct.byref(kind), ct.byref(value), 8,
                            ct.byref(needed), 0):
            return ''
        if kind.value != 0x10 or needed.value != 8:         # not a time stamp
            return ''
        return filetime_text(value.value)

    def remembered(self, marks, limit=60):
        """
        The USB devices that Windows remembers, plugged in or not, whose id
        contains one of marks: a list of (device dict, plugged in now,
        [(label, date text), ...]).
        """
        ct = self.ct
        handle = self.setup.SetupDiGetClassDevsW(None, 'USB', None, self.DIGCF_ALLCLASSES)
        if handle is None or handle == self.invalid:
            raise OSError('the device list cannot be read (error %d)' % ct.get_last_error())
        out = []
        try:
            for index in range(5000):
                info = self.DEVINFO()
                info.cbSize = ct.sizeof(info)
                if not self.setup.SetupDiEnumDeviceInfo(handle, index, ct.byref(info)):
                    break
                idbuf = ct.create_unicode_buffer(600)
                if not self.setup.SetupDiGetDeviceInstanceIdW(handle, ct.byref(info), idbuf, 600, None):
                    continue
                dev_id = idbuf.value
                if not any(mark in dev_id.upper() for mark in marks):
                    continue
                status = ct.c_ulong(0)
                problem = ct.c_ulong(0)
                present = self.cfg.CM_Get_DevNode_Status(ct.byref(status), ct.byref(problem),
                                                         info.DevInst, 0) == 0
                if present:
                    has_problem = bool(status.value & self.DN_HAS_PROBLEM)
                    st = 'OK' if (status.value & self.DN_STARTED) and not has_problem else 'Error'
                    pr = str(problem.value) if has_problem else '0'
                else:
                    st, pr = 'Unknown', ''
                dev = new_device(
                    dev_id,
                    self._text(handle, info, self.P_FRIENDLY) or self._text(handle, info, self.P_DESC),
                    self._text(handle, info, self.P_CLASS), st, pr,
                    self._list(handle, info, self.P_HWIDS), self._list(handle, info, self.P_COMPAT),
                    self._text(handle, info, self.P_LOCATION), self._text(handle, info, self.P_SERVICE))
                dates = [(label, self._date(handle, info, pid)) for pid, label in self.DATES]
                out.append((dev, present, [(label, text) for label, text in dates if text]))
                if len(out) >= limit:
                    break
        finally:
            self.setup.SetupDiDestroyDeviceInfoList(handle)
        return out

    def snapshot(self, known=None):
        """
        The present USB devices as a list of device dicts. known: id -> dict
        from the last call; a device whose state has not changed is taken
        from there instead of being asked about again.
        """
        ct = self.ct
        known = known or {}
        handle = self.setup.SetupDiGetClassDevsW(None, 'USB', None,
                                                 self.DIGCF_PRESENT | self.DIGCF_ALLCLASSES)
        if handle is None or handle == self.invalid:
            raise OSError('the device list cannot be read (error %d)' % ct.get_last_error())
        out = []
        try:
            for index in range(2000):
                info = self.DEVINFO()
                info.cbSize = ct.sizeof(info)
                if not self.setup.SetupDiEnumDeviceInfo(handle, index, ct.byref(info)):
                    break
                idbuf = ct.create_unicode_buffer(600)
                if not self.setup.SetupDiGetDeviceInstanceIdW(handle, ct.byref(info), idbuf, 600, None):
                    continue
                dev_id = idbuf.value
                status = ct.c_ulong(0)
                problem = ct.c_ulong(0)
                if self.cfg.CM_Get_DevNode_Status(ct.byref(status), ct.byref(problem), info.DevInst, 0) != 0:
                    st, pr = 'Unknown', ''
                else:
                    has_problem = bool(status.value & self.DN_HAS_PROBLEM)
                    st = 'OK' if (status.value & self.DN_STARTED) and not has_problem else 'Error'
                    pr = str(problem.value) if has_problem else '0'
                old = known.get(dev_id)
                if (old is not None and old['status'] == st and old['problem'] == pr and
                        not is_serial(old)):
                    out.append(old)
                    continue
                out.append(new_device(
                    dev_id,
                    self._text(handle, info, self.P_FRIENDLY) or self._text(handle, info, self.P_DESC),
                    self._text(handle, info, self.P_CLASS), st, pr,
                    self._list(handle, info, self.P_HWIDS), self._list(handle, info, self.P_COMPAT),
                    self._text(handle, info, self.P_LOCATION), self._text(handle, info, self.P_SERVICE)))
        finally:
            self.setup.SetupDiDestroyDeviceInfoList(handle)
        return out


# The same question put to PowerShell, for a PC where the direct way does
# not work. One line per device:
# status|class|problem code|instance id|location|hardware ids|compatible ids|name
PNP_SCRIPT = ("Get-PnpDevice -PresentOnly | "
              "Where-Object { $_.InstanceId -like 'USB\\*' } | "
              "ForEach-Object { '{0}|{1}|{2}|{3}|{4}|{5}|{6}|{7}' -f $_.Status, $_.Class, "
              "$_.ConfigManagerErrorCode, $_.InstanceId, '', (@($_.HardwareID) -join ';'), "
              "(@($_.CompatibleID) -join ';'), $_.FriendlyName }")

_CM_PROBLEMS = {'CM_PROB_NONE': '0', 'CM_PROB_FAILED_INSTALL': '28', 'CM_PROB_FAILED_START': '10',
                'CM_PROB_FAILED_POST_START': '43', 'CM_PROB_NOT_CONFIGURED': '1',
                'CM_PROB_DRIVER_FAILED_LOAD': '39', 'CM_PROB_DISABLED': '22'}


def parse_pnp_lines(text):
    devices = []
    for line in text.splitlines():
        parts = [x.strip() for x in line.split('|')]
        if len(parts) < 8 or '\\' not in parts[3]:
            continue
        problem = _CM_PROBLEMS.get(parts[2], parts[2])
        devices.append(new_device(parts[3], '|'.join(parts[7:]), parts[1], parts[0], problem,
                                  [x for x in parts[5].split(';') if x],
                                  [x for x in parts[6].split(';') if x], parts[4]))
    return devices


def query_windows_devices():
    """the present USB devices, asked through PowerShell; None when that did not work"""
    if not IS_WINDOWS:
        return None
    try:
        text = subprocess.check_output(
            ['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
             '-Command', PNP_SCRIPT],
            stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=40,
            creationflags=0x08000000)
    except Exception:
        return None
    return parse_pnp_lines(text.decode('utf-8', 'replace'))


def device_state_text(dev):
    if dev['status'].upper() == 'OK':
        return 'working, driver "%s"' % (dev['service'] or dev['class'] or '?')
    if dev['problem'] == '28':
        return 'no driver'
    if dev['problem'] not in ('', '0'):
        return 'problem code %s' % dev['problem']
    return 'not started' if dev['status'].upper() == 'ERROR' else 'state unknown'


class UsbWatch(object):
    """
    Looks at the USB devices of this PC at most once a second and writes
    every change to the log file. source: function(known) -> device list,
    quick, may raise; fallback: function() -> device list or None, slow.
    """

    def __init__(self, out, source=None, fallback=None):
        self.out = out
        self.source = source
        self.fallback = fallback
        self.mode = 'fast' if source else 'slow' if fallback else 'off'
        self.devices = None             # the last list; None: never read
        self.known = {}
        self.fresh = set()              # ids that appeared while this program ran
        self.failures = 0
        self.next_look = 0.0
        self.looks = 0
        self.api = None                 # the SetupApi behind source, where there is one

    def describe(self):
        return {'fast': 'directly', 'slow': 'through PowerShell', 'off': 'not possible here'}[self.mode]

    def look(self, quick_only=False):
        """the current device list, or None if Windows cannot be asked"""
        now = time.time()
        if self.mode == 'off' or now < self.next_look or (quick_only and self.mode != 'fast'):
            return self.devices
        self.next_look = now + (1.0 if self.mode == 'fast' else 10.0)
        devices = None
        try:
            devices = self.source(self.known) if self.mode == 'fast' else self.fallback()
            reason = 'no answer'
        except Exception as e:                      # never let the watching stop the program
            reason = repr(e)
        if devices is None:
            self.failures += 1
            if self.failures >= 3:
                if self.mode == 'fast' and self.fallback:
                    self.mode = 'slow'
                    self.out.note('USB watch: the direct way does not work (%s); asking PowerShell instead'
                                  % reason)
                else:
                    self.mode = 'off'
                    self.devices = None
                    self.out.note('USB watch: Windows cannot be asked about its USB devices (%s)' % reason)
                self.failures = 0
            return self.devices
        self.failures = 0
        self.looks += 1
        self._compare(devices)
        self.devices = devices
        self.known = dict((d['id'], d) for d in devices)
        return devices

    def _line(self, what, dev, details):
        text = 'USB %s: "%s" [%s] %s' % (what, dev['name'], device_state_text(dev), dev['id'])
        if details:
            text += ' | class %s | at %s | ids %s | compatible %s' % (
                dev['class'] or '-', dev['location'] or '-', ', '.join(dev['hwids'][:3]) or '-',
                ', '.join(dev['compat'][:3]) or '-')
        return text

    def _compare(self, devices):
        if self.devices is None:
            self.out.note('USB watch started (%s): %d devices' % (self.describe(), len(devices)))
            for dev in devices:
                self.out.note('  ' + self._line('now', dev, is_serial(dev) or is_drive(dev) or is_failed(dev)))
            return
        now_ids = set(d['id'] for d in devices)
        for dev_id, old in self.known.items():
            if dev_id not in now_ids:
                self.out.note(self._line('gone', old, False))
                self._say(old, False)
        for dev in devices:
            old = self.known.get(dev['id'])
            if old is None:
                self.fresh.add(dev['id'])
                self.out.note(self._line('new', dev, True))
                self._say(dev, True)
            elif (old['status'], old['problem'], old['class'], old['name']) != \
                    (dev['status'], dev['problem'], dev['class'], dev['name']):
                self.out.note(self._line('changed', dev, True))

    def _say(self, dev, arrived):
        """one line on the screen for the devices that matter"""
        if is_serial(dev):
            self.out.event('Windows sees the Navigon on USB ("%s", %s).' % (dev['name'][:60], device_state_text(dev))
                           if arrived else 'The Navigon is gone from USB.')
        elif is_drive(dev):
            self.out.event('The Navigon is on USB as a drive.' if arrived
                           else 'The Navigon drive is gone from USB.')
        elif is_failed(dev) and arrived:
            self.out.event('Windows noticed a USB device but could not tell what it is ("%s").' % dev['name'][:60])


def report_memory(out, api):
    """
    Writes to the log what Windows remembers from before this program ran:
    whether it has ever seen the Navigon in serial mode, and the devices it
    could not identify. api: a SetupApi, or None where there is none.
    """
    if api is None:
        return
    try:
        items = api.remembered(MEMORY_MARKS)
    except Exception as e:                          # never let this stop the program
        out.note('Windows\' memory of earlier devices could not be read (%r)' % (e,))
        return
    out.note('What Windows remembers from earlier (the Navigon, and USB devices it could not identify):')
    for dev, present, dates in items:
        state = device_state_text(dev) if present else 'not plugged in now'
        text = '  "%s" [%s] %s' % (dev['name'], state, dev['id'])
        for label, when in dates:
            text += ' | %s %s' % (label, when)
        if not dates:
            text += ' | no dates kept'
        if dev['service'] or dev['class']:
            text += ' | driver "%s"' % (dev['service'] or dev['class'])
        out.note(text)
    if not items:
        out.note('  (nothing)')
    if not any(is_serial(dev) for dev, _, _ in items):
        out.note('  Windows has never seen the Navigon in serial mode (it knows no %s device).' % SERIAL_MARK)


SETUP_LOG_LIMIT = 6 * 1024 * 1024       # bytes read from the end of Windows' device log


def setup_log_sections(text, marks):
    """
    The entries of Windows' log of setting up devices (setupapi.dev.log)
    whose heading contains one of marks: a list of dicts with head, start,
    status, and notes (the driver that was chosen, lines marked as errors).
    """
    found = []
    cur = None
    for line in text.splitlines():
        if line.startswith('>>>  ['):
            cur = {'head': line[5:].strip().strip('[]'), 'start': '', 'status': '', 'notes': []}
            if any(mark in cur['head'].upper() for mark in marks):
                found.append(cur)
        elif cur is None:
            continue
        elif line.startswith('>>>  Section start'):
            cur['start'] = line[len('>>>  Section start'):].strip()
        elif line.startswith('<<<  [Exit status'):
            cur['status'] = line[5:].strip().strip('[]')
        elif line.startswith('<<<'):
            continue
        elif line.startswith('!') or 'Driver INF' in line or 'Driver Description' in line:
            if len(cur['notes']) < 8:
                cur['notes'].append(' '.join(line.split())[:170])
    return found


def read_setup_log(path=None):
    """the end of Windows' device log as text; raises OSError"""
    if path is None:
        root = os.environ.get('SystemRoot') or os.environ.get('windir') or 'C:\\Windows'
        path = os.path.join(root, 'INF', 'setupapi.dev.log')
    with open(path, 'rb') as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(size - SETUP_LOG_LIMIT, 0))
        raw = f.read(SETUP_LOG_LIMIT)
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff') or raw[1:2] == b'\0':
        return raw.decode('utf-16', 'replace')
    return raw.decode('utf-8', 'replace')


def report_setup_log(out, path=None, limit=12):
    """writes to the log what Windows' own device log says about the Navigon"""
    try:
        sections = setup_log_sections(read_setup_log(path), MEMORY_MARKS[:4])
    except Exception as e:                          # missing, not readable, odd content
        out.note('Windows\' log of setting up devices could not be read (%s)' % (str(e)[:120] or repr(e)))
        return
    out.note('Windows\' own log of setting up devices, entries about the Navigon (%d, the last %d shown):'
             % (len(sections), min(len(sections), limit)))
    for sec in sections[-limit:]:
        out.note('  %s | %s | %s' % (sec['start'] or '?', sec['head'][:150], sec['status'] or 'no result noted'))
        for note in sec['notes']:
            out.note('      ' + note)
    if not sections:
        out.note('  (none)')


def make_watch(out, usb_file=None):
    """the watch for this system; usb_file: a JSON list of devices, read at every look (for tests)"""
    if usb_file:
        def from_file(known):
            with open(usb_file, encoding='utf-8') as f:
                return [new_device(d['id'], d.get('name'), d.get('class'), d.get('status'), d.get('problem'),
                                   d.get('hwids'), d.get('compat'), d.get('location'), d.get('service'))
                        for d in json.load(f)]
        return UsbWatch(out, from_file, None)
    if not IS_WINDOWS:
        return UsbWatch(out)
    source = None
    api = None
    try:
        api = SetupApi()
        source = api.snapshot
    except Exception as e:
        out.note('USB watch: the setup functions of Windows cannot be used (%r)' % (e,))
    watch = UsbWatch(out, source, query_windows_devices)
    watch.api = api
    return watch


def judge_devices(devices, fresh=None):
    """
    What state the Navigon is in, as far as Windows can tell:
      'serial-ready'      serial device with a working driver
      'serial-problem'    serial device with a driver that reports a problem
      'serial-no-driver'  serial device, Windows has no driver for it
      'drive'             connected as a drive: NaviLink is not running on it
      'failed'            a device that Windows could not identify has appeared
      'none'              nothing that looks like the Navigon
    fresh: ids of devices that appeared while this program ran; a device
    that could not be identified only counts if it is one of them.
    """
    serial_devs = [d for d in devices if is_serial(d)]
    for d in serial_devs:
        if d['status'].upper() == 'OK' and d['class'].lower() in ('ports', 'modem'):
            return 'serial-ready', d
    for d in serial_devs:
        if d['class'].lower() in ('ports', 'modem'):
            return 'serial-problem', d
    if serial_devs:
        return 'serial-no-driver', serial_devs[0]
    for d in devices:
        if is_drive(d):
            return 'drive', d
    for d in devices:
        if is_failed(d) and (fresh is None or d['id'] in fresh):
            return 'failed', d
    return 'none', None


def registry_port(instance_id):
    """the COM port Windows gave to a device, from the registry; None if unknown"""
    if not IS_WINDOWS:
        return None
    try:
        import winreg
    except ImportError:
        return None
    base = 'SYSTEM\\CurrentControlSet\\Enum\\' + instance_id
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + '\\Device Parameters') as key:
            name = winreg.QueryValueEx(key, 'PortName')[0]
            if isinstance(name, str) and name.upper().startswith('COM'):
                return name
    except OSError:
        pass
    # a modem keeps the port name with its driver settings
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as key:
            driver = winreg.QueryValueEx(key, 'Driver')[0]
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            'SYSTEM\\CurrentControlSet\\Control\\Class\\' + driver) as key:
            name = winreg.QueryValueEx(key, 'AttachedTo')[0]
            if isinstance(name, str) and name.upper().startswith('COM'):
                return name
    except (OSError, TypeError):
        pass
    return None


def port_of_device(device):
    """COM port of a device from judge_devices(), or None"""
    port = registry_port(device['id'])
    if port:
        return port
    m = re.search(r'\((COM\d+)\)', device['name'])
    return m.group(1) if m else None


WAITING_STEPS = (
    'The Navigon is not on USB yet (Windows has seen nothing new).',
    '  1. On the Navigon, NaviLink must be on the screen (Options > Manual).',
    '  2. The USB cable must be in: straight into the PC, and a cable that carries data.',
    '  3. About ten seconds after the cable goes in, NaviLink starts its USB link over',
    '     by itself (its screen counts down to that). This window says so the moment',
    '     Windows sees the Navigon.',
    '  4. Still nothing 20 seconds after that? Tap "Restart USB" on the Navigon and',
    '     wait 20 seconds. Every tap tries another way, four in all.',
)

REMINDER = ('Still nothing new on USB. Tap "Restart USB" on the Navigon once more '
            '(it tries the next way) and wait 20 seconds.')

DRIVER_STEPS = (
    'That is the hard part done: the USB link itself works. Leave the Navigon as it is',
    'now (do not tap "Restart USB" any more). What is missing is a driver on this PC.',
    'Windows may still be looking for one by itself: give it a minute. If nothing',
    'changes, give it the driver that Windows already has. This is needed only once:',
    'NaviLink gives the Navigon a serial number, so Windows knows',
    'it again in every USB socket.',
    '  1. Right-click the Start button and open Device Manager.',
    '  2. Under "Other devices", right-click the entry with the yellow mark',
    '     and choose "Update driver".',
    '  3. Choose "Browse my computer for drivers", then',
    '     "Let me pick from a list of available drivers on my computer".',
    '  4. Choose "Ports (COM & LPT)" and click Next.',
    '     (If a box "Show compatible hardware" is ticked, clear it.)',
    '  5. On the left choose "Microsoft", on the right "USB Serial Device".',
    '     Click Next and answer the warning with Yes.',
    'This window carries on by itself as soon as the port exists.',
)


def explain_state(out, serial, state, device):
    """tells the user what the situation is and what to do about it"""
    if state == 'serial-no-driver':
        for line in DRIVER_STEPS:
            out.event(line)
    elif state == 'serial-ready':
        out.event('Windows has set the Navigon up as "%s", but its port could not be found.' %
                  device['name'][:70])
        out.event('Look up its COM port in Device Manager and start this program with: --port COMx')
    elif state == 'serial-problem':
        out.event('Windows has a driver for the Navigon ("%s") but reports a problem with it' %
                  device['name'][:70])
        out.event('(status %s, code %s). Unplug the Navigon and plug it in again.' %
                  (device['status'], device['problem'] or '?'))
        out.event('If it stays like this, the details are in navilink_pc_log.txt.')
    elif state == 'drive':
        out.event('The Navigon is connected as a drive: that is its normal mode. NaviLink is not')
        out.event('running on it (or was just closed). To use NaviLink: unplug the cable, start')
        out.event('NaviLink on the Navigon (Options > Manual), then plug the cable in again.')
    elif state == 'failed':
        out.event('If that was the Navigon (it appeared when you plugged it in or tapped')
        out.event('"Restart USB"), the two are trying to talk but it is not getting through.')
        out.event('Tap "Restart USB" on the Navigon again; if it stays like this, try another')
        out.event('USB socket directly on the PC and another cable.')
    else:
        if state == 'none':
            for line in WAITING_STEPS:
                out.event(line)
        else:
            out.event('The Navigon was not found yet, and Windows cannot be asked about its USB devices.')
            out.event('Check: NaviLink is on the Navigon\'s screen, the cable is in; tap "Restart USB" on it.')
        out.event('Serial ports of this PC at the moment:')
        for line in describe_ports(serial):
            out.event(line)
        out.event('Still waiting ...')


class Finder(object):
    """looks for the Navigon's port and, while it is missing, finds out why"""

    QUIET_SECONDS = 20.0        # nothing is said about "nothing there" before this
    REMIND_EVERY = 60.0
    REMINDERS = 4

    def __init__(self, out, serial, watch=None):
        self.out = out
        self.serial = serial
        self.watch = watch if watch is not None else UsbWatch(out)
        self.last_told = None
        self.told_at = 0.0
        self.reminders = 0
        self.state = None
        self.state_since = 0.0
        self.reset()

    def reset(self):
        self.waiting_since = time.time()

    def find(self):
        """the port name, or None"""
        port = find_port(self.serial)
        devices = self.watch.look()
        if port:
            self.last_told = None
            return port
        now = time.time()
        if devices is None:
            state, device = 'unknown', None
        else:
            state, device = judge_devices(devices, self.watch.fresh)
        if state == 'serial-ready':
            port = port_of_device(device)
            if port:
                self.last_told = None
                return port
        if state != self.state:
            self.state = state
            self.state_since = now
        if state in ('none', 'unknown') and now - self.waiting_since < self.QUIET_SECONDS:
            return None
        if state == 'serial-problem' and now - self.state_since < 5.0:
            return None             # a driver that is just starting looks like this for a moment
        told = (state, device['id'] if device else None)
        if told != self.last_told:
            self.last_told = told
            self.told_at = now
            self.reminders = 0
            explain_state(self.out, self.serial, state, device)
        elif (state in ('none', 'failed') and now - self.told_at >= self.REMIND_EVERY and
              self.reminders < self.REMINDERS):
            self.told_at = now
            self.reminders += 1
            self.out.event(REMINDER)
        return None


class RawWinPort(object):
    """
    A serial port on Windows opened without setting baud rate or line
    format. A USB serial port does not need them, and some devices refuse
    the request, which makes the normal way of opening the port fail.
    Offers the few things this program uses: in_waiting, read, write, close.
    """

    def __init__(self, port, write_timeout=1.0):
        import ctypes
        from ctypes import wintypes
        self._ctypes = ctypes
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        self._k32 = k32
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                  ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.SetCommTimeouts.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k32.ClearCommError.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k32.EscapeCommFunction.argtypes = [wintypes.HANDLE, wintypes.DWORD]

        class COMSTAT(ctypes.Structure):
            _fields_ = [('flags', wintypes.DWORD), ('cbInQue', wintypes.DWORD), ('cbOutQue', wintypes.DWORD)]

        self._COMSTAT = COMSTAT
        self._DWORD = wintypes.DWORD
        self._handle = None
        name = port if port.startswith('\\\\.\\') else '\\\\.\\' + port
        handle = k32.CreateFileW(name, 0xC0000000, 0, None, 3, 0, None)     # read + write, existing
        if handle is None or handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self._handle = handle
        # reads return at once with what is there; writes give up after the timeout
        timeouts = (wintypes.DWORD * 5)(0xFFFFFFFF, 0, 0, 0, int(write_timeout * 1000))
        if not k32.SetCommTimeouts(handle, ctypes.byref(timeouts)):
            err = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(err)
        k32.EscapeCommFunction(handle, 5)       # DTR on; a refusal does not matter
        k32.EscapeCommFunction(handle, 3)       # RTS on

    def _fail(self):
        raise self._ctypes.WinError(self._ctypes.get_last_error())

    @property
    def in_waiting(self):
        errors = self._DWORD(0)
        stat = self._COMSTAT()
        if not self._k32.ClearCommError(self._handle, self._ctypes.byref(errors), self._ctypes.byref(stat)):
            self._fail()
        return int(stat.cbInQue)

    def read(self, size):
        buf = self._ctypes.create_string_buffer(max(int(size), 1))
        got = self._DWORD(0)
        if not self._k32.ReadFile(self._handle, buf, len(buf), self._ctypes.byref(got), None):
            self._fail()
        return buf.raw[:got.value]

    def write(self, data):
        data = bytes(data)
        done = self._DWORD(0)
        if not self._k32.WriteFile(self._handle, data, len(data), self._ctypes.byref(done), None):
            self._fail()
        return int(done.value)

    def close(self):
        if self._handle is not None:
            self._k32.CloseHandle(self._handle)
            self._handle = None


def open_port(serial, port, raw=False):
    """returns (port object, note for the log or None); raises SerialException / OSError"""
    if raw and IS_WINDOWS:
        return RawWinPort(port), 'opened in the plain way'
    try:
        return serial.Serial(port, 115200, timeout=0, write_timeout=1.0), None
    except serial.SerialException as e:
        # pyserial's words when Windows could not apply baud rate and line settings
        if not IS_WINDOWS or 'configure port' not in str(e):
            raise
        try:
            return RawWinPort(port), 'the port refused its settings (%s); opened in the plain way' % (str(e)[-60:],)
        except OSError:
            raise e
