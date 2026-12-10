"""
NaviLink PC - What is playing, and the music screen: Windows' media controls (WindowsMedia), the
browser (through WebNowPlaying), the demo, and Media, which turns it into pictures.
"""

import collections
import re
import threading
import time
import zlib

from .common import IS_WINDOWS
from .pictures import (
    BuiltinText, GdiPlus, GdiText, clean_text, cover_from, cover_tile, no_cover_tile, png_decode,
    png_encode, text_picture, text_tile)
from .webnowplaying import WNP_PAUSED, WNP_PLAYING, WNP_SET_STATE, WNP_SKIP_NEXT, WNP_SKIP_PREVIOUS


class DemoMusic(object):
    """made-up tracks, to try the display without a browser (--demo)"""

    TRACKS = (('Lantern Street', 'Northern Signal', 'Quiet Hours', (0x8E, 0x24, 0x30), (0xF2, 0xB5, 0x6B)),
              ('Paper Boats on the River of a Very Long Title', 'The Tin Roofs', '', (0x1D, 0x6F, 0x8F), (0xE8, 0xF1, 0xD2)),
              ('Green Light', 'Hollow Pines', 'Field Notes, Vol. 2', (0x3C, 0x7A, 0x2C), (0xF4, 0xE2, 0x7A)))

    def __init__(self):
        self.changed = threading.Event()
        self.version = 0
        self.index = 0
        self.playing = True
        self.since = time.time()
        self.pictures = {}
        self.summary = {'connected': True, 'player': None}
        self._publish()

    def _picture(self, index):
        if index not in self.pictures:
            _, _, _, back, front = self.TRACKS[index]
            size = 96
            rows = []
            for y in range(size):
                row = bytearray()
                for x in range(size):
                    inside = (x - size // 2) ** 2 + (y - size * 5 // 9) ** 2 < (size // 4) ** 2 and y < size * 5 // 9
                    stripe = y > size * 5 // 9 and (y // 5) % 2 == 0 and abs(x - size // 2) < (size - y) * 2 // 3
                    shade = 60 + (160 * (size - y)) // size
                    colour = front if (inside or stripe) else tuple(c * shade // 255 for c in back)
                    row += bytes(colour)
                rows.append(bytes(row))
            self.pictures[index] = png_encode(size, size, b''.join(rows))
        return self.pictures[index]

    def _publish(self):
        title, artist, album, _, _ = self.TRACKS[self.index]
        self.summary = {'connected': True, 'player': {
            'key': (0, 1), 'name': 'demo', 'title': title, 'artist': artist, 'album': album,
            'state': WNP_PLAYING if self.playing else WNP_PAUSED, 'can_play': True,
            'can_previous': self.index > 0, 'can_next': True, 'png': self._picture(self.index)}}
        self.version += 1
        self.changed.set()

    def timeline(self):
        """2.4: (seconds in, length, when, playing): the demo's tracks are 20 seconds long"""
        return (0.0, 20.0, self.since, True) if self.playing else (min(20.0, time.time() - self.since), 20.0,
                                                                     time.time(), False)

    def tick(self):
        """a new track every 20 seconds while "playing" """
        if self.playing and time.time() - self.since >= 20.0:
            self.act(None, WNP_SKIP_NEXT)

    def act(self, player, action, value=0):
        if action == WNP_SET_STATE:
            self.playing = value == WNP_PLAYING
        elif action == WNP_SKIP_NEXT:
            self.index = (self.index + 1) % len(self.TRACKS)
            self.since = time.time()
        elif action == WNP_SKIP_PREVIOUS:
            self.index = max(self.index - 1, 0)
            self.since = time.time()
        self._publish()


class NoMusic(object):
    """stands in for WebNowPlaying when it is switched off"""

    def __init__(self):
        self.changed = threading.Event()
        self.version = 0
        self.summary = {'connected': False, 'player': None, 'off': True}

    def act(self, player, action, value=0):
        pass


# --------------------------------------------------------------------------
# Windows media controls: a second source for what is playing
#
# Some sites (YouTube Music for one) are not read by the WebNowPlaying
# extension: it sends an empty player. Chromium browsers still tell Windows
# what is playing (the volume flyout, media keys), so this asks Windows.
# It is only used when WebNowPlaying has nothing to show, or its player is
# not playing while the one in Windows is.
# Needs: py -m pip install winrt-runtime winrt-Windows.Foundation
#        winrt-Windows.Foundation.Collections winrt-Windows.Media.Control
#        winrt-Windows.Storage.Streams
# --------------------------------------------------------------------------

WIN_KEY = ('windows', 0)
WIN_BROWSERS = ('vivaldi', 'chrome', 'msedge', 'edge', 'firefox', 'brave', 'opera')
# 1.9: names for the apps that tell Windows what they play (their "app user model ID" contains these)
WIN_APP_NAMES = (('youtube-music', 'YouTube Music'), ('youtubemusic', 'YouTube Music'),
                 ('cinhimbnkkaeohfgghhklpknlkffjgod', 'YouTube Music'),    # its web app, installed from the browser
                 ('spotify', 'Spotify'), ('applemusic', 'Apple Music'), ('itunes', 'iTunes'),
                 ('tidal', 'TIDAL'), ('deezer', 'Deezer'), ('amazonmusic', 'Amazon Music'), ('foobar2000', 'foobar2000'),
                 ('musicbee', 'MusicBee'), ('aimp', 'AIMP'), ('vlc', 'VLC'), ('zunemusic', 'Media Player'),
                 ('mediaplayer', 'Media Player'), ('wmplayer', 'Windows Media Player'), ('vivaldi', 'Vivaldi'),
                 ('msedge', 'Edge'), ('edge', 'Edge'), ('chrome', 'Chrome'), ('firefox', 'Firefox'),
                 ('brave', 'Brave'), ('opera', 'Opera'))
WIN_PACKAGES = ('winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections '
                'winrt-Windows.Media.Control winrt-Windows.Storage.Streams')
WIN_STATUS_PLAYING = 4          # GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
WIN_MAX_COVER = 8 * 1024 * 1024


def app_label(aumid):
    """a readable name for the app behind a Windows media session, from its app user model ID
    (e.g. "com.github.th-ch.youtube-music" -> "YouTube Music", "Spotify.exe" -> "Spotify")"""
    low = (aumid or '').lower()
    for part, name in WIN_APP_NAMES:
        if part in low:
            return name
    word = re.split(r'[!\\/]', aumid or '')[-1] if aumid else ''
    word = re.sub(r'\.exe$', '', word, flags=re.I)
    parts = [p for p in word.split('.') if p and p.lower() not in ('com', 'org', 'net', 'github', 'app', 'exe')]
    return (parts[-1] if parts else word) or 'an app'


def pick_session(sessions, current, status_of, id_of):
    """the session to show: a playing one (the one Windows itself shows, if it plays, else the first
    playing one), else the one Windows shows, else the first; and whether it plays"""
    sessions = list(sessions)
    if not sessions:
        return None, False
    playing = [x for x in sessions if status_of(x) == WIN_STATUS_PLAYING]
    cur_id = id_of(current) if current is not None else None
    for x in playing:
        if cur_id is not None and id_of(x) == cur_id:
            return x, True
    if playing:
        return playing[0], True
    for x in sessions:
        if cur_id is not None and id_of(x) == cur_id:
            return x, False
    return sessions[0], False


class WindowsMedia(threading.Thread):
    """what an app tells Windows it is playing (title, artist, album, cover) and the buttons for it:
    a browser, the YouTube Music or Spotify app, a media player ... (1.9: any app, not only browsers)"""

    def __init__(self, out, interval=1.0):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.interval = interval
        self.changed = threading.Event()        # replaced by the one of ComboMusic
        self.failed = collections.deque()       # replaced by the one of the WebNowPlaying server
        self.version = 0
        self.player = None                      # replaced as a whole
        self.stop_flag = False
        self.loop = None
        self.session = None
        self._sig = None
        self._cover = None
        self._cover_key = None
        self._cover_tries = 0
        self._noted = set()

    def stop(self):
        self.stop_flag = True

    def _once(self, key, text, event=False):
        if key not in self._noted:
            self._noted.add(key)
            (self.out.event if event else self.out.note)(text)

    def run(self):
        try:
            import asyncio
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
            from winrt.windows.storage.streams import Buffer, DataReader, InputStreamOptions
        except Exception as e:
            self._once('import', 'Music: Windows media controls are not available (%s). Without them the music '
                                 'screen shows only what WebNowPlaying reads: not YouTube Music, Spotify or other '
                                 'apps. The NaviLink window offers to install them (or: py -m pip install %s)'
                       % (str(e)[:80], WIN_PACKAGES), event=True)
            return
        self._asyncio = asyncio
        self._streams = (Buffer, DataReader, InputStreamOptions)
        try:
            asyncio.run(self._main(Manager))
        except Exception as e:
            self._once('main', 'Music: Windows media controls stopped (%r).' % (e,), event=True)

    async def _main(self, Manager):
        self.loop = self._asyncio.get_running_loop()
        manager = await Manager.request_async()
        self._once('ready', 'Music: Windows media controls found (YouTube Music, Spotify, media players, '
                            'browsers); they are used when WebNowPlaying has nothing playing to show.', event=True)
        while not self.stop_flag:
            try:
                await self._poll(manager)
            except Exception as e:
                self._once('poll', 'music: Windows media controls: %r' % (e,))
            await self._asyncio.sleep(self.interval)

    async def _poll(self, manager):
        try:
            current = manager.get_current_session()
        except Exception:
            current = None
        best, best_playing = pick_session(
            manager.get_sessions(), current,
            lambda x: int(x.get_playback_info().playback_status),
            lambda x: x.source_app_user_model_id or '')
        self.session = best
        if best is None:
            self._publish(None)
            return
        props = await best.try_get_media_properties_async()
        title = props.title or ''
        artist = props.artist or ''
        album = props.album_title or ''
        if not (title or artist):
            self._publish(None)
            return
        key = (title, artist, album)
        if key != self._cover_key:
            self._cover_key, self._cover, self._cover_tries = key, None, 0
        if self._cover_tries < 5 and props.thumbnail is not None:
            # the picture of a new track often arrives a moment after its title
            self._cover_tries += 1
            try:
                data = await self._read(props.thumbnail)
            except Exception as e:
                data = None
                self._once('cover', 'music: Windows media controls: cover not read (%r)' % (e,))
            if data and data != self._cover:
                self._cover = data
        info = best.get_playback_info()
        controls = info.controls
        self._timeline = self._read_timeline(best, best_playing)
        app = app_label(best.source_app_user_model_id or '')
        if app != getattr(self, '_last_app', None):
            self._last_app = app
            self.out.note('music: Windows media: %s (%s)' % (app, best.source_app_user_model_id or '?'))
        self._publish({
            'key': WIN_KEY, 'name': app, 'title': title, 'artist': artist, 'album': album,
            'state': WNP_PLAYING if best_playing else WNP_PAUSED,
            'can_play': bool(controls.is_play_pause_toggle_enabled or controls.is_play_enabled),
            'can_previous': bool(controls.is_previous_enabled), 'can_next': bool(controls.is_next_enabled),
            'png': self._cover})

    @staticmethod
    def _read_timeline(session, playing):
        """2.4: (seconds in, length, when that was, playing) or None"""
        try:
            import datetime
            tl = session.get_timeline_properties()
            pos = tl.position.total_seconds()
            end = tl.end_time.total_seconds() - tl.start_time.total_seconds()
            upd = tl.last_updated_time
            age = 0.0
            if upd is not None and getattr(upd, 'tzinfo', None) is not None:
                age = (datetime.datetime.now(datetime.timezone.utc) - upd).total_seconds()
            if end <= 0:
                return None
            return pos, end, time.time() - max(0.0, min(age, end)), bool(playing)
        except Exception:
            return None

    def timeline(self):
        return getattr(self, '_timeline', None) if self.player is not None else None

    async def _read(self, thumbnail):
        Buffer, DataReader, InputStreamOptions = self._streams
        stream = await thumbnail.open_read_async()
        try:
            size = int(stream.size)
            if size <= 0 or size > WIN_MAX_COVER:
                return None
            buf = Buffer(size)
            await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
            data = bytearray(buf.length)
            DataReader.from_buffer(buf).read_bytes(data)
            return bytes(data)
        finally:
            stream.close()

    def _publish(self, player):
        old = self.player
        sig = None if player is None else tuple(sorted((k, v) for k, v in player.items() if k != 'png'))
        if sig == self._sig and (player is None or (old is not None and old['png'] is player['png']) or
                                 (old is not None and old['png'] == player['png'])):
            return
        if player is not None and old is not None and sig == self._sig:
            player['png'] = old['png']          # same bytes: keep the same object
        self._sig = sig
        self.player = player
        self.version += 1
        self.changed.set()

    def act(self, player, action, value=0):
        """press a button of the session in Windows; actions it cannot do are reported in self.failed"""
        loop, session = self.loop, self.session
        if loop is None or session is None:
            self.failed.append(action)
            return

        async def go():
            ok = False
            try:
                if action == WNP_SET_STATE:
                    ok = await (session.try_play_async() if value == WNP_PLAYING else session.try_pause_async())
                elif action == WNP_SKIP_NEXT:
                    ok = await session.try_skip_next_async()
                elif action == WNP_SKIP_PREVIOUS:
                    ok = await session.try_skip_previous_async()
            except Exception as e:
                self._once('act', 'music: Windows media controls: button failed (%r)' % (e,))
            if not ok:
                self.failed.append(action)

        self._asyncio.run_coroutine_threadsafe(go(), loop)


class ComboMusic(object):
    """
    WebNowPlaying first. The track from Windows is shown only when WebNowPlaying has
    no usable player (YouTube Music), or its player is not playing while the one in
    Windows is. A playing player of WebNowPlaying (YouTube) always wins.
    """

    def __init__(self, wnp, win):
        self.wnp = wnp
        self.win = win
        self.changed = threading.Event()
        wnp.changed = self.changed
        win.changed = self.changed
        self.failed = wnp.failed
        win.failed = wnp.failed

    @property
    def version(self):
        return self.wnp.version + self.win.version

    @property
    def summary(self):
        summary = self.wnp.summary
        win = self.win.player
        if win is None:
            return summary
        player = summary['player']
        if player is None or (player['state'] != WNP_PLAYING and win['state'] == WNP_PLAYING):
            summary = dict(summary)
            summary['player'] = win
            summary['connected'] = True
        return summary

    def timeline(self):
        """2.4: of the player shown"""
        player = self.summary['player']
        if player is not None and player.get('key') == WIN_KEY:
            return self.win.timeline()
        return self.wnp.timeline()

    def start(self):
        self.wnp.start()
        self.win.start()

    def stop(self):
        self.wnp.stop()
        self.win.stop()

    def act(self, player, action, value=0):
        if player is not None and player.get('key') == WIN_KEY:
            self.win.act(player, action, value)
        else:
            self.wnp.act(player, action, value)



class Media(threading.Thread):
    """prepares cover and text for the Navigon from what the music source reports"""

    def __init__(self, out, source, font=None, plain_text=False, plain_pictures=False):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.source = source
        self.font = font or 'Segoe UI'
        self.plain_text = plain_text            # do not use Windows for drawing text
        self.plain_pictures = plain_pictures    # ... nor for reading pictures
        self.stop_flag = False
        self.sizes = (132, 240, 70)             # cover edge, text block width and height
        self.text = None                        # the Tiles to show; replaced as wholes
        self.cover = None
        self.text_key = None
        self.cover_key = None
        self.last_png = self
        self.last_png_key = None
        self.engine = None
        self.decoder = None
        self.decoder_tried = False
        self.cache = collections.OrderedDict()  # covers made before
        self.announced = None
        self.problems = set()

    def stop(self):
        self.stop_flag = True
        self.source.changed.set()

    def set_sizes(self, cover, width, height):
        sizes = (cover, width, height)
        if sizes != self.sizes:
            self.sizes = sizes
            self.source.changed.set()

    # ---- for the link to the Navigon
    def state(self):
        """(player: 0 none, 1 playing, 2 not playing; what it can do: 1 previous + 2 next)"""
        player = self.source.summary['player']
        if player is None:
            return (0, 0)
        return (1 if player['state'] == WNP_PLAYING else 2,
                (1 if player['can_previous'] else 0) | (2 if player['can_next'] else 0))

    def word(self):
        """the state of the music in a word or two, for the line at the bottom of the window"""
        summary = self.source.summary
        player = summary['player']
        if player is not None:
            return 'playing' if player['state'] == WNP_PLAYING else 'paused'
        if summary.get('off'):
            return 'off'
        return 'none' if summary['connected'] else 'no browser'

    def key(self, name):
        """
        Play, next and previous go to the player in the browser when
        there is one that can do it; returns its name then, else None
        (and the key is pressed on the keyboard instead).
        """
        player = self.source.summary['player']
        if player is None:
            return None
        if name == 'play' and player['can_play']:
            self.source.act(player, WNP_SET_STATE, WNP_PAUSED if player['state'] == WNP_PLAYING else WNP_PLAYING)
        elif name == 'next' and player['can_next']:
            self.source.act(player, WNP_SKIP_NEXT)
        elif name == 'prev' and player['can_previous']:
            self.source.act(player, WNP_SKIP_PREVIOUS)
        else:
            return None
        return player['name'] or 'the browser'

    def failed(self):
        """
        The keys that the player in the browser could not do after all
        (some web sites cannot be paused by WebNowPlaying, for example):
        those are pressed on the keyboard instead.
        """
        names = []
        queue = getattr(self.source, 'failed', None)
        while queue:
            try:
                action = queue.popleft()
            except IndexError:
                break
            name = {WNP_SET_STATE: 'play', WNP_SKIP_NEXT: 'next', WNP_SKIP_PREVIOUS: 'prev'}.get(action)
            if name is not None:
                names.append(name)
        return names

    # ---- the thread
    def run(self):
        while not self.stop_flag:
            self.source.changed.wait(0.5)
            self.source.changed.clear()
            if self.stop_flag:
                break
            try:
                if hasattr(self.source, 'tick'):
                    self.source.tick()
                self.update()
            except Exception as e:              # never die: the temperatures must go on
                self._problem('music', 'Music: preparing cover and text failed (%r).' % (e,))
                time.sleep(1.0)

    def _problem(self, key, text):
        if key not in self.problems:
            self.problems.add(key)
            self.out.event(text)

    def lines_for(self, summary):
        """(title, artist, album, plain) to show"""
        player = summary['player']
        if player is not None:
            return (clean_text(player['title']), clean_text(player['artist']), clean_text(player['album']), False)
        if summary.get('off'):
            return ('Nothing is playing', 'Music display is switched off', '', True)
        if summary['connected'] or summary.get('seen'):
            # also while the browser is closed: it has shown that it is set up
            return ('Nothing is playing', 'Start music in the browser', '', True)
        return ('Nothing is playing', 'Waiting for WebNowPlaying', '', True)

    def update(self):
        summary = self.source.summary
        cover_size, width, height = self.sizes
        lines = self.lines_for(summary)
        key = (lines, width, height)
        if key != self.text_key:
            self.text = text_tile(key, width, height, self.draw_text(width, height, lines))
            self.text_key = key
            player = summary['player']
            if player is not None and lines[:3] != self.announced:
                self.announced = lines[:3]
                self.out.event('Now playing: %s' % ' - '.join(x for x in lines[:3] if x)[:120])
        png = summary['player']['png'] if summary['player'] is not None else None
        if png is not self.last_png:
            self.last_png = png
            self.last_png_key = None if png is None else (len(png), zlib.crc32(png))
        key = (self.last_png_key, cover_size)
        if key != self.cover_key:
            self.cover = self.make_cover(key, png, cover_size)
            self.cover_key = key

    def draw_text(self, width, height, lines):
        title, artist, album, plain = lines
        if self.engine is None:
            if IS_WINDOWS and not self.plain_text:
                try:
                    self.engine = GdiText(self.font)
                    self.out.note('music: text is drawn by Windows, font "%s"' % self.font)
                except Exception as e:
                    self._problem('gdi', 'Music: Windows cannot be used for drawing text (%r); '
                                         'the built-in letters are used.' % (e,))
            if self.engine is None:
                self.engine = BuiltinText()
        try:
            return text_picture(self.engine, width, height, title, artist, album, plain)
        except Exception as e:
            if isinstance(self.engine, BuiltinText):
                raise
            self._problem('gdi', 'Music: drawing text with Windows failed (%r); '
                                 'the built-in letters are used.' % (e,))
            self.engine = BuiltinText()
            return text_picture(self.engine, width, height, title, artist, album, plain)

    def make_cover(self, key, png, size):
        if png is None:
            return no_cover_tile(key)
        tile = self.cache.get(key)
        if tile is not None:
            self.cache.move_to_end(key)
            return tile
        started = time.time()
        raster = None
        how = 'this program'
        if IS_WINDOWS and not self.plain_pictures and not self.decoder_tried:
            self.decoder_tried = True
            try:
                self.decoder = GdiPlus()
            except Exception as e:
                self.out.note('music: Windows cannot be used for reading pictures (%r)' % (e,))
        if self.decoder is not None:
            try:
                raster = self.decoder.decode(png)
                how = 'Windows'
            except Exception as e:
                self.out.note('music: Windows could not read a cover (%s); trying without it' % (str(e)[:80],))
        try:
            if raster is None:
                raster = png_decode(png)
            lines, background = cover_from(raster, size)
        except Exception as e:
            self.out.note('music: a cover could not be used (%s)' % (str(e)[:100] or repr(e),))
            return no_cover_tile(key)
        self.out.note('music: cover %d x %d read by %s, ready in %.2f s' % (
            raster.width, raster.height, how, time.time() - started))
        tile = cover_tile(key, size, lines, background)
        self.cache[key] = tile
        while len(self.cache) > 6:
            self.cache.popitem(last=False)
        return tile
