NaviLink 2.5
============

Made by RedZone02 - https://github.com/RedZone02
Open source under the MIT licence; see pc\LICENSE.txt.

Turns the Navigon 40 Premium into a small touch display for the PC:

  - Music: what is playing in the browser (cover, title, artist, album),
    previous / play-pause / next, quieter / mute / louder, and CPU / GPU
    temperature, memory use and the clock
  - Discord: the voice channel you are in, who is talking, mute, deafen,
    leave
  - Mixer: the volume of the PC and of each program, with sliders
  - Focus: a focus timer (25 minutes work, 5 rest; or 50 / 10)
  - Clock: date, time and the weather for the next days
  - Buttons: your own buttons that start programs, press keys, open web
    pages, switch the sound output ...
  - Power: lock, sleep, restart and shut down the PC
  - PC: temperatures, load, memory, network, disks, fan boost; tap CPU or
    GPU for the last 10 or 30 minutes as a graph
  - Game: FPS, CPU and GPU, fan boost and the music while a game runs
  - Messages: Discord mentions and direct messages, banners over any screen
  - OBS: record, go live, the mic and the scenes
  - Lyrics: tap the cover on the music screen for the words of the song
  - Tarkov map: your place in a raid of Escape from Tarkov, with a route
    through your quests to the extract (Game screen > MAP)
  - Tasks: the Navigon's Task Manager: apps and background processes,
    CPU and memory; end the one that is stuck

The two talk over the normal USB cable, as before. While NaviLink is on
the Navigon's screen, the Navigon is a serial port for the PC instead of
a drive. Closing NaviLink or restarting the Navigon brings the normal
behaviour back.


Installing
----------

NaviLink-Setup.exe is all that is needed: one file, with all of NaviLink
inside (the PC program, the Navigon program and this README).

 1. Double-click NaviLink-Setup.exe. Windows may say "Windows protected
    your PC", because the file is not signed by a company: click
    "More info", then "Run anyway".
 2. Choose the shortcuts and "Start with Windows", then Install. It
    installs for you only, without administrator rights, into
    %LOCALAPPDATA%\Programs\NaviLink. Stay connected to the internet:
    it fetches what NaviLink needs (Python from python.org if this PC
    has none yet, about 25 MB, and NaviLink's Python packages).
 3. At the end, leave "Set up the Navigon and the driver now" ticked and
    click Finish. A window then helps with the rest:
      - Navigon: plug it in with its cable (it shows up as a drive),
        click "Copy NaviLink to the Navigon", unplug it. Its own program
        is kept (as ManualReader_old.exe), so everything can be put back.
      - Driver: start NaviLink on the Navigon (in its main menu, where
        the manual used to open) and plug it in again. If Windows needs
        the driver, the window shows the five steps and a button for
        Device Manager, and turns green when it works. Once per PC.
      - Done: NaviLink starts. Its icon is among the hidden icons next
        to the clock; click it for the window, Settings and Buttons.

The same file updates NaviLink later: settings, buttons and the Discord
permission stay.

Removing it: Settings > Apps > NaviLink > Uninstall. It asks whether to
keep the settings, and, if the Navigon is plugged in as a drive, whether
to put the Navigon back as it was.

Where things are when installed: everything that is said below about the
pc folder (navilink_settings.txt, navilink_buttons.txt, the log) is in
%LOCALAPPDATA%\Programs\NaviLink instead ("Open folder" in the window).

To give NaviLink to someone else, give them NaviLink-Setup.exe.


What changed
------------

What is new in each version: CHANGELOG.txt.


Thanks
------

Thanks to keifufu and Trevor Hamilton for WebNowPlaying (what plays in
the browser), to the makers of LibreHardwareMonitor (the temperatures and
the fan boost), to OBS and its remote control obs-websocket, to LRCLIB
for the lyrics, to Open-Meteo for the weather, to tarkov.dev for the
Tarkov quests and extracts, and to Shebuka and the other makers of the
tarkov-dev-svg-maps for the Tarkov map pictures. The full list of what
NaviLink is built with, and their licences: pc\THIRD-PARTY-NOTICES.txt.


What is in this folder
----------------------

  NaviLink-Setup.exe         (on the release page) installs everything
  CHANGELOG.txt              what is new in each version
  navigon\ManualReader.exe   NaviLink for the Navigon
  navigon-src\               source code of the Navigon program
  pc\NaviLink.pyw            the PC side as an app (what the shortcuts start)
  pc\navilink\               the PC side itself (a Python program), one
                             file per feature (navilink\__init__.py lists
                             them): main.py starts it, app.py is the window
                             and the icon, mixer.py the volume mixer,
                             buttons.py the Buttons screen, link.py the USB
                             protocol with the Navigon, ...
  pc\Setup-NaviLink.bat      sets up the PC side by hand (without the
                             installer: packages, shortcuts)
  pc\NaviLink-PC.bat         the PC side in a console window
                             (the same as: python -m navilink)
  pc\NaviLink-SpeedTest.bat  how fast the cable to the Navigon is
  pc\NaviLink-PC-demo.bat    the console version with made-up values,
                             music, Discord, mixer and weather
  pc\NaviLink-PC-list-sensors.bat   shows the sensors that can be used
  pc\LICENSE.txt             the licence (MIT)
  pc\THIRD-PARTY-NOTICES.txt credits and licences of what NaviLink uses
  pc\navilink\maps\          the Tarkov map pictures (CC BY-NC-SA 4.0;
                             maps-src\ has the script that makes them)
  installer\                 how NaviLink-Setup.exe is made (NSIS);
                             installer\launcher\ makes NaviLink.exe, the
                             program Windows starts (it runs NaviLink.pyw
                             with the Python of the folder env)
  tests\                     the tests (run_all.sh, on Linux)


Without the installer: step 1 - the Navigon
-------------------------------------------

 1. Connect the Navigon to the PC as a drive, the way you did before.
 2. Open the folder ManualReader on it.
 3. Copy navigon\ManualReader.exe from this folder into it and let it
    replace the ManualReader.exe that is there. Leave
    ManualReader_old.exe alone.
 4. Eject the Navigon and unplug it.


Without the installer: step 2 - the PC
--------------------------------------

 1. Close the NaviLink PC window of the older version if it is open.
 2. Copy the new pc folder over your old one (or use it instead). Your
    settings, Discord permission and WebNowPlaying setting stay as they
    are. Put the folder where it can stay: the shortcuts point to it.
 3. Double-click pc\Setup-NaviLink.bat, once. It
      - installs the Python packages NaviLink uses (a minute or two),
      - asks whether NaviLink should start together with Windows,
      - makes a "NaviLink" shortcut in the Start menu and on the desktop,
      - and starts NaviLink.
 4. From then on start NaviLink from the Start menu or the desktop (or
    not at all, if it starts with Windows).

The town for the weather, the Discord values and the rest are under
"Settings..." in the NaviLink window (or in the icon's menu). They are
kept in pc\navilink_settings.txt.

To see all the screens before setting anything up, start
pc\NaviLink-PC-demo.bat (console version): everything on the Navigon is
then made up, and the buttons work on the made-up values.

If the icon does not appear among the hidden icons, Windows may have put
it in the overflow (the arrow ^); drag it next to the clock to keep it in
view. In Windows 11: Settings > Personalization > Taskbar > Other system
tray icons > NaviLink on.

Mixer
-----

The mixer uses Windows' own volume mixer through the Python package
"pycaw". Setup-NaviLink.bat installs it. (Using only the console version?
Install it once: open a command prompt and type

    py -m pip install pycaw comtypes psutil

If "py" is not found, use "python" instead. Then restart NaviLink.)
Without it the mixer screen says "Mixer not available" and the window on
the PC repeats the command above.

  - The first row is the PC's own volume, on every page. Below it are the
    programs that play or can play sound, in alphabetical order; with
    more than four, the arrows at the top show the next ones.
  - Drag a slider, or tap anywhere on it. The button on the right mutes
    and unmutes.
  - At the top, next to "Mixer": the sound output in use. Tap it to switch
    to the next one (as the sound settings of Windows would). It appears
    a few seconds after the mixer is opened.


Buttons
-------

The easy way: "Buttons..." in the NaviLink window (or right-click the
icon > "Buttons..."). Eight buttons are there to start with. Change
them, add your own, Save: the Navigon shows them within a few seconds.

They are kept in pc\navilink_buttons.txt, which can also be edited by
hand (save it, and the changes count within seconds; no restart).
One line per button, in the order they appear (8 to a page):

    name | picture | colour | what it does

For example:

    Calculator    | calculator | blue   | run calc.exe
    Spotify       | music      | green  | run "%APPDATA%\Spotify\Spotify.exe"
    YouTube       | globe      | red    | open https://www.youtube.com
    Downloads     | folder     | orange | open C:\Users\Me\Downloads
    Screenshot    | camera     | purple | keys win+shift+s
    Task Manager  | apps       | grey   | keys ctrl+shift+esc
    Mute in Teams | micoff     | pink   | keys ctrl+shift+m
    E-mail        | mail       |        | type me@example.com
    Headphones    | headphones | teal   | audio Headphones
    Next output   | speakers   | teal   | audio next
    Backup        | save       |        | script C:\Tools\backup.bat
    Lock          | lock       |        | lock

  name      what the button says; two short lines fit (about 12 letters
            each), it is split at a space by itself
  picture   a name from the list at the top of the file (globe, folder,
            music, play, mic, lock, game, mail, camera, ...), or any one
            letter or sign, or U+E700 style for any sign of Windows' icon
            font. Empty: the first letter of the name.
            app: the own icon of the program the button starts (Steam,
            Discord, Spotify, a game ...); it also works for links like
            steam://open/main. app:C:\path\to\program.exe takes the icon
            of another program. Or a picture file: C:\Pictures\x.png
            (.png, .ico, .jpg, .bmp, .gif).
            These pictures are shown in the button's one colour: their
            shape, with the lighter parts full and the darker ones fainter.
            Simple, bold icons come out best.
  colour    blue, green, red, orange, purple, pink, teal, yellow, grey;
            empty: dark grey
  what it does:
      run <program>        starts it (a path with spaces in "quotes")
      focus <program>      like clicking it on the taskbar: its window
                           comes to the front (restored if minimized);
                           if it is not running, it starts. Tapped again:
                           its next window, or it minimizes. A name
                           Windows knows is enough: focus vivaldi.exe
      open <something>     a file, a folder or a web address, with the
                           program Windows uses for it
      keys <keys>          pressed together, e.g. ctrl+shift+esc; several
                           one after the other: keys ctrl+c ctrl+v
                           Names: ctrl shift alt win, a-z, 0-9, f1-f24,
                           enter esc tab space backspace delete insert
                           home end pageup pagedown up down left right
                           printscreen, play next prev stop mute
                           volumeup volumedown, plus minus and the signs
      type <text>          types the text where the cursor is
      audio next           the next sound output
      audio <name>         the output whose name contains this
      script <command>     runs it without a window (a .bat file, ...)
      lock                 locks the PC

If a line is wrong, the NaviLink window says which one and why, and the
other buttons work. A tap that did not work is written there too.
Buttons press keys in the program that is in front, as if you typed them.


Power
-----

The Power screen has four buttons: Lock, Sleep, Restart and Shut down.
Lock works at once; the others turn red ("Tap again"), and a second tap
within 3 seconds does it. Restart and Shut down give 5 seconds; to stop
them, type "shutdown /a" in a command prompt (Win+R, shutdown /a, Enter).

To allow only some of them, untick the others under "Settings..." >
Power screen (in pc\navilink_settings.txt that is e.g.
"power_buttons = lock, sleep", or "off" for none). Buttons that
are not allowed are grey on the Navigon.

Sleep: on PCs with "Modern Standby" (many laptops) Windows may only turn
the screen off instead of sleeping fully.


Clock and weather
-----------------

The weather comes from open-meteo.com (free, no account). By default the
town is found from your internet address, which can be a bit off. To
choose it, write the town under "Settings..." > Weather (e.g. Bucharest)
and Save. Celsius or Fahrenheit is there too.
The weather is updated every 15 minutes.

The time is 24-hour. The Navigon takes the PC's time while it is
connected and its own time otherwise.


Focus timer
-----------

  - Tap Start (or the ring). 25 minutes of focus, then a 5-minute break
    starts by itself; after the break the timer waits for Start again.
    After four rounds the break is 15 minutes long. The dots under the
    time count the rounds.
  - Reset: the current phase from the beginning. Skip: the next phase.
  - The button at the top switches between 25 / 5 and 50 / 10.
  - At the end of each phase the Navigon beeps (if its sound is on) and
    the PC plays a short sound and writes a line in its window.
  - The timer keeps running while you use the other screens; the Focus
    tile of the menu shows the time left.


Discord panel
-------------

Discord only lets a program see your voice channel if you register it as
an "application" in your own Discord account. It takes about two minutes,
once:

 1. Open https://discord.com/developers/applications in the browser and
    log in with your Discord account.
 2. "New Application", name it NaviLink, tick the box, "Create".
 3. In the menu on the left choose "OAuth2".
 4. Under "Client information", copy the "Client ID".
    In the NaviLink window open "Settings..." and paste it into
    "Client ID" (under Discord voice panel).
 5. Still under "Client information", click "Reset Secret" (confirm),
    copy the secret and paste it into "Client secret".
    Keep the secret to yourself: it belongs only in NaviLink.
 6. Under "Redirects" click "Add Redirect", type   http://localhost
    and click "Save Changes" at the bottom.
 7. Click Save in the Settings window (NaviLink PC starts again by
    itself), with Discord running. Discord shows a window "NaviLink wants to access your
    account": click "Authorize". This happens only the first time;
    NaviLink PC keeps the permission in pc\navilink_discord_token.json.

The panel then shows the voice channel you are in: up to 8 people with
their pictures, a green ring around whoever is talking, a red symbol for
those who are muted or deafened. Mute and Deafen switch your own
microphone and sound, like the buttons in Discord; Leave leaves the
voice channel.

If the panel says "Discord: see the NaviLink window on the PC", the
window says what went wrong; most often the secret or the redirect in
steps 5 and 6. To start the permission over, delete
pc\navilink_discord_token.json and restart NaviLink PC.


Step 3 - WebNowPlaying
-----------------------------------

To show what plays in the browser:

 1. In the browser, click the WebNowPlaying symbol among the extensions.
    Its settings open on the list of adapters.
 2. At the bottom click "Add custom adapter".
 3. Type 6284 into the "Port" box of the new line.
 4. After a few seconds the NaviLink PC window says
    "Music: the browser has connected (WebNowPlaying)."

Besides WebNowPlaying, NaviLink reads what Windows' own media controls
know (what shows above the volume when you press a media key): YouTube
Music (in the browser or its app), Spotify, Apple Music, VLC, the Media
Player and the like - no extension needed. WebNowPlaying comes first
when it has something playing. This needs a few Python packages that
NaviLink-Setup.exe installs (winrt-...); if they are missing, the
NaviLink window offers to install them.


Closing
-------

Open the menu (the button at the top right) and tap "Close". With the
cable plugged in, NaviLink asks you to unplug it; when you do, it closes
and the Navigon is back to normal. (Tapping the X on that screen closes
at once; the Navigon then connects to the PC as a drive straight away.)
To stop the PC side: "Quit" in its window, or right-click its icon >
"Quit NaviLink". (Closing the window only hides it.)

While the Navigon waits for the PC, its screen has the X at the top right
as before, and next to it a button for the menu (for Focus and Clock).


The driver
----------

Windows has the driver for the Navigon, but does not choose it by itself.
This is needed only once: NaviLink gives the Navigon a serial number, so
Windows knows it again in every USB socket.
When NaviLink is on the Navigon's screen and the cable is in, NaviLink on
the PC says so ("What is missing is a driver on this PC"). Then:

  1. Right-click the Start button and open Device Manager.
  2. Under "Other devices", right-click the entry with the yellow mark
     and choose "Update driver".
  3. Choose "Browse my computer for drivers", then
     "Let me pick from a list of available drivers on my computer".
  4. Choose "Ports (COM & LPT)" and click Next.
     (If a box "Show compatible hardware" is ticked, clear it.)
  5. On the left choose "Microsoft", on the right "USB Serial Device".
     Click Next and answer the warning with Yes.

Why not fully by itself: Windows only picks a driver by itself when the
device says it is a standard serial device (the Navigon's USB driver says
"maker-specific", and this cannot be changed), or with a driver package
signed by a company Windows trusts.


If something is wrong
---------------------

Send me these files and say what you saw on both screens:

  from the Navigon, folder ManualReader:
      every file whose name begins with navilink_log
  from the PC, folder pc:
      navilink_pc_log.txt

A photo of the Navigon's screen helps a lot if a screen looks wrong.
Do not send navilink_settings.txt or navilink_discord_token.json: they
hold your Discord secret and key (encrypted by Windows for your account,
but there is no need to pass them on).

What I could only test in simulation, so it is the most likely to need a
second round:
  - the Discord connection with the real Discord program (it was tested
    against a program that answers like Discord does)
  - the mixer with Windows' real volume mixer
  - the new screens on the real Navigon screen


Temperatures
------------

For the CPU temperature start LibreHardwareMonitor as
administrator and switch on Options > Remote Web Server > Run.
pc\NaviLink-PC-list-sensors.bat shows the sensors it offers.


PC screen and fan boost
-----------------------

The PC screen reads LibreHardwareMonitor the same way. In its Options
menu tick: Run On Windows Startup, Start Minimized, Minimize To Tray, and
Remote Web Server > Run (port 8085). It must run as administrator (it
asks for that itself when it starts with Windows).

The fan boost asks LibreHardwareMonitor to set a fan to 100 %, and
afterwards gives it back to the board or the graphics card. It works for
the fans LibreHardwareMonitor lists under "Controls":
  - GPU fans: the card's controls (most NVIDIA and AMD cards).
  - CPU fan: the board's fan that turns (the first one with rpm), and the
    control of the same name. To choose another one, put its name in
    navilink_settings.txt, e.g.  hub_cpu_fan = Fan #2
If the board's "smart fan" setting in the BIOS fights with it, set that
fan to a fixed speed or manual mode in the BIOS.
Fans with no control are shown without the BOOST button.


Game mode
---------

A game in front for two seconds switches the Navigon to its Game screen:
FPS (with the "FPS counter" part of the installer: PresentMon by Intel),
CPU and GPU with their fan boost, and the music. When the game ends, the
Navigon goes back to where it was. Games from Steam and Epic are found by
themselves; launchers and anti-cheat programs are not taken for the game.
Settings > Game mode: "Not a game" for a wrong one, the programs open now
with "This is the game", and the lists of always and never.


Messages
--------

Discord mentions and direct messages show on the Messages screen, with
the sender's picture, and for six seconds as a banner over any screen
(tap it to read). Names and texts show in any language. The switches on
the Messages screen (or Settings > Messages) turn the banners off, or
off while a game runs. They also come while Discord is on Do Not Disturb
(Discord asks once for that permission).


Lyrics
------

Tap the cover on the music screen: the words of the song, in time, five
lines at a time; the small cover goes back. They come from lrclib.net;
not every song has them, and some have them without the timing (then the
first lines are shown).


OBS
---

The OBS screen (page 2 of the menu) starts and stops recording, goes live
or stops the stream (hold the tile: a tap alone does nothing), mutes the
mic and switches between up to six scenes. In OBS: Tools > WebSocket
Server Settings > Enable WebSocket server; Show Connect Info gives the
password, which goes into NaviLink's Settings > OBS.


Tasks
-----

The Tasks screen (menu, page 2) is the Navigon's Task Manager. At the top:
how busy the PC's processor is and how much of its memory is used (red
when nearly all of it is). Below, two lists, as Task Manager's
"Processes" has them:

  - Apps: those with a window. An app counts all of its processes, as
    Task Manager does (Vivaldi, Discord or Steam run as many): the one
    with the window and every process it started, unless that has a
    window of its own (a game Steam started is an app of its own). The
    one in front has a blue dot; those Windows says are not responding
    have a red "Stuck" and come first.
  - Background: everything else, each program once (all its copies
    counted together). Sorted by CPU, something using the PC when it
    should not (a crypto miner, say) is at the top.

Memory and CPU sort the list. Memory is what Task Manager's "Memory"
column shows (the private working set); CPU is the share of the whole
PC over the last two seconds. Tap one to see it, then:

  - Minimise (apps): puts it away, to get to the desktop behind it.
  - End task (hold it a moment; a tap alone only says "Hold"): NaviLink
    asks an app to close, as its X would. If it is still there after 3
    seconds, NaviLink ends it with all its processes, as Task Manager's
    End task does. Work not saved in it is lost. A program in the
    background is ended at once.

NaviLink does not run as administrator, and need not. What runs as
administrator, and some games whose anti-cheat protects them, cannot be
ended by it: they are grey and marked "Needs administrator". Windows' own
processes (Service Host, Explorer, Antimalware Service and the like) are
grey and marked "Part of Windows": NaviLink never ends them, because
ending them stops Windows or logs you out.


Tarkov map
----------

Escape from Tarkov writes where you are into the name of every
screenshot taken in a raid. NaviLink reads only those names (and the
game's own log files, for the map); it never presses a key in the game
and never looks into it. So:

 1. In Tarkov: Settings > Controls > Screenshot, give it a key (a spare
    mouse button works well; Print Screen is also Windows' own).
 2. In NaviLink: Settings > Tarkov map, pick the map and tick the quests
    you have. They count at once.
 3. In a raid, press the screenshot key whenever you want to see where
    you are. The Navigon's Game screen has MAP; it opens by itself when a
    raid starts.

The map shows you (the dot, and a cone for where you were looking), the
route through the objectives of your ticked quests on that map, nearest
first, and the extracts: green for PMCs (and the ones for both), violet
for scavs. The route ends at the extract chosen (in Settings, or with
Extract beside the map on the Navigon), or at the PMC one that makes the
whole way shortest. Beside the map: the next objective, how far and in
which direction, and what comes after. Done ticks it off (and it ticks
off by itself when a screenshot puts you next to it); Undo takes that
back. - and + zoom out and in; the floor comes from your height in the
screenshot. Your dot moves as soon as the screenshot is saved (NaviLink
looks four times a second, and the Navigon draws the dot itself; the map
picture is sent again only when you near its edge). Settings > Tarkov
map shows what the map is doing, switches between PvP and PvE (at once),
and also deletes the screenshots once read, if you want.

When the last objective of a quest (with a place on a map) is done, the
quest is completed: it leaves the route and moves to "Completed" on the
settings page (its "Completed" button does the same, "Not completed"
takes it back). Which map you are on comes from the game's logs; if it
is ever wrong, Map (on the map) lets you choose it until the next raid.

Quests and extracts come from tarkov.dev (fetched twice a day, kept in
tarkov_data_pvp.json). The map pictures come with NaviLink, made from
the tarkov-dev-svg-maps by Shebuka and others (CC BY-NC-SA 4.0); The Lab,
The Labyrinth and Icebreaker have no picture, only a grid. Which quests
you ticked: navilink_tarkov.json. The position only shows where you were
when you took the screenshot.


The menu
--------

The Navigon's menu has two pages. Which screens it shows and in which
order: on the Navigon (menu > Settings), or in NaviLink's Settings >
Navigon menu, where the tiles are dragged where they should go.


Good to know
------------

  - While NaviLink is on the Navigon's screen, the Navigon is not a drive
    on the PC. Close NaviLink from the menu first.
  - NaviLink PC uses the internet for: the weather (open-meteo.com;
    without a town set, also ip-api.com to find your town), the pictures
    of the people in the Discord panel and of who sent a message
    (Discord's own picture server), and the lyrics (lrclib.net: the
    title and artist of the song; Settings > Music & lyrics switches it
    off) and the Tarkov quests and extracts (json.tarkov.dev, twice a
    day; nothing about you is sent; Settings > Tarkov map switches it
    off). Start it with --no-weather or --no-discord to leave either
    out, and --no-mixer for the mixer.
  - navilink_pc_log.txt is kept from one start to the next; when it gets
    long, the older part moves to navilink_pc_log_old.txt.


Putting everything back
-----------------------

In the folder ManualReader on the Navigon delete ManualReader.exe and
rename ManualReader_old.exe to ManualReader.exe. All files whose names
begin with navilink_ can be deleted.

Installed with NaviLink-Setup.exe: Settings > Apps > NaviLink >
Uninstall does all of it (with the Navigon plugged in as a drive, also
the Navigon).

Installed from the pc folder: first switch "Start with Windows" off (in the window), quit
NaviLink, delete the shortcuts "NaviLink" (Start menu, desktop), then
delete the folder. The Python packages can be removed with
"py -m pip uninstall pyserial pystray pillow pycaw comtypes psutil". To remove the
Discord application, delete it at
https://discord.com/developers/applications.
