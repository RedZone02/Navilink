"""
What the PC sends to the Navigon, byte for byte: a regression test for the
USB protocol, without a Navigon.

A fixed scenario (a Navigon of 1.5 says hello, confirms every picture, the
user opens the mixer, moves a slider, opens the buttons and turns the page)
is played against the real PC program with made-up sources (no music, the
demo mixer and weather, fixed temperatures, a fixed clock, and a fixed
seed for the numbers that are random on purpose). Everything the
PC writes to the port is compared with golden/wire.txt.

  python3 test_wire.py            check (prints the first differences)
  python3 test_wire.py --update   the PC's output has changed on purpose:
                                  write golden/wire.txt anew (then look at
                                  the diff of that file before keeping it)

The pictures are in it as they go over the wire (R lines, base64), so a
change in how a picture is drawn shows up too.

Then the golden file is played into the Navigon's own code (./screens, the
device program on a fake Windows CE, built by run_all.sh): it must read
every line, and confirm every picture as complete with a matching CRC
("A id rows 2"). So the golden file is checked against the device, not
only against the PC's earlier output.
"""
import difflib
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'pc'))
sys.path.insert(0, HERE)
from navilink import main as n   # noqa: E402
import test_modes as tm          # noqa: E402

GOLDEN = os.path.join(HERE, 'golden', 'wire.txt')
CLOCK = time.struct_time((2026, 11, 21, 14, 30, 5, 5, 325, 0))      # Saturday 21 Nov 2026, 14:30:05
HELLO = ('H NaviLink 1.5 np=1 cv=132 tw=240 th=70 ti=0 ci=0 md=0 ' +
         ' '.join('p%d=0' % i for i in range(1, 7)) + ' ' + ' '.join('a%d=0' % i for i in range(8)))
BUTTONS = ('Calculator | calc   | blue  | run calc.exe\n'
           'Lock       | lock   | red   | lock\n'
           'Next track | next   | green | keys next\n'
           'Sound      | volume | teal  | audio next\n'
           'Files      | folder |       | open C:\\Users\n'
           'Copy       | copy   | grey  | keys ctrl+c\n'
           'Paste      | paste  | grey  | keys ctrl+v\n'
           'Notes      | edit   | pink  | run notepad.exe\n'
           'Ninth      |        | purple| type hello\n')


class DemoMixer(n.DemoMixerBackend):
    """the demo mixer, with its programs in a fixed state"""


def scenario():
    """plays the scenario; returns everything the PC wrote, as text, with a marker before each step"""
    n.random.seed(2026)                 # picture numbers and the mixer's list number are random on purpose
    real_localtime = n.time.localtime
    n.time.localtime = lambda *a: CLOCK if not a else real_localtime(*a)
    n.DemoMixerBackend.current = None
    try:
        out = tm.Out()
        d = tempfile.mkdtemp()
        path = os.path.join(d, 'buttons.txt')
        with open(path, 'w') as f:
            f.write(BUTTONS)
        mixer = n.Mixer(out, DemoMixer)
        buttons = n.ButtonPanel(out, path, mixer, runner=lambda b: None)
        power = n.Power(out, n.power_mask('lock, sleep, restart, shutdown'), runner=lambda w: None)
        panels = n.Panels(out, n.DemoDiscord(), mixer, n.DemoWeather(), None, plain=True, buttons=buttons,
                          power=power)
        mixer.start()
        mixer.show(True)
        if not tm.wait_until(lambda: mixer.state is not None):
            raise RuntimeError('the demo mixer did not start')
        mixer.show(False)
        panels.update()
        media = n.Media(out, n.NoMusic(), plain_text=True, plain_pictures=True)
        media.update()
        port = tm.Port()
        link = n.Link(out, port, 'COMX', tm.Collector(), tm.Keys(), media=media, panels=panels)
        log = []
        clock = [100.0]

        total = {}                              # picture number -> its rows, from the I line

        def run(steps):
            for _ in range(steps):
                link.step(tm.FakeSerial, clock[0])
                written = port.data.decode('ascii')
                port.data = b''
                log.append(written)
                # answers as the Navigon does: "1" while rows are missing, "2" when the picture is complete
                for line in written.split('\n'):
                    w = line.split()
                    if line.startswith('I '):
                        total[w[1]] = int(w[6] if w[2] in ('p', 'a') else w[5])
                    elif line.startswith('Q '):
                        done = int(w[2]) >= total.get(w[1], 0)
                        link.handle('A %s %s %d' % (w[1], w[2], 2 if done else 1), clock[0])
                clock[0] += 0.1

        def navigon(line, steps=20):
            log.append('#### Navigon: %s\n' % line)
            link.handle(line, clock[0])
            run(steps)

        def settle():
            """lets the mixer thread catch up, then the PC redraws (as it does once a second)"""
            time.sleep(0.4)
            panels.update()
            run(10)

        navigon(HELLO, 80)
        navigon('M 3')                          # the mixer
        settle()
        number = mixer.state[0]
        navigon('C mx %d 1 5' % number)         # the first program's slider to 5
        settle()
        navigon('M 6')                          # the buttons
        navigon('C bp 1')                       # page 2
        settle()
        mixer.stop()
        return ''.join(log)
    finally:
        n.time.localtime = real_localtime


def device_check(wire):
    """plays what the PC sent into the Navigon's code; returns a list of problems (None: no ./screens here)"""
    screens = os.path.join(HERE, 'screens')
    if not os.path.isfile(screens):
        return None
    views = {'M %d' % v: '#view %d' % v for v in range(9)}
    script = ['#connected 1']
    pictures = []
    for line in wire.split('\n'):
        if line.startswith('#### Navigon: '):
            said = line[len('#### Navigon: '):]
            script.append(views.get(said, '# ' + said))
            script.append('#tick 20')
            continue
        if not line:
            continue
        script.append(line)
        w = line.split()
        if line.startswith('I '):
            total = w[6] if w[2] in ('p', 'a') else w[5]
        elif line.startswith('Q '):
            # the Navigon answers each check; the last one of a picture must say "complete" (2)
            pictures.append(w[1])
            script.append('#expect A %s %s %s' % (w[1], w[2], '2' if w[2] == total else '1'))
    script += ['#tick 100', '#state']
    work = tempfile.mkdtemp()
    path = os.path.join(work, 'wire_script.txt')
    with open(path, 'w') as f:
        f.write('\n'.join(script) + '\n')
    r = subprocess.run([screens, path, work], capture_output=True, text=True, timeout=60)
    problems = [l for l in r.stdout.splitlines() if l.startswith(('FAIL', 'unknown'))]
    m = re.search(r'rxbad (\d+)', r.stdout)
    if not m:
        problems.append('the Navigon program did not report its state')
    elif m.group(1) != '0':
        problems.append('the Navigon could not read %s line(s)' % m.group(1))
    if not pictures:
        problems.append('no pictures in the scenario')
    return problems


def main():
    got = scenario()
    if '--update' in sys.argv:
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with open(GOLDEN, 'w', newline='\n') as f:
            f.write(got)
        print('written: %s (%d lines)' % (GOLDEN, got.count('\n')))
        return 0
    try:
        with open(GOLDEN, 'r', newline='') as f:
            want = f.read()
    except OSError:
        print('FAILED: %s is missing (python3 test_wire.py --update makes it)' % GOLDEN)
        return 1
    if got == want:
        problems = device_check(want)
        if problems:
            for p in problems[:10]:
                print(p[:200])
            print('FAILED: the Navigon does not accept golden/wire.txt')
            return 1
        print('ok (%d lines, %d bytes, as golden/wire.txt%s)' % (
            got.count('\n'), len(got), '' if problems is None else
            '; the Navigon reads it all and confirms all %d pictures' %
            len({l.split()[1] for l in want.split('\n') if l.startswith('I ')})))
        return 0
    diff = list(difflib.unified_diff(want.splitlines(), got.splitlines(), 'golden/wire.txt', 'now', n=1,
                                     lineterm=''))
    for line in diff[:40]:
        print(line[:160])
    if len(diff) > 40:
        print('... %d more lines of differences' % (len(diff) - 40))
    print('FAILED: what the PC sends has changed. If that is meant: python3 test_wire.py --update')
    return 1


if __name__ == '__main__':
    sys.exit(main())
