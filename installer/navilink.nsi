; NaviLink-Setup.exe: everything of NaviLink in one file.
;
;   makensis -DVERSION=1.6.1 -DTOP=<the NaviLink folder> -DOUT=<file> navilink.nsi
;
; Installs for the person who runs it (no administrator rights), into
; %LOCALAPPDATA%\Programs\NaviLink:
;   the NaviLink program (Python files), the Navigon program, the README,
;   env\  a Python environment of its own with NaviLink's packages,
;   Start menu (and desktop) shortcut, "Start with Windows" if wanted,
;   Settings > Apps entry, "Uninstall NaviLink.exe".
; Python itself: the one already on the PC (3.8 or newer, with tkinter), or
; Python 3.12 from python.org, installed for this person (needs internet,
; as do the packages from pypi.org).
; Settings, buttons and the Discord permission are never overwritten; those
; of an older NaviLink (the pc folder) are brought along.

!ifndef VERSION
  !define VERSION "2.7"
!endif
!ifndef TOP
  !define TOP ".."
!endif
!ifndef OUT
  !define OUT "NaviLink-Setup.exe"
!endif
!ifndef VIVERSION
  !define VIVERSION "${VERSION}.0"
!endif
!define PY_VERSION "3.12.10"
!define PY_URL "https://www.python.org/ftp/python/${PY_VERSION}/python-${PY_VERSION}-amd64.exe"
!define PACKAGES "pyserial pystray pillow pycaw comtypes psutil"
; Windows' media controls: what YouTube Music, Spotify and other apps play (not needed for the rest)
!define MEDIA_PACKAGES "winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Media.Control winrt-Windows.Storage.Streams"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\NaviLink"
!define RUNKEY "Software\Microsoft\Windows\CurrentVersion\Run"

Unicode true
Target amd64-unicode
ManifestDPIAware true
SetCompressor /SOLID lzma
RequestExecutionLevel user

Name "NaviLink ${VERSION}"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\NaviLink"
InstallDirRegKey HKCU "${UNKEY}" "InstallLocation"
BrandingText "NaviLink ${VERSION} by RedZone02"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VIVERSION}"
VIAddVersionKey "ProductName" "NaviLink"
VIAddVersionKey "FileDescription" "NaviLink Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "CompanyName" "RedZone02"
VIAddVersionKey "LegalCopyright" "(c) 2026 RedZone02"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

Var PY          ; the Python that NaviLink's environment is made from
Var ENVPY       ; env\Scripts\python.exe
Var ENVPYW      ; env\Scripts\pythonw.exe

!define MUI_ICON "${TOP}/pc/navilink.ico"
!define MUI_UNICON "${TOP}/pc/navilink.ico"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_NODESC

!define MUI_WELCOMEPAGE_TITLE "NaviLink ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Made by RedZone02 (github.com/RedZone02).$\r$\n$\r$\nNaviLink turns a Navigon 40 Premium into a small touch screen for this PC: music, Discord, the volume mixer, a focus timer, the clock and weather, your own buttons and power buttons.$\r$\n$\r$\nThis installs NaviLink for you (no administrator rights needed). If this PC has no Python yet, it is downloaded from python.org (about 25 MB), so please stay connected to the internet.$\r$\n$\r$\nAfterwards it helps you put NaviLink on the Navigon and check the driver."
!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_TEXT_TOP "NaviLink is free and open source, under the MIT licence."
!define MUI_LICENSEPAGE_TEXT_BOTTOM "Click $\"I Agree$\" to continue."
!insertmacro MUI_PAGE_LICENSE "${TOP}/pc/LICENSE.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "NaviLink is installed"
!define MUI_FINISHPAGE_TEXT "It is in the Start menu as $\"NaviLink$\". When it runs, its icon is among the hidden icons next to the clock.$\r$\n$\r$\nNext: put NaviLink on the Navigon and check the driver (a few minutes; have the Navigon and its USB cable at hand)."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Set up the Navigon and the driver now"
!define MUI_FINISHPAGE_RUN_FUNCTION RunWizard
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Start NaviLink now (when the Navigon is set up already)"
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION StartNaviLink
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; ---------------------------------------------------------------------------
; finding Python
; ---------------------------------------------------------------------------

; $0: a python.exe to try. Sets $PY when it is 3.8 or newer and has tkinter and venv.
Function TryPython
  ${If} $PY != ""
    Return
  ${EndIf}
  ${If} $0 == ""
    Return
  ${EndIf}
  IfFileExists "$0" 0 done
  nsExec::ExecToStack '"$0" -c "import sys, tkinter, venv; sys.exit(0 if sys.version_info >= (3, 8) else 1)"'
  Pop $1
  Pop $2
  ${If} $1 == "0"
    StrCpy $PY "$0"
  ${EndIf}
  done:
FunctionEnd

; $3: version ("3.12"). Looks in the registry, where python.org's Python is listed.
Function TryVersion
  ReadRegStr $0 HKCU "Software\Python\PythonCore\$3\InstallPath" "ExecutablePath"
  Call TryPython
  ReadRegStr $0 HKCU "Software\Python\PythonCore\$3\InstallPath" ""
  ${If} $0 != ""
    StrCpy $0 "$0\python.exe"
  ${EndIf}
  Call TryPython
  ReadRegStr $0 HKLM "Software\Python\PythonCore\$3\InstallPath" "ExecutablePath"
  Call TryPython
  ReadRegStr $0 HKLM "Software\Python\PythonCore\$3\InstallPath" ""
  ${If} $0 != ""
    StrCpy $0 "$0\python.exe"
  ${EndIf}
  Call TryPython
FunctionEnd

Function FindPython
  StrCpy $PY ""
  StrCpy $3 "3.13"
  Call TryVersion
  StrCpy $3 "3.12"
  Call TryVersion
  StrCpy $3 "3.14"
  Call TryVersion
  StrCpy $3 "3.11"
  Call TryVersion
  StrCpy $3 "3.10"
  Call TryVersion
  StrCpy $3 "3.9"
  Call TryVersion
  StrCpy $3 "3.8"
  Call TryVersion
  StrCpy $0 "$LOCALAPPDATA\Programs\Python\Python312\python.exe"
  Call TryPython
  StrCpy $0 "$LOCALAPPDATA\Programs\Python\Python313\python.exe"
  Call TryPython
FunctionEnd

Function DownloadPython
  StrCpy $4 "$TEMP\navilink-python-${PY_VERSION}.exe"
  Delete "$4"
  DetailPrint "Downloading Python ${PY_VERSION} from python.org (about 25 MB) ..."
  StrCpy $1 "1"
  IfFileExists "$SYSDIR\curl.exe" 0 +3
    nsExec::ExecToLog '"$SYSDIR\curl.exe" -L -f -s -S --retry 2 -o "$4" "${PY_URL}"'
    Pop $1
  ${If} $1 != "0"
    nsExec::ExecToLog `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri '${PY_URL}' -OutFile '$4'"`
    Pop $1
  ${EndIf}
  ${GetSize} "$TEMP" "/M=navilink-python-${PY_VERSION}.exe /S=0K /G=0" $5 $6 $7
  ${If} $1 != "0"
  ${OrIf} $5 < 10000
    MessageBox MB_OK|MB_ICONSTOP "Python could not be downloaded from python.org.$\r$\n$\r$\nPlease check the internet connection and start NaviLink-Setup.exe again. (Or install Python 3.12 from python.org yourself, ticking $\"tcl/tk$\", then start it again.)" /SD IDOK
    Delete "$4"
    Abort
  ${EndIf}
  DetailPrint "Installing Python ${PY_VERSION} for you (a minute) ..."
  ExecWait '"$4" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Shortcuts=0 AssociateFiles=0 Include_tcltk=1 Include_pip=1' $1
  Delete "$4"
  DetailPrint "Python installer finished (code $1)."
FunctionEnd

; ---------------------------------------------------------------------------
; installing
; ---------------------------------------------------------------------------

Section "NaviLink" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"

  ; 1. Python
  Call FindPython
  ${If} $PY == ""
    Call DownloadPython
    Call FindPython
  ${EndIf}
  ${If} $PY == ""
    MessageBox MB_OK|MB_ICONSTOP "No usable Python was found or could be installed (3.8 or newer, with tcl/tk).$\r$\n$\r$\nInstall Python 3.12 from python.org (tick $\"tcl/tk and IDLE$\"), then start NaviLink-Setup.exe again." /SD IDOK
    Abort
  ${EndIf}
  DetailPrint "Python: $PY"

  ; 2. the files (Python's own files are not locked while NaviLink runs)
  ; before 1.7.1 the program's files were next to NaviLink.pyw: they go
  Delete "$INSTDIR\navilink_pc.py"
  Delete "$INSTDIR\nl_*.py"
  Delete "$INSTDIR\navilink_tray.py"
  Delete "$INSTDIR\navilink_ui.py"
  Delete "$INSTDIR\navilink_setup.py"
  File "${TOP}/pc/NaviLink.pyw"
  ; 2.5: the program Windows starts and shows (Task Manager: "NaviLink", not "Python"); see launcher\launcher.c
  File "${TOP}/installer/launcher/NaviLink.exe"
  File "${TOP}/pc/navilink.ico"
  File "${TOP}/README.txt"
  File "${TOP}/pc/THIRD-PARTY-NOTICES.txt"
  File "${TOP}/pc/LICENSE.txt"
  ; the program itself, in its own folder (anything left from an earlier version goes first)
  RMDir /r "$INSTDIR\navilink"
  SetOutPath "$INSTDIR\navilink"
  File "${TOP}/pc/navilink/*.py"
  ; 2.5: the Tarkov map pictures (tarkov-dev-svg-maps, CC BY-NC-SA 4.0) and where they lie
  SetOutPath "$INSTDIR\navilink\maps"
  File "${TOP}/pc/navilink/maps/*.*"
  SetOutPath "$INSTDIR\navigon"
  File "${TOP}/navigon/ManualReader.exe"
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\__pycache__"

  ; 3. a NaviLink that runs is asked to quit (its environment is about to change)
  retry:
  nsExec::ExecToLog '"$PY" "$INSTDIR\NaviLink.pyw" --stop'
  Pop $1
  ${If} $1 != "0"
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "NaviLink is still running.$\r$\n$\r$\nRight-click its icon next to the clock and choose $\"Quit NaviLink$\", then click Retry." /SD IDCANCEL IDRETRY retry
    Abort
  ${EndIf}

  ; 4. settings of an older NaviLink (before the shortcuts and "Start with Windows" are replaced)
  nsExec::ExecToLog '"$PY" "$INSTDIR\NaviLink.pyw" --bring-settings "$INSTDIR"'
  Pop $1

  ; 5. NaviLink's own Python environment, with its packages
  StrCpy $ENVPY "$INSTDIR\env\Scripts\python.exe"
  StrCpy $ENVPYW "$INSTDIR\env\Scripts\pythonw.exe"
  IfFileExists "$ENVPY" have_env
    DetailPrint "Making NaviLink's Python environment ..."
    nsExec::ExecToLog '"$PY" -m venv "$INSTDIR\env"'
    Pop $1
  have_env:
  IfFileExists "$ENVPY" 0 env_bad
  DetailPrint "Installing NaviLink's Python packages from pypi.org (a minute or two) ..."
  nsExec::ExecToLog '"$ENVPY" -m pip install --disable-pip-version-check --no-warn-script-location --upgrade ${PACKAGES}'
  Pop $1
  ${If} $1 != "0"
    MessageBox MB_OK|MB_ICONSTOP "The Python packages could not be installed (see the lines in this window).$\r$\n$\r$\nPlease check the internet connection and start NaviLink-Setup.exe again." /SD IDOK
    Abort
  ${EndIf}
  DetailPrint "Installing the packages for Windows' media controls (YouTube Music, Spotify ...) ..."
  nsExec::ExecToLog '"$ENVPY" -m pip install --disable-pip-version-check --no-warn-script-location --upgrade ${MEDIA_PACKAGES}'
  Pop $1
  ${If} $1 != "0"
    DetailPrint "They could not be installed: the music screen then shows only what the browser extension reads. The NaviLink window offers to install them later."
  ${EndIf}
  Goto env_ok
  env_bad:
    MessageBox MB_OK|MB_ICONSTOP "NaviLink's Python environment could not be made from $PY." /SD IDOK
    Abort
  env_ok:

  ; 6. Start menu, uninstaller, Settings > Apps
  CreateShortCut "$SMPROGRAMS\NaviLink.lnk" "$INSTDIR\NaviLink.exe" "" "$INSTDIR\NaviLink.exe" 0 SW_SHOWNORMAL "" "NaviLink: the Navigon as a display for this PC"
  SetOutPath "$INSTDIR"
  CreateShortCut "$SMPROGRAMS\NaviLink cable speed test.lnk" "$SYSDIR\cmd.exe" '/k ""$ENVPY" -m navilink --speedtest"' "$INSTDIR\navilink.ico" 0 SW_SHOWNORMAL "" "How fast the cable to the Navigon is"
  ; the desktop shortcut and "Start with Windows" come from the next two parts, if chosen
  Delete "$DESKTOP\NaviLink.lnk"
  DeleteRegValue HKCU "${RUNKEY}" "NaviLink"
  WriteUninstaller "$INSTDIR\Uninstall NaviLink.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "NaviLink"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "RedZone02"
  WriteRegStr HKCU "${UNKEY}" "URLInfoAbout" "https://github.com/RedZone02"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\NaviLink.exe"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall NaviLink.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall NaviLink.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" $0
  DetailPrint "Done."
SectionEnd

Section "Shortcut on the desktop" SecDesktop
  CreateShortCut "$DESKTOP\NaviLink.lnk" "$INSTDIR\NaviLink.exe" "" "$INSTDIR\NaviLink.exe" 0 SW_SHOWNORMAL "" "NaviLink: the Navigon as a display for this PC"
SectionEnd

Section "Start NaviLink with Windows" SecAuto
  WriteRegStr HKCU "${RUNKEY}" "NaviLink" '"$INSTDIR\NaviLink.exe" --hidden'
SectionEnd

; 2.3: frames per second for game mode: Intel's PresentMon (MIT licence). It reads Windows' own
; trace of the frames, which needs the group "Performance Log Users" (S-1-5-32-559): Windows asks
; once to add this user to it; it counts from the next sign-in.
Section "FPS counter for game mode (PresentMon by Intel)" SecFPS
  SetOutPath "$INSTDIR\tools"
  File "${TOP}/tools/PresentMon-2.6.0-x64.exe"
  File "${TOP}/tools/PresentMon-LICENSE.txt"
  SetOutPath "$INSTDIR"
  ReadEnvStr $0 USERNAME
  ReadEnvStr $1 USERDOMAIN
  DetailPrint "FPS counter: Windows asks to let $1\$0 watch the frames of games (Performance Log Users)."
  ExecShellWait "runas" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" `-NoProfile -WindowStyle Hidden -Command "Add-LocalGroupMember -SID 'S-1-5-32-559' -Member '$1\$0' -ErrorAction SilentlyContinue"` SW_HIDE
  DetailPrint "FPS counter: counts from your next sign-in to Windows (sign out and in once)."
SectionEnd

Function RunWizard
  Exec '"$INSTDIR\NaviLink.exe" --after-install'
FunctionEnd

Function StartNaviLink
  Exec '"$INSTDIR\NaviLink.exe"'
FunctionEnd

Function .onInit
  ; an installation that is there already: the same folder again
  ReadRegStr $0 HKCU "${UNKEY}" "InstallLocation"
  ${If} $0 != ""
    StrCpy $INSTDIR "$0"
  ${EndIf}
FunctionEnd

; ---------------------------------------------------------------------------
; removing
; ---------------------------------------------------------------------------

Section "Uninstall"
  StrCpy $ENVPY "$INSTDIR\env\Scripts\python.exe"
  StrCpy $ENVPYW "$INSTDIR\env\Scripts\pythonw.exe"
  IfFileExists "$ENVPY" 0 no_env
    un_retry:
    nsExec::ExecToLog '"$ENVPY" "$INSTDIR\NaviLink.pyw" --stop'
    Pop $1
    ${If} $1 != "0"
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "NaviLink is still running.$\r$\n$\r$\nRight-click its icon next to the clock and choose $\"Quit NaviLink$\", then click Retry." /SD IDCANCEL IDRETRY un_retry
      Abort
    ${EndIf}
    ${IfNot} ${Silent}
      ; asks itself, only when the Navigon is plugged in as a drive with NaviLink on it
      ExecWait '"$ENVPYW" "$INSTDIR\NaviLink.pyw" --restore-navigon'
    ${EndIf}
  no_env:

  DeleteRegValue HKCU "${RUNKEY}" "NaviLink"
  Delete "$SMPROGRAMS\NaviLink.lnk"
  Delete "$SMPROGRAMS\NaviLink cable speed test.lnk"
  Delete "$DESKTOP\NaviLink.lnk"

  Delete "$INSTDIR\NaviLink.pyw"
  Delete "$INSTDIR\NaviLink.exe"
  Delete "$INSTDIR\navilink_pc.py"
  Delete "$INSTDIR\nl_*.py"
  Delete "$INSTDIR\navilink_tray.py"
  Delete "$INSTDIR\navilink_ui.py"
  Delete "$INSTDIR\navilink_setup.py"
  Delete "$INSTDIR\navilink.ico"
  Delete "$INSTDIR\README.txt"
  Delete "$INSTDIR\THIRD-PARTY-NOTICES.txt"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\navilink_pc_log.txt"
  Delete "$INSTDIR\navilink_pc_log_old.txt"
  Delete "$INSTDIR\navilink_error.txt"
  Delete "$INSTDIR\navigon\ManualReader.exe"
  RMDir "$INSTDIR\navigon"
  RMDir /r "$INSTDIR\__pycache__"
  RMDir /r "$INSTDIR\navilink"
  RMDir /r "$INSTDIR\env"
  RMDir /r "$INSTDIR\tools"

  ${IfNot} ${Silent}
    MessageBox MB_YESNO|MB_ICONQUESTION "Keep your NaviLink settings and buttons?$\r$\n$\r$\n(Yes: they are used again if NaviLink is installed later.)" IDYES keep
  ${Else}
    Goto keep
  ${EndIf}
  Delete "$INSTDIR\navilink_*.txt"
  Delete "$INSTDIR\navilink_*.json"
  Delete "$INSTDIR\tarkov_data_*.json"
  keep:

  Delete "$INSTDIR\Uninstall NaviLink.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd
