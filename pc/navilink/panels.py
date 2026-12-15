"""
NaviLink PC - The screens other than music, together: what Discord, the mixer, the weather, the
buttons and power need to show, as lines and pictures for the link (Panels).
"""

import re
import threading
import time

from .common import Fetcher, IS_WINDOWS, load_settings
from .pictures import (
    AVATAR, DC_MAX, MSG_FACES, GdiPlus, Painter, SLOT_SIZES, avatar_colour, avatar_tile, clean_text, cover_from,
    pack_text_rows, png_decode, slot_tile)
from .weather import DemoWeather, Weather
from .discord import DemoDiscord, Discord, DiscordPipe
from .mixer import DemoMixerBackend, Mixer
from .power import Power, power_mask
from .buttons import ButtonPainter, ButtonPanel
from .hub import Hub
from .gamemode import DemoGame, GameWatch
from .messages import MessageBoard, on_off
from .obs import DemoObs, Obs


# ---- what the modes show, made ready for the Navigon ----------------------------

class Panels(threading.Thread):
    """
    Turns what Discord, the mixer and the weather report into the lines
    and pictures for the Navigon (only when something changed).
    """

    def __init__(self, out, discord=None, mixer=None, weather=None, fetcher=None, font='Segoe UI', plain=False,
                 buttons=None, power=None, hub=None, board=None, obs=None):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.discord, self.mixer, self.weather, self.fetcher = discord, mixer, weather, fetcher
        self.buttons, self.power, self.hub = buttons, power, hub
        self.board = board          # 2.3: Discord messages
        self.obs = obs              # 2.4: OBS
        self.graph = None           # 2.4: (which, span) the Navigon's graph asks for
        self.lyrics = None          # 2.4: the words of the song (add_lyrics)
        self.tarkov = None          # 2.5: the Tarkov map (add_tarkov)
        self.tasks = None           # 2.6: the apps on the PC (add_tasks)
        self.shown = None           # the Navigon's screen
        self.changed = threading.Event()
        for src in (discord, mixer, weather, fetcher, buttons):
            if src is not None:
                src.changed = self.changed
        self.painter = Painter(out, font, plain)
        self.button_painter = ButtonPainter(self.painter)
        self.stop_flag = False
        self.lines = {}             # 'D', 'X', 'W' -> the line (str)
        self.tiles = {}             # kind ('p1'.., 'a0'..) -> Tile
        self._seen = {}
        self._decoder = None
        self._decoder_tried = False

    def start_all(self):
        for src in (self.discord, self.mixer, self.weather, self.fetcher):
            if src is not None:
                src.start()
        game = getattr(self.hub, 'game', None)
        if game is not None:
            game.start()
        if self.obs is not None:
            self.obs.start()
        if self.lyrics is not None:
            self.lyrics.start()
        if self.tarkov is not None:
            self.tarkov.start()
        self.start()

    def stop(self):
        self.stop_flag = True
        self.changed.set()
        for src in (self.discord, self.mixer, self.weather, self.fetcher):
            if src is not None:
                src.stop()
        if self.hub is not None:
            self.hub.stop()             # fans that are boosted go back to automatic

    def screen(self, number):
        """the Navigon says which screen it shows"""
        if self.mixer is not None:
            self.mixer.show(number == 3)
        self.shown = number
        if self.tasks is not None and number == 12:
            self.changed.set()          # 2.6: the apps at once

    def run(self):
        while not self.stop_flag:
            self.changed.wait(1.0)
            self.changed.clear()
            if self.stop_flag:
                break
            try:
                self.update()
            except Exception as e:
                self.out.note('modes: preparing the screens failed (%r)' % (e,))
                time.sleep(1.0)

    def add_lyrics(self, lyrics):
        lyrics.changed = self.changed
        self.lyrics = lyrics

    def add_tasks(self, tasks):
        tasks.changed = self.changed
        self.tasks = tasks

    def add_tarkov(self, tarkov):
        tarkov.changed = self.changed
        if tarkov.game is None:
            tarkov.game = getattr(self.hub, 'game', None)
        self.tarkov = tarkov

    def _once(self, key, value):
        if self._seen.get(key) == value:
            return False
        self._seen[key] = value
        return True

    def update(self):
        if self.discord is not None:
            self.update_discord(self.discord.snapshot())
        if self.mixer is not None and self.mixer.state is not None:
            self.update_mixer(self.mixer.state)
        if self.mixer is not None and self.mixer.output:
            self.update_output(self.mixer.output)
        if self.weather is not None and self.weather.state is not None:
            self.update_weather(self.weather.state)
        if self.buttons is not None:
            self.buttons.check()
            self.update_buttons()
        if self.power is not None:
            self.lines['P'] = 'P %d' % self.power.mask
        if self.hub is not None:
            self.lines.update(self.hub.lines())
        if self.obs is not None:
            self.lines.update(self.obs.lines())
        if self.graph is not None and self.hub is not None:
            self.lines['Y'] = self.hub.history.line(*self.graph)
        if self.lyrics is not None:
            self.lines.update(self.lyrics.lines())
            try:
                self.tiles.update(self.lyrics.tiles(self.painter))
            except Exception as e:
                self.out.note('lyrics: the picture could not be drawn (%r)' % (e,))
        if self.tasks is not None:
            # 2.6: the apps are looked at only while the Navigon shows them
            if self.shown == 12:
                self.lines.update(self.tasks.lines())
            else:
                self.lines.pop('K', None)
        if self.tarkov is not None:
            self.lines.update(self.tarkov.lines())
            try:
                self.tiles.update(self.tarkov.tiles(self.painter))
            except Exception as e:
                self.out.note('tarkov: the map could not be drawn (%r)' % (e,))
        if self.board is not None and self.discord is not None and hasattr(self.discord, 'recent'):
            game_on = bool(self.hub is not None and self.hub.game_name)
            recent = self.discord.recent()
            self.lines.update(self.board.lines(recent, game_on))
            try:
                self.tiles.update(self.board.tiles(self.painter, recent))     # 2.3.1: any language
            except Exception as e:
                self.out.note('messages: the pictures of the messages could not be drawn (%r)' % (e,))
            self.update_faces(recent)

    def update_faces(self, recent):
        """2.3.1: the Discord pictures of who sent the last messages (a8 .. a11); none: the Navigon shows the letter"""
        for i in range(MSG_FACES):
            k = 8 + i
            m = recent[i] if i < len(recent) else {}
            uid, avatar = str(m.get('uid') or ''), str(m.get('avatar') or '')
            key = ('av', uid, avatar) if uid else ('none',)
            tile = self.tiles.get('a%d' % k)
            if tile is not None and tile.key == key:
                continue
            made = self.make_avatar(k, key, uid, avatar) if uid else avatar_tile(k, key, None, avatar_colour(''))
            if made is not None:
                self.tiles['a%d' % k] = made

    def update_buttons(self):
        shown = self.buttons.shown()
        self.lines['B'] = ' '.join(['B', str(self.buttons.page), str(self.buttons.pages), str(len(shown))] +
                                   [str(b.colour) for b in shown])
        key = ('bgrid', self.buttons.page, tuple(b.key() for b in shown))
        if shown and self._once('bgrid', key):
            w, _ = SLOT_SIZES[5]
            self.tiles['p5'] = slot_tile(5, key, pack_text_rows(self.button_painter.page(shown), w))

    def update_output(self, name):
        if self._once('aout', name):
            w, h = SLOT_SIZES[6]
            rows = self.painter.draw(w, h, [(clean_text(name, 80), (13, True), 0, h)])
            self.tiles['p6'] = slot_tile(6, ('aout', name), pack_text_rows(rows, w))

    def update_discord(self, snap):
        state, text, mute, deaf, people = snap
        people = people[:DC_MAX]
        talk = sum(1 << i for i, p in enumerate(people) if p[3])
        muted = sum(1 << i for i, p in enumerate(people) if p[4])
        deafened = sum(1 << i for i, p in enumerate(people) if p[5])
        self.lines['D'] = 'D %d %d %d %d %d %d %d' % (state, int(mute), int(deaf), len(people), talk, muted, deafened)
        if self._once('dhead', text):
            w, h = SLOT_SIZES[1]
            rows = self.painter.draw(w, h, [(clean_text(text, 120), (17, True), 0, h)])
            self.tiles['p1'] = slot_tile(1, ('dhead', text), pack_text_rows(rows, w))
        names = tuple(p[1] for p in people)
        if self._once('dnames', names):
            self.tiles['p2'] = slot_tile(2, ('dnames', names), self.painter.stack(2, names))
        for i in range(DC_MAX):
            if i >= len(people):
                continue
            uid, avatar = people[i][0], people[i][2]
            key = ('av', uid, avatar)
            tile = self.tiles.get('a%d' % i)
            if tile is not None and tile.key == key:
                continue
            made = self.make_avatar(i, key, uid, avatar)
            if made is not None:
                self.tiles['a%d' % i] = made

    def make_avatar(self, i, key, uid, avatar):
        colour = avatar_colour(uid)
        if self.fetcher is None:
            return avatar_tile(i, key, None, colour)
        if avatar:
            url = 'https://cdn.discordapp.com/avatars/%s/%s.png?size=64' % (uid, avatar)
        else:
            try:
                url = 'https://cdn.discordapp.com/embed/avatars/%d.png' % ((int(uid) >> 22) % 6)
            except ValueError:
                return avatar_tile(i, key, None, colour)
        png = self.fetcher.get(url)
        if png is None:
            if url in self.fetcher.done:
                return avatar_tile(i, key, None, colour)       # it could not be fetched
            # not there yet: a coloured circle for now (another key, so the picture follows)
            return avatar_tile(i, key + ('wait',), None, colour)
        try:
            raster = None
            if IS_WINDOWS and not self._decoder_tried:
                self._decoder_tried = True
                try:
                    self._decoder = GdiPlus()
                except Exception:
                    self._decoder = None
            if self._decoder is not None:
                try:
                    raster = self._decoder.decode(png)
                except Exception:
                    raster = None
            if raster is None:
                raster = png_decode(png)
            lines, _ = cover_from(raster, AVATAR)
            return avatar_tile(i, key, lines, colour)
        except Exception as e:
            self.out.note('modes: a picture of %s could not be used (%s)' % (uid, str(e)[:80]))
            return avatar_tile(i, key, None, colour)

    def update_mixer(self, state):
        number, page, pages, rows = state
        parts = ['X', str(number), str(page), str(pages), str(len(rows))]
        for name, vol, mute in rows:
            parts += [str(max(0, min(100, int(vol)))), '1' if mute else '0']
        self.lines['X'] = ' '.join(parts)
        names = tuple(r[0] for r in rows)
        if self._once('mnames', names):
            self.tiles['p3'] = slot_tile(3, ('mnames', names), self.painter.stack(3, names))

    def update_weather(self, state):
        line, text, place = state
        self.lines['W'] = line
        if self._once('wtext', (text, place)):
            w, h = SLOT_SIZES[4]
            rows = self.painter.draw(w, h, [(clean_text(text, 60), (15, True), 0, 20),
                                            (clean_text(place, 60), (13, False), 20, 20)])
            self.tiles['p4'] = slot_tile(4, ('wtext', text, place), pack_text_rows(rows, w), y2=20)


def make_panels(out, args, collector=None):
    """Discord, mixer and weather for the modes of the Navigon, as the settings and the arguments say"""
    settings = load_settings(out, args.settings)
    power = Power(out, power_mask(settings.get('power_buttons', '')))
    if args.demo:
        mixer = Mixer(out, DemoMixerBackend)
        buttons = None if args.no_buttons else ButtonPanel(
            out, args.buttons, mixer, runner=lambda b: out.event('Demo: a button would %s %s.' % (b.action, b.arg)))
        power.runner = lambda name: out.event('Demo: the PC would now %s.' % name)
        return Panels(out, DemoDiscord(), mixer, DemoWeather(), None, args.font, args.plain_text, buttons, power,
                      Hub(out, demo=True, game=DemoGame()), MessageBoard(out, settings, args.settings), DemoObs())
    fetcher = Fetcher(out)
    discord = None
    if not args.no_discord:
        pipe = DiscordPipe([args.discord_pipe]) if args.discord_pipe else None
        discord = Discord(out, settings.get('discord_client_id', ''), settings.get('discord_client_secret', ''),
                          pipe=pipe, in_dnd=on_off(settings.get('discord_messages_in_dnd'), True),
                          watch=[c for c in re.split(r'[,;\s]+', settings.get('discord_watch_channels', '')) if c])
    mixer = None if args.no_mixer else Mixer(out)
    weather = None
    if not args.no_weather:
        weather = Weather(out, args.city if args.city is not None else settings.get('weather_city', ''),
                          settings.get('weather_units', 'C'))
    buttons = None if args.no_buttons else ButtonPanel(out, args.buttons, mixer)
    hub = Hub(out, collector, None if args.no_lhm else args.lhm_url, settings.get('hub_cpu_fan', '') or None,
              game=GameWatch(out, settings))
    return Panels(out, discord, mixer, weather, fetcher, args.font, args.plain_text, buttons, power, hub,
                  MessageBoard(out, settings, args.settings), Obs(out, settings))
