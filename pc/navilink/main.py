"""
NaviLink - PC side

Sends to a Navigon running NaviLink (over the USB cable, where the Navigon
appears as a serial port):
  - what is playing in the browser: cover, title, artist, album
  - the PC's temperatures and load, and its clock
  - for the menu of the Navigon (since 1.3): the Discord voice channel,
    a mixer for the volume of the PC's programs, the weather, the date
and lets the Navigon's touch buttons work the player and the volume.

  python -m navilink                 normal use (in the folder with NaviLink.pyw)
  python -m navilink --demo          made-up values and music, to test the link
  python -m navilink --list-sensors
  python -m navilink --help

Needs Python 3.7 or newer and the "pyserial" package.
What is playing comes from the browser extension WebNowPlaying: add a
"custom adapter" with port 6284 in its settings (see README.txt).
Temperatures come from LibreHardwareMonitor (its "Remote Web Server").
Without it the program still sends CPU load, memory use and the clock, and
the temperature and load of an NVIDIA graphics card.

While it waits for the Navigon, the program watches the USB devices that
Windows knows and writes every change to navilink_pc_log.txt, so that the
log shows what Windows saw when the Navigon was plugged in.

This file starts the program (main, main_loop); each feature is in a file
of its own in this package (see __init__.py). All their names can also be
used from here: navilink.main.<name>.
"""

import argparse
import base64
import collections
import colorsys
import datetime
import hashlib
import itertools
import json
import math
import os
import random
import re
import select
import socket
import struct
import subprocess
import sys
import threading
import time
import unicodedata
import zlib

# every part, also as navilink.main.<name> (the app, the installer and the tests use them so)
from .common import *  # noqa: F401,F403
from .stats import *  # noqa: F401,F403
from .keys import *  # noqa: F401,F403
from .pictures import *  # noqa: F401,F403
from .webnowplaying import *  # noqa: F401,F403
from .music import *  # noqa: F401,F403
from .weather import *  # noqa: F401,F403
from .discord import *  # noqa: F401,F403
from .mixer import *  # noqa: F401,F403
from .power import *  # noqa: F401,F403
from .hub import *  # noqa: F401,F403
from .gamemode import *  # noqa: F401,F403
from .messages import *  # noqa: F401,F403
from .obs import *  # noqa: F401,F403
from .lyrics import *  # noqa: F401,F403
from .tarkov import *  # noqa: F401,F403
from .taskman import *  # noqa: F401,F403
from .buttons import *  # noqa: F401,F403
from .panels import *  # noqa: F401,F403
from .usb import *  # noqa: F401,F403
from .link import *  # noqa: F401,F403

from .common import HERE, IS_WINDOWS, Output, SETTINGS_NAME, STOP, VERSION
from .stats import Collector, DEFAULT_LHM_URL, list_sensors
from .keys import KeySender
from .webnowplaying import WNP_PORT, WnpServer
from .music import ComboMusic, DemoMusic, Media, NoMusic, WindowsMedia
from .panels import make_panels
from .usb import Finder, load_pyserial, make_watch, open_port, report_memory, report_setup_log
from .link import Link


def disable_quick_edit():
    """a click into the console window must not freeze the program"""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        k32.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        handle = k32.GetStdHandle(-10)                  # standard input
        mode = ctypes.c_uint32(0)
        if handle and k32.GetConsoleMode(handle, ctypes.byref(mode)):
            k32.SetConsoleMode(handle, (mode.value & ~0x0040) | 0x0080)
    except Exception:
        pass


def main_loop(out, serial, args, collector, keys, watch=None, media=None, panels=None):
    started = time.time()
    finder = Finder(out, serial, watch)
    last_open_error = None
    announced_wait = False
    told_to_stay = False
    quiet = False               # the last connection broke at once: say less
    last_reason = None
    while True:
        if args.max_seconds is not None and time.time() - started >= args.max_seconds:
            return 0
        if STOP.is_set():
            return 0
        if not args.port and not announced_wait:
            announced_wait = True
            quiet = False
            out.state('navigon', 'waiting')
            out.event('Waiting for the Navigon: start NaviLink on it (Options > Manual), '
                      'then plug it into this PC.')
            if not told_to_stay:
                told_to_stay = True
                out.event('Leave this program running; it reports what Windows sees.' if out.gui else
                          'Leave this window open; it reports what Windows sees.')
        port = args.port or finder.find()
        if not port:
            out.status('Waiting for the Navigon ...')
            STOP.wait(1.0)
            continue
        try:
            ser, note = open_port(serial, port, args.raw_port)
        except (serial.SerialException, OSError, ValueError) as e:
            text = str(e)
            if text != last_open_error:
                last_open_error = text
                out.event('Port %s cannot be opened: %s' % (port, text))
                if 'denied' in text.lower() or 'PermissionError(13' in text:
                    out.event('  Another program may be using it (a second NaviLink window?).')
            STOP.wait(2.0)
            continue
        last_open_error = None
        if not quiet:
            out.event('Navigon found on %s%s. Sending data.' % (port, ' (%s)' % note if note else ''))
        out.state('navigon', 'port ' + port)
        link = Link(out, ser, port, collector, keys, args.max_seconds, finder.watch, media, panels)
        reason = None
        opened_at = time.time()
        try:
            reason = link.run(serial, started)
        except (serial.SerialException, OSError) as e:
            reason = str(e)
        finally:
            try:
                ser.close()
            except Exception:
                pass
        if reason in ('time', 'stopped'):
            out.state('navigon', 'stopped')
            return 0
        reason = (reason or 'unknown reason')[:150]
        # a connection that breaks at once, again and again, is reported once
        flop = not link.answered and time.time() - opened_at < 3.0
        if not (flop and quiet and reason == last_reason):
            out.event('Connection to the Navigon ended (%s). %d lines were sent.' % (reason, link.sent))
            if not link.answered and link.sent:
                out.event('  The Navigon never answered on this connection.')
        quiet = flop
        last_reason = reason
        finder.reset()
        announced_wait = False
        out.state('navigon', 'waiting')
        STOP.wait(1.5)


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog='python -m navilink' if sys.argv[0].endswith('__main__.py') else None,
        description='NaviLink %s, PC side: sends what is playing, temperatures and load to the '
                    'Navigon, and lets its buttons work the player and the volume.' % VERSION)
    p.add_argument('--port', help='serial port of the Navigon (default: found automatically), e.g. COM7')
    p.add_argument('--lhm-url', default=DEFAULT_LHM_URL, metavar='URL',
                   help='address of the LibreHardwareMonitor web server (default: %(default)s)')
    p.add_argument('--no-lhm', action='store_true', help='do not ask a sensor program')
    p.add_argument('--cpu-sensor', metavar='NAME', help='use the temperature sensor whose name contains NAME for the CPU')
    p.add_argument('--gpu-sensor', metavar='NAME', help='the same for the GPU')
    p.add_argument('--list-sensors', action='store_true', help='show the sensors that are offered, then stop')
    p.add_argument('--demo', action='store_true', help='send made-up values and music (to test the link)')
    p.add_argument('--music-port', type=int, default=WNP_PORT, metavar='N',
                   help='port on which the WebNowPlaying browser extension is expected '
                        '(default: %(default)s; enter the same number there as a custom adapter)')
    p.add_argument('--no-music', action='store_true', help='do not show what is playing')
    p.add_argument('--no-windows-media', action='store_true',
                   help='do not ask Windows what the browser plays (used only for sites WebNowPlaying cannot read)')
    p.add_argument('--font', default='Segoe UI', metavar='NAME',
                   help='font for title, artist and album (default: %(default)s)')
    p.add_argument('--no-discord', action='store_true', help='no Discord panel')
    p.add_argument('--no-buttons', action='store_true',
                   help='no buttons for the Buttons screen of the Navigon (navilink_buttons.txt)')
    p.add_argument('--buttons', metavar='FILE',
                   help='the buttons from this file instead of navilink_buttons.txt next to the program')
    p.add_argument('--no-mixer', action='store_true', help='no mixer')
    p.add_argument('--no-weather', action='store_true', help='no weather on the clock screen')
    p.add_argument('--city', metavar='NAME', help='town for the weather (default: weather_city in %s)' % SETTINGS_NAME)
    p.add_argument('--dry-run', action='store_true', help='show the keys from the Navigon without pressing them')
    p.add_argument('--no-log', action='store_true', help='do not write navilink_pc_log.txt')
    p.add_argument('--raw-port', action='store_true',
                   help='open the port without setting it up (only if the normal way fails)')
    p.add_argument('--speedtest', nargs='?', type=float, const=8.0, metavar='SECONDS',
                   help='measure how fast the cable is (8 seconds for each of 3 batch sizes), then stop')
    p.add_argument('--max-seconds', type=float, default=None, help=argparse.SUPPRESS)
    p.add_argument('--usb-file', default=None, help=argparse.SUPPRESS)
    p.add_argument('--setup-log', default=None, help=argparse.SUPPRESS)
    p.add_argument('--plain-text', action='store_true', help=argparse.SUPPRESS)
    p.add_argument('--plain-pictures', action='store_true', help=argparse.SUPPRESS)
    p.add_argument('--settings', default=None, help=argparse.SUPPRESS)
    p.add_argument('--discord-pipe', default=None, help=argparse.SUPPRESS)
    p.add_argument('--version', action='version', version='NaviLink PC ' + VERSION)
    return p.parse_args(argv)


def main(argv=None, make_output=None):
    """make_output(log_path) -> Output: the tray app passes its own"""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(errors='replace')
    except Exception:
        pass
    log_path = None if (args.no_log or args.list_sensors) else os.path.join(HERE, 'navilink_pc_log.txt')
    out = (make_output or Output)(log_path)
    try:
        if args.list_sensors:
            return list_sensors(out, args.lhm_url, args.cpu_sensor, args.gpu_sensor)

        out.event('NaviLink %s, PC side. Python %s on %s.%s' % (
            VERSION, sys.version.split()[0], sys.platform, '' if out.gui else ' Stop with Ctrl+C.'))
        if not out.gui:
            disable_quick_edit()
        serial = load_pyserial(out, allow_install=not out.gui)
        if serial is None:
            return 2
        out.event('Serial port package: pyserial %s.' % getattr(serial, '__version__', '?'))
        if args.speedtest is not None:
            from .speedtest import speed_test
            return speed_test(out, serial, args.port, max(1.0, args.speedtest), args.raw_port)
        collector = Collector(out, None if args.no_lhm else args.lhm_url,
                              args.cpu_sensor, args.gpu_sensor, demo=args.demo)
        if args.demo:
            out.event('Demo mode: the values are made up.')
        collector.start()
        if args.demo:
            music = DemoMusic()
        elif args.no_music or not 1 <= args.music_port <= 65535:
            music = NoMusic()
            out.event('Music: the display of what is playing is switched off.')
        else:
            music = WnpServer(out, args.music_port)
            if IS_WINDOWS and not args.no_windows_media:
                music = ComboMusic(music, WindowsMedia(out))
            music.start()
            out.event('Music: waiting for the WebNowPlaying browser extension (port %d of this PC).' %
                      args.music_port)
        media = Media(out, music, args.font, args.plain_text, args.plain_pictures)
        media.start()
        panels = make_panels(out, args, collector)
        panels.add_lyrics(Lyrics(out, music, demo_fetch if args.demo else lrclib_fetch,
                                 on_off(load_settings(out, args.settings).get('lyrics'), True)))
        panels.add_tarkov(DemoTarkov(out, args.settings) if args.demo else Tarkov(out, args.settings))
        panels.add_tasks(Tasks(out, DemoApps() if args.demo else None))
        panels.start_all()
        keys = KeySender(out, args.dry_run)
        watch = make_watch(out, args.usb_file)
        if not args.port:
            watch.look()
            out.note('USB watch: %s' % watch.describe())
        if IS_WINDOWS and not args.usb_file:
            # what Windows saw before this program ran, for the log
            report_memory(out, watch.api)
            report_setup_log(out)
        elif args.setup_log:
            report_setup_log(out, args.setup_log)
        try:
            return main_loop(out, serial, args, collector, keys, watch, media, panels)
        except KeyboardInterrupt:
            out.event('Stopped.')
            return 0
        finally:
            collector.stop()
            media.stop()
            panels.stop()
            if hasattr(music, 'stop'):
                music.stop()
    finally:
        out.close()

