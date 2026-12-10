/*
 * Just enough of the Windows CE API for compiling navilink.c on Linux
 * (gcc -m32 -fshort-wchar -DNL_MOCK). The functions are in mockwin.c;
 * the test programs control what they return.
 */
#ifndef MOCKWIN_H
#define MOCKWIN_H

#include <stddef.h>

#define WINAPI
#define CALLBACK
#define TRUE 1
#define FALSE 0

typedef unsigned char BYTE;
typedef unsigned short WORD;
typedef unsigned int DWORD;
typedef int LONG;
typedef unsigned int UINT;
typedef int BOOL;
typedef wchar_t WCHAR;
typedef WCHAR *LPWSTR;
typedef const WCHAR *LPCWSTR;
typedef void *HANDLE;
typedef void *HWND;
typedef void *HDC;
typedef void *HBITMAP;
typedef void *HFONT;
typedef void *HGDIOBJ;
typedef void *HINSTANCE;
typedef void *HKEY;
typedef void *HMODULE;
typedef DWORD COLORREF;
typedef unsigned int WPARAM;
typedef long LPARAM;
typedef long LRESULT;
typedef void *FARPROC;

#define INVALID_HANDLE_VALUE ((HANDLE)(long)-1)
#define RGB(r, g, b) ((COLORREF)(((BYTE)(r)) | ((WORD)((BYTE)(g)) << 8) | (((DWORD)(BYTE)(b)) << 16)))
#define LOWORD(l) ((WORD)((DWORD)(l) & 0xffff))
#define HIWORD(l) ((WORD)(((DWORD)(l) >> 16) & 0xffff))

typedef struct { LONG left, top, right, bottom; } RECT;
typedef struct { HDC hdc; BOOL fErase; RECT rcPaint; BOOL fRestore, fIncUpdate; BYTE rgbReserved[32]; } PAINTSTRUCT;
typedef struct { HWND hwnd; UINT message; WPARAM wParam; LPARAM lParam; DWORD time; LONG x, y; } MSG;
typedef LRESULT (*WNDPROC)(HWND, UINT, WPARAM, LPARAM);
typedef struct {
    UINT style; WNDPROC lpfnWndProc; int cbClsExtra, cbWndExtra; HINSTANCE hInstance; HANDLE hIcon, hCursor, hbrBackground;
    LPCWSTR lpszMenuName, lpszClassName;
} WNDCLASSW;
typedef struct {
    LONG lfHeight, lfWidth, lfEscapement, lfOrientation, lfWeight;
    BYTE lfItalic, lfUnderline, lfStrikeOut, lfCharSet, lfOutPrecision, lfClipPrecision, lfQuality, lfPitchAndFamily;
    WCHAR lfFaceName[32];
} LOGFONTW;
typedef struct {
    WORD wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds;
} SYSTEMTIME;
typedef struct {
    DWORD dwLength, dwMemoryLoad, dwTotalPhys, dwAvailPhys, dwTotalPageFile, dwAvailPageFile, dwTotalVirtual,
        dwAvailVirtual;
} MEMORYSTATUS;
typedef struct {
    DWORD dwOSVersionInfoSize, dwMajorVersion, dwMinorVersion, dwBuildNumber, dwPlatformId;
    WCHAR szCSDVersion[128];
} OSVERSIONINFOW;
typedef struct {
    BYTE ACLineStatus, BatteryFlag, BatteryLifePercent, Reserved1;
    DWORD BatteryLifeTime, BatteryFullLifeTime;
    BYTE Reserved2, BackupBatteryFlag, BackupBatteryLifePercent, Reserved3;
    DWORD BackupBatteryLifeTime, BackupBatteryFullLifeTime;
} SYSTEM_POWER_STATUS_EX;
typedef struct {
    DWORD DCBlength, BaudRate, flags;
    WORD wReserved, XonLim, XoffLim;
    BYTE ByteSize, Parity, StopBits;
    char XonChar, XoffChar, ErrorChar, EofChar, EvtChar;
    WORD wReserved1;
} DCB;
typedef struct {
    DWORD ReadIntervalTimeout, ReadTotalTimeoutMultiplier, ReadTotalTimeoutConstant, WriteTotalTimeoutMultiplier,
        WriteTotalTimeoutConstant;
} COMMTIMEOUTS;

#define GENERIC_READ 0x80000000u
#define GENERIC_WRITE 0x40000000u
#define FILE_SHARE_READ 1
#define FILE_SHARE_WRITE 2
#define CREATE_ALWAYS 2
#define OPEN_EXISTING 3
#define OPEN_ALWAYS 4
#define FILE_ATTRIBUTE_NORMAL 0x80
#define FILE_END 2
#define ERROR_SUCCESS 0
#define ERROR_NO_MORE_ITEMS 259
#define ERROR_INVALID_PARAMETER 87
#define HKEY_LOCAL_MACHINE ((HKEY)(long)0x80000002)
#define REG_SZ 1
#define REG_DWORD 4
#define SM_CXSCREEN 0
#define SM_CYSCREEN 1
#define SW_SHOW 5
#define WS_POPUP 0x80000000u
#define WS_VISIBLE 0x10000000u
#define WS_EX_TOPMOST 8
#define WM_DESTROY 2
#define WM_PAINT 15
#define WM_CLOSE 16
#define WM_ERASEBKGND 20
#define WM_TIMER 0x113
#define WM_MOUSEMOVE 0x200
#define WM_LBUTTONDOWN 0x201
#define WM_LBUTTONUP 0x202
#define ETO_OPAQUE 2
#define TA_LEFT 0
#define TA_RIGHT 2
#define TA_CENTER 6
#define TA_TOP 0
#define TRANSPARENT 1
#define SRCCOPY 0x00CC0020u
#define DEFAULT_CHARSET 1
#define DEFAULT_QUALITY 0
#define ANTIALIASED_QUALITY 4
#define SPI_GETOEMINFO 258
#define MB_OK 0

DWORD GetTickCount(void);
DWORD GetLastError(void);
void Sleep(DWORD);
HANDLE CreateFileW(LPCWSTR, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
BOOL ReadFile(HANDLE, void *, DWORD, DWORD *, void *);
BOOL WriteFile(HANDLE, const void *, DWORD, DWORD *, void *);
BOOL CloseHandle(HANDLE);
BOOL FlushFileBuffers(HANDLE);
DWORD SetFilePointer(HANDLE, LONG, LONG *, DWORD);
DWORD GetFileSize(HANDLE, DWORD *);
DWORD GetFileAttributesW(LPCWSTR);
BOOL DeleteFileW(LPCWSTR);
BOOL MoveFileW(LPCWSTR, LPCWSTR);
BOOL FindClose(HANDLE);
BOOL DeviceIoControl(HANDLE, DWORD, void *, DWORD, void *, DWORD, DWORD *, void *);
DWORD GetModuleFileNameW(HMODULE, LPWSTR, DWORD);
HINSTANCE LoadLibraryW(LPCWSTR);
FARPROC GetProcAddressW(HMODULE, LPCWSTR);
HANDLE CreateEventW(void *, BOOL, BOOL, LPCWSTR);
BOOL EventModify(HANDLE, DWORD);
#define SetEvent(h) EventModify(h, 3)
void GetLocalTime(SYSTEMTIME *);
BOOL GetVersionExW(OSVERSIONINFOW *);
void GlobalMemoryStatus(MEMORYSTATUS *);
BOOL SystemParametersInfoW(UINT, UINT, void *, UINT);
HANDLE GetCurrentProcess(void);
BOOL TerminateProcess(HANDLE, UINT);
LONG RegOpenKeyExW(HKEY, LPCWSTR, DWORD, DWORD, HKEY *);
LONG RegQueryValueExW(HKEY, LPCWSTR, DWORD *, DWORD *, BYTE *, DWORD *);
LONG RegSetValueExW(HKEY, LPCWSTR, DWORD, DWORD, const BYTE *, DWORD);
LONG RegCloseKey(HKEY);
LONG RegDeleteValueW(HKEY, LPCWSTR);

HWND FindWindowW(LPCWSTR, LPCWSTR);
BOOL SetForegroundWindow(HWND);
int GetSystemMetrics(int);
UINT RegisterClassW(const WNDCLASSW *);
HWND CreateWindowExW(DWORD, LPCWSTR, LPCWSTR, DWORD, int, int, int, int, HWND, void *, HINSTANCE, void *);
BOOL ShowWindow(HWND, int);
BOOL UpdateWindow(HWND);
BOOL InvalidateRect(HWND, const RECT *, BOOL);
BOOL DestroyWindow(HWND);
void PostQuitMessage(int);
LRESULT DefWindowProcW(HWND, UINT, WPARAM, LPARAM);
BOOL GetMessageW(MSG *, HWND, UINT, UINT);
BOOL TranslateMessage(const MSG *);
LRESULT DispatchMessageW(const MSG *);
UINT SetTimer(HWND, UINT, UINT, void *);
HWND SetCapture(HWND);
BOOL ReleaseCapture(void);
HDC BeginPaint(HWND, PAINTSTRUCT *);
BOOL EndPaint(HWND, const PAINTSTRUCT *);
HDC GetDC(HWND);
int ReleaseDC(HWND, HDC);
HDC CreateCompatibleDC(HDC);
HBITMAP CreateCompatibleBitmap(HDC, int, int);
HGDIOBJ SelectObject(HDC, HGDIOBJ);
BOOL DeleteObject(HGDIOBJ);
BOOL DeleteDC(HDC);
BOOL BitBlt(HDC, int, int, int, int, HDC, int, int, DWORD);
HFONT CreateFontIndirectW(const LOGFONTW *);
COLORREF SetBkColor(HDC, COLORREF);
int SetBkMode(HDC, int);
COLORREF SetTextColor(HDC, COLORREF);
UINT SetTextAlign(HDC, UINT);
BOOL ExtTextOutW(HDC, int, int, UINT, const RECT *, LPCWSTR, UINT, const int *);

#endif
