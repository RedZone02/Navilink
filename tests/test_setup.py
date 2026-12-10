"""
The installer (pc/navilink/setupwizard.py) on Linux, under a virtual display:
the steps of installing and removing on folders made up for the test, and
the wizard clicked through page by page (with pictures).
  xvfb-run python3 test_setup.py OUTDIR
"""
import os
import queue
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(TOP, 'pc'))
from navilink import setupwizard as st   # noqa: E402
from navilink import app as tray         # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
fails = []


def check(ok, what):
    print('%s %s' % ('  ok  ' if ok else '  FAIL', what))
    if not ok:
        fails.append(what)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb' if isinstance(data, bytes) else 'w') as f:
        f.write(data)


def read(path):
    with open(path, 'rb') as f:
        return f.read()


real_navigon = None
for p in (os.path.join(TOP, 'navigon', 'ManualReader.exe'),):
    if os.path.isfile(p):
        real_navigon = p
check(real_navigon is not None, 'the Navigon program is there')

work = tempfile.mkdtemp(prefix='nlsetup')
payload = os.path.join(work, 'payload')
write(os.path.join(payload, 'NaviLink.exe'), b'MZ navilink app v2')
write(os.path.join(payload, 'navilink.ico'), b'ico')
write(os.path.join(payload, 'README.txt'), 'readme')
os.makedirs(os.path.join(payload, 'navigon'))
shutil.copy(real_navigon, os.path.join(payload, 'navigon', 'ManualReader.exe'))
logs = []
log = lambda t, tag=None: logs.append(t)     # noqa: E731

# ---- pure parts
check(st.split_command('"C:\\Program Files\\Py\\pythonw.exe" "C:\\Nav Link\\pc\\NaviLink.pyw" --hidden') ==
      ['C:\\Program Files\\Py\\pythonw.exe', 'C:\\Nav Link\\pc\\NaviLink.pyw', '--hidden'], 'command line split')
old = os.path.join(work, 'old', 'pc')
write(os.path.join(old, 'navilink_settings.txt'), 'weather_city = Brasov\n')
write(os.path.join(old, 'navilink_buttons.txt'), 'Calc | calc | blue | run calc.exe\n')
write(os.path.join(old, 'navilink_discord_token.json'), '{}')
write(os.path.join(old, 'navilink_pc_log.txt'), 'log')
write(os.path.join(old, 'NaviLink.pyw'), '')
check(st.old_folders('"python" "%s" --hidden' % os.path.join(old, 'NaviLink.pyw'), None) == [old],
      'the older NaviLink found from "Start with Windows"')
check(st.old_folders('', os.path.join(old, 'dist', 'NaviLink-Setup.exe')) == [old] and
      st.old_folders('', os.path.join(old, 'NaviLink-Setup.exe')) == [old],
      'and from where the installer was made')
check(st.old_folders('', None) == [], 'none when there is none')

us = st.usb_state
dev = lambda i, status='OK', problem='', service='usbser': {   # noqa: E731
    'id': i, 'name': '', 'class': '', 'status': status, 'problem': problem, 'hwids': [], 'compat': [],
    'location': '', 'service': service}
check(us([], 'COM5') == ('ready', 'COM5'), 'driver: port found = working')
check(us([dev('USB\\VID_045E&PID_0079\\NAVILINK0001')], None) == ('ready', ''), 'driver: device OK = working')
check(us([dev('USB\\VID_045E&PID_0079\\5&1', 'Error', '28', '')], None) == ('driver', ''), 'driver: code 28')
check(us([dev('USB\\VID_045E&PID_0079\\5&1', 'Error', '10')], None) == ('problem', '10'), 'driver: other problem')
check(us([dev('USB\\VID_045E&PID_FFFF\\5&1')], None) == ('drive', ''), 'driver: plugged in as a drive')
check(us([dev('USB\\VID_1234&PID_0001\\1')], None) == ('none', ''), 'driver: no Navigon')

# ---- installing
target = os.path.join(work, 'Programs', 'NaviLink')
st.install(payload, target, {'old_folders': [old]}, log, system=False)
check(read(os.path.join(target, 'NaviLink.exe')) == b'MZ navilink app v2' and
      os.path.isfile(os.path.join(target, 'navigon', 'ManualReader.exe')), 'installed')
check(open(os.path.join(target, 'navilink_settings.txt')).read() == 'weather_city = Brasov\n' and
      os.path.isfile(os.path.join(target, 'navilink_discord_token.json')) and
      not os.path.exists(os.path.join(target, 'navilink_pc_log.txt')), 'settings, buttons, token brought along')
write(os.path.join(target, 'navilink_settings.txt'), 'weather_city = Cluj\n')
write(os.path.join(payload, 'NaviLink.exe'), b'MZ navilink app v3')
st.install(payload, target, {'old_folders': [old]}, log, system=False)
check(read(os.path.join(target, 'NaviLink.exe')) == b'MZ navilink app v3' and
      open(os.path.join(target, 'navilink_settings.txt')).read() == 'weather_city = Cluj\n',
      'updating: the program replaced, the settings kept')

# ---- the Navigon drive
nav = os.path.join(work, 'E', 'ManualReader')
write(os.path.join(nav, 'ManualReader.exe'), b'MZ navigon original manual')
check(st.find_navigons([os.path.join(work, 'E'), os.path.join(work, 'F')]) == [nav], 'Navigon drive found')
check(st.navigon_state(nav) == 'original' and st.is_navilink(real_navigon), 'NaviLink told from the original')
src = os.path.join(payload, 'navigon', 'ManualReader.exe')
st.copy_to_navigon(src, nav, log)
check(read(os.path.join(nav, 'ManualReader_old.exe')) == b'MZ navigon original manual' and
      read(os.path.join(nav, 'ManualReader.exe')) == read(real_navigon), 'copied; the original kept as _old')
st.copy_to_navigon(src, nav, log)
check(read(os.path.join(nav, 'ManualReader_old.exe')) == b'MZ navigon original manual',
      'copying again keeps the original')
check(st.restore_navigon(nav, log) and read(os.path.join(nav, 'ManualReader.exe')) ==
      b'MZ navigon original manual' and not os.path.exists(os.path.join(nav, 'ManualReader_old.exe')),
      'the Navigon put back')

# ---- a running NaviLink is asked to quit (the real "only one copy" code of the app)
inbox = queue.Queue()
inst = tray.Instance(inbox)
claimed = inst.claim()
check(claimed and st.running(), 'a running NaviLink is noticed')


def app_side():
    what = inbox.get(timeout=5)
    if what == ('cmd', 'quit'):
        inst.release()
threading.Thread(target=app_side, daemon=True).start()
t0 = time.time()
check(st.stop_running(wait=5) and not st.running(), 'asked to quit, it quits (%.1f s)' % (time.time() - t0))

# ---- removing
st.uninstall(target, True, log, system=False)
check(not os.path.exists(os.path.join(target, 'NaviLink.exe')) and
      os.path.isfile(os.path.join(target, 'navilink_settings.txt')), 'removed, settings kept when asked')
st.install(payload, target, {}, log, system=False)
st.uninstall(target, False, log, system=False)
check(not os.path.exists(target) or not os.listdir(target), 'removed with the settings')

# ---- the wizard, page by page
from PIL import ImageGrab   # noqa: E402
target2 = os.path.join(work, 'Programs2', 'NaviLink')
nav2 = os.path.join(work, 'G', 'ManualReader')
write(os.path.join(nav2, 'ManualReader.exe'), b'MZ navigon original manual')
events = {}


def shot(w, name):
    w.root.update()
    r = w.root
    x, y, ww, hh = r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + ww, y + hh)).save(os.path.join(OUT, name))


def wait_for(w, cond, limit=10):
    end = time.time() + limit
    while time.time() < end:
        w.root.update()
        if cond():
            return True
        time.sleep(0.05)
    return False


w = st.Wizard(['--payload', payload, '--dir', target2, '--no-system', '--navigon', nav2, '--old', old,
               '--usb', 'driver'])
w.root.update()
shot(w, 'setup1-welcome.png')
events['old shown'] = bool(w.old)
w.do_install()
events['installed'] = wait_for(w, lambda: 'Done.' in w.lines)
shot(w, 'setup2-installing.png')
w.page_navigon()
events['found'] = wait_for(w, lambda: w.nv_folder == nav2)
shot(w, 'setup3-navigon.png')
w.do_copy()
wait_for(w, lambda: False, 0.5)
shot(w, 'setup3b-navigon-copied.png')
w.page_driver()
events['steps'] = wait_for(w, lambda: w.dr_steps.winfo_ismapped())
w.root.update()
shot(w, 'setup4-driver.png')
w.page_done()
w.root.update()
shot(w, 'setup5-done.png')
w.finish()
check(events['old shown'], 'wizard: says the older settings come along')
check(events['installed'] and os.path.isfile(os.path.join(target2, 'NaviLink.exe')) and
      os.path.isfile(os.path.join(target2, 'navilink_buttons.txt')), 'wizard: installs')
check(events['found'] and st.is_navilink(os.path.join(nav2, 'ManualReader.exe')) and
      os.path.isfile(os.path.join(nav2, 'ManualReader_old.exe')), 'wizard: finds the Navigon and copies to it')
check(events['steps'], 'wizard: the driver steps are shown when the driver is missing')

u = st.Wizard(['--uninstall', '--dir', target2, '--no-system', '--navigon', nav2])
u.root.update()
shot(u, 'setup6-remove.png')
u.v_keep.set(0)
u.do_remove()
done = wait_for(u, lambda: 'Done.' in u.lines)
shot(u, 'setup7-removed.png')
u.close()
check(done and not os.path.exists(os.path.join(target2, 'NaviLink.exe')) and
      not os.path.exists(os.path.join(target2, 'navilink_settings.txt')), 'wizard: removes')
check(read(os.path.join(nav2, 'ManualReader.exe')) == b'MZ navigon original manual', 'wizard: Navigon put back')

# ---- the helpers NaviLink-Setup.exe (NSIS) calls, as it calls them: a separate Python
import subprocess   # noqa: E402
SETUP = os.path.join(TOP, 'pc', 'NaviLink.pyw')      # the installer calls its steps through it


def helper(*args, timeout=30):
    r = subprocess.run([sys.executable, SETUP] + list(args), capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


rc, text = helper('--stop')
check(rc == 0 and 'not running' in text, '--stop with nothing running: 0')
inbox2 = queue.Queue()
inst2 = tray.Instance(inbox2)
inst2.claim()
threading.Thread(target=lambda: inbox2.get(timeout=10) == ('cmd', 'quit') and inst2.release(), daemon=True).start()
rc, text = helper('--stop')
check(rc == 0 and not st.running(), '--stop: a running NaviLink quits, then 0')
old_app = socket.socket()           # an older NaviLink: has the port, does not quit when asked
old_app.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
old_app.bind(('127.0.0.1', st.INSTANCE_PORT))
old_app.listen(4)
stop_old = threading.Event()


def old_side():
    old_app.settimeout(0.5)
    while not stop_old.is_set():
        try:
            c, _ = old_app.accept()
            c.close()
        except OSError:
            pass
threading.Thread(target=old_side, daemon=True).start()
rc, text = helper('--stop')
stop_old.set()
old_app.close()
check(rc == 1 and 'still running' in text, '--stop: an older NaviLink that does not quit: 1 (the installer asks)')
dest = os.path.join(work, 'dest')
os.makedirs(dest)
rc, text = helper('--bring-settings', dest)
check(rc == 0 and os.listdir(dest) == [], '--bring-settings with no older NaviLink: nothing, 0')
nav3 = os.path.join(work, 'H', 'ManualReader')
write(os.path.join(nav3, 'ManualReader.exe'), b'MZ navigon original manual')
st.copy_to_navigon(src, nav3, log)
rc, text = helper('--restore-navigon', '--navigon', nav3, '--yes')
check(rc == 0 and read(os.path.join(nav3, 'ManualReader.exe')) == b'MZ navigon original manual',
      '--restore-navigon puts the Navigon back')
rc, text = helper('--restore-navigon', '--navigon', os.path.join(work, 'nothing'))
check(rc == 0, '--restore-navigon without a Navigon: nothing, 0')

# ---- the window after NaviLink-Setup.exe: the Navigon, the driver, done
inst_dir = os.path.join(work, 'Installed')
write(os.path.join(inst_dir, 'NaviLink.pyw'), '')
os.makedirs(os.path.join(inst_dir, 'navigon'))
shutil.copy(real_navigon, os.path.join(inst_dir, 'navigon', 'ManualReader.exe'))
nav4 = os.path.join(work, 'J', 'ManualReader')
write(os.path.join(nav4, 'ManualReader.exe'), b'MZ navigon original manual')
a = st.Wizard(['--after-install', '--dir', inst_dir, '--no-system', '--navigon', nav4, '--usb', 'ready'])
found = wait_for(a, lambda: a.nv_folder == nav4)
shot(a, 'after1-navigon.png')
a.do_copy()
a.page_driver()
ready = wait_for(a, lambda: a.dr_text.cget('text').startswith('Working'))
shot(a, 'after2-driver-ok.png')
a.page_done()
a.root.update()
check(st.start_command(inst_dir) and st.start_command(inst_dir)[-1] == os.path.join(inst_dir, 'NaviLink.pyw'),
      'NaviLink is started with Python and NaviLink.pyw')
a.finish()
check(found and st.is_navilink(os.path.join(nav4, 'ManualReader.exe')), 'after install: copies to the Navigon')
check(ready, 'after install: the driver page turns green when it works')

shutil.rmtree(work, ignore_errors=True)
print('FAILED' if fails else 'ok')
sys.exit(1 if fails else 0)
