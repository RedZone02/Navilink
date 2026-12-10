"""
The tray app (pc/navilink/app.py) on Linux under a virtual display:
the real app, the real PC program in demo mode, a fake Navigon on a
pseudo terminal that says hello. Run with:  xvfb-run python3 test_tray.py OUTDIR
Checks: the state reaches "linked", the window shows it, the Settings and
Buttons windows save their files the way NaviLink reads them, hiding and a
second start ("show yourself") work, Quit stops everything within seconds.
"""
import json
import os
import pty
import sys
import threading
import time
import tty

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'pc'))
from navilink import app as tray    # noqa: E402
from navilink import main as nl     # noqa: E402
from navilink import ui             # noqa: E402

os.environ['NAVILINK_FRAMELESS'] = '1'      # 2.4: the window's own top (Windows' title bar is only taken off on Windows)
# 2.4: the programs open now, as Windows would list them (2.4 first came out without this, and the list's
# drawing failed on Windows only)
nl.window_programs = lambda: [('gta5_enhanced.exe', r'D:\\Steam\\steamapps\\common\\GTA V\\GTA5_Enhanced.exe',
                               'Grand Theft Auto V Enhanced ' + 'with a very long window title ' * 3),
                              ('vivaldi.exe', r'C:\\Vivaldi\\vivaldi.exe', 'Vivaldi')]

OUT = sys.argv[1] if len(sys.argv) > 1 else '/tmp'
for _old in ('navilink_tarkov.json', 'tarkov_data_pvp.json', 'tarkov_data_pve.json'):     # 2.5: from a run before
    if os.path.exists(os.path.join(OUT, _old)):
        os.remove(os.path.join(OUT, _old))
fails = []


def check(ok, what):
    print('%s %s' % ('  ok  ' if ok else '  FAIL', what))
    if not ok:
        fails.append(what)


# ---- pure parts ----
check(tray.state_text('linked COM4') == 'Connected to the Navigon on COM4', 'state text')
check(tray.state_colour('silent COM4') == tray.COLOURS['silent'], 'state colour')
img = tray.icon_image(tray.COLOURS['linked'], 16)
check(img.size == (16, 16) and img.getpixel((8, 8))[3] == 255, 'icon at 16 px')
ico = os.path.join(OUT, 'navilink.ico')
tray.write_ico(ico)
check(os.path.getsize(ico) > 2000, 'icon file written (%d bytes)' % os.path.getsize(ico))
check(tray.autostart_get() is None, 'no "start with Windows" off Windows')
check(tray.quote_command(['C:\\Program Files\\Python\\pythonw.exe', 'x.pyw', '--hidden']) ==
      '"C:\\Program Files\\Python\\pythonw.exe" x.pyw --hidden', 'command line quoting')
check(tray.launch_command(['--hidden'])[-2:] == [os.path.join(nl.HERE, 'NaviLink.pyw'), '--hidden'],
      'start command')

# ---- the fake Navigon ----
master, slave = pty.openpty()
tty.setraw(slave)
port = os.ttyname(slave)
got = []


def navigon():
    os.set_blocking(master, False)
    t0 = time.time()
    while time.time() - t0 < 40:
        try:
            data = os.read(master, 4096)
            if data:
                got.append(data)
        except (BlockingIOError, OSError):
            pass
        try:
            os.write(master, b'H NaviLink-test 1.3.1\n')
        except OSError:
            pass
        time.sleep(0.5)


# ---- the files of the two pop-up windows, without a window ----
SET = os.path.join(OUT, 'settings.txt')
BTN = os.path.join(OUT, 'buttons.txt')
for f in (SET, BTN):
    if os.path.exists(f):
        os.remove(f)
nl.load_settings(nl.Output(None), SET)
with open(SET, 'a') as f:
    f.write('# my own note\nweather_city = Old Town\n')
ui.settings_write({'weather_city': 'Cluj-Napoca', 'discord_client_id': '123'}, SET)
text = open(SET).read()
got_s = nl.load_settings(nl.Output(None), SET)
check(got_s['weather_city'] == 'Cluj-Napoca' and got_s['discord_client_id'] == '123' and
      '# my own note' in text and text.count('weather_city =') == 1 and '# Weather on the clock' in text,
      'settings written back with their notes')
os.remove(SET)
header, entries, bad = ui.buttons_read(BTN)       # no file yet: the example buttons
check(len(entries) == 8 and entries[0].name == 'Calculator' and entries[0].colour == 'blue' and not bad,
      'the example buttons read (%d)' % len(entries))
check(ui.Entry('X', '', '', 'keys', 'ctrl+nope').problem() is not None and
      ui.Entry('X', '', '', 'lock', '').problem() is None and ui.Entry('', '', '', 'lock').problem(),
      'a button with a problem is found before saving')


threading.Thread(target=navigon, daemon=True).start()

app = tray.App(['--demo', '--port', port, '--no-log', '--no-discord', '--no-weather',
                '--buttons', os.path.join(OUT, 'buttons.txt'),
                '--settings', os.path.join(OUT, 'settings.txt')])
events = {}


def shot(name, w=None):
    try:
        from PIL import ImageGrab
        r = w or app.root
        r.update()
        x, y, w, h = r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(os.path.join(OUT, name))
        events['shot ' + name] = True
    except Exception as e:
        print('  (no picture: %s)' % e)


def screen(name):
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(os.path.join(OUT, name))
    except Exception as e:
        print('  (no picture: %s)' % e)


def step(t, fn):
    app.root.after(int(t * 1000), fn)


def settings_window():
    app.inbox.put(('cmd', 'settings'))

    def fill():
        d = app.dialog
        events['settings_open'] = isinstance(d, ui.SettingsDialog)
        shot('settings.png', d)
        d.city.set('Brasov')
        d.units.set('F')
        d.power[3].set(0)           # no shut down
        d.secret.set('s3cret')
        d.client_id.set('abc')
        events['id_note'] = d.discord_note.cget('text')
        d.client_id.set('987654')
        # 2.2: the Navigon's menu: nothing to set without the Navigon; 2.4: with it, tiles dragged where they go
        ed = d.menu_editor
        events['menu_without'] = [ed.itemcget(i, 'text')[:22] for i in ed.find_all() if ed.type(i) == 'text']
        sent = []                   # what the app sends (the link thread takes it off the queue at once)
        send_menu = app.send_menu
        app.send_menu = lambda order, hidden: (sent.append(('menu', list(order), hidden)), send_menu(order, hidden))
        app.handle(('state', 'menu', {'order': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], 'hidden': 0}))
        d.show_page('Navigon menu')
        d.update()
        events['menu_rows'] = len({t for i in ed.find_withtag('tile') for t in ed.gettags(i) if t[1:].isdigit()})

        def drag(v, to):
            x, y = ed.centre_of(v)
            ed.event_generate('<ButtonPress-1>', x=x, y=y)
            ed.event_generate('<B1-Motion>', x=(x + to[0]) // 2, y=(y + to[1]) // 2)
            ed.event_generate('<B1-Motion>', x=to[0], y=to[1])
            ed.event_generate('<ButtonRelease-1>', x=to[0], y=to[1])
            d.update()
        c = ed.cell(1)
        drag(1, ((c[0] + c[2]) // 2, (c[1] + c[3]) // 2))           # Music to the second place
        c = ed.cell(8)
        drag(11, ((c[0] + c[2]) // 2, (c[1] + c[3]) // 2))          # OBS (page 2) to the first place of page 2
        drag(1, (200, ed.TRAY_Y + 40))                              # Music into Hidden
        events['menu_sent'] = sent[:]
        app.send_menu = send_menu
        events['menu_shown'] = list(app.menu['order']), app.menu['hidden']
        events['menu_tray'] = ed.tray_cell(0)[0] < ed.centre_of(1)[0] < ed.tray_cell(0)[2]
        shot('settings_menu.png', d)
        app.handle(('state', 'game', {'name': 'GTA5 Enhanced BE', 'exe': r'D:\\Games\\GTA5_Enhanced_BE.exe',
                                      'file': 'GTA5_Enhanced_BE.exe'}))
        d.show_page('Game mode')
        d.update()
        events['game_text'] = d.game_text.cget('text')
        asked = []
        game_request = app.game_request
        app.game_request = lambda kind, exe=None: (asked.append((kind, exe)), game_request(kind, exe))
        d.not_a_game()
        app.game_request = game_request
        events['game_sent'] = asked[0] if asked else None
        events['game_never'] = nl.load_settings(nl.Output(None), SET).get('not_games')
        rows = [w for w in d.programs.winfo_children() if isinstance(w, ui.ttk.Button)]
        events['programs'] = len(rows)
        asked.clear()
        app.game_request = lambda kind, exe=None: (asked.append((kind, exe)), game_request(kind, exe))
        rows[0].invoke()
        app.game_request = game_request
        events['game_is'] = asked[0] if asked else None
        events['game_always'] = nl.load_settings(nl.Output(None), SET).get('game_programs')
        events['window_buttons'] = app.window_buttons is not None and \
            sorted(app.window_buttons.buttons) == ['close', 'min']
        shot('settings_game.png', d)
        # 2.5: the Tarkov map: the quests of a map ticked (saved at once, next to the settings)
        with open(os.path.join(OUT, 'tarkov_data_pvp.json'), 'w') as f:
            json.dump(nl.DEMO_DATA, f)
        d.show_page('Tarkov map')
        d.tarkov_draw()
        d.update()
        events['tarkov_map'] = d.tk_names.get(d.tarkov_key())
        events['tarkov_rows'] = sorted(d.tk_rows)
        d.tarkov_toggle('demo-2')
        d.tarkov_choose_extract('Old Road Gate')
        d.tk_find.set('deb')
        d.update()
        events['tarkov_found'] = sorted(d.tk_rows)
        events['tarkov_picks'] = nl.load_picks(OUT)
        d.tarkov_complete('demo-2', True)           # 2.5: a quest completed: listed apart
        d.tarkov_set_show('completed')
        d.tk_find.set('')
        d.update()
        events['tarkov_completed'] = (sorted(d.tk_rows), nl.load_picks(OUT).get('completed'),
                                      nl.load_picks(OUT).get('quests'))
        shot('settings_tarkov_completed.png', d)
        d.tarkov_set_show('all')
        d.tk_find.set('deb')
        d.tarkov_set_mode('pve')                    # no PvE quests yet: asked for at once
        d.update()
        events['tarkov_pve'] = (d.tk_mode.get(), d.tk_data_note.cget('text'))
        d.tarkov_set_mode('pvp')
        d.tk_find.set('')
        d.update()
        d.tarkov_status(loop=False)
        events['tarkov_headline'] = d.tk_headline.cget('text')
        shot('settings_tarkov.png', d)
        d.body_canvas.yview_moveto(0.45)
        d.update()
        shot('settings_tarkov2.png', d)
        d.body_canvas.yview_moveto(0.0)
        d.save()
        events['settings_saved'] = nl.load_settings(nl.Output(None), SET)
        events['reloading'] = app.reload_after
    step(1.0, fill)


def buttons_window():
    app.inbox.put(('cmd', 'buttons'))

    def fill():
        d = app.dialog
        events['buttons_open'] = isinstance(d, ui.ButtonsEditor)
        d.select(1)
        shot('buttons.png', d)
        d.add()
        d.v_name.set('Spotify')
        d.v_icon.set('music')
        d.v_action.set('Press keys')
        d.from_form()
        d.v_arg.set('ctrl+nope')
        events['problem'] = d.problem.cget('text')
        events['save_off'] = d.save_button.instate(['disabled'])
        d.v_action.set('Start a program')
        d.from_form()
        d.v_arg.set('%APPDATA%\\Spotify\\Spotify.exe')
        d.entries[d.sel].colour = 'green'
        d.draw_colours()
        d.draw_preview()
        events['save_on'] = not d.save_button.instate(['disabled'])
        # 1.8: a picture file as the picture; the preview shows it in the button's one colour
        from PIL import Image, ImageDraw
        png = os.path.join(OUT, 'picture.png')
        pic = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(pic).ellipse((2, 2, 61, 61), fill=(23, 42, 87, 255))
        ImageDraw.Draw(pic).rectangle((14, 28, 49, 35), fill=(255, 255, 255, 255))
        pic.save(png)
        d.v_icon.set(png)
        d.from_form()
        events['photo'] = d._photo is not None
        shot('buttons3.png', d)
        d.v_icon.set(os.path.join(OUT, 'not-there.png'))
        d.from_form()
        events['photo_missing'] = d._photo is None and 'first letter' in d.picture_hint.cget('text')
        d.v_icon.set('music')
        d.from_form()
        d.select(0)
        d.move(1)                   # Calculator second
        d.select(len(d.entries) - 1)
        shot('buttons2.png', d)
        d.save()
        events['buttons_saved'] = open(BTN).read()
        events['buttons_closed'] = app.dialog is None
    step(1.2, fill)


def at_start():
    step(6, lambda: (events.__setitem__('state6', app.state), shot('window.png')))
    def about():
        app.inbox.put(('cmd', 'about'))

        def look():
            events['about_tab'] = app.tabs.current == 'About' and app.about is not None and \
                app.about.winfo_ismapped() and not app.home_page.winfo_ismapped()
            texts = []

            def walk(w):
                for c in w.winfo_children():
                    try:
                        texts.append(str(c.cget('text')))
                    except Exception:
                        pass
                    walk(c)
            walk(app.about)
            events['about_text'] = ' '.join(texts)
            shot('about.png')
            app.show_tab('Overview')
            app.root.update()
            events['back'] = app.home_page.winfo_ismapped() and not app.about.winfo_ismapped()
        step(0.6, look)
    step(6.2, about)
    step(7, settings_window)
    step(10, buttons_window)
    step(15, lambda: (events.__setitem__('state15', app.state), shot('window2.png')))
    step(15.5, lambda: (events.__setitem__('icon', app.icon is not None), app.hide(),
                        events.__setitem__('hidden', app.root.state())))
    step(16.0, lambda: screen('screen.png'))

    def second_start():
        events['second'] = tray.Instance(None).claim()
    step(16.5, lambda: threading.Thread(target=second_start).start())
    step(18, lambda: events.__setitem__('shown', app.root.state()))
    step(18.5, lambda: (events.__setitem__('quit_at', time.time()), app.inbox.put(('cmd', 'quit'))))


orig_build = app.build


def build():
    orig_build()
    at_start()


app.build = build
t0 = time.time()
rc = app.run()
end = time.time()
check(rc == 0, 'app ended with 0')
check(events.get('state6', '').startswith('linked'), 'state reached "linked" (%s)' % events.get('state6'))
s = events.get('settings_saved') or {}
check(events.get('about_tab'), 'About: the tab opens from the icon menu command')
check('RedZone02' in events.get('about_text', '') and 'github.com/RedZone02' in events.get('about_text', '') and
      'Open-Meteo' in events.get('about_text', ''), 'About: the creator, the link and the weather credit')
check('keifufu and Trevor Hamilton' in events.get('about_text', '') and 'LibreHardwareMonitor' in
      events.get('about_text', '') and 'LRCLIB' in events.get('about_text', '') and
      'Shebuka' in events.get('about_text', '') and 'tarkov.dev' in events.get('about_text', ''),
      'About: thanks to WebNowPlaying, LibreHardwareMonitor, the Tarkov map pictures; lyrics and tarkov.dev')
check(events.get('back'), 'About: back to Overview')
check(events.get('settings_open'), 'Settings window opened')
check(events.get('id_note', '').startswith('A client ID'), 'Settings: a wrong client ID is pointed out')
check(s.get('weather_city') == 'Brasov' and s.get('weather_units') == 'F' and
      nl.power_mask(s.get('power_buttons')) == 7 and s.get('discord_client_secret') == 's3cret' and
      s.get('discord_client_id') == '987654', 'Settings saved (%s)' % s)
check(events.get('reloading'), 'Settings: the PC program starts again')
check(events.get('menu_without') == ['Connect the Navigon to'], 'Settings: no Navigon menu without the Navigon (%s)'
      % events.get('menu_without'))
check(events.get('menu_rows') == 11, 'Settings: the Navigon menu, a tile for each screen (%s)'
      % events.get('menu_rows'))
check(events.get('menu_sent') == [('menu', [2, 1, 3, 4, 5, 6, 7, 8, 9, 10, 11], 0),
                                  ('menu', [2, 1, 3, 4, 5, 6, 7, 8, 11, 9, 10], 0),
                                  ('menu', [2, 3, 4, 5, 6, 7, 8, 11, 9, 10, 1], 2)],
      'Settings: tiles dragged and hidden go to the Navigon at once (%s)' % events.get('menu_sent'))
check(events.get('menu_shown') == ([2, 3, 4, 5, 6, 7, 8, 11, 9, 10, 1], 2) and events.get('menu_tray'),
      'Settings: Music hidden, in the tray (%s)' % (events.get('menu_shown'),))
check('GTA5_Enhanced_BE.exe' in events.get('game_text', '') and events.get('game_sent') == ('not', None) and
      'gta5_enhanced_be.exe' in (events.get('game_never') or ''),
      'Settings: the game now, "Not a game" told and kept (%s, %s)' % (events.get('game_sent'), events.get('game_never')))
check(events.get('programs') == 2 and events.get('game_is', (None,))[0] == 'is' and
      'gta5_enhanced.exe' in (events.get('game_always') or ''),
      'Settings: the programs open now, "This is the game" told and kept (%s, %s)'
      % (events.get('game_is'), events.get('game_always')))
check(events.get('tarkov_map') == 'Customs' and events.get('tarkov_rows') == ['demo-1', 'demo-2', 'demo-3'] and
      events.get('tarkov_found') == ['demo-1'],
      'Settings: Tarkov map: the quests of Customs, found by name (%s %s %s)'
      % (events.get('tarkov_map'), events.get('tarkov_rows'), events.get('tarkov_found')))
picks = events.get('tarkov_picks') or {}
check(picks.get('quests') == ['demo-2'] and picks.get('extract') == {'customs': 'Old Road Gate'} and
      picks.get('map') == 'customs', 'Settings: Tarkov map: the quest ticked and the extract kept at once (%s)' % picks)
check(events.get('tarkov_completed') == (['demo-2'], ['demo-2'], []),
      'Settings: Tarkov map: a quest completed, listed apart (%s)' % (events.get('tarkov_completed'),))
pve = events.get('tarkov_pve') or ('', '')
check(pve[0] == 'pve' and 'Getting the quests' in pve[1], 'Settings: Tarkov map: PvE asks for its quests at once (%s)'
      % (pve,))
check(events.get('tarkov_headline') == 'In a raid on Customs',
      'Settings: Tarkov map: what the map does now (%s)' % events.get('tarkov_headline'))
check(events.get('window_buttons'), 'the window has its own minimise and close buttons')
check(events.get('state15', '').startswith('linked'), 'and links again (%s)' % events.get('state15'))
check(events.get('buttons_open'), 'Buttons window opened')
check('not a key' in events.get('problem', '') and events.get('save_off'), 'Buttons: a wrong key is pointed '
      'out and Save waits (%r)' % events.get('problem'))
check(events.get('save_on'), 'Buttons: fixed, Save can be used')
bs, problems = nl.parse_buttons(events.get('buttons_saved', ''))
check(not problems and len(bs) == 9 and bs[1].name == 'Calculator' and bs[-1].name == 'Spotify' and
      bs[-1].action == 'run' and bs[-1].colour == 2 and bs[-1].icon == 'music' and
      '# NaviLink buttons' in events.get('buttons_saved', ''),
      'Buttons saved the way NaviLink reads them (%d, %s)' % (len(bs), problems))
check(events.get('buttons_closed'), 'Buttons window closed after saving')
check(events.get('photo'), 'Buttons: a picture file shows in the preview')
check(events.get('photo_missing'), 'Buttons: a picture that is not there: the letter, and the editor says so')
if os.environ.get('NAVILINK_WANT_ICON'):
    check(events.get('icon'), 'the icon is in the notification area')
check(events.get('hidden') == ('withdrawn' if events.get('icon') else 'iconic'),
      'Hide: window %s (icon %s)' % (events.get('hidden'), events.get('icon')))
check(events.get('second') is False, 'a second start finds the first one')
check(events.get('shown') == 'normal', 'and the window is shown again (%s)' % events.get('shown'))
check('quit_at' in events and end - events['quit_at'] < 6.0,
      'Quit: everything stopped in %.1f s' % (end - events.get('quit_at', end)))
time.sleep(0.5)
alive = [t.name for t in threading.enumerate() if t.name == 'navilink' and t.is_alive()]
check(not alive, 'the link thread has ended')
check(any(b'S ' in g for g in got), 'the Navigon got stats lines')
print('FAILED' if fails else 'ok')
sys.exit(1 if fails else 0)
