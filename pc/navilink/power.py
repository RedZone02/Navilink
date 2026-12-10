"""
NaviLink PC - The Power screen: lock, sleep, restart, shut down (Power, power_mask, lock_pc).
"""

import re
import subprocess
import threading
import time

from .common import IS_WINDOWS, SETTINGS_NAME


def lock_pc():
    import ctypes
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError('Windows did not lock')


POWER_ACTIONS = ('lock', 'sleep', 'restart', 'shutdown')


def power_mask(text):
    """'lock, sleep, restart, shutdown' (the setting power_buttons) -> 1 + 2 + 4 + 8; 'off' -> 0"""
    text = (text or '').strip().lower()
    if text in ('', 'all', 'on', 'yes'):
        return 15
    mask = 0
    for word in re.split(r'[\s,;]+', text):
        word = {'shut': 'shutdown', 'shut-down': 'shutdown', 'reboot': 'restart'}.get(word, word)
        if word in POWER_ACTIONS:
            mask |= 1 << POWER_ACTIONS.index(word)
    return mask


class Power(object):
    """lock, sleep, restart and shut down from the Navigon"""

    def __init__(self, out, mask=15, runner=None):
        self.out = out
        self.mask = mask
        self.runner = runner or self._run_windows

    def command(self, name):
        if name not in POWER_ACTIONS:
            return
        if not (self.mask >> POWER_ACTIONS.index(name)) & 1:
            self.out.event('Power: "%s" from the Navigon refused (switched off in %s).' % (name, SETTINGS_NAME))
            return
        self.out.event('Power: %s, asked for on the Navigon.' % {'lock': 'locking', 'sleep': 'going to sleep',
                                                                   'restart': 'restarting in 5 seconds',
                                                                   'shutdown': 'shutting down in 5 seconds'}[name])
        threading.Thread(target=self._do, args=(name,), name='power', daemon=True).start()

    def _do(self, name):
        try:
            self.runner(name)
        except Exception as e:
            self.out.event('Power: %s did not work: %s' % (name, str(e)[:160] or repr(e)))

    @staticmethod
    def _run_windows(name):
        if not IS_WINDOWS:
            raise OSError('only on Windows')
        import ctypes
        if name == 'lock':
            lock_pc()
        elif name == 'sleep':
            # a moment for the Navigon to hear that it was done
            time.sleep(1.0)
            if not ctypes.windll.powrprof.SetSuspendState(0, 0, 0):
                raise OSError('Windows did not go to sleep (error %d)' % ctypes.GetLastError())
        else:
            flag = '/r' if name == 'restart' else '/s'
            subprocess.check_call(['shutdown', flag, '/t', '5', '/c', 'NaviLink: asked for on the Navigon'],
                                  creationflags=0x08000000)
