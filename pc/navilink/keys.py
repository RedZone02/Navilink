"""
NaviLink PC - Pressing keys on the PC: media keys for the Navigon's player (KeySender), and key
combinations and typed text for the buttons (parse_keys, press_keys, type_text).
"""

import time

from .common import IS_WINDOWS


# --------------------------------------------------------------------------
# Keys
# --------------------------------------------------------------------------

VK = {
    'mute': 0xAD,
    'vdn': 0xAE,
    'vup': 0xAF,
    'next': 0xB0,
    'prev': 0xB1,
    'play': 0xB3,
}


class KeySender(object):
    def __init__(self, out, dry_run=False):
        self.out = out
        self.dry_run = dry_run
        self.count = 0
        self.warned = False

    def send(self, name, count=True):
        """presses the key; returns True when it was done"""
        if name not in VK:
            return False
        if count:
            self.count += 1
        if self.dry_run:
            return True
        if IS_WINDOWS:
            try:
                import ctypes
                user32 = ctypes.windll.user32
                vk = VK[name]
                user32.keybd_event(vk, 0, 0x0001, 0)            # extended key, down
                user32.keybd_event(vk, 0, 0x0001 | 0x0002, 0)   # up
                return True
            except Exception as e:
                if not self.warned:
                    self.warned = True
                    self.out.event('Could not press a key: %r' % (e,))
                return False
        if not self.warned:
            self.warned = True
            self.out.event('Keys are only pressed on Windows; on this system they are just shown.')
        return False

# keys by name: (virtual key code, extended key)
KEY_CODES = {
    'ctrl': (0x11, False), 'control': (0x11, False), 'shift': (0x10, False), 'alt': (0x12, False),
    'win': (0x5B, True), 'windows': (0x5B, True),
    'enter': (0x0D, False), 'return': (0x0D, False), 'esc': (0x1B, False), 'escape': (0x1B, False),
    'tab': (0x09, False), 'space': (0x20, False), 'backspace': (0x08, False),
    'delete': (0x2E, True), 'del': (0x2E, True), 'insert': (0x2D, True), 'ins': (0x2D, True),
    'home': (0x24, True), 'end': (0x23, True), 'pageup': (0x21, True), 'pgup': (0x21, True),
    'pagedown': (0x22, True), 'pgdn': (0x22, True),
    'up': (0x26, True), 'down': (0x28, True), 'left': (0x25, True), 'right': (0x27, True),
    'printscreen': (0x2C, True), 'prtsc': (0x2C, True), 'capslock': (0x14, False),
    'play': (0xB3, True), 'playpause': (0xB3, True), 'next': (0xB0, True), 'prev': (0xB1, True),
    'previous': (0xB1, True), 'stop': (0xB2, True), 'mute': (0xAD, True), 'volumedown': (0xAE, True),
    'volumeup': (0xAF, True),
    'plus': (0xBB, False), 'minus': (0xBD, False), 'comma': (0xBC, False), 'period': (0xBE, False),
    '-': (0xBD, False), '=': (0xBB, False), ',': (0xBC, False), '.': (0xBE, False), '/': (0xBF, False),
    ';': (0xBA, False), "'": (0xDE, False), '[': (0xDB, False), ']': (0xDD, False), '\\': (0xDC, False),
    '`': (0xC0, False),
}
for _i in range(26):
    KEY_CODES[chr(ord('a') + _i)] = (0x41 + _i, False)
for _i in range(10):
    KEY_CODES[str(_i)] = (0x30 + _i, False)
for _i in range(1, 25):
    KEY_CODES['f%d' % _i] = (0x6F + _i, False)
MODIFIER_CODES = (0x11, 0x10, 0x12, 0x5B)


def parse_keys(text):
    """'ctrl+shift+esc win+d' -> [[(vk, ext), ...], ...]; raises ValueError with a readable reason"""
    combos = []
    for part in text.replace(',', ' ').split():
        combo = []
        for name in part.lower().split('+'):
            name = name.strip()
            if not name:
                raise ValueError('"%s": a "+" with nothing next to it (the key itself is called "plus")' % part)
            if name not in KEY_CODES:
                raise ValueError('"%s" is not a key NaviLink knows' % name)
            combo.append(KEY_CODES[name])
        combos.append(combo)
    if not combos:
        raise ValueError('no keys given')
    return combos


def press_keys(combos):
    """presses each combination (keys down in order, up in reverse)"""
    import ctypes
    user32 = ctypes.windll.user32
    for combo in combos:
        for vk, ext in combo:
            user32.keybd_event(vk, 0, 0x0001 if ext else 0, 0)
        time.sleep(0.02)
        for vk, ext in reversed(combo):
            user32.keybd_event(vk, 0, (0x0001 if ext else 0) | 0x0002, 0)
        time.sleep(0.03)


def type_text(text):
    """types text as if from the keyboard (any language: Unicode)"""
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                    ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):     # the largest part of the union: sets its size
        _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                    ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

    class UNION(ctypes.Union):
        _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [('type', wintypes.DWORD), ('u', UNION)]

    user32 = ctypes.windll.user32
    units = text.encode('utf-16-le')
    for i in range(0, len(units), 2):
        code = units[i] | (units[i + 1] << 8)
        if code == 10:
            press_keys([[KEY_CODES['enter']]])
            continue
        if code == 13:
            continue
        pair = (INPUT * 2)()
        for k, flags in enumerate((0x0004, 0x0004 | 0x0002)):      # KEYEVENTF_UNICODE, + KEYUP
            pair[k].type = 1
            pair[k].u.ki = KEYBDINPUT(0, code, flags, 0, 0)
        user32.SendInput(2, pair, ctypes.sizeof(INPUT))
        time.sleep(0.005)
