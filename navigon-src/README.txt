NaviLink 1.7 - source of the Navigon program
============================================

navilink.c   the whole program (C, no C runtime, only coredll functions)
np_assets.h  symbols, digits and labels of the screens, as tables (made
             by gen_assets.py from the DejaVu fonts)
gen_assets.py  writes np_assets.h (needs Python and Pillow)
build.sh     builds it with the cegcc cross compiler (arm-mingw32ce-gcc),
             https://github.com/brain-hackers/cegcc-build/releases or any other
             cegcc build:   ./build.sh   ->  navilink.exe

The PC side (pc\navilink\) is a Python program and is its own source.

..\tests\   how 1.3.1 was tested, on Linux (gcc with -m32, Python 3, Pillow):
             mockwin.h/.c  just enough of Windows CE to compile navilink.c
             screens.c     draws the screens from a script: ./shots.sh
             devsim.c      the program on a pseudo terminal, talking to the
                           real PC program in demo mode: ./e2e.sh
             fuzz.c        random lines and touches, with the address and
                           undefined-behaviour sanitizers
             test_modes.py the PC side: Discord (against a fake Discord),
                           mixer, weather, settings, the link
             unplug.c      the PC going quiet and the cable being pulled:
                           no USB restart while the cable stays in
             serialno.c    the USB serial number (1.4.1) against a fake
                           registry
             mkbuttons.py  the Buttons, Power and mixer-output screens with
                           pictures drawn by the PC program itself, and
             buttons_checks_*.txt  the taps on them (1.5)
             run_all.sh    all of the above

1.3.1: why the Navigon restarted when the cable came out. Read from
MainMenu_Onyx.exe (navilink_extra.bin): a thread waits for the named
events EVENT_USB_SHOW (a PC enumerated the device; set by the system's
drivers) and USB_DISMOUNT_EVENT (the USB connection ended); it keeps
state 1 or 2 (at 0x3d6a0 in its memory). A 500 ms timer enters "USB
mode" at state 1 and starts a 400 ms timer, which at state 2 counts
"Reboot in 3 s" down and calls KernelIoControl(IOCTL_HAL_REBOOT).
The guard (gd_* in navilink.c) is a thread above the menu program's
priority that answers EVENT_USB_SHOW at once with USB_DISMOUNT_EVENT
while NaviLink has the USB port, so the state ends at 2 before the
500 ms timer sees 1. If the menu program is found in its USB mode anyway
(its state read with ReadProcessMemory, only when its code matches the
version analysed), every USB_DISMOUNT_EVENT is answered with
EVENT_USB_SHOW instead. Also: when the PC goes quiet, the USB client is
no longer unloaded and loaded again.
tests\guardsim.c runs the guard against a copy of that logic in real
threads (without the guard the copy restarts every time).


How the two sides talk
----------------------

While NaviLink runs, it asks the Navigon's USB function bus to load the
serial client "USBSER_Class" (serialusbfn.dll, part of the Navigon's
system) in place of "Mass_Storage_Class", and puts the old client back
when it closes. The request is the documented run-time one
(IOCTL_UFN_CHANGE_CURRENT_CLIENT); the boot default in the registry is not
changed. The PC then should see a USB serial device (VID 045E, PID 0079).

The traffic is plain text lines, each ended by a line feed.

PC -> Navigon, once per second:

    S ct=54 gt=61 cl=12 gl=30 rm=41 tm=1432

    ct  CPU temperature in degrees C      (0..150)
    gt  GPU temperature in degrees C      (0..150)
    cl  CPU load in percent               (0..100)
    gl  GPU load in percent               (0..100)
    rm  memory in use in percent          (0..100)
    tm  the PC's clock as HHMM

    A value that is not known is left out. Keys the Navigon does not know
    are ignored, so newer PC programs can send more.

Navigon -> PC (only after a valid line arrived in the last 3.5 seconds):

    H NaviLink 1.1        every 5 seconds: "I am here"
    K prev | play | next | vdn | mute | vup      a button was pressed

The Navigon shows "PC connected" while valid lines keep arriving and goes
back to "Waiting for the PC" 3.5 seconds after the last one.

Added in 1.2:

PC -> Navigon, in the same S line:

    pl  the player: 0 nothing, 1 playing, 2 paused
    cn  what it can do: 1 = previous, 2 = next (added up)
    np  1 = this PC program also sends cover and text

PC -> Navigon, pictures (cover 132 x 132, text block 240 x 70), sent in
small pieces; the PC waits for each answer before it sends more:

    I <n> c 132 132 132 <rrggbb>          a cover begins (0 0 0: no cover)
    I <n> t 240 70 <lines> <c1> <c2> <c3> <y2> <y3>    a text block begins
    R <n> <y> <base64>                     one line of the picture
    Q <n> <count> <crc32>                  check of the lines so far

Navigon -> PC:

    A <n> <count> <0|1|2>    0 start again, 1 fine so far, 2 complete
    H NaviLink 1.2 np=1 cv=132 tw=240 th=70 ti=<n> ci=<n>
                             the hello line now also says which text and
                             cover are on the screen

Added in 1.3 (the menu and its modes; a 1.2 PC program sends none of
it, and a 1.2 Navigon gets none of it):

PC -> Navigon:

    D <state> <mute> <deaf> <count> <speaking> <muted> <deafened>
                             Discord voice channel; the last three are bit
                             masks over the people shown (up to 8)
    X <list> <page> <pages> <rows> <volume> <mute> ...
                             the mixer, up to 5 rows
    W <icon> <temp> <high> <low> [<icon> <high> <low>] x 3
                             the weather now and for three days
    T <year> <month> <day> <weekday> <hour> <minute> <second>
    I <n> p <slot> <w> <h> <lines> <c1> <c2> <y2>    text of a mode
    I <n> a <slot> 28 28 28 <rrggbb>                 picture of a person

Navigon -> PC:

    M <screen>               the screen shown (0 menu, 1 music, 2 Discord,
                             3 mixer, 4 focus, 5 clock)
    C dc mute | deaf | leave
    C mx <list> <row> <volume>    C mm <list> <row>    C mp <list> <page>
    C fc <phase>             the focus timer finished a phase
    H ... md=<screen> p1=.. p4=.. a0=.. a7=..    (more in the hello line)

The full description is in navilink.c, above the functions that read
these lines.


Starting the USB link over
--------------------------

On the real Navigon 40 Premium the PC saw nothing when the cable was
plugged in while the serial client was already loaded. The program
therefore starts the link over eight seconds after the cable goes in (it
sees the cable through the power status), and on a tap on "Restart USB".
Four ways:

    1  unload the serial client, wait 0.4 s, load it again
    2  the same, with the registry value DisableUsbDiskMode (under
       HKLM\Drivers\USB\FunctionDrivers) at 0 for five seconds
    3  the same, with that value at 0 for as long as the cable stays in
    4  ask the power manager to put the USB controller (OTG1:) into the
       sleep state D3 and back to D0; the client stays loaded

The way that was in use when the PC first connected is remembered in
navilink_method.txt and used by itself from then on. While
DisableUsbDiskMode is changed, its old value is kept in
navilink_usbflag.txt; a later start puts it back if a run ended without
doing so.

If something else loads another USB client while the cable is in, that
is the Navigon's own software going into its drive mode. The program then
leaves the USB port alone and only keeps its log going. With the cable out
it loads the serial client again (up to three times).


Files the Navigon program writes (next to itself)
-------------------------------------------------

navilink_log.txt        what it did during the last run
navilink_log_prev.txt   the same for the run before; the three runs before
                        that are navilink_log_prev2.txt to ..._prev4.txt
navilink_method.txt     the way of starting the link over that worked
navilink_usbflag.txt    only while DisableUsbDiskMode is changed
navilink_sysinfo.txt    written once: readable text found inside the system
                        programs that deal with the USB cable
navilink_sysinfo2.txt   written once, at the first start: the same for
                        built-in programs that cannot be read as files, and
                        the module list
navilink_extra.bin      written once, at the first start: copies of the menu
                        program (MainMenu_Onyx.exe), BackGroundApp.exe,
                        ceconfig.h, and memory pictures of the built-in USB
                        programs where the system lets them be read. Entries
                        follow one another: a 64-byte header (4 bytes "NLX1",
                        name 44 bytes, then four 32-bit numbers: kind 1 =
                        file / 2 = memory picture, address, length, 0), for
                        a memory picture a 64-byte page map ('1' read, '0'
                        not readable, '-' not part of it), then the bytes.

1.4.1: NaviLink writes the value "SerialNumber" = "NAVILINK0001" into
HKLM\Drivers\USB\FunctionDrivers\USBSER_Class before it loads that USB
client, and puts back what was there on exit. serialusbfn.dll reads it as
an optional value (its UfnGetRegistryInfo table: idVendor, Manufacturer,
idProduct, Product, bcdDevice, SerialNumber) and gives it to the PC as the
device's serial number; it accepts 0x20-0x7f without ',' and fewer than 127
characters. Windows then names the device by it
(USB\VID_045E&PID_0079\NAVILINK0001) instead of by the USB socket.

1.5: two more modes, Buttons (6) and Power (7); the menu has 8 tiles
(4 x 2). New from the PC:
  B <page> <pages> <n> <colour> ...   the buttons of the page shown:
                                      n (0..8), colour 0..9 each (g_btPal)
  P <mask>                            power buttons allowed: 1 lock,
                                      2 sleep, 4 restart, 8 shut down
  text slot 5 (432 x 180)             the page of buttons: sign and name
                                      of each, cells 102 x 86, 8 apart
  text slot 6 (150 x 20)              the mixer's sound output
New to the PC:
  C bt <page> <i>     a button was tapped      C bp <page>   another page
  C pw lock|sleep|restart|shutdown             C ao next     next output
The hello line has p5= and p6=; a PC of 1.5 sends B, P and slots 5 and 6
only to a Navigon whose hello has p5 (older ones would count them as bad
lines).

1.7: the screen around the link (V_LINK, not a mode) is drawn like the
modes when the device can (g_npOn): starting, no cable, waiting for the
PC, "Connected" (LK_SPLASH_MS after the PC is first heard, then the
music), a USB problem, unplug to finish, closing (link_state, lk_compose,
lk_hit). It moves: a new picture every LK_FRAME_MS. The old plain screen
(draw_scene) stays for devices without the picture of the screen.
Text that changes (the error, the step of the start, the message of the
moment, the seconds) is written with four fonts in np_assets.h (np_fs,
np_fm, np_fb, np_fh: characters 32..126, middle dot, ellipsis; lk_text).
Nothing new on the wire; the hello says NaviLink 1.7.

2.5: the Tarkov map (V_TMAP 24, not a mode: opened with MAP on the Game
screen, or by itself when a raid starts while the Game screen is shown).
New from the PC:
  J <st> <zoom> <zmax> <age> <stops> <undo> <auto> <x> <y> <dir> <nx> <ny>|<map>|<floor>
                  st 0 off, 1 waiting for a raid, 2 no screenshot yet,
                  3 your place shown; age: seconds since the screenshot
                  (-1 none); auto 1: open by itself when a raid starts;
                  x y: you on the map picture, dir: the way you look
                  (0 up, clockwise), nx ny: the next objective (-9999:
                  none). The Navigon draws you and the way to the next
                  one, so that a screenshot moves you at once
  Z <chosen> <n>|P:<name>|S:<name>|B:<name>...   the extracts (PMC, scav,
                  both); chosen 0 the shortest way, i the i-th
  F <chosen> <n>|<name>|<name>...   the maps; chosen 0: from the game's log
  I <n> m 256 256 <lines> <16 colours, 96 hex digits>    the map picture:
                  each line R ... 128 bytes, two pixels a byte (a colour
                  number 0..15, high half first)
  text slot 10 (180 x 144)  the text beside the map (head and body)
New to the PC:
  C tk 0 | 1 | 2 | 3    zoom out, zoom in, next objective done, undo
  C tk 4 <i>            the route ends at that extract (0: the shortest way)
  C tk 5 <i>            you are on that map, until the next raid (0: as the game says)
  M 24                  the map is shown (the PC sends its pictures only then)
The hello line has p10= and m=, and tk=1.

2.6: Tasks (V_TASKS 12, a mode: the menu has twelve, the menu's settings
6 x 2). 2.7: the receive line is 1024 bytes (was 620). New from the PC,
only while M 12 is shown:
  K <n>|<message>|<cpu> <used> <total> <list> <sort> <count>|
        <pid>:<flags>:<MB>:<cpu>:<processes>:<name>|...
                  2.7 (hello ts=2): the first n (at most 15) of a list:
                  list 0 apps (with a window, each with all its
                  processes), 1 background (each program once); sort 0
                  memory, 1 CPU; count: the list's length. cpu in tenths
                  of a percent (the PC's, then each one's); used/total:
                  the PC's memory in MB. flags - or any of f (in front),
                  h (not responding), x (NaviLink may not end it), w
                  (part of Windows: never ended). message: what the last
                  button did
  K <n>|<message>|<pid>:<flags>:<MB>:<cpu>:<name>|...
                  2.6 (hello ts=1): the apps, cpu in percent
New to the PC:
  C ts 1 <pid>          end it: an app is asked to close, then ended with
                        all its processes after 3 s (the button is held
                        0.8 s; a tap says "Hold")
  C ts 2 <pid>          minimise it
  C ts 3 <view>         2.7: which list: list + 2 * sort (sent when a chip
                        is tapped, and when the PC sends another list)
The hello line has ts=2 (2.6: ts=1).
