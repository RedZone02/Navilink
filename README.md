# NaviLink

NaviLink turns an old **Navigon 40** satnav (Windows CE) into a second screen for a Windows PC, over its USB cable.

The Navigon shows music with lyrics, PC stats with graphs, Discord messages and voice, game mode with FPS, an OBS remote, a clock, weather, a mixer, power buttons and custom buttons. Version 2.5 adds a **Tarkov map**: your position in a raid of Escape from Tarkov, read from your own screenshots, with a route through your quests.

## Install

Download `NaviLink-Setup.exe` from the [Releases](../../releases) page and run it. It installs the PC app and puts NaviLink on the Navigon. [README.txt](README.txt) is the full manual: setup, every screen, the Tarkov map and troubleshooting.

## What is in here

| Folder | What |
|---|---|
| `pc/` | The PC app (Python, Tkinter): `NaviLink.pyw` and the `navilink` package |
| `navigon-src/` | The Navigon program (C, Windows CE, built with cegcc) |
| `navigon/` | The built Navigon program (`ManualReader.exe`) |
| `installer/` | The Windows installer (NSIS) and `launcher/`, the source of `NaviLink.exe` |
| `maps-src/` | The script that makes the Tarkov map pictures |
| `tests/` | Tests: PC unit tests, a Navigon simulator, a fuzzer, end-to-end checks |
| `tools/` | Intel PresentMon (MIT), for FPS in game mode |

## Build and test

On Linux, all at once:

```sh
cd tests && ./run_all.sh
```

- Navigon program: `cd navigon-src && sh build.sh` (needs cegcc)
- `NaviLink.exe`: `sh installer/launcher/build.sh` (needs mingw-w64)
- Installer: `sh installer/build.sh` (needs NSIS)

## Licences and credits

NaviLink is under the MIT licence ([LICENSE.txt](LICENSE.txt)). Third-party parts are listed in [pc/THIRD-PARTY-NOTICES.txt](pc/THIRD-PARTY-NOTICES.txt). In particular, the Tarkov map pictures come from [tarkov-dev-svg-maps](https://github.com/the-hideout/tarkov-dev-svg-maps) by Shebuka and others, under CC BY-NC-SA 4.0, and are not covered by the MIT licence. Quests and extracts come from [tarkov.dev](https://tarkov.dev/). Thanks also to WebNowPlaying, LibreHardwareMonitor, obs-websocket and LRCLIB.

NaviLink is an independent project, not made or endorsed by Navigon, Garmin, Discord, OBS, Microsoft or Battlestate Games. The Tarkov map only reads screenshot file names and the game's logs; it never reads the game's memory or presses keys.
