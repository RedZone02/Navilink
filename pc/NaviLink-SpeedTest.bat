@echo off
rem NaviLink 1.10: how fast the cable to the Navigon is (start NaviLink on the Navigon first,
rem and quit the NaviLink app on the PC: only one program can use the port)
call "%~dp0NaviLink-PC.bat" --speedtest %*
