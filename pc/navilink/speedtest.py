"""
1.10: how fast the cable is.  python -m navilink --speedtest

The PC sends the Navigon colour pictures (random dots, like video at its
hardest) the way it sends covers: a batch of lines, then "how far are
you?", and the next batch only when the Navigon has answered. It counts
what the Navigon confirms. Three batch sizes are tried: the one NaviLink
uses (1.5 KB), and two bigger ones, to see how much of the time goes to
waiting for answers. Nothing new is needed on the Navigon.
"""

import os
import time

from .common import STOP
from .link import Link, PictureSender
from .pictures import cover_tile
from .usb import find_port, open_port

SCREEN_BYTES = 480 * 272 * 2        # one whole Navigon screen, 2 bytes a pixel
PHASES = (1500, 3000, 6000)         # bytes sent before asking the Navigon


class _NoStats(object):
    ct = gt = cl = gl = rm = None


class _NoCollector(object):
    def get(self):
        return _NoStats()


class _NoKeys(object):
    count = 0
    dry_run = True

    def send(self, name, count=True):
        return False


class TestPictures(object):
    """stands in for the music: its "cover" is a new picture of random dots each time one has arrived"""

    def __init__(self):
        self.size = 132
        self.number = 0
        self.cover = None
        self.text = None
        self.source = None
        self.new_picture()

    def new_picture(self):
        self.number += 1
        rows = [os.urandom(self.size * 2) for _ in range(self.size)]
        self.cover = cover_tile('speedtest %d' % self.number, self.size, rows, (0, 0, 0))

    def set_sizes(self, cover, width, height):
        if cover != self.size:
            self.size = cover
            self.new_picture()

    def state(self):
        return (0, 0)           # nothing playing; tells the Navigon that pictures come

    def failed(self):
        return []

    def key(self, name):
        return None

    def word(self):
        return 'speed test'


class CountingSender(PictureSender):
    """a PictureSender that counts: bytes on the wire, picture bytes confirmed, time spent waiting"""

    def __init__(self, out, pictures):
        PictureSender.__init__(self, out)
        self.pictures = pictures
        self.reset(PHASES[0])

    def reset(self, batch):
        self.BATCH = batch
        self.wire = 0               # bytes written
        self.confirmed = 0          # bytes of pictures the Navigon has confirmed (2 a pixel)
        self.pictures_done = 0
        self.asked_at = None
        self.waited = 0.0
        self.answers = 0
        self.again = 0
        self.job = None

    def step(self, now):
        data = PictureSender.step(self, now)
        if data:
            self.wire += len(data)
            if self.job is not None and self.job['waiting']:
                self.asked_at = now
        return data

    def answer(self, pic_id, count, flag, now):
        job = self.job
        before = self.count
        if job is not None and pic_id == job['id'] and job['waiting'] and self.asked_at is not None:
            self.waited += now - self.asked_at
            self.answers += 1
            self.asked_at = None
        if job is not None and pic_id == job['id'] and job['waiting'] and flag in (1, 2) and count == job['count']:
            done = job.get('confirmed', 0)          # lines of this picture the Navigon has confirmed
            self.confirmed += sum(len(data) for _, data in job['tile'].rows[done:count])
            job['confirmed'] = count
        PictureSender.answer(self, pic_id, count, flag, now)
        if self.count != before:
            self.pictures_done += 1
            self.pictures.new_picture()

    def _again(self, now, why):
        self.again += 1
        PictureSender._again(self, now, why)


def _kb(n):
    return n / 1024.0


def speed_test(out, serial, port=None, seconds=8.0, raw=False):
    """returns 0 when it measured, 1 when it could not"""
    if not port:
        out.event('Looking for the Navigon (start NaviLink on it, cable in) ...')
        until = time.time() + 30
        while not port and time.time() < until and not STOP.is_set():
            port = find_port(serial)
            if not port:
                time.sleep(1.0)
        if not port:
            out.event('No Navigon found. Is NaviLink running on it, with the cable in? (Or give --port COM7)')
            return 1
    try:
        ser, _ = open_port(serial, port, raw)
    except (OSError, serial.SerialException) as e:
        out.event('Port %s cannot be opened: %s' % (port, e))
        out.event('If the NaviLink app is running (tray icon), quit it first: only one program can use the port.')
        return 1
    pictures = TestPictures()
    link = Link(out, ser, port, _NoCollector(), _NoKeys(), media=pictures)
    sender = link.sender = CountingSender(out, pictures)
    try:
        out.event('Port %s open. Waiting for the Navigon to answer ...' % port)
        until = time.time() + 15
        while not (link.answering and sender.enabled):
            now = time.time()
            if now > until or STOP.is_set():
                out.event('The Navigon did not answer (or does not take pictures). Is NaviLink on its screen?')
                return 1
            reason, rest = link.step(serial, now)
            if reason:
                out.event('The link stopped: %s' % reason)
                return 1
            time.sleep(rest)
        out.event('Measuring, %d seconds for each of %d batch sizes. Leave the cable alone ...' % (
            seconds, len(PHASES)))
        results = []
        for batch in PHASES:
            sender.reset(batch)
            start = time.time()
            while not STOP.is_set():
                now = time.time()
                if now - start >= seconds:
                    break
                reason, rest = link.step(serial, now)
                if reason:
                    out.event('The link stopped: %s' % reason)
                    return 1
                if rest:
                    time.sleep(min(rest, 0.003))
            took = time.time() - start
            results.append((batch, took, sender.wire, sender.confirmed, sender.pictures_done,
                            sender.waited, sender.answers, sender.again))
        out.event('')
        out.event('Cable speed (PC to Navigon), %s:' % port)
        best = 0.0
        for batch, took, wire, confirmed, done, waited, answers, again in results:
            speed = confirmed / took
            best = max(best, speed)
            line = '  batches of %4d bytes: %6.1f KB/s of picture (%6.1f KB/s on the wire), %d pictures' % (
                batch, _kb(speed), _kb(wire / took), done)
            if answers:
                line += ', answer after %.0f ms on average' % (waited / answers * 1000)
            if again:
                line += ', %d sent again (lines lost)' % again
            out.event(line)
        out.event('')
        if best <= 0:
            out.event('Nothing got through. The log (navilink_pc_log.txt) may say why.')
            return 1
        out.event('Best: %.1f KB/s of picture. A whole screen (480 x 272) is %d KB:' % (
            _kb(best), SCREEN_BYTES // 1024))
        out.event('  %.2f screens a second as they are, about %.1f with compression that halves them,' % (
            best / SCREEN_BYTES, 2 * best / SCREEN_BYTES))
        out.event('  %.1f a second at half size (240 x 136).' % (4 * best / SCREEN_BYTES))
        return 0
    finally:
        try:
            ser.close()
        except Exception:
            pass
