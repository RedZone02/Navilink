"""
NaviLink PC: the PC side of NaviLink, one file per feature.

  main.py           starts the program (console: python -m navilink)
  app.py            the window and the icon next to the clock (NaviLink.pyw)
  ui.py             the look of the window, Settings and the Buttons editor
  setupwizard.py    the installer's window: the Navigon, the driver
  common.py         version, folders, log, settings file, internet
  stats.py          CPU, GPU and memory (LibreHardwareMonitor)
  keys.py           media keys, key combinations, typing
  pictures.py       pictures and text drawn for the Navigon
  music.py          what is playing (Windows, the browser, demo)
  webnowplaying.py  the browser extension's connection
  weather.py        the weather (Open-Meteo)
  discord.py        the Discord voice panel
  mixer.py          the volume mixer and the sound output
  buttons.py        the Buttons screen
  power.py          the Power screen
  hub.py            the PC screen and its graphs
  gamemode.py       game mode: which game is in front, FPS
  messages.py       Discord messages for the Messages screen
  obs.py            the OBS screen (OBS's remote control)
  lyrics.py         the words of the song (LRCLIB)
  tarkov.py         the Tarkov map (screenshots, the game's log, tarkov.dev)
  panels.py         the screens other than music, together
  usb.py            finding the Navigon, the driver hints
  link.py           the USB protocol with the Navigon

Kept light on purpose: the installer imports setupwizard with a plain
Python, before NaviLink's packages are installed.
"""
