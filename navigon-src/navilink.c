/*
 * NaviLink 1.3 - Navigon side
 *
 * Turns a Windows CE navigation device (written for the Navigon 40
 * Premium) into a small touch display for a PC:
 *
 *   - shows what is playing on the PC: cover picture, title, artist, album
 *   - shows CPU / GPU temperature and load and memory use sent by the PC
 *   - six touch buttons for the player and the volume of the PC
 *   - since 1.3 a menu with more modes: a Discord voice panel, a volume
 *     mixer for the PC's programs, a focus timer and a clock with the
 *     weather (the last two also work without the PC)
 *
 * How it talks to the PC: while the program runs, the USB port is
 * switched from "mass storage" to the USB serial function driver that is
 * in the device ROM (USBSER_Class, serialusbfn.dll). The PC then sees a
 * COM port. On exit the previous USB mode is put back. The switch is a
 * run-time request to the USB function bus; the boot default is not
 * touched, so a restart of the device also brings the normal mode back.
 *
 * What the first run on a real Navigon 40 Premium showed: the switch
 * works and the port can be opened, but the PC saw no USB device when the
 * cable was plugged in afterwards. The program therefore starts the USB
 * link over some seconds after the cable goes in ("method 1"), and offers
 * three more ways of doing that on its waiting screen (see apply_method).
 * If the Navigon's own software takes the USB port back while the cable
 * is in (its drive mode), the program lets it and only watches.
 *
 * Everything the program does is written to navilink_log.txt next to the
 * program. For troubleshooting it also saves, once and before it touches
 * the USB mode, readable text and copies of the system programs that deal
 * with the USB cable (navilink_sysinfo*.txt, navilink_extra.bin).
 *
 * Build with the cegcc toolchain (arm-mingw32ce), see build.sh. No C
 * runtime is linked; only basic coredll functions are imported.
 */

#ifdef NL_MOCK
#  include "mockwin.h"
#else
#  ifndef UNICODE
#    define UNICODE
#  endif
#  ifndef _UNICODE
#    define _UNICODE
#  endif
#  include <windows.h>
#endif

#include <stdarg.h>

#define NL_VERSION   "2.7"
#define NL_VERSION_W L"2.4"

#define NL_SERIAL_CLIENT L"USBSER_Class"
/* Given to the PC as the USB serial number while NaviLink runs (1.4).
 * Without one, Windows tells the Navigon apart by the USB socket it is in,
 * and every new socket wanted the driver chosen by hand again. With one,
 * it is the same device in every socket. serialusbfn.dll reads it from
 * its registry key (optional value "SerialNumber"; 0x20-0x7f without ',',
 * shorter than 127 characters). */
#define NL_USB_SERIAL    L"NAVILINK0001"
#define NL_SERIAL_KEY    L"Drivers\\USB\\FunctionDrivers\\USBSER_Class"
#define NL_MASS_CLIENT   L"Mass_Storage_Class"

/* ------------------------------------------------------------------ */
/* Definitions that are not in every header set                        */
/* ------------------------------------------------------------------ */

#define NL_SEARCH_LEGACYNAME 0
#define NL_SEARCH_DEVICENAME 1
#define NL_SEARCH_GUID       3

typedef struct {
    DWORD  dwSize;
    HANDLE hDevice;
    HANDLE hParentDevice;
    WCHAR  szLegacyName[6];
    WCHAR  szDeviceKey[260];
    WCHAR  szDeviceName[260];
    WCHAR  szBusName[260];
} NL_DEVINFO;

/* USB function bus requests (usbfnioctl.h) */
#define NL_UFN_IOCTL(fn)            ((DWORD)((0x22u << 16) | ((DWORD)(fn) << 2)))
#define NL_IOCTL_UFN_ENUM_SETUP     NL_UFN_IOCTL(1)
#define NL_IOCTL_UFN_ENUM           NL_UFN_IOCTL(2)
#define NL_IOCTL_UFN_GET_CURRENT    NL_UFN_IOCTL(3)
#define NL_IOCTL_UFN_CHANGE_CURRENT NL_UFN_IOCTL(4)
#define NL_IOCTL_UFN_GET_DEFAULT    NL_UFN_IOCTL(5)
#define NL_IOCTL_UFN_CHANGE_DEFAULT NL_UFN_IOCTL(6)

#define NL_UFN_NAME_MAX 128
#define NL_UFN_DESC_MAX 250

typedef struct {
    WCHAR szName[NL_UFN_NAME_MAX];
    WCHAR szDescription[NL_UFN_DESC_MAX];
} NL_UFN_INFO;

/* {E2BDC372-598F-4619-BC50-54B3F7848D35}: interface class of the USB
 * function bus driver, in GUID memory layout, word aligned. */
static const DWORD g_ufnGuid[4] = {
    0xE2BDC372u, 0x4619598Fu, 0xB35450BCu, 0x358D84F7u
};

/* Serial port settings. Same layout as DCB, with the flag bits as one
 * plain 32-bit word so that the layout does not depend on bit fields. */
typedef struct {
    DWORD DCBlength;
    DWORD BaudRate;
    DWORD fFlags;
    WORD  wReserved;
    WORD  XonLim;
    WORD  XoffLim;
    BYTE  ByteSize;
    BYTE  Parity;
    BYTE  StopBits;
    char  XonChar;
    char  XoffChar;
    char  ErrorChar;
    char  EofChar;
    char  EvtChar;
    WORD  wReserved1;
} NL_DCB;

#define NL_DCB_BINARY   0x0001u
#define NL_DCB_OUTXCTS  0x0004u
#define NL_DCB_OUTXDSR  0x0008u
#define NL_DCB_DTRMASK  0x0030u
#define NL_DCB_DTRON    0x0010u
#define NL_DCB_DSRSENS  0x0040u
#define NL_DCB_OUTX     0x0100u
#define NL_DCB_INX      0x0200u
#define NL_DCB_RTSMASK  0x3000u
#define NL_DCB_RTSON    0x1000u
#define NL_DCB_ABORT    0x4000u

typedef struct {
    DWORD ReadIntervalTimeout;
    DWORD ReadTotalTimeoutMultiplier;
    DWORD ReadTotalTimeoutConstant;
    DWORD WriteTotalTimeoutMultiplier;
    DWORD WriteTotalTimeoutConstant;
} NL_TIMEOUTS;

#define NL_MS_CTS  0x0010u
#define NL_MS_DSR  0x0020u
#define NL_MS_RLSD 0x0080u
#define NL_SETRTS  3
#define NL_SETDTR  5
#define NL_PURGE_TXABORT 0x0001u
#define NL_PURGE_TXCLEAR 0x0004u
#define NL_PURGE_RXCLEAR 0x0008u

/* Process and module lists (toolhelp.dll) */
#define NL_TH32CS_SNAPPROCESS 0x00000002u
#define NL_TH32CS_SNAPMODULE  0x00000008u
#define NL_TH32CS_SNAPNOHEAPS 0x40000000u

typedef struct {
    DWORD dwSize;
    DWORD cntUsage;
    DWORD th32ProcessID;
    DWORD th32DefaultHeapID;
    DWORD th32ModuleID;
    DWORD cntThreads;
    DWORD th32ParentProcessID;
    LONG  pcPriClassBase;
    DWORD dwFlags;
    WCHAR szExeFile[260];
    DWORD th32MemoryBase;
    DWORD th32AccessKey;
} NL_PROCESSENTRY;

typedef struct {
    DWORD dwSize;
    DWORD th32ModuleID;
    DWORD th32ProcessID;
    DWORD GlblcntUsage;
    DWORD ProccntUsage;
    BYTE *modBaseAddr;
    DWORD modBaseSize;
    HINSTANCE hModule;
    WCHAR szModule[260];
    WCHAR szExePath[260];
    DWORD dwFlags;
} NL_MODULEENTRY;

/* a 64-bit number as two halves (free disk space) */
typedef struct {
    DWORD lo;
    DWORD hi;
} NL_U64;

/* device power requests (pm.h) */
#define NL_POWER_NAME 0x00000001u
#define NL_D0 0
#define NL_D3 3
#define NL_DX_UNSPECIFIED (-1)

#ifndef FILE_END
#  define FILE_END 2
#endif

#ifndef NL_MOCK
/* layouts the device expects (32-bit target) */
typedef char nl_check_dcb[(sizeof(NL_DCB) == 28 && sizeof(NL_DCB) == sizeof(DCB)) ? 1 : -1];
typedef char nl_check_tmo[(sizeof(NL_TIMEOUTS) == sizeof(COMMTIMEOUTS)) ? 1 : -1];
typedef char nl_check_ufn[(sizeof(NL_UFN_INFO) == 756) ? 1 : -1];
typedef char nl_check_dev[(sizeof(NL_DEVINFO) == 1584) ? 1 : -1];
typedef char nl_check_proc[(sizeof(NL_PROCESSENTRY) == 564) ? 1 : -1];
typedef char nl_check_mod[(sizeof(NL_MODULEENTRY) == 1076) ? 1 : -1];
#endif

/* functions that are looked up at run time, so that the program still
 * starts (and can say what is missing) on a device without them */
typedef HANDLE (WINAPI *NL_PFN_FINDFIRSTDEVICE)(int, const void *, NL_DEVINFO *);
typedef BOOL   (WINAPI *NL_PFN_FINDNEXTDEVICE)(HANDLE, NL_DEVINFO *);
typedef BOOL   (WINAPI *NL_PFN_POWERSTATUS)(SYSTEM_POWER_STATUS_EX *, BOOL);
typedef void   (WINAPI *NL_PFN_IDLERESET)(void);
typedef HANDLE (WINAPI *NL_PFN_SETPOWERREQ)(void *, int, DWORD, void *, DWORD);
typedef DWORD  (WINAPI *NL_PFN_RELPOWERREQ)(HANDLE);
typedef BOOL   (WINAPI *NL_PFN_GETCOMMSTATE)(HANDLE, NL_DCB *);
typedef BOOL   (WINAPI *NL_PFN_SETCOMMSTATE)(HANDLE, NL_DCB *);
typedef BOOL   (WINAPI *NL_PFN_SETCOMMTIMEOUTS)(HANDLE, NL_TIMEOUTS *);
typedef BOOL   (WINAPI *NL_PFN_PURGECOMM)(HANDLE, DWORD);
typedef BOOL   (WINAPI *NL_PFN_MODEMSTATUS)(HANDLE, DWORD *);
typedef BOOL   (WINAPI *NL_PFN_ESCAPECOMM)(HANDLE, DWORD);
typedef HANDLE (WINAPI *NL_PFN_OPENEVENT)(DWORD, BOOL, const WCHAR *);
typedef HINSTANCE (WINAPI *NL_PFN_LOADLIBEX)(const WCHAR *, HANDLE, DWORD);
typedef BOOL   (WINAPI *NL_PFN_FREELIB)(HINSTANCE);
typedef BOOL   (WINAPI *NL_PFN_READMEM)(HANDLE, const void *, void *, DWORD, DWORD *);
typedef BOOL   (WINAPI *NL_PFN_MODULEWALK)(HANDLE, NL_MODULEENTRY *);
typedef DWORD  (WINAPI *NL_PFN_SETDEVPOWER)(const void *, DWORD, int);
typedef HWND   (WINAPI *NL_PFN_GETFRONT)(void);
typedef int    (WINAPI *NL_PFN_GETCLASS)(HWND, WCHAR *, int);
typedef BOOL   (WINAPI *NL_PFN_DISKFREE)(const WCHAR *, NL_U64 *, NL_U64 *, NL_U64 *);
typedef HANDLE (WINAPI *NL_PFN_SNAPSHOT)(DWORD, DWORD);
typedef BOOL   (WINAPI *NL_PFN_PROCESSWALK)(HANDLE, NL_PROCESSENTRY *);
typedef BOOL   (WINAPI *NL_PFN_CLOSESNAP)(HANDLE);
typedef DWORD  (WINAPI *NL_PFN_THREADPROC)(void *);
typedef HANDLE (WINAPI *NL_PFN_CREATETHREAD)(void *, DWORD, NL_PFN_THREADPROC, void *, DWORD, DWORD *);
typedef DWORD  (WINAPI *NL_PFN_WAITMULTI)(DWORD, const HANDLE *, BOOL, DWORD);
typedef DWORD  (WINAPI *NL_PFN_WAITONE)(HANDLE, DWORD);
typedef BOOL   (WINAPI *NL_PFN_THREADPRIO)(HANDLE, int);
typedef HANDLE (WINAPI *NL_PFN_OPENPROCESS)(DWORD, BOOL, DWORD);
/* copying a picture that the program has made itself to the screen */
typedef HBITMAP (WINAPI *NL_PFN_DIBSECTION)(HDC, const void *, UINT, void **, HANDLE, DWORD);
typedef COLORREF (WINAPI *NL_PFN_GETPIXEL)(HDC, int, int);
typedef int    (WINAPI *NL_PFN_SETDIB)(HDC, int, int, DWORD, DWORD, int, int, UINT, UINT,
                                       const void *, const void *, UINT);
typedef int    (WINAPI *NL_PFN_STRETCHDIB)(HDC, int, int, int, int, int, int, int, int,
                                           const void *, const void *, UINT, DWORD);

static NL_PFN_FINDFIRSTDEVICE g_pFindFirstDevice;
static NL_PFN_FINDNEXTDEVICE  g_pFindNextDevice;
static NL_PFN_POWERSTATUS     g_pPowerStatus;
static NL_PFN_IDLERESET       g_pIdleReset;
static NL_PFN_SETPOWERREQ     g_pSetPowerReq;
static NL_PFN_RELPOWERREQ     g_pRelPowerReq;
static NL_PFN_GETCOMMSTATE    g_pGetCommState;
static NL_PFN_SETCOMMSTATE    g_pSetCommState;
static NL_PFN_SETCOMMTIMEOUTS g_pSetCommTimeouts;
static NL_PFN_PURGECOMM       g_pPurgeComm;
static NL_PFN_MODEMSTATUS     g_pModemStatus;
static NL_PFN_ESCAPECOMM      g_pEscapeComm;
static NL_PFN_OPENEVENT       g_pOpenEvent;
static NL_PFN_LOADLIBEX       g_pLoadLibEx;
static NL_PFN_FREELIB         g_pFreeLib;
static NL_PFN_READMEM         g_pReadMem;
static NL_PFN_MODULEWALK      g_pModFirst, g_pModNext;
static NL_PFN_SETDEVPOWER     g_pSetDevPower;
static NL_PFN_GETFRONT        g_pGetFront;
static NL_PFN_GETCLASS        g_pGetClass;
static NL_PFN_GETCLASS        g_pGetText;
static NL_PFN_DISKFREE        g_pDiskFree;
static NL_PFN_SNAPSHOT        g_pSnapshot;
static NL_PFN_PROCESSWALK     g_pProcFirst, g_pProcNext;
static NL_PFN_CLOSESNAP       g_pCloseSnap;
static NL_PFN_CREATETHREAD     g_pCreateThread;
static NL_PFN_WAITMULTI        g_pWaitMulti;
static NL_PFN_WAITONE          g_pWaitOne;
static NL_PFN_THREADPRIO       g_pThreadPrio;
static NL_PFN_OPENPROCESS      g_pOpenProcess;
static NL_PFN_DIBSECTION      g_pDibSection;
static NL_PFN_GETPIXEL        g_pGetPixel;
static NL_PFN_SETDIB          g_pSetDib;
static NL_PFN_STRETCHDIB      g_pStretchDib;

typedef unsigned long NL_UPTR;      /* an address as a number */

#ifndef ERROR_INVALID_PARAMETER
#  define ERROR_INVALID_PARAMETER 87
#endif
#ifndef ERROR_NO_MORE_ITEMS
#  define ERROR_NO_MORE_ITEMS 259
#endif

/* ------------------------------------------------------------------ */
/* Small string helpers (no C runtime)                                 */
/* ------------------------------------------------------------------ */

static int nl_wlen(const WCHAR *s)
{
    int n = 0;
    while (s[n])
        n++;
    return n;
}

/* Copy with truncation; cap is the size of d in characters. */
static void nl_wcpy(WCHAR *d, const WCHAR *s, int cap)
{
    int i = 0;
    if (cap <= 0)
        return;
    while (s[i] && i < cap - 1) {
        d[i] = s[i];
        i++;
    }
    d[i] = 0;
}

static void nl_wcat(WCHAR *d, const WCHAR *s, int cap)
{
    int n = nl_wlen(d);
    if (n < cap - 1)
        nl_wcpy(d + n, s, cap - n);
}

static void nl_wcat_uint(WCHAR *d, DWORD v, int cap)
{
    WCHAR t[12];
    int n = 0, len = nl_wlen(d);
    do {
        t[n++] = (WCHAR)('0' + v % 10u);
        v /= 10u;
    } while (v && n < 11);
    while (n && len < cap - 1)
        d[len++] = t[--n];
    d[len] = 0;
}

/* two digits with a leading zero */
static void nl_wcat_2d(WCHAR *d, int v, int cap)
{
    int len = nl_wlen(d);
    if (v < 0)
        v = 0;
    if (v > 99)
        v = 99;
    if (len < cap - 2) {
        d[len++] = (WCHAR)('0' + v / 10);
        d[len++] = (WCHAR)('0' + v % 10);
        d[len] = 0;
    }
}

static WCHAR nl_wlow(WCHAR c)
{
    return (c >= 'A' && c <= 'Z') ? (WCHAR)(c + 32) : c;
}

static int nl_wieq(const WCHAR *a, const WCHAR *b)
{
    while (*a && *b) {
        if (nl_wlow(*a) != nl_wlow(*b))
            return 0;
        a++;
        b++;
    }
    return *a == *b;
}

static int nl_wistarts(const WCHAR *s, const WCHAR *prefix)
{
    while (*prefix) {
        if (nl_wlow(*s) != nl_wlow(*prefix))
            return 0;
        s++;
        prefix++;
    }
    return 1;
}

static int nl_wicontains(const WCHAR *s, const WCHAR *sub)
{
    int i, j;
    if (!sub[0])
        return 1;
    for (i = 0; s[i]; i++) {
        for (j = 0; sub[j] && s[i + j] && nl_wlow(s[i + j]) == nl_wlow(sub[j]); j++)
            ;
        if (!sub[j])
            return 1;
    }
    return 0;
}

static void nl_zero(void *p, int n)
{
    BYTE *b = (BYTE *)p;
    while (n-- > 0)
        *b++ = 0;
}

/* ------------------------------------------------------------------ */
/* Text file writer: buffered, UTF-8, CRLF line ends                   */
/* ------------------------------------------------------------------ */

typedef struct {
    HANDLE h;
    int    open;
    int    lineflush;   /* write and flush after every line */
    DWORD  bytes;
    DWORD  limit;       /* hard cap on the file size */
    int    n;
    char   b[1024];
} NL_WR;

static void wr_flush(NL_WR *w)
{
    DWORD done = 0;
    if (w->open && w->n > 0)
        WriteFile(w->h, w->b, (DWORD)w->n, &done, NULL);
    w->n = 0;
}

static void wr_raw(NL_WR *w, char c)
{
    if (!w->open || w->bytes >= w->limit)
        return;
    if (w->n >= (int)sizeof(w->b))
        wr_flush(w);
    w->b[w->n++] = c;
    w->bytes++;
}

static void wr_s(NL_WR *w, const char *s)
{
    while (*s)
        wr_raw(w, *s++);
}

/* One UTF-16 code unit as UTF-8; control characters become '.',
 * surrogates '?'. */
static void wr_wc(NL_WR *w, WCHAR wc)
{
    unsigned c = (unsigned)wc & 0xFFFFu;
    if (c < 0x20 && c != '\t') {
        wr_raw(w, '.');
    } else if (c < 0x80) {
        wr_raw(w, (char)c);
    } else if (c < 0x800) {
        wr_raw(w, (char)(0xC0 | (c >> 6)));
        wr_raw(w, (char)(0x80 | (c & 0x3F)));
    } else if (c >= 0xD800 && c <= 0xDFFF) {
        wr_raw(w, '?');
    } else {
        wr_raw(w, (char)(0xE0 | (c >> 12)));
        wr_raw(w, (char)(0x80 | ((c >> 6) & 0x3F)));
        wr_raw(w, (char)(0x80 | (c & 0x3F)));
    }
}

static void wr_w(NL_WR *w, const WCHAR *s)
{
    while (*s)
        wr_wc(w, *s++);
}

static void wr_num(NL_WR *w, DWORD v, DWORD base, int width, char pad)
{
    char t[12];
    int n = 0;
    do {
        DWORD d = v % base;
        t[n++] = (char)(d < 10 ? '0' + d : 'a' + (d - 10));
        v /= base;
    } while (v && n < 11);
    while (width > n) {
        wr_raw(w, pad);
        width--;
    }
    while (n)
        wr_raw(w, t[--n]);
}

/*
 * Minimal printf: %s (char*), %w (WCHAR*), %u (DWORD), %d (int),
 * %x (DWORD, hex), %c, %%; u/d/x take an optional width with an optional
 * leading 0, e.g. %03u, %08x. Every numeric argument must be 32 bits.
 */
static void wr_vf(NL_WR *w, const char *f, va_list ap)
{
    while (*f) {
        char pad = ' ';
        int width = 0;
        if (*f != '%') {
            wr_raw(w, *f++);
            continue;
        }
        f++;
        if (*f == '0') {
            pad = '0';
            f++;
        }
        while (*f >= '0' && *f <= '9') {
            width = width * 10 + (*f - '0');
            f++;
        }
        if (width > 10)
            width = 10;
        switch (*f) {
        case 0:
            return;
        case 's': {
            const char *s = va_arg(ap, const char *);
            wr_s(w, s ? s : "(null)");
            break;
        }
        case 'w': {
            const WCHAR *ws = va_arg(ap, const WCHAR *);
            if (ws)
                wr_w(w, ws);
            else
                wr_s(w, "(null)");
            break;
        }
        case 'u':
            wr_num(w, va_arg(ap, DWORD), 10, width, pad);
            break;
        case 'x':
            wr_num(w, va_arg(ap, DWORD), 16, width, pad);
            break;
        case 'd': {
            int v = va_arg(ap, int);
            if (v < 0) {
                wr_raw(w, '-');
                wr_num(w, (DWORD)0 - (DWORD)v, 10, width, pad);
            } else {
                wr_num(w, (DWORD)v, 10, width, pad);
            }
            break;
        }
        case 'c':
            wr_raw(w, (char)va_arg(ap, int));
            break;
        case '%':
            wr_raw(w, '%');
            break;
        default:
            wr_raw(w, '%');
            wr_raw(w, *f);
            break;
        }
        f++;
    }
}

static void wr_f(NL_WR *w, const char *f, ...)
{
    va_list ap;
    va_start(ap, f);
    wr_vf(w, f, ap);
    va_end(ap);
}

static void wr_nl(NL_WR *w)
{
    wr_raw(w, '\r');
    wr_raw(w, '\n');
    if (w->lineflush) {
        wr_flush(w);
        if (w->open)
            FlushFileBuffers(w->h);
    }
}

static int wr_open(NL_WR *w, const WCHAR *path, DWORD limit, int lineflush)
{
    w->n = 0;
    w->bytes = 0;
    w->limit = limit;
    w->lineflush = lineflush;
    w->open = 0;
    w->h = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                       CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (w->h == INVALID_HANDLE_VALUE)
        return 0;
    w->open = 1;
    /* UTF-8 byte order mark so that every editor picks the right encoding */
    wr_raw(w, (char)0xEF);
    wr_raw(w, (char)0xBB);
    wr_raw(w, (char)0xBF);
    return 1;
}

static void wr_close(NL_WR *w)
{
    if (!w->open)
        return;
    wr_flush(w);
    FlushFileBuffers(w->h);
    CloseHandle(w->h);
    w->open = 0;
}

/* ------------------------------------------------------------------ */
/* Log                                                                 */
/* ------------------------------------------------------------------ */

#define NL_LOG_LIMIT (300u * 1024u)

static NL_WR g_log;
static DWORD g_t0;

static WCHAR g_exeDir[300];   /* folder of the program, with trailing \ */
static WCHAR g_logPath[340];
static WCHAR g_sysPath[340];
static WCHAR g_sys2Path[340];
static WCHAR g_flagPath[340];     /* remembers a registry value that was changed */
static WCHAR g_methodPath[340];   /* remembers which USB method worked */
static WCHAR g_modePath[340];     /* remembers the mode that was chosen last */
static WCHAR g_menuPath[340];     /* 2.2: the order of the menu and what it hides */
static WCHAR g_extraPath[340];    /* copies of system programs, for troubleshooting */
static WCHAR g_dataDir[300];      /* the folder all these files are in, without the last \ */

/* one line per call, prefixed with the time since start */
static void lg(const char *f, ...)
{
    va_list ap;
    DWORD t;
    if (!g_log.open)
        return;
    t = GetTickCount() - g_t0;
    wr_f(&g_log, "[%4u.%03u] ", t / 1000u, t % 1000u);
    va_start(ap, f);
    wr_vf(&g_log, f, ap);
    va_end(ap);
    wr_nl(&g_log);
}

static void find_exe_dir(void)
{
    int n, i;
    g_exeDir[0] = 0;
    n = (int)GetModuleFileNameW(NULL, g_exeDir, 299);
    if (n <= 0 || n >= 299) {
        g_exeDir[0] = 0;
        return;
    }
    g_exeDir[n] = 0;
    for (i = n - 1; i >= 0; i--) {
        if (g_exeDir[i] == '\\') {
            g_exeDir[i + 1] = 0;
            return;
        }
    }
    g_exeDir[0] = 0;
}

#define NL_LOGS_KEPT 4      /* logs of earlier runs that are kept */

/* Name of the log of the run n starts back: navilink_log.txt (n = 0),
 * navilink_log_prev.txt, navilink_log_prev2.txt, ... */
static void log_name(WCHAR *out, const WCHAR *dir, int n)
{
    nl_wcpy(out, dir, 300);
    nl_wcat(out, n ? L"navilink_log_prev" : L"navilink_log", 340);
    if (n > 1)
        nl_wcat_uint(out, (DWORD)n, 340);
    nl_wcat(out, L".txt", 340);
}

/* Makes room for a new log: every older one moves one place back. */
static void log_rotate(const WCHAR *dir)
{
    static WCHAR from[340], to[340];
    int n;
    log_name(to, dir, NL_LOGS_KEPT);
    DeleteFileW(to);
    for (n = NL_LOGS_KEPT - 1; n >= 0; n--) {
        log_name(from, dir, n);
        log_name(to, dir, n + 1);
        if (GetFileAttributesW(from) != 0xFFFFFFFFu)
            MoveFileW(from, to);
    }
}

static void log_open(void)
{
    static const WCHAR *const fallback[] = {
        L"\\My Flash Disk\\", L"\\Storage Card\\", L"\\", NULL
    };
    int i;

    for (i = -1; i < 0 || fallback[i]; i++) {
        const WCHAR *dir = (i < 0) ? g_exeDir : fallback[i];
        if (!dir[0])
            continue;
        nl_wcpy(g_logPath, dir, 300);
        nl_wcat(g_logPath, L"navilink_log.txt", 340);
        nl_wcpy(g_sysPath, dir, 300);
        nl_wcat(g_sysPath, L"navilink_sysinfo.txt", 340);
        nl_wcpy(g_sys2Path, dir, 300);
        nl_wcat(g_sys2Path, L"navilink_sysinfo2.txt", 340);
        nl_wcpy(g_flagPath, dir, 300);
        nl_wcat(g_flagPath, L"navilink_usbflag.txt", 340);
        nl_wcpy(g_methodPath, dir, 300);
        nl_wcat(g_methodPath, L"navilink_method.txt", 340);
        nl_wcpy(g_modePath, dir, 300);
        nl_wcat(g_modePath, L"navilink_mode.txt", 340);
        nl_wcpy(g_menuPath, dir, 300);
        nl_wcat(g_menuPath, L"navilink_menu.txt", 340);
        nl_wcpy(g_extraPath, dir, 300);
        nl_wcat(g_extraPath, L"navilink_extra.bin", 340);
        nl_wcpy(g_dataDir, dir, 300);
        while (nl_wlen(g_dataDir) > 1 && g_dataDir[nl_wlen(g_dataDir) - 1] == '\\')
            g_dataDir[nl_wlen(g_dataDir) - 1] = 0;

        /* keep the logs of the last few runs */
        log_rotate(dir);
        if (wr_open(&g_log, g_logPath, NL_LOG_LIMIT, 1))
            return;
    }
    g_logPath[0] = 0;
    g_sysPath[0] = 0;
    g_sys2Path[0] = 0;
    g_flagPath[0] = 0;
    g_methodPath[0] = 0;
    g_modePath[0] = 0;
    g_menuPath[0] = 0;
    g_extraPath[0] = 0;
    g_dataDir[0] = 0;
}

/* A small file with one line of text. */
static int file_put(const WCHAR *path, const char *text)
{
    HANDLE h;
    DWORD n = 0, done = 0;
    if (!path[0])
        return 0;
    h = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                    CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    while (text[n])
        n++;
    if (!WriteFile(h, text, n, &done, NULL))
        done = 0;
    FlushFileBuffers(h);
    CloseHandle(h);
    return done == n;
}

/* The first character of a small file as a digit; -1 without such a file. */
static int file_get_digit(const WCHAR *path)
{
    HANDLE h;
    BYTE b[4];
    DWORD got = 0;
    if (!path[0] || GetFileAttributesW(path) == 0xFFFFFFFFu)
        return -1;
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return -1;
    b[0] = 0;
    if (!ReadFile(h, b, 1, &got, NULL))
        got = 0;
    CloseHandle(h);
    if (got < 1 || b[0] < '0' || b[0] > '0' + 10)      /* 2.3: ':' for 10 */
        return -1;
    return b[0] - '0';
}

/* A small file as text (at most cap - 1 bytes); the number of bytes, -1 without such a file. */
static int file_get_text(const WCHAR *path, char *buf, int cap)
{
    HANDLE h;
    DWORD got = 0;
    if (!path[0] || cap < 2 || GetFileAttributesW(path) == 0xFFFFFFFFu)
        return -1;
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return -1;
    if (!ReadFile(h, buf, (DWORD)(cap - 1), &got, NULL))
        got = 0;
    CloseHandle(h);
    buf[got] = 0;
    return (int)got;
}

/* ------------------------------------------------------------------ */
/* Program state                                                       */
/* ------------------------------------------------------------------ */

enum { ST_STARTING, ST_RUNNING, ST_UNPLUG, ST_CLOSING };

static int   g_state = ST_STARTING;
static int   g_w = 480, g_h = 272;
static HINSTANCE g_coredll;

/* link */
static WCHAR  g_busName[260];
static HANDLE g_ufn = INVALID_HANDLE_VALUE;
static WCHAR  g_startClient[NL_UFN_NAME_MAX];   /* USB client found at start */
static WCHAR  g_restoreClient[NL_UFN_NAME_MAX]; /* what to put back on exit */
static int    g_serialOffered;
static int    g_usbOk;            /* the serial client is (believed to be) active */
static int    g_reswitches;       /* automatic repeat switches so far */
static int    g_linkStopped;
static int    g_loadedNow;        /* the first switch really loaded the client */
static DWORD  g_reloads;          /* how often the USB link was started over */
static HANDLE g_comDev;           /* device handle of the USB COM port (changes on a reload) */
static WCHAR  g_busLegacy[8];     /* the USB controller's short name, "OTG1:" */

/*
 * How the USB link is started over once the cable is in:
 *   1  unload the serial client and load it again
 *   2  the same with the registry flag DisableUsbDiskMode at 0 for a moment
 *   3  the same with the flag at 0 for as long as the cable stays in
 *   4  switch the USB controller off and on (the flag is left alone)
 */
#define NL_METHODS 4
static int    g_method = 1;
static int    g_methodSaved;      /* what the method file holds */
static int    g_acKicked;         /* the client was loaded since the cable went in */
static DWORD  g_acOnSince;
/* How long after the cable went in the link is started over without a
 * tap. Not at once: the Navigon's own software also looks at the cable
 * when it goes in, and it is given time to finish with that first. */
#define NL_PLUG_WAIT 8000u
static DWORD  g_autoWait = NL_PLUG_WAIT;  /* ms after g_acOnSince before the restart without a tap */
static const char *g_autoWhy = "the cable was plugged in";
static DWORD  g_acCost;           /* how long a fresh power reading took, ms */
static DWORD  g_acNextFresh;
static int    g_acQuickNotes;
static int    g_flagChanged;      /* DisableUsbDiskMode was set to 0 by this program */
static DWORD  g_flagOrig;
static int    g_flagBackPending;
static DWORD  g_flagBackAt;
static int    g_flagWentBack;     /* method 2 has put the flag back ... */
static DWORD  g_flagWentBackAt;   /* ... at this time */
static int    g_unplugSeen;
static DWORD  g_lastWatch;
static int    g_fastWatch;        /* look once a second instead of every five */
static int    g_quickWatch;       /* ... or four times a second, for a few seconds */
static DWORD  g_quickWatchUntil;
static int    g_pcThisPlug;       /* the PC was heard since the cable went in */
static DWORD  g_fastWatchUntil;
static int    g_settling;         /* power changes right after a restart are its echo */
#define NL_AUTO_MAX 5              /* restarts without a tap allowed in two minutes */
static DWORD  g_autoAt[NL_AUTO_MAX];  /* when the last restarts without a tap were made */
static int    g_autoN;
static int    g_autoSkip;         /* this plugging-in gets no restart without a tap */
static int    g_yielded;          /* the Navigon went into its drive mode: hands off the USB port */
static DWORD  g_settleUntil;
static DWORD  g_flagSeen;         /* the disk mode flag as last seen */
static int    g_flagSeenValid;
static HWND   g_frontSeen;        /* the window in front as last seen */
static int    g_frontValid;
static int    g_modListed;
static WCHAR  g_curClient[NL_UFN_NAME_MAX];
static WCHAR  g_errText[80];      /* shown in the header when the link cannot work */
static WCHAR  g_detail[100];      /* small detail line on the waiting screen */

static HANDLE g_port = INVALID_HANDLE_VALUE;
static int    g_portOpen;
static WCHAR  g_portName[64];
static DWORD  g_lastOpenTry;
static int    g_openTries;
static int    g_openFast;         /* after a restart: look for the port often */
static DWORD  g_openFastUntil;
static DWORD  g_lastFastLook;
static int    g_readErrors;
static int    g_txFail;
static int    g_txHold;           /* sending is paused after repeated failures */
static DWORD  g_txHoldUntil;
static DWORD  g_txLines;

/* data from the PC; -1 = not known */
typedef struct {
    int ct, gt;     /* CPU, GPU temperature in degrees C */
    int cl, gl;     /* CPU, GPU load in percent */
    int rm;         /* memory in use in percent */
    int tmH, tmM;   /* PC clock */
    int pl;         /* the player on the PC: 0 nothing, 1 playing, 2 paused */
    int cn;         /* what it can do: 1 = previous track, 2 = next track */
} NL_STATS;

static NL_STATS g_st = { -1, -1, -1, -1, -1, -1, -1, 0, 0 };

/* Longest line from the PC: one line of the cover picture, 132 pixels of
 * 2 bytes each written as 352 characters, plus a few numbers in front. */
static char  g_line[1024];         /* 2.7: 1024 (Tasks' lines are long) */
static int   g_lineLen;
static int   g_lineBad;
static DWORD g_rxBytes, g_rxOk, g_rxBad;
static DWORD g_lastRx;
static int   g_haveRx;
static int   g_connected;
static DWORD g_lastHello;
static BYTE  g_first[40];
static int   g_firstN;
static int   g_firstLogged;

/* the now-playing screen (see further down) */
#define NP_W     480
#define NP_H     272
#define NP_COVER 132            /* the cover picture is a square of this size */
#define NP_TW    240            /* the block of text: title, artist, album */
#define NP_TH    70

#define NPD_ALL    0x01u        /* parts of the screen that must be drawn again */
#define NPD_COVER  0x02u
#define NPD_TEXT   0x04u
#define NPD_CLOSE  0x08u
#define NPD_PLAYER 0x10u
#define NPD_CLOCK  0x20u
#define NPD_TILES  0x40u
#define NPD_VOLUME 0x80u

static int      g_npOn;         /* this device can show the now-playing screen */
static unsigned g_npDirty = NPD_ALL;
static int      g_pcMedia;      /* the PC program says that it sends track information */
static int      g_pcOld;        /* ... and this one clearly does not */
static DWORD    g_connSince;
static int      g_textId, g_coverId;    /* numbers of the text and the cover on the screen, 0 = none */

/* the modes (1.3): what the menu offers */
enum { V_MENU = 0, V_MUSIC = 1, V_DISCORD = 2, V_MIXER = 3, V_FOCUS = 4, V_CLOCK = 5, V_BUTTONS = 6, V_POWER = 7,
       V_HUB = 8, V_GAME = 9, V_MSGS = 10, V_OBS = 11, V_TASKS = 12, V_COUNT = 13 };  /* 2.3: game mode, Discord
                                                                                     * messages; 2.4: OBS; 2.6: Tasks */
#define MENU_TILES 9         /* the eight modes and Close (2.0: the PC hub); pictures in np_menu_icon/word */
#define MENU_CLOSE 8         /* ... Close is the last of them */
/* 2.1: the menu shows 8 modes a page (4 x 2), with a bar below: Close, and when there is more
 * than one page, arrows and the page number */
#define MENU_COLS     4
#define MENU_PER_PAGE 8
#define MENU_MAX      16
/* 1.6: the screen around the link (starting, waiting for the PC, closing ...)
 * is drawn like the modes when the device can; it is not a mode of its own */
#define V_LINK 20
#define V_SETUP 21              /* 2.2: the menu's settings: order, hide (not a mode either) */
#define V_GRAPH 22              /* 2.4: the PC's last minutes, from the PC screen (not a mode either) */
#define V_LYRICS 23             /* 2.4: the words of the song, from the music screen (not a mode either) */
#define V_TMAP 24               /* 2.5: the Tarkov map, from the Game screen (not a mode either) */
enum { LK_STARTING, LK_NOCABLE, LK_WAITING, LK_CONNECTED, LK_ERROR, LK_UNPLUG, LK_CLOSING };
#define LK_SPLASH_MS 1200       /* "Connected" is shown this long before the music */
#define LK_FRAME_MS  160        /* the animations: a new picture this often */
static DWORD    g_lkConnAt;     /* when the PC was first heard */
static int      g_lkSplash;     /* "Connected" is (still) to be shown */
static DWORD    g_lkFrame;      /* when the last picture of an animation was drawn */
static int      g_view = V_MUSIC;       /* the mode chosen last */
static int      g_menuOpen;             /* the menu is on the screen */
static int      g_menuList[MENU_MAX] = { V_MUSIC, V_DISCORD, V_MSGS, V_MIXER, V_FOCUS, V_CLOCK, V_BUTTONS, V_POWER,
                                         V_HUB, V_GAME, V_OBS, V_TASKS };
static int      g_menuN = 12;           /* modes in the menu, in this order */
static int      g_menuPage;             /* the page shown */
/* 2.2: the menu as set: every mode in its order, and those hidden (bit 1 << view) */
#define MENU_MODES 12
static const int g_menuFirst[MENU_MODES] = { V_MUSIC, V_DISCORD, V_MSGS, V_MIXER, V_FOCUS, V_CLOCK, V_BUTTONS,
                                             V_POWER, V_HUB, V_GAME, V_OBS, V_TASKS };
static int      g_menuOrder[MENU_MODES] = { V_MUSIC, V_DISCORD, V_MSGS, V_MIXER, V_FOCUS, V_CLOCK, V_BUTTONS,
                                            V_POWER, V_HUB, V_GAME, V_OBS, V_TASKS };
static unsigned g_menuHidden;
static int      g_setupOpen;            /* the settings screen is shown */
static int      g_grOpen;               /* 2.4: the PC screen shows its graph */
static int      g_lyOpen;               /* 2.4: the music screen shows the words of the song */
static int      g_tmOpen;               /* 2.5: the Game screen shows the Tarkov map */
static int      g_tmSt = -1, g_tmZoom, g_tmZmax, g_tmAge = -1, g_tmStops, g_tmUndo;   /* "J"; -1: not heard */
static int      g_tmX = -9999, g_tmY = -9999, g_tmDir, g_tmNx = -9999, g_tmNy = -9999;  /* you, the next one */
#define TM_EX_MAX 17                    /* "Z": the shortest way and 16 extracts */
static int      g_tmExN, g_tmExChosen, g_tmPick;   /* g_tmPick: 1 the list of extracts, 2 of maps */
static char     g_tmExSide[TM_EX_MAX];
static WCHAR    g_tmEx[TM_EX_MAX][24];
static int      g_tmMapN, g_tmMapChosen;            /* "F": the maps; 0: the one from the game */
static WCHAR    g_tmMap[TM_EX_MAX][24];
static DWORD    g_tmTick;
static WCHAR    g_tmName[34], g_tmFloor[26];
static int      g_setupSel = -1;        /* the place chosen on it */
static int      g_menuSent;             /* the PC has heard the menu as it is now */
static int      g_idleClock;            /* the music mode shows the clock: nothing has played for a while */
static DWORD    g_idleSince;
static int      g_mdDirty = 1;          /* the screen of the mode must be drawn again */
static int      g_mdShown = -2;         /* the screen the PC was last told about */

/* user interface */
enum { BTN_PREV, BTN_PLAY, BTN_NEXT, BTN_VDN, BTN_MUTE, BTN_VUP, BTN_COUNT };
#define PRESS_NONE (-1)
#define PRESS_EXIT (-2)
#define PRESS_USB  (-3)
/* 1.3: the menu and the buttons of the modes */
#define PRESS_MENU    100       /* the menu button */
#define PRESS_TILE    110       /* + 0..5: the tiles of the menu */
#define PRESS_DC      120       /* + 0..2: Discord mute, deafen, leave */
#define PRESS_MXROW   130       /* + row: a mixer slider */
#define PRESS_MXMUTE  140       /* + row: a mixer mute button */
#define PRESS_MXPREV  150
#define PRESS_MXNEXT  151
#define PRESS_FC      160       /* + 0 start/pause, 1 reset, 2 skip, 3 preset */
#define PRESS_BACK    170       /* the clock that the music mode shows while idle: back to music */
#define PRESS_BT      180       /* + 0..7: a button of the Buttons mode (1.5) */
#define PRESS_BTPREV  190
#define PRESS_BTNEXT  191
#define PRESS_PW      200       /* + 0..3: lock, sleep, restart, shut down */
#define PRESS_AOUT    210       /* the mixer: the sound output (switches to the next one) */
#define PRESS_LKCLOCK 220       /* 1.6, the waiting screen: the clock */
#define PRESS_LKFOCUS 221       /* ... the focus timer */
#define PRESS_HBFAN   230       /* 2.0, the PC hub: + 0 CPU fan, 1 GPU fans */
#define PRESS_HBPICK  232       /* + 0..2: boost for 30 s, 1 min, 5 min */
#define PRESS_HBCANCEL 235      /* the picker's Cancel (or a tap beside it) */
#define PRESS_MCLOSE  236       /* 2.1, the menu's bar: Close NaviLink */
#define PRESS_MPREV   237       /* ... the page before */
#define PRESS_MNEXT   238       /* ... the next page */
#define PRESS_MSETUP  239       /* 2.2: ... Settings */
#define PRESS_STILE   280       /* + 0..15: a mode on the settings screen (2.4: was 240, too few for 11) */
#define PRESS_SLEFT   250       /* ... move the chosen one back */
#define PRESS_SRIGHT  251       /* ... on */
#define PRESS_SHIDE   252       /* ... hide or show it */
#define PRESS_SRESET  253       /* ... all as at first */
#define PRESS_SDONE   254       /* ... back to the menu */
#define PRESS_GMKEY   260       /* 2.3, the Game screen: + 0..2 previous, play/pause, next */
#define PRESS_MSBAN   263       /* ... the Messages screen: banners on/off */
#define PRESS_MSGAME  264       /* ... banners while a game runs on/off */
#define PRESS_BANNER  265       /* ... a message's banner: open the Messages screen */
#define PRESS_OB      300       /* 2.4, OBS: + 0 record, 1 stream, 2 mic */
#define PRESS_OBSCENE 304       /* ... + 0..5: a scene */
#define PRESS_HBGRAPH 310       /* 2.4, the PC screen: + 0 CPU, 1 GPU: their last minutes */
#define PRESS_GRBACK  312       /* ... the graph: back to the PC screen */
#define PRESS_GRSEL   313       /* ... + 0..2: CPU, GPU, fans */
#define PRESS_GRSPAN  316       /* ... + 0: 10 minutes, 1: 30 */
#define PRESS_LYOPEN  320       /* ... the music screen's cover: the words of the song */
#define PRESS_LYBACK  321       /* ... the lyrics' small cover: back to the music screen */
#define PRESS_TMOPEN  330       /* 2.5, the Game screen: MAP */
#define PRESS_TMBACK  331       /* ... the map: back to the Game screen */
#define PRESS_TMZOOM  332       /* ... + 0 zoom out, 1 zoom in */
#define PRESS_TMDONE  334       /* ... the next objective is done */
#define PRESS_TMUNDO  335       /* ... not done after all */
#define PRESS_TMEXT   336       /* ... the list of extracts */
#define PRESS_TMPBACK 337       /* ... back from it to the map */
#define PRESS_TMMAPS  338       /* ... the list of maps (when the game's log gives the wrong one) */
#define PRESS_TMPICK  340       /* ... + i: the shortest way (0) or the i-th extract */
#define PRESS_TSROW   360       /* 2.6, Tasks: + i, an app of the list */
#define PRESS_TSPREV  366       /* ... the page before */
#define PRESS_TSNEXT  367       /* ... the next page */
#define PRESS_TSMIN   368       /* ... minimise the app chosen */
#define PRESS_TSEND   369       /* ... end it (held) */
#define PRESS_TSAPPS  370       /* 2.7: the list of apps */
#define PRESS_TSBG    371       /* ... of the processes in the background */
#define PRESS_TSBYMEM 372       /* ... sorted by memory */
#define PRESS_TSBYCPU 373       /* ... by CPU */

static const char *const g_btnCmd[BTN_COUNT] = {
    "K prev\n", "K play\n", "K next\n", "K vdn\n", "K mute\n", "K vup\n"
};
static const WCHAR *const g_btnCaption[BTN_COUNT] = {
    L"previous", L"play/pause", L"next", L"quieter", L"mute", L"louder"
};

static int   g_pressed = PRESS_NONE;
static DWORD g_pressTick;
static DWORD g_repeatTick;
static int   g_dirty = 1;
static DWORD g_flashUntil;
static int   g_flashOn;
static WCHAR g_flashText[60];
static DWORD g_keysSent;

/* housekeeping */
static DWORD  g_lastMonitor;
static DWORD  g_lastAwake;
static int    g_lastAc = -2;
static DWORD  g_lastModem = 0xFFFFFFFFu;
static HANDLE g_powerReq;
static HANDLE g_evUser = NULL, g_evSystem = NULL;
static DWORD  g_startTick;

static HWND g_hwnd;
static const WCHAR *g_startMsg = L"Starting...";

/* Text on the start screen; drawn at once. */
static void show_start(const WCHAR *msg)
{
    g_startMsg = msg;
    if (g_hwnd) {
        InvalidateRect(g_hwnd, NULL, FALSE);
        UpdateWindow(g_hwnd);
    }
}

static void *nl_proc(HINSTANCE mod, const WCHAR *name)
{
    if (!mod)
        return NULL;
    return (void *)GetProcAddressW(mod, name);
}

static void set_flash(const WCHAR *text, DWORD ms)
{
    nl_wcpy(g_flashText, text, 60);
    g_flashUntil = GetTickCount() + ms;
    g_flashOn = 1;
    g_dirty = 1;
}

/* ------------------------------------------------------------------ */
/* Start-up information for the log                                    */
/* ------------------------------------------------------------------ */

static WCHAR g_tmpw[520];

/*
 * 1 = external power (the USB cable or a charger), 0 = battery,
 * -1 = unknown. A fresh reading asks the battery driver, which takes a
 * few hundred milliseconds on this device; otherwise the system's last
 * reading is returned.
 */
static int power_ac(int *battPercent, int fresh)
{
    SYSTEM_POWER_STATUS_EX ps;
    if (battPercent)
        *battPercent = -1;
    if (!g_pPowerStatus)
        return -1;
    ps.ACLineStatus = 255;
    ps.BatteryFlag = 255;
    ps.BatteryLifePercent = 255;
    if (!g_pPowerStatus(&ps, fresh ? TRUE : FALSE))
        return -1;
    if (battPercent && ps.BatteryLifePercent <= 100)
        *battPercent = (int)ps.BatteryLifePercent;
    if (ps.ACLineStatus == 1)
        return 1;
    if (ps.ACLineStatus == 0)
        return 0;
    return -1;
}

static void log_system(void)
{
    OSVERSIONINFOW vi;
    MEMORYSTATUS ms;
    SYSTEMTIME st;
    DWORD t0;
    int batt = -1, ac;

    nl_zero(&st, sizeof(st));
    GetLocalTime(&st);
    lg("clock of the device: %04u-%02u-%02u %02u:%02u:%02u; it has been running for %u s",
       (DWORD)st.wYear, (DWORD)st.wMonth, (DWORD)st.wDay, (DWORD)st.wHour, (DWORD)st.wMinute,
       (DWORD)st.wSecond, g_t0 / 1000u);

    vi.dwOSVersionInfoSize = sizeof(vi);
    vi.dwMajorVersion = vi.dwMinorVersion = vi.dwBuildNumber = 0;
    vi.dwPlatformId = 0;
    vi.szCSDVersion[0] = 0;
    if (GetVersionExW(&vi))
        lg("os %u.%u build %u", vi.dwMajorVersion, vi.dwMinorVersion, vi.dwBuildNumber);

    g_tmpw[0] = 0;
    if (SystemParametersInfoW(SPI_GETOEMINFO, 250, g_tmpw, 0)) {
        g_tmpw[250] = 0;
        lg("oem info \"%w\"", g_tmpw);
    }
    lg("screen %d x %d", g_w, g_h);

    ms.dwLength = sizeof(ms);
    ms.dwMemoryLoad = 0;
    ms.dwTotalPhys = ms.dwAvailPhys = 0;
    GlobalMemoryStatus(&ms);
    lg("memory %u KB total, %u KB free", (DWORD)(ms.dwTotalPhys >> 10),
       (DWORD)(ms.dwAvailPhys >> 10));

    t0 = GetTickCount();
    ac = power_ac(&batt, 1);
    g_acCost = GetTickCount() - t0;
    lg("power: external %d (1 yes, 0 no, -1 unknown), battery %d%%, reading took %u ms",
       ac, batt, g_acCost);
    g_lastAc = ac;
    g_acOnSince = GetTickCount();
    g_acNextFresh = g_acOnSince;
    lg("program folder \"%w\"", g_exeDir);
}

static NL_PROCESSENTRY g_pe;

#define NL_MAXPROC 48
#define NL_PROCNAME 28

static WCHAR g_procOld[NL_MAXPROC][NL_PROCNAME];
static WCHAR g_procNew[NL_MAXPROC][NL_PROCNAME];
static int   g_procOldN = -1;       /* -1: no list taken yet */

/* Names of the running programs; returns how many, -1 if not available. */
static int proc_list(WCHAR out[][NL_PROCNAME], int max)
{
    HANDLE snap;
    int count = 0;

    if (!g_pSnapshot || !g_pProcFirst || !g_pProcNext || !g_pCloseSnap)
        return -1;
    snap = g_pSnapshot(NL_TH32CS_SNAPPROCESS | NL_TH32CS_SNAPNOHEAPS, 0);
    if (snap == INVALID_HANDLE_VALUE || snap == NULL)
        return -1;
    g_pe.dwSize = sizeof(g_pe);
    g_pe.szExeFile[0] = 0;
    if (g_pProcFirst(snap, &g_pe)) {
        do {
            g_pe.szExeFile[259] = 0;
            if (count < max)
                nl_wcpy(out[count], g_pe.szExeFile, NL_PROCNAME);
            count++;
            g_pe.dwSize = sizeof(g_pe);
            g_pe.szExeFile[0] = 0;
        } while (count < 200 && g_pProcNext(snap, &g_pe));
    }
    g_pCloseSnap(snap);
    return count < max ? count : max;
}

static int proc_in(WCHAR list[][NL_PROCNAME], int n, const WCHAR *name)
{
    int i;
    for (i = 0; i < n; i++)
        if (nl_wieq(list[i], name))
            return 1;
    return 0;
}

static void log_processes(void)
{
    int i;
    g_procOldN = proc_list(g_procOld, NL_MAXPROC);
    for (i = 0; i < g_procOldN; i++)
        lg("running: %w", g_procOld[i]);
}

/* Logs programs that were started or have ended since the last look. */
static void proc_watch(void)
{
    int n, i;
    if (g_procOldN < 0)
        return;
    n = proc_list(g_procNew, NL_MAXPROC);
    if (n < 0)
        return;
    for (i = 0; i < n; i++)
        if (!proc_in(g_procOld, g_procOldN, g_procNew[i]))
            lg("programs: \"%w\" was started", g_procNew[i]);
    for (i = 0; i < g_procOldN; i++)
        if (!proc_in(g_procNew, n, g_procOld[i]))
            lg("programs: \"%w\" has ended", g_procOld[i]);
    for (i = 0; i < n; i++)
        nl_wcpy(g_procOld[i], g_procNew[i], NL_PROCNAME);
    g_procOldN = n;
}

/* Which of the system's USB signals exist (looked at, never touched). */
static void log_events(void)
{
    static const WCHAR *const names[] = {
        L"EVENT_USB_SHOW", L"USB_DISMOUNT_EVENT", L"BG_USB_IN", L"BG_USB_OUT", NULL
    };
    int i;
    if (!g_pOpenEvent)
        return;
    for (i = 0; names[i]; i++) {
        HANDLE h = g_pOpenEvent(0x001F0003u, FALSE, names[i]);
        lg("signal \"%w\": %s", names[i], h ? "exists" : "not there");
        if (h)
            CloseHandle(h);
    }
}

/* ------------------------------------------------------------------ */
/* USB function bus                                                    */
/* ------------------------------------------------------------------ */

static NL_DEVINFO g_di;
static NL_UFN_INFO g_ci;

static void di_reset(void)
{
    g_di.dwSize = sizeof(g_di);
    g_di.hDevice = NULL;
    g_di.hParentDevice = NULL;
    g_di.szLegacyName[0] = 0;
    g_di.szDeviceKey[0] = 0;
    g_di.szDeviceName[0] = 0;
    g_di.szBusName[0] = 0;
}

static void di_terminate(void)
{
    g_di.szLegacyName[5] = 0;
    g_di.szDeviceKey[259] = 0;
    g_di.szDeviceName[259] = 0;
    g_di.szBusName[259] = 0;
}

/* Finds the bus name of the USB function controller. */
static int ufn_find(void)
{
    int pass;
    if (!g_pFindFirstDevice)
        return 0;
    for (pass = 0; pass < 3; pass++) {
        HANDLE hf;
        di_reset();
        if (pass == 0)
            hf = g_pFindFirstDevice(NL_SEARCH_GUID, g_ufnGuid, &g_di);
        else
            hf = g_pFindFirstDevice(NL_SEARCH_LEGACYNAME,
                                    pass == 1 ? L"UFN*" : L"OTG*", &g_di);
        if (hf == INVALID_HANDLE_VALUE || hf == NULL)
            continue;
        di_terminate();
        FindClose(hf);
        if (!g_di.szBusName[0])
            continue;
        nl_wcpy(g_busName, g_di.szBusName, 260);
        nl_wcpy(g_busLegacy, g_di.szLegacyName, 8);
        lg("usb bus: \"%w\" (%w), found by search %d", g_busName, g_di.szLegacyName, pass);
        return 1;
    }
    return 0;
}

static int ufn_open(void)
{
    if (g_ufn != INVALID_HANDLE_VALUE)
        return 1;
    if (!g_busName[0] && !ufn_find()) {
        lg("usb bus: not found");
        return 0;
    }
    g_ufn = CreateFileW(g_busName, GENERIC_READ, FILE_SHARE_READ, NULL,
                        OPEN_EXISTING, 0, NULL);
    if (g_ufn == INVALID_HANDLE_VALUE) {
        DWORD e = GetLastError();
        g_ufn = CreateFileW(g_busName, GENERIC_READ | GENERIC_WRITE,
                            FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                            OPEN_EXISTING, 0, NULL);
        if (g_ufn == INVALID_HANDLE_VALUE) {
            lg("usb bus: open failed, errors %u / %u", e, GetLastError());
            return 0;
        }
    }
    return 1;
}

static void ufn_close(void)
{
    if (g_ufn != INVALID_HANDLE_VALUE) {
        CloseHandle(g_ufn);
        g_ufn = INVALID_HANDLE_VALUE;
    }
}

/* Reads the current or the default client name. out holds 128 chars. */
static int ufn_get(DWORD code, WCHAR *out)
{
    DWORD got = 0;
    out[0] = 0;
    nl_zero(&g_ci, sizeof(g_ci));
    if (!DeviceIoControl(g_ufn, code, NULL, 0, &g_ci, sizeof(g_ci), &got, NULL))
        return 0;
    g_ci.szName[NL_UFN_NAME_MAX - 1] = 0;
    nl_wcpy(out, g_ci.szName, NL_UFN_NAME_MAX);
    return 1;
}

static DWORD g_ufnErr;      /* error code of the last failed change request */

/* Sends a "change client" request (current or default). */
static int ufn_set(DWORD code, const WCHAR *name)
{
    DWORD got = 0, e1, e2;
    nl_zero(&g_ci, sizeof(g_ci));
    nl_wcpy(g_ci.szName, name, NL_UFN_NAME_MAX);
    /* documented input: the client name alone (128 characters) */
    if (DeviceIoControl(g_ufn, code, &g_ci, sizeof(g_ci.szName), NULL, 0, &got, NULL))
        return 1;
    e1 = GetLastError();
    g_ufnErr = e1;
    if (e1 != ERROR_INVALID_PARAMETER && e1 != 122 && e1 != 24) {
        lg("usb: request %x for \"%w\" failed, error %u", code, name, e1);
        return 0;
    }
    /* some builds want the whole name + description structure */
    if (DeviceIoControl(g_ufn, code, &g_ci, sizeof(g_ci), NULL, 0, &got, NULL))
        return 1;
    e2 = GetLastError();
    g_ufnErr = e2;
    lg("usb: request %x for \"%w\" failed, errors %u / %u", code, name, e1, e2);
    return 0;
}

static void ufn_log_available(void)
{
    DWORD got = 0;
    int i;
    g_serialOffered = 0;
    if (!DeviceIoControl(g_ufn, NL_IOCTL_UFN_ENUM_SETUP, NULL, 0, NULL, 0, &got, NULL)) {
        lg("usb: client list not available, error %u", GetLastError());
        return;
    }
    for (i = 0; i < 16; i++) {
        nl_zero(&g_ci, sizeof(g_ci));
        got = 0;
        if (!DeviceIoControl(g_ufn, NL_IOCTL_UFN_ENUM, NULL, 0, &g_ci, sizeof(g_ci), &got, NULL))
            break;
        g_ci.szName[NL_UFN_NAME_MAX - 1] = 0;
        lg("usb: offers \"%w\"", g_ci.szName);
        if (nl_wieq(g_ci.szName, NL_SERIAL_CLIENT))
            g_serialOffered = 1;
    }
}

/* DefaultClientDriver from the registry (what the device loads at boot). */
static int reg_default_client(WCHAR *out)
{
    HKEY h = NULL;
    DWORD type = 0, cb = (NL_UFN_NAME_MAX - 1) * sizeof(WCHAR);
    LONG rc;
    int i;
    for (i = 0; i < NL_UFN_NAME_MAX; i++)
        out[i] = 0;
    if (RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"Drivers\\USB\\FunctionDrivers", 0, 0, &h) != ERROR_SUCCESS)
        return 0;
    rc = RegQueryValueExW(h, L"DefaultClientDriver", NULL, &type, (BYTE *)out, &cb);
    RegCloseKey(h);
    out[NL_UFN_NAME_MAX - 1] = 0;
    if (rc != ERROR_SUCCESS || type != REG_SZ) {
        out[0] = 0;
        return 0;
    }
    return 1;
}

/* A number stored in the same registry key (read only, for the log). */
static int reg_usb_dword(const WCHAR *name, DWORD *out)
{
    HKEY h = NULL;
    DWORD type = 0, cb = sizeof(DWORD), v = 0;
    LONG rc;
    if (RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"Drivers\\USB\\FunctionDrivers", 0, 0, &h) != ERROR_SUCCESS)
        return 0;
    rc = RegQueryValueExW(h, name, NULL, &type, (BYTE *)&v, &cb);
    RegCloseKey(h);
    if (rc != ERROR_SUCCESS || type != REG_DWORD || cb != sizeof(DWORD))
        return 0;
    *out = v;
    return 1;
}

static DWORD g_regErr;      /* error code of the last failed registry write */

static int reg_usb_set_dword(const WCHAR *name, DWORD v)
{
    HKEY h = NULL;
    LONG rc;
    rc = RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"Drivers\\USB\\FunctionDrivers", 0, 0, &h);
    if (rc != ERROR_SUCCESS) {
        g_regErr = (DWORD)rc;
        return 0;
    }
    rc = RegSetValueExW(h, name, 0, REG_DWORD, (const BYTE *)&v, sizeof(v));
    RegCloseKey(h);
    g_regErr = (DWORD)rc;
    return rc == ERROR_SUCCESS;
}

/* ---- the USB serial number (see NL_USB_SERIAL) ---- */
static WCHAR g_snOld[130];
static int   g_snState;     /* 0 not touched, 1 set (there was none), 2 set (old one kept in g_snOld) */

static void serial_number_set(void)
{
    HKEY h = NULL;
    DWORD type = 0, cb = sizeof(g_snOld) - sizeof(WCHAR);
    LONG rc;
    if (g_snState)
        return;
    rc = RegOpenKeyExW(HKEY_LOCAL_MACHINE, NL_SERIAL_KEY, 0, 0, &h);
    if (rc != ERROR_SUCCESS) {
        lg("usb: serial number not set (registry key not opened, error %d)", (int)rc);
        return;
    }
    for (cb = 0; cb < 130; cb++)
        g_snOld[cb] = 0;
    cb = sizeof(g_snOld) - sizeof(WCHAR);
    rc = RegQueryValueExW(h, L"SerialNumber", NULL, &type, (BYTE *)g_snOld, &cb);
    g_snOld[129] = 0;
    if (rc == ERROR_SUCCESS && type == REG_SZ && nl_wieq(g_snOld, NL_USB_SERIAL)) {
        /* an earlier run did not get to take it back: keep it, take it back this time */
        g_snState = 1;
        RegCloseKey(h);
        lg("usb: serial number \"%w\" already set", NL_USB_SERIAL);
        return;
    }
    g_snState = (rc == ERROR_SUCCESS && type == REG_SZ) ? 2 : 1;
    rc = RegSetValueExW(h, L"SerialNumber", 0, REG_SZ, (const BYTE *)NL_USB_SERIAL,
                        (DWORD)sizeof(NL_USB_SERIAL));
    RegCloseKey(h);
    if (rc != ERROR_SUCCESS) {
        g_snState = 0;
        lg("usb: serial number not set (error %d)", (int)rc);
        return;
    }
    if (g_snState == 2)
        lg("usb: serial number \"%w\" set (was \"%w\")", NL_USB_SERIAL, g_snOld);
    else
        lg("usb: serial number \"%w\" set (there was none): the PC knows the Navigon in every USB socket",
           NL_USB_SERIAL);
}

static void serial_number_restore(void)
{
    HKEY h = NULL;
    LONG rc;
    if (!g_snState)
        return;
    rc = RegOpenKeyExW(HKEY_LOCAL_MACHINE, NL_SERIAL_KEY, 0, 0, &h);
    if (rc == ERROR_SUCCESS) {
        if (g_snState == 2)
            rc = RegSetValueExW(h, L"SerialNumber", 0, REG_SZ, (const BYTE *)g_snOld,
                                (DWORD)((nl_wlen(g_snOld) + 1) * sizeof(WCHAR)));
        else
            rc = RegDeleteValueW(h, L"SerialNumber");
        RegCloseKey(h);
    }
    lg("usb: serial number taken back (%s)", rc == ERROR_SUCCESS ? "done" : "failed");
    g_snState = 0;
}

static void log_disk_mode_flag(const char *when)
{
    DWORD v = 0;
    if (reg_usb_dword(L"DisableUsbDiskMode", &v))
        lg("usb: registry DisableUsbDiskMode %s: %u", when, v);
    else
        lg("usb: registry DisableUsbDiskMode %s: not present", when);
}

/* ------------------------------------------------------------------ */
/* COM port devices                                                    */
/* ------------------------------------------------------------------ */

#define NL_MAXCOM 16

typedef struct {
    WCHAR legacy[8];    /* "COM3:" or empty */
    WCHAR dev[48];      /* "$device\COM3" */
    WCHAR key[120];     /* registry key the driver was loaded from */
    HANDLE hdev;        /* the system's handle of this driver instance */
} NL_COM;

static NL_COM g_comBefore[NL_MAXCOM];
static int    g_comBeforeN = -1;       /* -1: no list taken */
static NL_COM g_comNow[NL_MAXCOM];

static int com_list(NL_COM *out, int max)
{
    HANDLE hf;
    int n = 0, guard = 0;
    if (!g_pFindFirstDevice || !g_pFindNextDevice)
        return 0;
    di_reset();
    hf = g_pFindFirstDevice(NL_SEARCH_DEVICENAME, L"*", &g_di);
    if (hf == INVALID_HANDLE_VALUE || hf == NULL) {
        di_reset();
        hf = g_pFindFirstDevice(NL_SEARCH_LEGACYNAME, L"*", &g_di);
    }
    if (hf == INVALID_HANDLE_VALUE || hf == NULL)
        return 0;
    do {
        di_terminate();
        if (nl_wistarts(g_di.szLegacyName, L"COM") ||
            nl_wicontains(g_di.szDeviceName, L"\\COM")) {
            if (n < max) {
                nl_wcpy(out[n].legacy, g_di.szLegacyName, 8);
                nl_wcpy(out[n].dev, g_di.szDeviceName, 48);
                nl_wcpy(out[n].key, g_di.szDeviceKey, 120);
                out[n].hdev = g_di.hDevice;
                n++;
            }
        }
        di_reset();
    } while (++guard < 400 && g_pFindNextDevice(hf, &g_di));
    FindClose(hf);
    return n;
}

static int com_known_before(const NL_COM *c)
{
    int i;
    for (i = 0; i < g_comBeforeN; i++) {
        if (nl_wieq(g_comBefore[i].legacy, c->legacy) && nl_wieq(g_comBefore[i].dev, c->dev))
            return 1;
    }
    return 0;
}

/* The COM port that belongs to the USB serial client, if it exists. */
static int com_find_usb(NL_COM *found)
{
    int n = com_list(g_comNow, NL_MAXCOM), i;
    for (i = 0; i < n; i++) {
        if (nl_wicontains(g_comNow[i].key, NL_SERIAL_CLIENT)) {
            *found = g_comNow[i];
            return 1;
        }
    }
    /* fall back to "a COM port that was not there before the switch" */
    if (g_comBeforeN >= 0) {
        for (i = 0; i < n; i++) {
            if (!com_known_before(&g_comNow[i])) {
                *found = g_comNow[i];
                return 1;
            }
        }
    }
    return 0;
}

static void com_log(const char *what, const NL_COM *list, int n)
{
    int i;
    for (i = 0; i < n; i++)
        lg("%s: \"%w\" \"%w\" key \"%w\" id %x", what, list[i].legacy, list[i].dev, list[i].key,
           (DWORD)(NL_UPTR)list[i].hdev);
    if (n == 0)
        lg("%s: (none)", what);
}

/* ------------------------------------------------------------------ */
/* Serial port                                                         */
/* ------------------------------------------------------------------ */

static void port_close(void)
{
    if (g_port != INVALID_HANDLE_VALUE) {
        CloseHandle(g_port);
        g_port = INVALID_HANDLE_VALUE;
    }
    g_portOpen = 0;
}

static int port_open(const NL_COM *c)
{
    const WCHAR *name = c->legacy[0] ? c->legacy : c->dev;
    NL_DCB dcb;
    NL_TIMEOUTS to;
    DWORD st = 0;

    port_close();
    g_port = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    if (g_port == INVALID_HANDLE_VALUE) {
        DWORD e1 = GetLastError(), e2 = 0;
        if (c->legacy[0] && c->dev[0]) {
            name = c->dev;
            g_port = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, NULL,
                                 OPEN_EXISTING, 0, NULL);
            if (g_port == INVALID_HANDLE_VALUE)
                e2 = GetLastError();
        }
        if (g_port == INVALID_HANDLE_VALUE) {
            if (g_openTries < 3 || (g_openTries % 30) == 0)
                lg("port: cannot open \"%w\" / \"%w\", errors %u / %u",
                   c->legacy, c->dev, e1, e2);
            return 0;
        }
    }
    nl_wcpy(g_portName, c->legacy[0] ? c->legacy : c->dev, 64);
    lg("port: opened \"%w\"", name);

    if (g_pGetCommState && g_pSetCommState) {
        nl_zero(&dcb, sizeof(dcb));
        dcb.DCBlength = sizeof(dcb);
        if (!g_pGetCommState(g_port, &dcb)) {
            lg("port: GetCommState failed, error %u", GetLastError());
            nl_zero(&dcb, sizeof(dcb));
            dcb.DCBlength = sizeof(dcb);
        }
        dcb.BaudRate = 115200;
        dcb.ByteSize = 8;
        dcb.Parity = 0;
        dcb.StopBits = 0;
        /* no flow control of any kind; DTR and RTS on */
        dcb.fFlags &= ~(NL_DCB_OUTXCTS | NL_DCB_OUTXDSR | NL_DCB_DSRSENS | NL_DCB_OUTX |
                        NL_DCB_INX | NL_DCB_ABORT | NL_DCB_DTRMASK | NL_DCB_RTSMASK);
        dcb.fFlags |= NL_DCB_BINARY | NL_DCB_DTRON | NL_DCB_RTSON;
        if (!g_pSetCommState(g_port, &dcb))
            lg("port: SetCommState failed, error %u", GetLastError());
    } else {
        lg("port: serial settings functions are missing");
    }

    if (g_pSetCommTimeouts) {
        /* reads return at once with what is there; writes give up after 300 ms */
        to.ReadIntervalTimeout = 0xFFFFFFFFu;
        to.ReadTotalTimeoutMultiplier = 0;
        to.ReadTotalTimeoutConstant = 0;
        to.WriteTotalTimeoutMultiplier = 0;
        to.WriteTotalTimeoutConstant = 300;
        if (!g_pSetCommTimeouts(g_port, &to))
            lg("port: SetCommTimeouts failed, error %u", GetLastError());
    } else {
        lg("port: SetCommTimeouts is missing");
    }
    if (g_pPurgeComm)
        g_pPurgeComm(g_port, NL_PURGE_RXCLEAR | NL_PURGE_TXCLEAR);
    if (g_pEscapeComm) {
        g_pEscapeComm(g_port, NL_SETDTR);
        g_pEscapeComm(g_port, NL_SETRTS);
    }
    if (g_pModemStatus && g_pModemStatus(g_port, &st)) {
        lg("port: line state 0x%02x (0x20 = PC has the port open)", st);
        g_lastModem = st;
    }

    g_portOpen = 1;
    g_readErrors = 0;
    g_txFail = 0;
    g_txHold = 0;
    g_lineLen = 0;
    g_lineBad = 0;
    return 1;
}

static int port_write(const char *s)
{
    DWORD n = 0, done = 0;
    if (!g_portOpen)
        return 0;
    if (g_txHold) {
        if ((int)(GetTickCount() - g_txHoldUntil) < 0)
            return 0;
        g_txHold = 0;
    }
    while (s[n])
        n++;
    if (!WriteFile(g_port, s, n, &done, NULL) || done != n) {
        DWORD e = GetLastError();
        g_txFail++;
        if (g_txFail == 1 || (g_txFail % 100) == 0)
            lg("port: write failed (%u of %u bytes), error %u, %d in a row", done, n, e, g_txFail);
        /* what could not be sent now must not arrive later: a key press
         * that shows up seconds late would be worse than a lost one */
        if (g_pPurgeComm)
            g_pPurgeComm(g_port, NL_PURGE_TXABORT | NL_PURGE_TXCLEAR);
        /* a write that fails takes its whole timeout: after three in a
         * row, try only once every 3 seconds */
        if (g_txFail >= 3) {
            g_txHold = 1;
            g_txHoldUntil = GetTickCount() + 3000;
        }
        return 0;
    }
    if (g_txFail)
        lg("port: writing works again after %d failures", g_txFail);
    g_txFail = 0;
    g_txLines++;
    return 1;
}

/* ------------------------------------------------------------------ */
/* Protocol: lines from the PC                                         */
/* ------------------------------------------------------------------ */

/* decimal number of 1..4 digits, otherwise -1 */
static int parse_num(const char *s, int len)
{
    int v = 0, i;
    if (len < 1 || len > 4)
        return -1;
    for (i = 0; i < len; i++) {
        if (s[i] < '0' || s[i] > '9')
            return -1;
        v = v * 10 + (s[i] - '0');
    }
    return v;
}

/* a valid line has arrived */
static void rx_good(void)
{
    g_rxOk++;
    g_lastRx = GetTickCount();
    g_haveRx = 1;
    if (g_rxOk == 1)
        lg("link: first valid line from the PC");
}

/*
 * "S ct=54 gt=61 cl=12 gl=30 rm=41 tm=1432 pl=1 cn=3 np=1"
 * ct/gt: CPU/GPU temperature, cl/gl: CPU/GPU load, rm: memory in use,
 * tm: PC clock as HHMM, pl: player (0 nothing, 1 playing, 2 paused),
 * cn: what the player can do (1 previous + 2 next), np: 1 = this PC
 * program also sends cover and text. A missing key or the value "-" means
 * "not known". Unknown keys are ignored.
 */
static void on_stats(const char *s, int n)
{
    NL_STATS st = { -1, -1, -1, -1, -1, -1, -1, 0, 0 };
    int i = 1;

    while (i < n) {
        int start, eq = -1, v;
        while (i < n && s[i] == ' ')
            i++;
        start = i;
        while (i < n && s[i] != ' ') {
            if (s[i] == '=' && eq < 0)
                eq = i;
            i++;
        }
        if (eq < 0 || eq - start != 2)
            continue;
        v = parse_num(s + eq + 1, i - eq - 1);
        if (v < 0)
            continue;
        if (s[start] == 'c' && s[start + 1] == 't') {
            if (v <= 150)
                st.ct = v;
        } else if (s[start] == 'g' && s[start + 1] == 't') {
            if (v <= 150)
                st.gt = v;
        } else if (s[start] == 'c' && s[start + 1] == 'l') {
            st.cl = v > 100 ? 100 : v;
        } else if (s[start] == 'g' && s[start + 1] == 'l') {
            st.gl = v > 100 ? 100 : v;
        } else if (s[start] == 'r' && s[start + 1] == 'm') {
            st.rm = v > 100 ? 100 : v;
        } else if (s[start] == 't' && s[start + 1] == 'm') {
            if (v / 100 < 24 && v % 100 < 60) {
                st.tmH = v / 100;
                st.tmM = v % 100;
            }
        } else if (s[start] == 'p' && s[start + 1] == 'l') {
            if (v <= 2)
                st.pl = v;
        } else if (s[start] == 'c' && s[start + 1] == 'n') {
            st.cn = v & 3;
        } else if (s[start] == 'n' && s[start + 1] == 'p') {
            if (v == 1 && !g_pcMedia) {
                g_pcMedia = 1;
                g_pcOld = 0;
                g_npDirty |= NPD_TEXT;
                g_dirty = 1;
            }
        }
    }
    if (st.ct != g_st.ct || st.gt != g_st.gt || st.cl != g_st.cl || st.gl != g_st.gl ||
        st.rm != g_st.rm) {
        g_npDirty |= NPD_TILES;
        g_dirty = 1;
    }
    if (st.tmH != g_st.tmH || st.tmM != g_st.tmM) {
        g_npDirty |= NPD_CLOCK;
        g_dirty = 1;
    }
    if (st.pl != g_st.pl || st.cn != g_st.cn) {
        g_npDirty |= NPD_PLAYER;
        g_dirty = 1;
    }
    g_st = st;
    rx_good();
}

static void np_on_image(const char *p, const char *end);
static void np_on_row(const char *p, const char *end);
static void np_on_query(const char *p, const char *end);
static void md_on_line(char kind, const char *p, const char *end);

/*
 * Lines from the PC, told apart by their first letter:
 *   S   values, once a second (on_stats)
 *   I   a picture begins    \
 *   R   one line of it       >  cover and text of the now-playing screen
 *   Q   "how far are you?"  /
 *   D   Discord: voice channel, who talks, mute and deafen   \
 *   X   mixer: volume of the PC and its programs              > since 1.3
 *   W   weather                                               |
 *   T   the PC's date and time                               /
 */
static void on_line(const char *s, int n)
{
    if (n >= 1 && (n == 1 || s[1] == ' ')) {
        if (s[0] == 'S') {
            on_stats(s, n);
            return;
        }
        if (g_npOn && n > 2) {
            if (s[0] == 'I') {
                np_on_image(s + 2, s + n);
                return;
            }
            if (s[0] == 'R') {
                np_on_row(s + 2, s + n);
                return;
            }
            if (s[0] == 'Q') {
                np_on_query(s + 2, s + n);
                return;
            }
            if (s[0] == 'D' || s[0] == 'X' || s[0] == 'W' || s[0] == 'T' || s[0] == 'B' || s[0] == 'P' ||
                s[0] == 'G' || s[0] == 'N' || s[0] == 'L' || s[0] == 'E' || s[0] == 'O' || s[0] == 'V' || s[0] == 'Y' ||
                s[0] == 'U' || s[0] == 'J' || s[0] == 'Z' || s[0] == 'F' || s[0] == 'K') {
                md_on_line(s[0], s + 2, s + n);
                return;
            }
        }
    }
    g_rxBad++;
}

static void log_first_bytes(void)
{
    int i;
    if (g_firstLogged || !g_log.open)
        return;
    g_firstLogged = 1;
    wr_f(&g_log, "[%4u.%03u] link: first %d bytes received:",
         (GetTickCount() - g_t0) / 1000u, (GetTickCount() - g_t0) % 1000u, g_firstN);
    for (i = 0; i < g_firstN; i++)
        wr_f(&g_log, " %02x", (DWORD)g_first[i]);
    wr_nl(&g_log);
}

static void feed(const BYTE *p, DWORD n)
{
    DWORD i;
    g_rxBytes += n;
    for (i = 0; i < n; i++) {
        BYTE c = p[i];
        if (g_firstN < (int)sizeof(g_first)) {
            g_first[g_firstN++] = c;
            if (g_firstN == (int)sizeof(g_first))
                log_first_bytes();
        }
        if (c == '\n') {
            if (g_lineBad)
                g_rxBad++;
            else
                on_line(g_line, g_lineLen);
            g_lineLen = 0;
            g_lineBad = 0;
            if (!g_firstLogged)
                log_first_bytes();
        } else if (c == '\r') {
            /* ignored */
        } else if (c < 0x20 || c > 0x7E || g_lineLen >= (int)sizeof(g_line) - 1) {
            g_lineBad = 1;
        } else {
            g_line[g_lineLen++] = (char)c;
        }
    }
}

static BYTE g_rbuf[256];

static void port_poll(void)
{
    int rounds;
    if (!g_portOpen)
        return;
    for (rounds = 0; rounds < 8; rounds++) {
        DWORD got = 0;
        if (!ReadFile(g_port, g_rbuf, sizeof(g_rbuf), &got, NULL)) {
            g_readErrors++;
            if (g_readErrors == 1)
                lg("port: read failed, error %u", GetLastError());
            if (g_readErrors >= 5) {
                lg("port: closing after repeated read errors");
                port_close();
                g_lastOpenTry = GetTickCount();
            }
            return;
        }
        g_readErrors = 0;
        if (got == 0)
            return;
        if (got > sizeof(g_rbuf))
            got = sizeof(g_rbuf);
        feed(g_rbuf, got);
    }
}

/* ------------------------------------------------------------------ */
/* One-time system information file (for troubleshooting)              */
/* ------------------------------------------------------------------ */

static NL_WR g_sys;
static BYTE  g_fbuf[4096];

static int ascii_has(const char *s, int n, const char *word)
{
    int i, j;
    for (i = 0; i < n; i++) {
        for (j = 0; word[j] && i + j < n; j++) {
            char c = s[i + j];
            if (c >= 'A' && c <= 'Z')
                c = (char)(c + 32);
            if (c != word[j])
                break;
        }
        if (!word[j])
            return 1;
    }
    return 0;
}

static int string_wanted(const char *s, int n)
{
    static const char *const words[] = {
        "usb", "otg", "event", "cable", "disk", "boot", "autorun", ".exe", ".dll",
        ".mscr", "ioctl", "iocontrol", "power", "sleep", "suspend", "wake", "host",
        "storage", "serial", "client", "charg", "vbus", "plug", "attach", "detect",
        "connect", "notif", "queue", "mode", "mass", "ufn", "regopen", "regset",
        "regquery", "createfile", "backlight", "batt", "drivers\\", "software\\",
        "system\\", "$bus", "\\windows", "\\my flash", NULL
    };
    int i;
    for (i = 0; words[i]; i++)
        if (ascii_has(s, n, words[i]))
            return 1;
    /* device names like "UTL0:" */
    if (n >= 5 && n <= 6 && s[n - 1] == ':' && s[n - 2] >= '0' && s[n - 2] <= '9')
        return 1;
    return 0;
}

typedef struct {
    char buf[100];
    int  n;
} NL_RUN;

static int g_strLines, g_strMax, g_strFiltered;
static NL_RUN g_runA, g_runU;
static int  g_scanPhase;    /* 16-bit text: 1 = low byte seen, waiting for the zero */
static char g_scanCand;

static void run_end(NL_RUN *r, char tag)
{
    if (r->n >= 5 && g_strLines < g_strMax &&
        (!g_strFiltered || string_wanted(r->buf, r->n))) {
        int i;
        wr_raw(&g_sys, tag);
        wr_raw(&g_sys, ' ');
        for (i = 0; i < r->n; i++)
            wr_raw(&g_sys, r->buf[i]);
        wr_nl(&g_sys);
        g_strLines++;
    }
    r->n = 0;
}

static void run_add(NL_RUN *r, char c, char tag)
{
    if (r->n >= (int)sizeof(r->buf)) {
        /* very long text: emit in pieces */
        run_end(r, tag);
    }
    r->buf[r->n++] = c;
}

static void scan_begin(int filtered, int maxLines)
{
    g_runA.n = 0;
    g_runU.n = 0;
    g_scanPhase = 0;
    g_scanCand = 0;
    g_strLines = 0;
    g_strMax = maxLines;
    g_strFiltered = filtered;
}

/* Text does not continue past this point (end of the data, or a gap). */
static void scan_break(void)
{
    if (g_runA.n)
        run_end(&g_runA, 'A');
    if (g_runU.n)
        run_end(&g_runU, 'U');
    g_scanPhase = 0;
}

/* Finds readable text, 8-bit and 16-bit, in the next piece of data. */
static void scan_bytes(const BYTE *p, DWORD n)
{
    DWORD i;
    for (i = 0; i < n; i++) {
        BYTE c = p[i];
        int printable = (c >= 0x20 && c <= 0x7E);
        /* 8-bit text */
        if (printable)
            run_add(&g_runA, (char)c, 'A');
        else if (g_runA.n)
            run_end(&g_runA, 'A');
        /* 16-bit text: printable byte followed by a zero byte */
        if (g_scanPhase == 1) {
            if (c == 0) {
                run_add(&g_runU, g_scanCand, 'U');
                g_scanPhase = 0;
                continue;
            }
            if (g_runU.n)
                run_end(&g_runU, 'U');
            g_scanPhase = 0;
        }
        if (printable) {
            g_scanCand = (char)c;
            g_scanPhase = 1;
        } else if (g_runU.n) {
            run_end(&g_runU, 'U');
        }
    }
}

/* Lists readable text found inside a file. */
static void dump_strings(const WCHAR *path, int filtered, int maxLines)
{
    HANDLE h;
    DWORD total = 0;

    wr_nl(&g_sys);
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                    OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        wr_f(&g_sys, "==== text in \"%w\": cannot open, error %u ====", path, GetLastError());
        wr_nl(&g_sys);
        return;
    }
    wr_f(&g_sys, "==== text in \"%w\"%s (A = 8-bit, U = 16-bit) ====", path,
         filtered ? ", selected lines" : "");
    wr_nl(&g_sys);

    scan_begin(filtered, maxLines);
    for (;;) {
        DWORD got = 0;
        if (!ReadFile(h, g_fbuf, sizeof(g_fbuf), &got, NULL) || got == 0)
            break;
        if (got > sizeof(g_fbuf))
            got = sizeof(g_fbuf);
        scan_bytes(g_fbuf, got);
        total += got;
        if (total >= 8u * 1024u * 1024u || g_strLines >= g_strMax)
            break;
    }
    scan_break();
    CloseHandle(h);
    wr_f(&g_sys, "---- %u bytes read, %d lines ----", total, g_strLines);
    wr_nl(&g_sys);
    wr_flush(&g_sys);
}

/* ------------------------------------------------------------------ */
/* Copies of system programs for troubleshooting (navilink_extra.bin)  */
/* ------------------------------------------------------------------ */

/*
 * One file that collects what is needed to find out why the USB link
 * does not come up on a particular device: a copy of the menu program
 * that reacts to the USB cable and, where the system lets a program look
 * at them, the built-in USB drivers as they sit in memory. Nothing in it
 * is personal. Layout: entries one after the other, each with a 64-byte
 * header; a memory picture has a 64-byte page map next ('1' = page read,
 * '0' = not readable, '-' = not part of it); then the bytes.
 */
typedef struct {
    char  magic[4];     /* "NLX1" */
    char  name[44];
    DWORD kind;         /* 1 = file, 2 = memory picture */
    DWORD base;         /* memory picture: address of the first byte */
    DWORD length;       /* number of bytes after the header (and page map) */
    DWORD spare;
} NL_XHDR;

static HANDLE extra_open(void)
{
    HANDLE h;
    if (!g_extraPath[0])
        return INVALID_HANDLE_VALUE;
    h = CreateFileW(g_extraPath, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                    OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE)
        SetFilePointer(h, 0, NULL, FILE_END);
    return h;
}

static int extra_put(HANDLE x, const void *p, DWORD n)
{
    DWORD done = 0;
    if (x == INVALID_HANDLE_VALUE)
        return 0;
    return WriteFile(x, p, n, &done, NULL) && done == n;
}

static int extra_header(HANDLE x, const char *name, DWORD kind, DWORD base, DWORD length)
{
    NL_XHDR hd;
    int i;
    nl_zero(&hd, sizeof(hd));
    hd.magic[0] = 'N';
    hd.magic[1] = 'L';
    hd.magic[2] = 'X';
    hd.magic[3] = '1';
    for (i = 0; name[i] && i < (int)sizeof(hd.name) - 1; i++)
        hd.name[i] = name[i];
    hd.kind = kind;
    hd.base = base;
    hd.length = length;
    return extra_put(x, &hd, sizeof(hd));
}

/* Free space in the folder of the log, in KB; 0xFFFFFFFF = not known. */
static DWORD free_kb(void)
{
    NL_U64 avail, total, all;
    if (!g_pDiskFree || !g_dataDir[0])
        return 0xFFFFFFFFu;
    avail.lo = avail.hi = 0;
    total.lo = total.hi = 0;
    all.lo = all.hi = 0;
    if (!g_pDiskFree(g_dataDir, &avail, &total, &all))
        return 0xFFFFFFFFu;
    if (avail.hi >= 0x400u)
        return 0xFFFFFFFEu;
    return (avail.lo >> 10) | (avail.hi << 22);
}

#define NL_COPY_MAX (8u * 1024u * 1024u)

static WCHAR g_progress[48];

/* Copying takes a while on the first start: say how far it is. */
static void show_progress(DWORD done, DWORD all)
{
    nl_wcpy(g_progress, L"Reading system information... ", 48);
    nl_wcat_uint(g_progress, all ? (DWORD)(done / (all / 100u + 1u)) : 0, 48);
    nl_wcat(g_progress, L"%", 48);
    show_start(g_progress);
}

/* Appends a copy of one file. */
static void extra_add_file(HANDLE x, const WCHAR *path, const char *name)
{
    HANDLE h;
    DWORD size, total = 0, shown = 0;

    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                    OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        lg("copy: \"%w\" cannot be opened, error %u", path, GetLastError());
        return;
    }
    size = GetFileSize(h, NULL);
    if (size == 0 || size > NL_COPY_MAX) {
        lg("copy: \"%w\" left out, size %u", path, size);
        CloseHandle(h);
        return;
    }
    if (!extra_header(x, name, 1, 0, size)) {
        lg("copy: writing failed, error %u", GetLastError());
        CloseHandle(h);
        return;
    }
    while (total < size) {
        DWORD want = size - total, got = 0;
        if (want > sizeof(g_fbuf))
            want = sizeof(g_fbuf);
        if (!ReadFile(h, g_fbuf, want, &got, NULL) || got == 0 || got > want) {
            /* keep the entries in step: fill the rest with zeros */
            nl_zero(g_fbuf, (int)sizeof(g_fbuf));
            got = want;
        }
        if (!extra_put(x, g_fbuf, got)) {
            lg("copy: writing failed after %u bytes, error %u", total, GetLastError());
            break;
        }
        total += got;
        if (total - shown >= 256u * 1024u) {
            shown = total;
            show_progress(total, size);
        }
    }
    CloseHandle(h);
    lg("copy: \"%w\", %u of %u bytes", path, total, size);
}

/*
 * Made once, at the first start: a copy of the Navigon's own menu
 * program, which decides what happens when the USB cable goes in. It
 * sits in the device's built-in memory, where a PC cannot get at it.
 */
static void write_extra_copies(void)
{
    HANDLE x;
    DWORD kb;

    if (!g_extraPath[0] || GetFileAttributesW(g_extraPath) != 0xFFFFFFFFu)
        return;
    kb = free_kb();
    if (kb < 12u * 1024u) {
        lg("copy: only %u KB free; no copies are made", kb);
        return;
    }
    show_start(L"Reading system information...");
    x = extra_open();
    if (x == INVALID_HANDLE_VALUE) {
        lg("copy: \"%w\" cannot be created, error %u", g_extraPath, GetLastError());
        return;
    }
    extra_add_file(x, L"\\Windows\\MainMenu_Onyx.exe", "MainMenu_Onyx.exe");
    extra_add_file(x, L"\\Windows\\BackGroundApp.exe", "BackGroundApp.exe");
    extra_add_file(x, L"\\Windows\\ceconfig.h", "ceconfig.h");
    extra_add_file(x, L"\\Windows\\BuildSysTime.txt", "BuildSysTime.txt");
    FlushFileBuffers(x);
    CloseHandle(x);
    lg("copy: written to \"%w\"", g_extraPath);
}

/* file name part of a path */
static const WCHAR *nl_basename(const WCHAR *path)
{
    const WCHAR *b = path;
    while (*path) {
        if (*path == '\\')
            b = path + 1;
        path++;
    }
    return b;
}

static NL_MODULEENTRY g_me;

/*
 * Asks the system's list of the modules of this program where one of
 * them is. With list set, writes the whole list to the information file
 * instead.
 */
static int module_where(HINSTANCE h, const WCHAR *file, NL_UPTR *base, DWORD *size, int list)
{
    HANDLE snap;
    int found = 0, guard = 0;

    if (!g_pSnapshot || !g_pModFirst || !g_pModNext || !g_pCloseSnap)
        return 0;
    snap = g_pSnapshot(NL_TH32CS_SNAPMODULE, 0);
    if (snap == INVALID_HANDLE_VALUE || snap == NULL)
        return 0;
    nl_zero(&g_me, (int)sizeof(g_me));
    g_me.dwSize = sizeof(g_me);
    if (g_pModFirst(snap, &g_me)) {
        do {
            g_me.szModule[259] = 0;
            if (list) {
                wr_f(&g_sys, "module \"%w\" at %08x, %u bytes, handle %08x", g_me.szModule,
                     (DWORD)(NL_UPTR)g_me.modBaseAddr, g_me.modBaseSize,
                     (DWORD)(NL_UPTR)g_me.hModule);
                wr_nl(&g_sys);
            } else if (!found && ((h && g_me.hModule == h) || nl_wieq(g_me.szModule, file))) {
                *base = (NL_UPTR)g_me.modBaseAddr;
                *size = g_me.modBaseSize;
                found = 1;
            }
            nl_zero(&g_me, (int)sizeof(g_me));
            g_me.dwSize = sizeof(g_me);
        } while (++guard < 300 && g_pModNext(snap, &g_me));
    }
    g_pCloseSnap(snap);
    return found;
}

/* One page of a program's memory into g_fbuf; 0 if it cannot be read.
 * The system does the reading, so a page that is not there is an answer
 * and not a crash. */
static int page_read(HANDLE proc, NL_UPTR addr)
{
    DWORD got = 0;
    if (!g_pReadMem(proc, (const void *)addr, g_fbuf, 4096, &got))
        return 0;
    return got == 4096;
}

/*
 * Looks through a stretch of memory page by page: the text in it goes to
 * the information file, the bytes to navilink_extra.bin. Returns the
 * number of pages that could be read.
 */
static DWORD dump_pages(HANDLE x, HANDLE proc, const char *name, NL_UPTR base, DWORD window, int maxLines)
{
    DWORD off, pages = 0, gaps = 0;
    char map[64];
    int i, ok;

    for (i = 0; i < 64; i++)
        map[i] = '-';
    for (off = 0; off < window; off += 4096) {
        if (page_read(proc, base + off)) {
            map[off >> 12] = '1';
            pages++;
        } else {
            map[off >> 12] = '0';
            gaps++;
        }
    }
    g_strLines = 0;
    if (pages) {
        ok = extra_header(x, name, 2, (DWORD)base, window) && extra_put(x, map, 64);
        scan_begin(0, maxLines);
        for (off = 0; off < window; off += 4096) {
            if (map[off >> 12] == '1' && page_read(proc, base + off)) {
                scan_bytes(g_fbuf, 4096);
            } else {
                scan_break();
                nl_zero(g_fbuf, 4096);
            }
            if (ok)
                ok = extra_put(x, g_fbuf, 4096);
        }
        scan_break();
        if (x != INVALID_HANDLE_VALUE && !ok)
            lg("extra information: the copy could not be written, error %u", GetLastError());
    }
    wr_f(&g_sys, "---- %u pages read, %u not readable, %d lines ----", pages, gaps, g_strLines);
    wr_nl(&g_sys);
    wr_flush(&g_sys);
    return pages;
}

/*
 * A program or library that is built into the system cannot be read as a
 * file (reading returns nothing). It is brought into this program's
 * memory instead, in a way in which nothing of it is run, and that memory
 * is looked through. how:
 *   2  mapped as data
 *   1  loaded without its start-up code and without its links to other
 *      libraries (libraries only, never a program)
 * Nothing is ever loaded the normal way and no program is ever started:
 * what cannot be read like this stays unread.
 */
static DWORD dump_module_as(HANDLE x, const WCHAR *path, const char *name, DWORD window,
                            int maxLines, int how)
{
    const char *did = (how == 2) ? "mapped" : "loaded without its start-up code";
    HINSTANCE h;
    NL_UPTR base = 0;
    DWORD size = 0, pages;
    int listed;

    h = g_pLoadLibEx(path, NULL, (DWORD)how);
    if (!h) {
        wr_f(&g_sys, "==== \"%w\": cannot be %s, error %u ====", path, did, GetLastError());
        wr_nl(&g_sys);
        wr_flush(&g_sys);
        return 0;
    }
    listed = module_where(h, nl_basename(path), &base, &size, 0);
    if (!listed) {
        base = (NL_UPTR)h;
        size = 0;
    }
    base &= ~(NL_UPTR)0xFFF;        /* memory is read in whole pages */
    if (!g_modListed) {
        g_modListed = 1;
        module_where(NULL, path, &base, &size, 1);
    }
    if (size >= 4096 && size < window)
        window = (size + 4095u) & ~4095u;
    if (window > 64u * 4096u)
        window = 64u * 4096u;
    wr_f(&g_sys, "==== text in \"%w\": %s, handle %08x, %s %08x, %u bytes looked at "
         "(A = 8-bit, U = 16-bit) ====", path, did, (DWORD)(NL_UPTR)h,
         listed ? "listed at" : "assumed at", (DWORD)base, window);
    wr_nl(&g_sys);
    wr_flush(&g_sys);
    pages = dump_pages(x, GetCurrentProcess(), name, base, window, maxLines);
    if (g_pFreeLib)
        g_pFreeLib(h);
    return pages;
}

static void dump_module(HANDLE x, const WCHAR *path, const char *name, DWORD window,
                        int maxLines, int isLibrary)
{
    wr_nl(&g_sys);
    if (!g_pLoadLibEx || !g_pReadMem) {
        wr_f(&g_sys, "==== \"%w\": not possible on this system ====", path);
        wr_nl(&g_sys);
        return;
    }
    lg("extra information: looking into \"%w\"", path);
    if (dump_module_as(x, path, name, window, maxLines, 2))
        return;
    if (isLibrary)
        dump_module_as(x, path, name, window, maxLines, 1);
}

/*
 * Written once. It lists text found inside the system programs that
 * react to the USB cable; it helps to explain the device's behaviour if
 * the link does not work. Nothing personal is in these files.
 */
static void write_sysinfo(void)
{
    if (!g_sysPath[0] || GetFileAttributesW(g_sysPath) != 0xFFFFFFFFu)
        return;
    show_start(L"Reading system information...");
    if (!wr_open(&g_sys, g_sysPath, 600u * 1024u, 0))
        return;
    wr_s(&g_sys, "NaviLink " NL_VERSION " system information (text found in system programs)");
    wr_nl(&g_sys);
    dump_strings(L"\\Windows\\BackGroundApp.exe", 0, 600);
    dump_strings(L"\\Windows\\MainMenu_Onyx.exe", 1, 1500);
    dump_strings(L"\\Windows\\Reboot.exe", 1, 400);
    dump_strings(L"\\Windows\\UsbClientSwitch.exe", 1, 400);
    wr_nl(&g_sys);
    wr_s(&g_sys, "==== END ====");
    wr_nl(&g_sys);
    wr_close(&g_sys);
    lg("system information written to \"%w\"", g_sysPath);
}

/*
 * Written once, at the first start and before the USB mode is touched:
 * text and bytes of the built-in programs and drivers that deal with
 * USB. See dump_module. The file is created before anything is looked
 * into, so that a start that ends badly in here is not repeated.
 */
static void write_sysinfo2(void)
{
    HANDLE x;

    if (!g_sys2Path[0] || GetFileAttributesW(g_sys2Path) != 0xFFFFFFFFu)
        return;
    show_start(L"Reading system information...");
    if (!wr_open(&g_sys, g_sys2Path, 700u * 1024u, 0))
        return;
    lg("extra information: writing \"%w\"", g_sys2Path);
    wr_s(&g_sys, "NaviLink " NL_VERSION " extra system information (text found in built-in programs)");
    wr_nl(&g_sys);
    wr_flush(&g_sys);
    FlushFileBuffers(g_sys.h);
    x = (free_kb() >= 4u * 1024u) ? extra_open() : INVALID_HANDLE_VALUE;
    dump_module(x, L"\\Windows\\UsbClientSwitch.exe", "UsbClientSwitch.exe", 0x24000u, 1500, 0);
    dump_module(x, L"\\Windows\\cplswitch.cpl", "cplswitch.cpl", 0x8000u, 400, 1);
    dump_module(x, L"\\Windows\\FoxKernelIOCtrl.dll", "FoxKernelIOCtrl.dll", 0x8000u, 400, 1);
    dump_module(x, L"\\Windows\\oalioctl.dll", "oalioctl.dll", 0x4000u, 200, 1);
    dump_module(x, L"\\Windows\\usbmsfn.dll", "usbmsfn.dll", 0x10000u, 900, 1);
    dump_module(x, L"\\Windows\\serialusbfn.dll", "serialusbfn.dll", 0x10000u, 900, 1);
    dump_module(x, L"\\Windows\\battdrvr.dll", "battdrvr.dll", 0x10000u, 900, 1);
    dump_module(x, L"\\Windows\\usbotg1.dll", "usbotg1.dll", 0x30000u, 2500, 1);
    if (x != INVALID_HANDLE_VALUE) {
        FlushFileBuffers(x);
        CloseHandle(x);
    }
    /* the navigation software's own program manager: text only */
    dump_strings(L"\\My Flash Disk\\NAVIGON\\PM.exe", 1, 600);
    wr_nl(&g_sys);
    wr_s(&g_sys, "==== END ====");
    wr_nl(&g_sys);
    wr_close(&g_sys);
    lg("extra information: done");
}

/* ------------------------------------------------------------------ */
/* Link: USB mode and serial port                                      */
/* ------------------------------------------------------------------ */

static WCHAR g_name1[NL_UFN_NAME_MAX];
static WCHAR g_name2[NL_UFN_NAME_MAX];
static WCHAR g_bootDefault0[NL_UFN_NAME_MAX];   /* the boot default as found at the start */

static void set_error(const WCHAR *text, DWORD code)
{
    nl_wcpy(g_errText, text, 80);
    if (code) {
        nl_wcat(g_errText, L" (", 80);
        nl_wcat_uint(g_errText, code, 80);
        nl_wcat(g_errText, L")", 80);
    }
    nl_wcpy(g_detail, g_errText, 100);
    g_dirty = 1;
}

static void set_detail_port(void)
{
    nl_wcpy(g_detail, L"USB mode: serial, port ", 100);
    nl_wcat(g_detail, g_portName, 100);
    g_errText[0] = 0;
    g_dirty = 1;
}

/*
 * The boot default must never point at the serial client: after a restart
 * the device would not show up as a drive on the PC any more. A standard
 * driver never changes the boot default on a run-time switch; this is a
 * safeguard against one that does.
 */
static void check_boot_default(const char *when)
{
    const WCHAR *want = NULL;

    if (!reg_default_client(g_name2))
        return;
    lg("usb: registry boot default %s \"%w\"", when, g_name2);
    if (nl_wieq(g_name2, NL_SERIAL_CLIENT)) {
        if (g_bootDefault0[0] && !nl_wieq(g_bootDefault0, NL_SERIAL_CLIENT))
            want = g_bootDefault0;
        else if (g_restoreClient[0])
            want = g_restoreClient;
        if (!want)
            return;
        lg("usb: boot default points at the serial client; setting it back to \"%w\"", want);
    } else if (g_bootDefault0[0] && !nl_wieq(g_bootDefault0, NL_SERIAL_CLIENT) &&
               !nl_wieq(g_name2, g_bootDefault0)) {
        /* whatever changed it: what the device starts with stays as it was */
        want = g_bootDefault0;
        lg("usb: THE BOOT DEFAULT HAS CHANGED (it was \"%w\" when the program started); "
           "setting it back", want);
    } else {
        return;
    }
    if (ufn_set(NL_IOCTL_UFN_CHANGE_DEFAULT, want) && reg_default_client(g_name2))
        lg("usb: registry boot default now \"%w\"", g_name2);
    else
        lg("usb: THE BOOT DEFAULT COULD NOT BE SET BACK");
}

/* Makes the USB serial client the active one. */
static int usb_to_serial(int firstTime)
{
    DWORD e;

    if (!ufn_open()) {
        set_error(L"USB controller not found", 0);
        return 0;
    }
    if (!ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1)) {
        e = GetLastError();
        lg("usb: cannot read the current client, error %u", e);
        set_error(L"USB mode cannot be read", e);
        ufn_close();
        return 0;
    }
    if (firstTime) {
        serial_number_set();
        nl_wcpy(g_startClient, g_name1, NL_UFN_NAME_MAX);
        lg("usb: current client \"%w\"", g_name1);
        if (ufn_get(NL_IOCTL_UFN_GET_DEFAULT, g_name2))
            lg("usb: default client \"%w\"", g_name2);
        if (reg_default_client(g_name2))
            lg("usb: registry boot default \"%w\"", g_name2);
        else
            g_name2[0] = 0;
        log_disk_mode_flag("at start");
        ufn_log_available();

        /* what to put back on exit */
        if (g_name1[0] && !nl_wieq(g_name1, NL_SERIAL_CLIENT))
            nl_wcpy(g_restoreClient, g_name1, NL_UFN_NAME_MAX);
        else if (g_name2[0] && !nl_wieq(g_name2, NL_SERIAL_CLIENT))
            nl_wcpy(g_restoreClient, g_name2, NL_UFN_NAME_MAX);
        else
            nl_wcpy(g_restoreClient, NL_MASS_CLIENT, NL_UFN_NAME_MAX);
        lg("usb: will restore \"%w\" on exit", g_restoreClient);
    }

    if (nl_wieq(g_name1, NL_SERIAL_CLIENT)) {
        if (firstTime)
            lg("usb: serial client is already active");
        g_usbOk = 1;
        g_loadedNow = 0;
        nl_wcpy(g_curClient, g_name1, NL_UFN_NAME_MAX);
        ufn_close();
        return 1;
    }
    if (firstTime && !g_serialOffered)
        lg("usb: note: the bus did not list \"%w\"", NL_SERIAL_CLIENT);

    lg("usb: switching to \"%w\"", NL_SERIAL_CLIENT);
    if (!ufn_set(NL_IOCTL_UFN_CHANGE_CURRENT, NL_SERIAL_CLIENT)) {
        set_error(L"USB serial mode refused", g_ufnErr);
        /* make sure the device is not left without any USB client */
        if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1) && !nl_wieq(g_name1, g_restoreClient)) {
            lg("usb: current client is now \"%w\", restoring \"%w\"", g_name1, g_restoreClient);
            if (ufn_set(NL_IOCTL_UFN_CHANGE_CURRENT, g_restoreClient))
                lg("usb: restored");
        }
        ufn_close();
        return 0;
    }
    if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1)) {
        lg("usb: current client is now \"%w\"", g_name1);
        nl_wcpy(g_curClient, g_name1, NL_UFN_NAME_MAX);
    }
    check_boot_default("after the switch");
    g_usbOk = 1;
    g_loadedNow = 1;
    ufn_close();
    return 1;
}

/* Finds and opens the COM port of the serial client. */
static int try_open_port(void)
{
    NL_COM c;
    g_lastOpenTry = GetTickCount();
    g_openTries++;
    if (!com_find_usb(&c))
        return 0;
    if (!port_open(&c))
        return 0;
    if (c.hdev != g_comDev)
        lg("port: driver instance %x", (DWORD)(NL_UPTR)c.hdev);
    g_comDev = c.hdev;
    set_detail_port();
    return 1;
}

/* ------------------------------------------------------------------ */
/* The registry flag DisableUsbDiskMode                                */
/* ------------------------------------------------------------------ */

/*
 * The Navigon's own software keeps this flag at 1 while the navigation
 * runs. It may be what stops the USB port from announcing itself to a
 * PC. Methods 2 and 3 set it to 0 for a while. The old value is kept in
 * a small file as long as the flag is changed, so that a later start
 * can put it back if this run ends without doing so.
 */
#define NL_FLAG_NAME L"DisableUsbDiskMode"

static void flag_recover(void)
{
    int d = file_get_digit(g_flagPath);
    DWORD v = 0;
    if (d < 0)
        return;
    lg("usb: an earlier run left the disk mode flag changed; the value to put back is %d", d);
    if (reg_usb_dword(NL_FLAG_NAME, &v) && v != (DWORD)d) {
        if (reg_usb_set_dword(NL_FLAG_NAME, (DWORD)d)) {
            lg("usb: disk mode flag back to %d (was %u)", d, v);
            g_flagSeen = (DWORD)d;
        } else {
            /* the file stays, so that the next start tries again */
            lg("usb: THE DISK MODE FLAG COULD NOT BE PUT BACK, error %u; the next start tries again",
               g_regErr);
            return;
        }
    }
    DeleteFileW(g_flagPath);
}

static int flag_zero(void)
{
    DWORD v = 0;
    char t[4];
    if (g_flagChanged)
        return 1;
    if (!reg_usb_dword(NL_FLAG_NAME, &v)) {
        lg("usb: there is no disk mode flag in the registry");
        return 0;
    }
    if (v == 0) {
        lg("usb: the disk mode flag is 0 already");
        return 1;
    }
    if (v > 9) {
        lg("usb: unexpected disk mode flag %u; left alone", v);
        return 0;
    }
    t[0] = (char)('0' + v);
    t[1] = '\r';
    t[2] = '\n';
    t[3] = 0;
    /* without the note in a file, a run that ends badly could not be
     * tidied up by the next one: then the flag is not touched at all */
    if (!file_put(g_flagPath, t)) {
        lg("usb: the old flag value cannot be saved in a file; the flag is left alone");
        DeleteFileW(g_flagPath);
        return 0;
    }
    if (!reg_usb_set_dword(NL_FLAG_NAME, 0)) {
        lg("usb: the disk mode flag could not be changed, error %u", g_regErr);
        DeleteFileW(g_flagPath);
        return 0;
    }
    g_flagChanged = 1;
    g_flagOrig = v;
    g_flagSeen = 0;
    lg("usb: disk mode flag set to 0 (was %u)", v);
    return 1;
}

static void flag_restore(const char *why)
{
    g_flagBackPending = 0;
    if (!g_flagChanged)
        return;
    if (reg_usb_set_dword(NL_FLAG_NAME, g_flagOrig)) {
        lg("usb: disk mode flag back to %u (%s)", g_flagOrig, why);
        g_flagSeen = g_flagOrig;
        DeleteFileW(g_flagPath);
        g_flagChanged = 0;
    } else {
        /* stays marked as changed: tried again later, and by the next start */
        lg("usb: THE DISK MODE FLAG COULD NOT BE PUT BACK (%s), error %u", why, g_regErr);
    }
}

/* ------------------------------------------------------------------ */
/* Starting the USB link over                                          */
/* ------------------------------------------------------------------ */

/* The end of every restart: the serial client must be the current one. */
static int usb_ensure_serial(void)
{
    int ok = 1;
    g_name1[0] = 0;
    if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1))
        lg("usb: current client is now \"%w\"", g_name1);
    if (!nl_wieq(g_name1, NL_SERIAL_CLIENT)) {
        /* never leave the port without the serial client while we run */
        lg("usb: the serial client is not loaded; one more try");
        ufn_set(NL_IOCTL_UFN_CHANGE_CURRENT, NL_SERIAL_CLIENT);
        g_name1[0] = 0;
        if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1))
            lg("usb: current client is now \"%w\"", g_name1);
        ok = nl_wieq(g_name1, NL_SERIAL_CLIENT);
    }
    nl_wcpy(g_curClient, g_name1, NL_UFN_NAME_MAX);
    return ok;
}

/* The port comes back a moment after a restart: look for it often for a
 * few seconds (see tick), then at the usual pace again. */
static void usb_restarted(void)
{
    DWORD now = GetTickCount();
    g_openFast = 1;
    g_openFastUntil = now + 6000;
    g_lastFastLook = now;
    g_lastOpenTry = now;
    g_openTries = 0;
    g_lastModem = 0xFFFFFFFFu;
}

/*
 * Unloads the serial client, waits a moment and loads it again. Seen on
 * the real device: the PC notices nothing when the cable is plugged in
 * while the client is already loaded. Loading it with the cable in is the
 * first thing to try; the pause makes sure the PC sees a fresh device.
 */
static int usb_reload(const char *why)
{
    int ok;

    g_reloads++;
    lg("usb: loading \"%w\" again (%s; method %d, restart %u)", NL_SERIAL_CLIENT, why, g_method,
       g_reloads);
    port_close();
    if (!ufn_open()) {
        lg("usb: the USB controller cannot be opened");
        return 0;
    }
    if (ufn_set(NL_IOCTL_UFN_CHANGE_CURRENT, L"")) {
        g_name1[0] = 0;
        if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1))
            lg("usb: client unloaded, current client \"%w\"", g_name1);
        Sleep(400);
    } else {
        lg("usb: unloading alone is not possible here; loading over the old one");
    }
    ok = ufn_set(NL_IOCTL_UFN_CHANGE_CURRENT, NL_SERIAL_CLIENT);
    if (!usb_ensure_serial())
        ok = 0;
    check_boot_default("after the restart");
    ufn_close();
    if (!ok)
        lg("usb: loading the client again did not work");
    usb_restarted();
    return ok;
}

/*
 * Switches the USB controller off and on through the system's power
 * management: to the state the system itself puts it in when the device
 * goes to sleep, and back, the way a wake-up does. The client stays
 * loaded.
 */
static int usb_power_cycle(const char *why)
{
    const WCHAR *dev = g_busLegacy[0] ? g_busLegacy : L"OTG1:";
    DWORD r1, r2, r3;
    int ok;

    g_reloads++;
    lg("usb: switching the USB controller \"%w\" off and on (%s; method %d, restart %u)", dev, why,
       g_method, g_reloads);
    port_close();
    r1 = g_pSetDevPower(dev, NL_POWER_NAME, NL_D3);
    Sleep(600);
    r2 = g_pSetDevPower(dev, NL_POWER_NAME, NL_D0);
    Sleep(300);
    /* hand the choice back to the system */
    r3 = g_pSetDevPower(dev, NL_POWER_NAME, NL_DX_UNSPECIFIED);
    lg("usb: the three power requests were answered with %u, %u, %u (0 = done)", r1, r2, r3);
    ok = (r1 == 0 && r2 == 0);
    if (ufn_open()) {
        if (!usb_ensure_serial())
            ok = 0;
        check_boot_default("after the restart");
        ufn_close();
    }
    usb_restarted();
    return ok;
}

/*
 * Has something else put a USB client of its own in the place of the
 * serial one while the cable is in? That can only be the Navigon's own
 * software, on its way into its drive mode (it hands its storage to the
 * PC). Nothing must get in its way then: taking the port back would pull
 * a drive out from under the PC. With the cable out there is no PC to
 * hand anything to, and the serial client is simply loaded again (see
 * link_retry).
 */
static void keep_awake(int on);

static int usb_taken_over(void)
{
    int taken = 0;

    if (g_yielded)
        return 1;
    if (g_lastAc == 0)
        return 0;
    if (!ufn_open())
        return 0;
    g_name1[0] = 0;
    if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1) && g_name1[0] &&
        !nl_wieq(g_name1, NL_SERIAL_CLIENT))
        taken = 1;
    ufn_close();
    return taken;
}

static void gd_stop(const char *why);

/* From here on the program only watches and waits to be closed. */
static void usb_yield(void)
{
    if (g_yielded)
        return;
    g_yielded = 1;
    lg("usb: something else has loaded \"%w\" while the cable is in: the Navigon is taking the USB "
       "port for itself (its drive mode). NaviLink leaves the USB port alone from here on.", g_name1);
    nl_wcpy(g_curClient, g_name1, NL_UFN_NAME_MAX);
    gd_stop("the Navigon has taken the USB port");
    port_close();
    keep_awake(0);
    g_usbOk = 0;
    g_openFast = 0;
    g_connected = 0;
    g_haveRx = 0;
    g_fastWatch = 1;
    g_fastWatchUntil = GetTickCount() + 60000;
    set_error(L"The Navigon took the USB port itself", 0);
}

/* Starts the USB link over with the current method (see g_method). */
static void apply_method(const char *why)
{
    g_acKicked = 1;
    g_flagBackPending = 0;
    g_flagWentBack = 0;
    if ((g_method == 2 || g_method == 3) && !flag_zero()) {
        lg("usb: method %d is not possible here; method 4 is used instead", g_method);
        g_method = 4;
    }
    if (g_method == 4 && !g_pSetDevPower) {
        lg("usb: method 4 is not possible here; method 1 is used instead");
        g_method = 1;
    }
    if (g_method == 1 || g_method == 4)
        flag_restore("not used by this method");
    if (g_method == 4)
        usb_power_cycle(why);
    else
        usb_reload(why);
    if (g_method == 2 && g_flagChanged) {
        g_flagBackPending = 1;
        g_flagBackAt = GetTickCount() + 5000;
    }
    /* what the power reading does in the next seconds is the echo of this */
    g_settling = 1;
    g_settleUntil = GetTickCount() + 6000;
    g_fastWatch = 1;
    g_fastWatchUntil = GetTickCount() + 60000;
    g_dirty = 1;
}


/* ------------------------------------------------------------------ */
/* Keeping the Navigon's menu program from restarting the device      */
/* ------------------------------------------------------------------ */

/*
 * What MainMenu_Onyx.exe does (read from its code, the copy in
 * navilink_extra.bin):
 *  - a thread waits for two signals of the system: "EVENT_USB_SHOW"
 *    (a PC has taken the Navigon on USB) and "USB_DISMOUNT_EVENT" (that
 *    USB connection is over: cable out, or the USB client unloaded). It
 *    keeps the last of them as a state: 1 = PC, 2 = over.
 *  - a timer looks at that state twice a second. At 1 the program goes
 *    into its "USB mode" and starts a second timer, which from then on
 *    looks at it every 0.4 s; at 2 it shows "Reboot in 3 s ... 1 s" and
 *    restarts the device (KernelIoControl IOCTL_HAL_REBOOT).
 * In its normal life that is right: the PC had the Navigon's storage, so
 * it restarts afterwards. With NaviLink the PC only has a serial port.
 *
 * The guard answers every "PC has taken it" at once with "it is over",
 * before the menu program's timer sees the 1: its state goes 1 -> 2
 * within a moment and it never goes into its USB mode, so pulling the
 * cable later is nothing to it. It runs only while NaviLink has the USB
 * port; from the moment the normal USB mode is put back, the menu
 * program works as always.
 *
 * Should the menu program have gone into its USB mode all the same (seen
 * in its memory, below), the guard answers the other way round: every
 * "it is over" gets a "PC has taken it" back, so that its second timer
 * keeps finding 1.
 */
#define GD_SETTLE_MS 1000u
#define GD_SELF_MS   1500u

static HANDLE g_gdShow, g_gdOut, g_gdStop, g_gdThread;
static volatile LONG  g_gdAnswered;     /* "PC" answered with "over" */
static volatile LONG  g_gdBounced;      /* "over" answered with "PC" */
static volatile LONG  g_gdIgnored;      /* signals the guard made itself */
static volatile int   g_gdArmed;        /* the menu program is in its USB mode */
static volatile int   g_gdStuck;        /* nobody takes the signals back */
static volatile DWORD g_gdOutAt, g_gdShowAt; /* when the guard sent each */
static LONG g_gdLogA, g_gdLogB;
static int  g_gdLogStuck;

/* waits until the menu program has taken a signal back (it does at once) */
static int gd_settle(HANDLE h)
{
    DWORD t0 = GetTickCount();
    while (GetTickCount() - t0 < GD_SETTLE_MS) {
        if (g_pWaitOne(h, 0) != 0)          /* 0 = still set */
            return 1;
        if (g_pWaitOne(g_gdStop, 10) == 0)
            return 1;
    }
    return 0;
}

static DWORD WINAPI gd_thread(void *arg)
{
    HANDLE h[3];
    (void)arg;
    h[0] = g_gdStop;
    h[1] = g_gdShow;
    h[2] = g_gdOut;
    for (;;) {
        DWORD r = g_pWaitMulti(3, h, FALSE, 0xFFFFFFFFu), now;
        if (r == 0 || r > 2)
            break;
        now = GetTickCount();
        if (r == 1) {
            if (now - g_gdShowAt < GD_SELF_MS) {
                g_gdIgnored++;
            } else if (!g_gdArmed) {
                g_gdOutAt = GetTickCount();
                SetEvent(g_gdOut);
                g_gdAnswered++;
            }
        } else {
            if (now - g_gdOutAt < GD_SELF_MS) {
                g_gdIgnored++;
            } else if (g_gdArmed) {
                /* the menu program takes the two signals in a fixed order
                 * ("PC" first): the answer must come after it has taken
                 * this one, or it would end on "over" all the same */
                DWORD t0 = GetTickCount();
                while (g_pWaitOne(g_gdOut, 0) == 0 && GetTickCount() - t0 < GD_SETTLE_MS)
                    if (g_pWaitOne(g_gdStop, 1) == 0)
                        break;
                g_gdShowAt = GetTickCount();
                SetEvent(g_gdShow);
                g_gdBounced++;
            }
        }
        if (!gd_settle(h[r])) {
            g_gdStuck = 1;
            break;
        }
    }
    return 0;
}

static void gd_start(void)
{
    if (g_gdThread)
        return;
    if (!g_pOpenEvent || !g_pCreateThread || !g_pWaitMulti || !g_pWaitOne) {
        lg("guard: not possible here (functions missing)");
        return;
    }
    g_gdShow = g_pOpenEvent(0x001F0003u, FALSE, L"EVENT_USB_SHOW");
    g_gdOut = g_pOpenEvent(0x001F0003u, FALSE, L"USB_DISMOUNT_EVENT");
    if (!g_gdShow || !g_gdOut) {
        lg("guard: the menu program's USB signals are not there (%d %d); not needed", g_gdShow != NULL,
           g_gdOut != NULL);
        if (g_gdShow)
            CloseHandle(g_gdShow);
        if (g_gdOut)
            CloseHandle(g_gdOut);
        g_gdShow = g_gdOut = NULL;
        return;
    }
    g_gdStop = CreateEventW(NULL, TRUE, FALSE, NULL);
    g_gdStuck = 0;
    g_gdShowAt = g_gdOutAt = GetTickCount() - 10u * GD_SELF_MS;
    g_gdThread = g_gdStop ? g_pCreateThread(NULL, 0, gd_thread, NULL, 0, NULL) : NULL;
    if (!g_gdThread) {
        lg("guard: cannot be started, error %u", GetLastError());
        if (g_gdStop)
            CloseHandle(g_gdStop);
        CloseHandle(g_gdShow);
        CloseHandle(g_gdOut);
        g_gdShow = g_gdOut = g_gdStop = NULL;
        return;
    }
    /* above the menu program's threads (251), so that it answers first */
    if (g_pThreadPrio && !g_pThreadPrio(g_gdThread, 248))
        lg("guard: priority not set, error %u", GetLastError());
    lg("guard: on (a PC connection is not left for the menu program to restart the Navigon over)");
}

static void gd_stop(const char *why)
{
    if (!g_gdThread)
        return;
    SetEvent(g_gdStop);
    if (g_pWaitOne(g_gdThread, 2000) != 0)
        lg("guard: the thread did not end in time");
    CloseHandle(g_gdThread);
    CloseHandle(g_gdStop);
    CloseHandle(g_gdShow);
    CloseHandle(g_gdOut);
    g_gdThread = g_gdStop = g_gdShow = g_gdOut = NULL;
    lg("guard: off (%s); PC connections answered %d, cable-outs answered %d", why, (int)g_gdAnswered,
       (int)g_gdBounced);
}

/* The menu program's state, read from its memory - only if its code at
 * the known place is exactly the one this was worked out from. */
#define MM_CODE_AT   0x000134a0u    /* ldr r4, =block (its USB thread) */
#define MM_CODE      0xe59f40acu
#define MM_LIT_AT    0x00013554u
#define MM_BLOCK     0x0003d67cu
#define MM_STATE_AT  (MM_BLOCK + 0x24u)

static HANDLE g_mmProc;
static int    g_mmOk = -1;          /* -1 not looked yet, 0 not readable, 1 readable */
static int    g_mmState = -1;
static DWORD  g_mmOneSince;

static int mm_read(DWORD at, DWORD *v)
{
    DWORD got = 0;
    return g_pReadMem(g_mmProc, (const void *)(NL_UPTR)at, v, 4, &got) && got == 4;
}

static void mm_open(void)
{
    HANDLE snap;
    DWORD pid = 0, a = 0, b = 0;
    if (g_mmOk >= 0)
        return;
    g_mmOk = 0;
    if (!g_pOpenProcess || !g_pReadMem || !g_pSnapshot || !g_pProcFirst || !g_pProcNext || !g_pCloseSnap)
        return;
    snap = g_pSnapshot(NL_TH32CS_SNAPPROCESS | NL_TH32CS_SNAPNOHEAPS, 0);
    if (snap == INVALID_HANDLE_VALUE || snap == NULL)
        return;
    g_pe.dwSize = sizeof(g_pe);
    if (g_pProcFirst(snap, &g_pe)) {
        do {
            g_pe.szExeFile[259] = 0;
            if (nl_wieq(g_pe.szExeFile, L"MainMenu_Onyx.exe")) {
                pid = g_pe.th32ProcessID;
                break;
            }
            g_pe.dwSize = sizeof(g_pe);
        } while (g_pProcNext(snap, &g_pe));
    }
    g_pCloseSnap(snap);
    if (!pid) {
        lg("menu program: not running");
        return;
    }
    g_mmProc = g_pOpenProcess(0, FALSE, pid);
    if (!g_mmProc) {
        lg("menu program: cannot be looked at, error %u", GetLastError());
        return;
    }
    if (!mm_read(MM_CODE_AT, &a) || !mm_read(MM_LIT_AT, &b)) {
        lg("menu program: its memory cannot be read, error %u", GetLastError());
    } else if (a != MM_CODE || b != MM_BLOCK) {
        lg("menu program: another version (%08x %08x); its state is not looked at", a, b);
    } else {
        g_mmOk = 1;
        lg("menu program: known version; its USB state is watched");
        return;
    }
    CloseHandle(g_mmProc);
    g_mmProc = NULL;
}

/* Main thread, a few times a second: what the guard and the menu program did. */
static void gd_watch(void)
{
    DWORD v = 0, now = GetTickCount();
    if (g_gdAnswered != g_gdLogA) {
        g_gdLogA = g_gdAnswered;
        lg("guard: the system announced a PC connection; the menu program was told at once that it is "
           "over (%d so far)", (int)g_gdLogA);
    }
    if (g_gdBounced != g_gdLogB) {
        g_gdLogB = g_gdBounced;
        lg("guard: the system announced the end of the USB connection; the menu program was told the PC "
           "is still there (%d so far)", (int)g_gdLogB);
    }
    if (g_gdStuck && !g_gdLogStuck) {
        g_gdLogStuck = 1;
        lg("guard: a signal was not taken back by the menu program; the guard has stopped");
    }
    if (g_mmOk != 1)
        return;
    if (!mm_read(MM_STATE_AT, &v)) {
        lg("menu program: reading stopped working, error %u", GetLastError());
        CloseHandle(g_mmProc);
        g_mmProc = NULL;
        g_mmOk = 0;
        return;
    }
    if ((int)v != g_mmState) {
        lg("menu program: USB state %u (was %d; 1 = PC, 2 = over)", v, g_mmState);
        g_mmState = (int)v;
        g_mmOneSince = now;
    }
    /* its timer looks every 0.5 s: a 1 that stayed longer than that has
     * been seen, and the menu program is in its USB mode now */
    if (v == 1 && !g_gdArmed && g_gdThread && now - g_mmOneSince > 800u) {
        g_gdArmed = 1;
        lg("menu program: it has gone into its USB mode; from now on the end of a USB connection is "
           "answered for it");
    }
}

static void gd_close(void)
{
    gd_stop("closing");
    if (g_mmProc)
        CloseHandle(g_mmProc);
    g_mmProc = NULL;
    g_mmOk = 0;
}

static void link_start(void)
{
    int i, d;

    lg("NaviLink " NL_VERSION " started");
    log_system();
    log_processes();
    log_events();
    flag_recover();
    d = file_get_digit(g_methodPath);
    if (d >= 1 && d <= NL_METHODS) {
        g_method = d;
        g_methodSaved = d;
        lg("usb: method %d worked before and is used again", d);
    }

    g_comBeforeN = com_list(g_comBefore, NL_MAXCOM);
    com_log("com before", g_comBefore, g_comBeforeN);
    if (!reg_default_client(g_bootDefault0))
        g_bootDefault0[0] = 0;

    /* before the USB mode is touched, so that the files exist whatever
     * the device does next */
    write_sysinfo();
    write_extra_copies();
    write_sysinfo2();

    show_start(L"Starting the USB link...");
    if (g_lastAc == 1) {
        lg("link: the cable is already in");
        if ((g_method == 2 || g_method == 3) && !flag_zero())
            g_method = 1;
    }
    if (!usb_to_serial(1)) {
        flag_restore("no serial mode");
        lg("link: USB serial mode is not available");
        return;
    }
    gd_start();
    mm_open();
    gd_watch();
    if (g_lastAc == 1) {
        /* a client loaded just now, with the cable in, is the restart;
         * method 4 does more than that and is still to come */
        g_acKicked = (g_method == 4) ? 0 : g_loadedNow;
        if (g_method == 2 && g_flagChanged) {
            g_flagBackPending = 1;
            g_flagBackAt = GetTickCount() + 5000;
        }
    }

    /* the COM port appears shortly after the switch */
    for (i = 0; i < 50; i++) {
        if (try_open_port())
            break;
        Sleep(100);
    }
    if (!g_portOpen) {
        int n = com_list(g_comNow, NL_MAXCOM);
        com_log("com now", g_comNow, n);
        lg("link: no serial port yet; will keep trying");
        set_error(L"USB serial port did not appear", 0);
    }
}

/* Called every 2 seconds while the port is not open. */
static void link_retry(void)
{
    if (g_yielded)
        return;
    if (try_open_port())
        return;
    if (g_openTries == 4) {
        int n = com_list(g_comNow, NL_MAXCOM);
        com_log("com now", g_comNow, n);
    }
    if (g_openTries == 3 && !g_errText[0])
        set_error(L"USB serial port did not appear", 0);
    if (g_openTries % 2)
        return;
    /* is the serial client still the active one? */
    if (!ufn_open())
        return;
    if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1) && !nl_wieq(g_name1, NL_SERIAL_CLIENT)) {
        ufn_close();
        if (g_usbOk && usb_taken_over()) {
            usb_yield();
            return;
        }
        if (g_reswitches < 3) {
            g_reswitches++;
            lg("usb: current client is \"%w\" again; switching once more (%d of 3)",
               g_name1, g_reswitches);
            usb_to_serial(0);
        } else if (g_usbOk) {
            g_usbOk = 0;
            lg("usb: giving up switching; current client stays \"%w\"", g_name1);
            set_error(L"USB serial mode does not stay on", 0);
        }
        return;
    }
    ufn_close();
}

/* Logs when something else changes the USB client while we run, and
 * steps back if the Navigon's own software has taken the port. */
static void client_watch(void)
{
    int changed = 0;
    if (!ufn_open())
        return;
    if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1) && !nl_wieq(g_name1, g_curClient)) {
        lg("usb: current client is \"%w\" (was \"%w\")", g_name1, g_curClient);
        nl_wcpy(g_curClient, g_name1, NL_UFN_NAME_MAX);
        changed = 1;
    }
    ufn_close();
    if (changed && g_usbOk && !g_linkStopped && g_state != ST_CLOSING && usb_taken_over())
        usb_yield();
}

/* Logs when something else changes the disk mode flag. */
static void flag_watch(void)
{
    DWORD v = 0;
    if (!reg_usb_dword(NL_FLAG_NAME, &v))
        v = 0xFFFFFFFFu;
    if (g_flagSeenValid && v != g_flagSeen) {
        if (v == 0xFFFFFFFFu)
            lg("usb: the disk mode flag is gone from the registry");
        else
            lg("usb: the disk mode flag is now %u", v);
    }
    g_flagSeen = v;
    g_flagSeenValid = 1;
}

/* Logs when another window comes to the front (the Navigon's own
 * software reacting to the cable, for example). */
static void front_watch(void)
{
    HWND w;
    if (!g_pGetFront)
        return;
    w = g_pGetFront();
    if (g_frontValid && w == g_frontSeen)
        return;
    g_frontSeen = w;
    g_frontValid = 1;
    if (!w) {
        lg("screen: no window is in front");
    } else if (w == g_hwnd) {
        lg("screen: NaviLink is in front");
    } else {
        g_tmpw[0] = 0;
        if (g_pGetClass)
            g_pGetClass(w, g_tmpw, 80);
        g_tmpw[80] = 0;
        g_tmpw[100] = 0;
        if (g_pGetText)
            g_pGetText(w, g_tmpw + 100, 80);
        g_tmpw[180] = 0;
        lg("screen: another window is in front (kind \"%w\", title \"%w\")", g_tmpw, g_tmpw + 100);
    }
}

static void watch_all(void)
{
    client_watch();
    flag_watch();
    proc_watch();
    front_watch();
}

static void keep_awake(int on);

static void link_stop(void)
{
    if (g_linkStopped)
        return;
    g_linkStopped = 1;

    lg("link: stopping; received %u bytes, %u good lines, %u bad lines, sent %u lines, %u key presses",
       g_rxBytes, g_rxOk, g_rxBad, g_txLines, g_keysSent);
    lg("link: method %d, USB restarts %u", g_method, g_reloads);
    if (!g_firstLogged && g_firstN)
        log_first_bytes();
    port_close();
    keep_awake(0);
    flag_restore("closing");
    gd_watch();
    /* from here on the menu program must work as always: putting the
     * drive mode back with the cable in is its normal PC connection */
    gd_close();
    watch_all();

    if (ufn_open()) {
        if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1)) {
            lg("usb: current client at exit \"%w\"", g_name1);
            if (g_restoreClient[0] && !nl_wieq(g_name1, g_restoreClient)) {
                if (ufn_set(NL_IOCTL_UFN_CHANGE_CURRENT, g_restoreClient)) {
                    if (ufn_get(NL_IOCTL_UFN_GET_CURRENT, g_name1))
                        lg("usb: restored, current client \"%w\"", g_name1);
                } else {
                    lg("usb: RESTORE FAILED - restart the device to get the normal USB mode back");
                }
            }
        }
        log_disk_mode_flag("at exit");
        check_boot_default("at exit");
        ufn_close();
    }
    serial_number_restore();
    /* With the cable in, the Navigon may hand its storage to the PC any
     * moment now: nothing more is written than the last line. */
    lg("NaviLink closed");
    wr_close(&g_log);
}

/* ------------------------------------------------------------------ */
/* Keeping the screen on while the PC is connected                     */
/* ------------------------------------------------------------------ */

static void keep_awake(int on)
{
    if (on) {
        if (g_pIdleReset)
            g_pIdleReset();
        if (!g_evUser)
            g_evUser = CreateEventW(NULL, FALSE, FALSE, L"PowerManager/ActivityTimer/UserActivity");
        if (g_evUser)
            SetEvent(g_evUser);
        if (!g_evSystem)
            g_evSystem = CreateEventW(NULL, FALSE, FALSE, L"PowerManager/ActivityTimer/SystemActivity");
        if (g_evSystem)
            SetEvent(g_evSystem);
        if (!g_powerReq && g_pSetPowerReq) {
            /* backlight at full power (D0), by device name */
            g_powerReq = g_pSetPowerReq((void *)L"BKL1:", 0, 1, NULL, 0);
            if (g_powerReq == INVALID_HANDLE_VALUE)
                g_powerReq = NULL;
        }
    } else {
        if (g_powerReq && g_pRelPowerReq)
            g_pRelPowerReq(g_powerReq);
        g_powerReq = NULL;
    }
}

/* ------------------------------------------------------------------ */
/* Drawing                                                             */
/* ------------------------------------------------------------------ */

#define C_BG       RGB(10, 14, 20)
#define C_HEADER   RGB(22, 30, 44)
#define C_TILE     RGB(24, 33, 48)
#define C_EDGE     RGB(46, 60, 84)
#define C_LABEL    RGB(150, 166, 188)
#define C_TEXT     RGB(255, 255, 255)
#define C_DIM      RGB(92, 104, 122)
#define C_ACCENT   RGB(74, 158, 255)
#define C_OK       RGB(96, 220, 132)
#define C_WARN     RGB(255, 190, 64)
#define C_HOT      RGB(255, 96, 84)
#define C_BTN      RGB(32, 44, 64)
#define C_BTNDOWN  RGB(74, 158, 255)

#define PX(v) ((int)(((long)(v) * (long)g_w) / 480L))
#define PY(v) ((int)(((long)(v) * (long)g_h) / 272L))
#define PF(v) (PX(v) < PY(v) ? PX(v) : PY(v))      /* font sizes */

static HFONT g_fBig, g_fMid, g_fSmall;
static HDC   g_memDC;
static HBITMAP g_memBmp;
static HGDIOBJ g_memOldBmp;

static void fill(HDC dc, int x0, int y0, int x1, int y1, COLORREF col)
{
    RECT rc;
    if (x1 <= x0 || y1 <= y0)
        return;
    rc.left = x0;
    rc.top = y0;
    rc.right = x1;
    rc.bottom = y1;
    SetBkColor(dc, col);
    ExtTextOutW(dc, 0, 0, ETO_OPAQUE, &rc, NULL, 0, NULL);
}

static void frame(HDC dc, const RECT *r, COLORREF inner, COLORREF edge)
{
    fill(dc, r->left, r->top, r->right, r->bottom, edge);
    fill(dc, r->left + 1, r->top + 1, r->right - 1, r->bottom - 1, inner);
}

static void text(HDC dc, HFONT font, int x, int y, UINT align, COLORREF col, const WCHAR *s)
{
    if (font)
        SelectObject(dc, font);
    SetTextAlign(dc, align | TA_TOP);
    SetTextColor(dc, col);
    SetBkMode(dc, TRANSPARENT);
    ExtTextOutW(dc, x, y, 0, NULL, s, (UINT)nl_wlen(s), NULL);
}

/* Triangle with a vertical base at x = xa and its tip at x = xt. */
static void tri(HDC dc, int xa, int xt, int yt, int yb, COLORREF col)
{
    int rows = yb - yt, y, len = xt > xa ? xt - xa : xa - xt, half;
    if (rows < 2 || len < 1)
        return;
    half = (rows - 1) / 2;
    for (y = 0; y < rows; y++) {
        int t = y < rows - 1 - y ? y : rows - 1 - y;
        int e = (len * (t + 1)) / (half + 1);
        if (e < 1)
            e = 1;
        if (xt > xa)
            fill(dc, xa, yt + y, xa + e, yt + y + 1, col);
        else
            fill(dc, xa - e, yt + y, xa, yt + y + 1, col);
    }
}

/* Diagonal cross inside the square (x, y, size). */
static void cross(HDC dc, int x, int y, int size, int thick, COLORREF col)
{
    int i;
    for (i = 0; i + thick <= size; i++) {
        fill(dc, x + i, y + i, x + i + thick, y + i + thick, col);
        fill(dc, x + size - thick - i, y + i, x + size - i, y + i + thick, col);
    }
}

/* Loudspeaker: box plus widening cone, pointing right. */
static void speaker(HDC dc, int x, int cy, COLORREF col)
{
    int bw = PX(9), cw = PX(13), h0 = PY(7), h1 = PY(17), c;
    fill(dc, x, cy - h0, x + bw, cy + h0, col);
    if (cw < 2)
        cw = 2;
    for (c = 0; c < cw; c++) {
        int hh = h0 + ((h1 - h0) * c) / (cw - 1);
        fill(dc, x + bw + c, cy - hh, x + bw + c + 1, cy + hh, col);
    }
}

static void btn_rect(int i, RECT *r)
{
    r->left = PX(6 + i * 79);
    r->right = PX(6 + i * 79 + 73);
    r->top = PY(158);
    r->bottom = PY(266);
}

static void tile_rect(int i, RECT *r)
{
    r->left = PX(6 + i * 158);
    r->right = PX(6 + i * 158 + 152);
    r->top = PY(36);
    r->bottom = PY(152);
}

static void draw_icon(HDC dc, int i, int cx, int cy, COLORREF col)
{
    int h = PY(16);          /* half height of the transport symbols */
    switch (i) {
    case BTN_PREV:
        fill(dc, cx - PX(20), cy - h, cx - PX(15), cy + h, col);
        tri(dc, cx + PX(3), cx - PX(15), cy - h, cy + h, col);
        tri(dc, cx + PX(21), cx + PX(3), cy - h, cy + h, col);
        break;
    case BTN_NEXT:
        tri(dc, cx - PX(21), cx - PX(3), cy - h, cy + h, col);
        tri(dc, cx - PX(3), cx + PX(15), cy - h, cy + h, col);
        fill(dc, cx + PX(15), cy - h, cx + PX(20), cy + h, col);
        break;
    case BTN_PLAY:
        tri(dc, cx - PX(21), cx - PX(1), cy - h, cy + h, col);
        fill(dc, cx + PX(5), cy - h, cx + PX(11), cy + h, col);
        fill(dc, cx + PX(15), cy - h, cx + PX(21), cy + h, col);
        break;
    case BTN_VDN:
        speaker(dc, cx - PX(23), cy, col);
        fill(dc, cx + PX(7), cy - PY(2), cx + PX(22), cy + PY(2), col);
        break;
    case BTN_VUP:
        speaker(dc, cx - PX(23), cy, col);
        fill(dc, cx + PX(7), cy - PY(2), cx + PX(22), cy + PY(2), col);
        fill(dc, cx + PX(12), cy - PY(7), cx + PX(17), cy + PY(8), col);
        break;
    case BTN_MUTE:
        speaker(dc, cx - PX(23), cy, col);
        cross(dc, cx + PX(6), cy - PY(8), PX(16), PX(3) > 1 ? PX(3) : 2, col);
        break;
    }
}

static COLORREF temp_color(int t)
{
    if (t < 0)
        return C_DIM;
    if (t < 70)
        return C_OK;
    if (t < 85)
        return C_WARN;
    return C_HOT;
}

static WCHAR g_txt[64];

/* label left, small text right, big value, bar at the bottom */
static void draw_tile(HDC dc, int i, const WCHAR *label, int value, const WCHAR *unit,
                      COLORREF valueColor, int barPercent)
{
    RECT r;
    int cx, bx0, bx1, by0, by1;

    tile_rect(i, &r);
    frame(dc, &r, C_TILE, C_EDGE);
    cx = (r.left + r.right) / 2;

    text(dc, g_fMid, r.left + PX(10), r.top + PY(6), TA_LEFT, C_LABEL, label);

    if (barPercent >= 0 && unit[0] != '%') {
        g_txt[0] = 0;
        nl_wcat_uint(g_txt, (DWORD)barPercent, 64);
        nl_wcat(g_txt, L"% load", 64);
        text(dc, g_fSmall, r.right - PX(10), r.top + PY(10), TA_RIGHT, C_LABEL, g_txt);
    }

    g_txt[0] = 0;
    if (value >= 0) {
        nl_wcat_uint(g_txt, (DWORD)value, 64);
        nl_wcat(g_txt, unit, 64);
        text(dc, g_fBig, cx, r.top + PY(34), TA_CENTER, valueColor, g_txt);
    } else {
        text(dc, g_fBig, cx, r.top + PY(34), TA_CENTER, C_DIM, L"--");
    }

    bx0 = r.left + PX(10);
    bx1 = r.right - PX(10);
    by0 = r.bottom - PY(16);
    by1 = r.bottom - PY(9);
    fill(dc, bx0, by0, bx1, by1, C_EDGE);
    if (barPercent > 0) {
        int wbar = ((bx1 - bx0) * (barPercent > 100 ? 100 : barPercent)) / 100;
        fill(dc, bx0, by0, bx0 + (wbar < 1 ? 1 : wbar), by1, C_ACCENT);
    }
}

static void draw_header(HDC dc)
{
    const WCHAR *status;
    COLORREF dot;
    int hh = PY(30);

    fill(dc, 0, 0, g_w, hh, C_HEADER);

    if (g_state == ST_STARTING) {
        status = L"Starting";
        dot = C_WARN;
    } else if (g_state == ST_CLOSING) {
        status = L"Closing";
        dot = C_WARN;
    } else if (g_state == ST_UNPLUG) {
        status = L"Unplug the USB cable";
        dot = C_WARN;
    } else if (g_flashOn) {
        status = g_flashText;
        dot = C_WARN;
    } else if (g_connected) {
        status = L"PC connected";
        dot = C_OK;
    } else if (g_errText[0]) {
        status = L"USB link problem";
        dot = C_HOT;
    } else {
        status = L"Waiting for the PC";
        dot = C_WARN;
    }
    fill(dc, PX(9), PY(10), PX(19), PY(20), dot);
    text(dc, g_fSmall, PX(27), PY(7), TA_LEFT, C_TEXT, status);

    if (g_connected && g_st.tmH >= 0) {
        g_txt[0] = 0;
        nl_wcat_2d(g_txt, g_st.tmH, 64);
        nl_wcat(g_txt, L":", 64);
        nl_wcat_2d(g_txt, g_st.tmM, 64);
        text(dc, g_fMid, PX(424), PY(4), TA_RIGHT, C_TEXT, g_txt);
    }

    /* the menu of the modes (1.3), where the device can show them */
    if (g_npOn && g_state == ST_RUNNING) {
        int i;
        fill(dc, PX(366), 0, PX(412), hh, g_pressed == PRESS_MENU ? C_BTNDOWN : C_BTN);
        for (i = 0; i < 4; i++) {
            int x0 = PX(380) + (i % 2) * PX(10), y0 = PY(7) + (i / 2) * PY(9);
            fill(dc, x0, y0, x0 + PX(7), y0 + PY(7), C_TEXT);
        }
    }

    /* close button */
    fill(dc, PX(436), 0, g_w, hh, g_pressed == PRESS_EXIT ? C_HOT : C_BTN);
    cross(dc, PX(451), PY(8), PX(14), PX(2) > 1 ? PX(2) : 2, C_TEXT);
}

/* Seconds until the USB link is started over without a tap; -1 if no
 * such restart is on its way. */
static int auto_pending_secs(void)
{
    DWORD waited;
    if (g_state != ST_RUNNING || !g_usbOk || g_lastAc != 1 || g_acKicked || g_autoSkip || g_connected)
        return -1;
    if (g_portOpen && g_lastModem != 0xFFFFFFFFu && (g_lastModem & NL_MS_DSR))
        return -1;
    waited = GetTickCount() - g_acOnSince;
    if (waited >= g_autoWait)
        return 0;
    return (int)((g_autoWait - waited + 999u) / 1000u);
}

/* the "Restart USB" button on the waiting panel */
static void usb_btn_rect(RECT *r)
{
    r->left = PX(338);
    r->right = PX(466);
    r->top = PY(44);
    r->bottom = PY(106);
}

static void draw_wait(HDC dc)
{
    RECT r;
    int down, cx, next, secs;
    r.left = PX(6);
    r.right = PX(474);
    r.top = PY(36);
    r.bottom = PY(152);
    frame(dc, &r, C_TILE, C_EDGE);
    if (g_errText[0]) {
        text(dc, g_fMid, PX(20), PY(46), TA_LEFT, C_TEXT, L"The USB link is not working");
        text(dc, g_fSmall, PX(20), PY(76), TA_LEFT, C_HOT, g_errText);
        text(dc, g_fSmall, PX(20), PY(98), TA_LEFT, C_LABEL,
             L"Details are in navilink_log.txt on the Navigon.");
        text(dc, g_fSmall, PX(20), PY(126), TA_LEFT, C_DIM,
             L"Close with the X at the top right.");
        return;
    }
    text(dc, g_fMid, PX(20), PY(44), TA_LEFT, C_TEXT, L"Not connected to the PC");
    text(dc, g_fSmall, PX(20), PY(72), TA_LEFT, C_LABEL, L"1. Plug the USB cable into the PC.");
    text(dc, g_fSmall, PX(20), PY(91), TA_LEFT, C_LABEL, L"2. Start NaviLink on the PC.");
    text(dc, g_fSmall, PX(20), PY(110), TA_LEFT, C_LABEL,
         L"3. Nothing after 20 s? Tap Restart USB.");

    /* what the program sees: port, cable, method */
    g_txt[0] = 0;
    nl_wcat(g_txt, g_portOpen ? g_portName : L"no port", 64);
    if (g_lastAc == 1)
        nl_wcat(g_txt, L"  cable in", 64);
    else if (g_lastAc == 0)
        nl_wcat(g_txt, L"  cable out", 64);
    nl_wcat(g_txt, L"  method ", 64);
    nl_wcat_uint(g_txt, (DWORD)g_method, 64);
    if (g_reloads) {
        nl_wcat(g_txt, L"  restarts ", 64);
        nl_wcat_uint(g_txt, g_reloads, 64);
    }
    secs = auto_pending_secs();
    if (secs >= 0) {
        nl_wcat(g_txt, L"  USB restart in ", 64);
        nl_wcat_uint(g_txt, (DWORD)secs, 64);
        nl_wcat(g_txt, L" s", 64);
    }
    text(dc, g_fSmall, PX(20), PY(130), TA_LEFT, C_DIM, g_txt);

    usb_btn_rect(&r);
    down = (g_pressed == PRESS_USB);
    frame(dc, &r, down ? C_BTNDOWN : C_BTN, down ? C_BTNDOWN : C_EDGE);
    cx = (r.left + r.right) / 2;
    text(dc, g_fSmall, cx, r.top + PY(11), TA_CENTER, C_TEXT, L"Restart USB");
    /* the method the next tap uses */
    next = (g_acKicked && g_lastAc != 0) ? g_method % NL_METHODS + 1 : g_method;
    g_txt[0] = 0;
    nl_wcat(g_txt, L"with method ", 64);
    nl_wcat_uint(g_txt, (DWORD)next, 64);
    text(dc, g_fSmall, cx, r.top + PY(34), TA_CENTER, down ? C_TEXT : C_LABEL, g_txt);
}

static void draw_unplug(HDC dc)
{
    text(dc, g_fMid, g_w / 2, PY(60), TA_CENTER, C_TEXT, L"Unplug the USB cable to finish");
    text(dc, g_fSmall, g_w / 2, PY(100), TA_CENTER, C_LABEL,
         L"NaviLink then closes and the Navigon is back to normal.");
    text(dc, g_fSmall, g_w / 2, PY(150), TA_CENTER, C_DIM,
         L"To close right now instead, tap the X again.");
    text(dc, g_fSmall, g_w / 2, PY(172), TA_CENTER, C_DIM,
         L"The Navigon then connects to the PC as a drive.");
}

static void draw_buttons(HDC dc)
{
    int i;
    for (i = 0; i < BTN_COUNT; i++) {
        RECT r;
        int cx, cy, down = (g_pressed == i);
        COLORREF fg = g_connected ? C_TEXT : C_DIM;
        btn_rect(i, &r);
        frame(dc, &r, down ? C_BTNDOWN : C_BTN, down ? C_BTNDOWN : C_EDGE);
        cx = (r.left + r.right) / 2;
        cy = r.top + PY(44);
        draw_icon(dc, i, cx, cy, fg);
        text(dc, g_fSmall, cx, r.bottom - PY(26), TA_CENTER,
             down ? C_TEXT : (g_connected ? C_LABEL : C_DIM), g_btnCaption[i]);
    }
}

static void draw_scene(HDC dc)
{
    fill(dc, 0, 0, g_w, g_h, C_BG);
    draw_header(dc);

    if (g_state == ST_STARTING) {
        text(dc, g_fMid, g_w / 2, PY(110), TA_CENTER, C_TEXT, g_startMsg);
        text(dc, g_fSmall, g_w / 2, PY(144), TA_CENTER, C_LABEL, L"NaviLink " NL_VERSION_W);
        return;
    }
    if (g_state == ST_CLOSING) {
        text(dc, g_fMid, g_w / 2, PY(110), TA_CENTER, C_TEXT, L"Closing...");
        text(dc, g_fSmall, g_w / 2, PY(144), TA_CENTER, C_LABEL,
             L"Putting the normal USB mode back.");
        return;
    }
    if (g_state == ST_UNPLUG) {
        draw_unplug(dc);
        return;
    }

    if (g_connected) {
        draw_tile(dc, 0, L"CPU", g_st.ct, L"\x00B0", temp_color(g_st.ct), g_st.cl);
        draw_tile(dc, 1, L"GPU", g_st.gt, L"\x00B0", temp_color(g_st.gt), g_st.gl);
        draw_tile(dc, 2, L"RAM", g_st.rm, L"%", C_TEXT, g_st.rm);
    } else {
        draw_wait(dc);
    }
    draw_buttons(dc);
}

/* ------------------------------------------------------------------ */
/* Now-playing screen                                                  */
/* ------------------------------------------------------------------ */

/*
 * While the PC is connected the screen shows what is playing on it: the
 * cover picture, title, artist and album in a black card with the buttons
 * for the player, and below it three small tiles with the PC's
 * temperatures next to the volume buttons.
 *
 * This screen is not drawn with the system's drawing functions. The
 * program keeps a picture of the whole screen in memory, 16 bits per
 * pixel, and changes its pixels itself: that is how it gets smooth round
 * corners and smooth symbols, and how it can show a cover picture. The
 * system is only asked to copy the finished picture to the screen. If it
 * cannot do that, the plain screen of version 1.1 is used instead.
 *
 * The cover and the lines of text come from the PC as pictures. The PC
 * draws the text because it has fonts for every script; this device has
 * not. The symbols and digits are tables in np_assets.h.
 */

#include "np_assets.h"

/* description of the picture for the system (BITMAPINFO with three colour masks) */
typedef struct {
    DWORD biSize;
    LONG  biWidth, biHeight;
    WORD  biPlanes, biBitCount;
    DWORD biCompression, biSizeImage;
    LONG  biXPelsPerMeter, biYPelsPerMeter;
    DWORD biClrUsed, biClrImportant;
    DWORD mask[3];
} NP_BMI;

typedef char nl_check_bmi[(sizeof(NP_BMI) == 52) ? 1 : -1];

static NP_BMI  g_fbInfo;
static WORD   *g_fb;                    /* the picture: NP_W x NP_H pixels */
static int     g_fbMode;                /* 0: none. 1: the system keeps the picture and copies it
                                           with BitBlt. 2, 3: the program keeps it and has it
                                           copied with SetDIBitsToDevice / StretchDIBits. */
static int     g_fbFlip = 1;            /* the first line in memory is the bottom line on the screen */
static int     g_fbSwap;                /* red and blue are the other way round */
static HDC     g_fbDC;
static HBITMAP g_fbBmp;
static HGDIOBJ g_fbOldBmp;
static WORD    g_fbOwn[NP_W * NP_H];    /* only used in mode 2 and 3 */
static int     g_npWas;                 /* the last thing drawn was this screen */

static WORD    g_npBg;                  /* colour around the card (taken from the cover by the PC) */
static int     g_haveCover, g_haveText;
static WORD    g_cover[NP_COVER * NP_COVER];    /* the cover on the screen */
static WORD    g_coverIn[NP_COVER * NP_COVER];  /* the one that is arriving */
static BYTE    g_text[NP_TW * NP_TH];           /* the text on the screen, 0..16 per pixel */
static BYTE    g_textIn[NP_TW * NP_TH];
static WORD    g_textCol[3];            /* colours of its three bands (title, artist, album) */
static int     g_textY2, g_textY3;      /* first line of the second and third band */

/* a picture that is arriving */
static int     g_xfOn;
static int     g_xfId, g_xfKind, g_xfW, g_xfRows, g_xfCount, g_xfBroken;
static DWORD   g_xfCrc, g_xfLast;
static WORD    g_xfBg, g_xfCol[3];
static int     g_xfY2, g_xfY3;
static BYTE    g_xfRow[NP_COVER * 2];
static int     g_xfSlot;                /* which text slot or avatar ('p' and 'a', since 1.3) */

/*
 * Text of the other modes (1.3), drawn by the PC like the text of the
 * now-playing screen, 0..16 per pixel. Each slot has a fixed size; the
 * colours are chosen where it is drawn, or come with it (two bands: the
 * lines 0..y2-1 and y2..h-1).
 */
#define PS_DHEAD  1             /* Discord: name of the voice channel, or what is wrong */
#define PS_DNAMES 2             /* Discord: the names, one under the other, 20 lines each */
#define PS_MNAMES 3             /* mixer: the names of the rows, 20 lines each */
#define PS_WTEXT  4             /* weather: what it is like, and the place */
#define PS_BGRID  5             /* buttons (1.5): pictures and names of one page, 4 x 2 */
#define PS_AOUT   6             /* mixer (1.5): the name of the sound output */
#define PS_MSGS   7             /* messages (2.3.1): the four of the Messages screen, MS_ROW lines each */
#define PS_MBAN   8             /* ... the newest, for its banner */
#define PS_LYR    9             /* 2.4: the words of the song: five lines */
#define PS_TMAP   10            /* 2.5: the text beside the Tarkov map */
#define PS_COUNT  10
#define MS_ROW    44
#define PS_ROW    20            /* lines per name in PS_DNAMES and PS_MNAMES */
#define DC_MAX    8             /* people shown in the Discord panel */
#define MX_ROWS   5             /* rows of the mixer */

/* the buttons: 4 x 2 on a page; a cell is BT_W x BT_H, BT_GAP between */
#define BT_COLS   4
#define BT_ROWS   2
#define BT_N      (BT_COLS * BT_ROWS)
#define BT_W      102
#define BT_H      86
#define BT_GAP    8
#define BT_X0     24
#define BT_Y0     68
#define BT_GW     (BT_COLS * BT_W + (BT_COLS - 1) * BT_GAP)   /* 432 */
#define BT_GH     (BT_ROWS * BT_H + (BT_ROWS - 1) * BT_GAP)   /* 180 */

static const short g_psW[PS_COUNT + 1] = { 0, 300, 152, 120, 156, BT_GW, 150, 426, 422, 432, 180 };
static const short g_psH[PS_COUNT + 1] = { 0, 26, PS_ROW * DC_MAX, PS_ROW * MX_ROWS, 40, BT_GH, 20, 4 * MS_ROW, 60, 180,
                                           144 };
static BYTE    g_ps1[300 * 26], g_ps2[152 * PS_ROW * DC_MAX], g_ps3[120 * PS_ROW * MX_ROWS], g_ps4[156 * 40];
static BYTE    g_ps5[BT_GW * BT_GH], g_ps6[150 * 20], g_ps7[426 * 4 * MS_ROW], g_ps8[422 * 60], g_ps9[432 * 180];
static BYTE    g_ps10[180 * 144];
static BYTE   *const g_psBuf[PS_COUNT + 1] = { NULL, g_ps1, g_ps2, g_ps3, g_ps4, g_ps5, g_ps6, g_ps7, g_ps8, g_ps9,
                                               g_ps10 };
static BYTE    g_psIn[BT_GW * BT_GH];              /* the largest slot */
typedef char nl_ps_in_fits[(432 * 180 <= BT_GW * BT_GH && 426 * 176 <= BT_GW * BT_GH) ? 1 : -1];
static int     g_psId[PS_COUNT + 1], g_psHave[PS_COUNT + 1], g_psY2[PS_COUNT + 1];
static WORD    g_psCol[PS_COUNT + 1][2];

/* 2.5: the Tarkov map, drawn by the PC: TM_SIZE x TM_SIZE, 16 colours (a number 0..15 a pixel) */
#define TM_SIZE 256
static BYTE    g_tm[TM_SIZE * TM_SIZE], g_tmIn[TM_SIZE * TM_SIZE];
static WORD    g_tmPal[16], g_tmPalIn[16];
static int     g_tmHave, g_tmId;

/* pictures of the people in the Discord panel: 28 x 28, drawn as circles */
#define AV_SIZE 28
#define AV_SLOTS (DC_MAX + 4)     /* 2.3.1: 8 .. 11 are the senders of the last four messages */
static WORD    g_av[AV_SLOTS][AV_SIZE * AV_SIZE];
static WORD    g_avIn[AV_SIZE * AV_SIZE];
static int     g_avId[AV_SLOTS], g_avHave[AV_SLOTS];
static WORD    g_avCol[AV_SLOTS];         /* colour of the circle when there is no picture */

/* colours: 5 bits red, 6 bits green, 5 bits blue */
#define NPC(r, g, b) ((WORD)((((r) >> 3) << 11) | (((g) >> 2) << 5) | ((b) >> 3)))
#define NPC_BLACK   NPC(0, 0, 0)
#define NPC_WHITE   NPC(255, 255, 255)
#define NPC_GREY    NPC(0x9A, 0xA0, 0xA8)
#define NPC_DIM     NPC(0x5E, 0x64, 0x6E)
#define NPC_AMBER   NPC(0xFF, 0xBE, 0x40)
#define NPC_HOT     NPC(0xFF, 0x60, 0x54)
#define NPC_BUTTON  NPC(0x16, 0x18, 0x1C)
#define NPC_PRESS   NPC(0x2E, 0x33, 0x3B)
#define NPC_TRACK   NPC(0x2B, 0x2E, 0x33)
#define NPC_BAR     NPC(0xC9, 0xCD, 0xD3)
#define NPC_HOLE    NPC(0x14, 0x18, 0x1F)       /* where the cover goes when there is none */
#define NPC_NOTE    NPC(0x3A, 0x43, 0x50)
#define NPC_IDLE    NPC(0x14, 0x1A, 0x24)       /* around the card when there is no cover */

/* a colour in the order the screen wants */
static WORD np_c(WORD c)
{
    if (g_fbSwap)
        return (WORD)(((unsigned)c >> 11) | ((unsigned)c & 0x07E0u) | (((unsigned)c & 31u) << 11));
    return c;
}

/* 24-bit colour (as sent by the PC) to 16 bits */
static WORD np_from_rgb(DWORD rgb)
{
    return (WORD)((((rgb >> 19) & 31u) << 11) | (((rgb >> 10) & 63u) << 5) | ((rgb >> 3) & 31u));
}

static WORD *fb_row(int y)
{
    return g_fb + (g_fbFlip ? (NP_H - 1 - y) : y) * NP_W;
}

/* a of 16 parts c, the rest d */
static WORD np_mix(WORD d, WORD c, unsigned a)
{
    unsigned ia = 16u - a;
    unsigned r = (((unsigned)c >> 11) * a + ((unsigned)d >> 11) * ia + 8u) >> 4;
    unsigned g = ((((unsigned)c >> 5) & 63u) * a + (((unsigned)d >> 5) & 63u) * ia + 8u) >> 4;
    unsigned b = (((unsigned)c & 31u) * a + ((unsigned)d & 31u) * ia + 8u) >> 4;
    return (WORD)((r << 11) | (g << 5) | b);
}

/* one pixel, a of 16 parts of the colour c (already in the screen's order) */
static void fb_blend(int x, int y, WORD c, unsigned a)
{
    WORD *p;
    if (x < 0 || y < 0 || x >= NP_W || y >= NP_H || !a)
        return;
    p = fb_row(y) + x;
    *p = (a >= 16u) ? c : np_mix(*p, c, a);
}

static void fb_fill(int x0, int y0, int x1, int y1, WORD col)
{
    WORD c = np_c(col);
    int x, y;
    if (x0 < 0)
        x0 = 0;
    if (y0 < 0)
        y0 = 0;
    if (x1 > NP_W)
        x1 = NP_W;
    if (y1 > NP_H)
        y1 = NP_H;
    for (y = y0; y < y1; y++) {
        WORD *row = fb_row(y);
        for (x = x0; x < x1; x++)
            row[x] = c;
    }
}

/*
 * How much of a pixel lies inside a quarter circle of radius r, in 16ths.
 * The quarter circle sits in a square of r x r pixels with its centre in
 * the far corner; the pixel is i columns and j lines away from the near
 * corner. Sixteen points of the pixel are tested.
 */
static unsigned np_corner(int r, int i, int j)
{
    int s, t;
    unsigned n = 0;
    for (s = 0; s < 4; s++) {
        int dx = 8 * r - (8 * i + 2 * s + 1);
        for (t = 0; t < 4; t++) {
            int dy = 8 * r - (8 * j + 2 * t + 1);
            if (dx * dx + dy * dy <= 64 * r * r)
                n++;
        }
    }
    return n;
}

/* a filled box with round corners of radius r, over what is there */
static void fb_round(int x0, int y0, int x1, int y1, int r, WORD col)
{
    WORD c = np_c(col);
    int i, j;
    if (x1 <= x0 || y1 <= y0)
        return;
    if (r * 2 > x1 - x0)
        r = (x1 - x0) / 2;
    if (r * 2 > y1 - y0)
        r = (y1 - y0) / 2;
    fb_fill(x0, y0 + r, x1, y1 - r, col);
    fb_fill(x0 + r, y0, x1 - r, y0 + r, col);
    fb_fill(x0 + r, y1 - r, x1 - r, y1, col);
    for (j = 0; j < r; j++) {
        for (i = 0; i < r; i++) {
            unsigned a = np_corner(r, i, j);
            fb_blend(x0 + i, y0 + j, c, a);
            fb_blend(x1 - 1 - i, y0 + j, c, a);
            fb_blend(x0 + i, y1 - 1 - j, c, a);
            fb_blend(x1 - 1 - i, y1 - 1 - j, c, a);
        }
    }
}

/* one of the pictures of np_assets.h in the given colour */
static void fb_img(int x, int y, const NP_IMG *im, WORD col)
{
    WORD c = np_c(col);
    int i, j, stride = (im->w + 1) / 2;
    for (j = 0; j < im->h; j++) {
        const BYTE *m = im->m + j * stride;
        for (i = 0; i < im->w; i++) {
            unsigned a = (i & 1) ? ((unsigned)m[i >> 1] & 15u) : ((unsigned)m[i >> 1] >> 4);
            if (a)
                fb_blend(x + i, y + j, c, a + (a >> 3));
        }
    }
}

/* width of the pictures idx[0..n) of a set side by side */
static int np_run_width(const NP_IMG *set, const BYTE *idx, int n)
{
    int i, w = 0;
    for (i = 0; i < n; i++)
        w += set[idx[i]].w;
    return w;
}

static void np_run(int x, int y, const NP_IMG *set, const BYTE *idx, int n, WORD col)
{
    int i;
    for (i = 0; i < n; i++) {
        fb_img(x, y, &set[idx[i]], col);
        x += set[idx[i]].w;
    }
}

/* the digits of v (0..999) and, if sign >= 0, the sign that follows them */
static int np_digits(BYTE *idx, int v, int sign)
{
    int n = 0;
    if (v >= 100)
        idx[n++] = (BYTE)(v / 100 % 10);
    if (v >= 10)
        idx[n++] = (BYTE)(v / 10 % 10);
    idx[n++] = (BYTE)(v % 10);
    if (sign >= 0)
        idx[n++] = (BYTE)sign;
    return n;
}

static void np_draw_cover(void)
{
    const int x0 = 24, y0 = 24, r = 8;
    int x, y;

    if (!g_haveCover) {
        fb_fill(x0, y0, x0 + NP_COVER, y0 + NP_COVER, NPC_BLACK);
        fb_round(x0, y0, x0 + NP_COVER, y0 + NP_COVER, r, NPC_HOLE);
        fb_img(x0 + 33, y0 + 33, &np_i_note, NPC_NOTE);
        return;
    }
    for (y = 0; y < NP_COVER; y++) {
        WORD *row = fb_row(y0 + y) + x0;
        const WORD *src = g_cover + y * NP_COVER;
        for (x = 0; x < NP_COVER; x++)
            row[x] = src[x];
    }
    /* round corners: the black card shows through */
    for (y = 0; y < r; y++) {
        for (x = 0; x < r; x++) {
            unsigned a = 16u - np_corner(r, x, y);
            fb_blend(x0 + x, y0 + y, 0, a);
            fb_blend(x0 + NP_COVER - 1 - x, y0 + y, 0, a);
            fb_blend(x0 + x, y0 + NP_COVER - 1 - y, 0, a);
            fb_blend(x0 + NP_COVER - 1 - x, y0 + NP_COVER - 1 - y, 0, a);
        }
    }
}

static void np_draw_text(void)
{
    const int x0 = 172, y0 = 24;
    int x, y;

    fb_fill(x0, y0, x0 + NP_TW, y0 + NP_TH, NPC_BLACK);
    if (g_haveText) {
        for (y = 0; y < NP_TH; y++) {
            WORD c = np_c(y < g_textY2 ? g_textCol[0] : y < g_textY3 ? g_textCol[1] : g_textCol[2]);
            const BYTE *src = g_text + y * NP_TW;
            WORD *row = fb_row(y0 + y) + x0;
            for (x = 0; x < NP_TW; x++) {
                unsigned a = src[x];
                if (a)
                    row[x] = (a >= 16u) ? c : np_mix(row[x], c, a);
            }
        }
    } else if (g_pcOld) {
        fb_img(x0, y0, &np_i_oldpc1, NPC_WHITE);
        fb_img(x0, y0 + 29, &np_i_oldpc2, NPC_GREY);
    }
}

/* the menu button (the X of 1.2: closing is in the menu now) */
static void np_draw_close(void)
{
    fb_fill(420, 24, 456, 56, NPC_BLACK);
    fb_round(420, 24, 456, 56, 8, g_pressed == PRESS_MENU ? NPC_PRESS : NPC_BUTTON);
    fb_img(429, 31, &np_i_grid, NPC_GREY);
}

/* previous, play or pause, next */
static void np_draw_player(void)
{
    int i;
    fb_fill(172, 104, 364, 156, NPC_BLACK);
    for (i = 0; i < 3; i++) {
        int x = 172 + 64 * i;
        const NP_IMG *im = (i == 0) ? &np_i_prev : (i == 2) ? &np_i_next :
                           (g_st.pl == 1) ? &np_i_pause : &np_i_play;
        WORD col = NPC_WHITE;
        if (g_pressed == BTN_PREV + i)
            fb_round(x, 104, x + 60, 156, 10, NPC_PRESS);
        if ((i == 0 && !(g_st.cn & 1)) || (i == 2 && !(g_st.cn & 2)))
            col = NPC_DIM;
        fb_img(x + 15, 115, im, col);
    }
}

/* the PC's clock, at the right end of the line with the player buttons */
static void np_draw_clock(void)
{
    BYTE idx[5];
    fb_fill(376, 118, 456, 142, NPC_BLACK);
    if (g_st.tmH < 0)
        return;
    idx[0] = (BYTE)(g_st.tmH / 10);
    idx[1] = (BYTE)(g_st.tmH % 10);
    idx[2] = 10;
    idx[3] = (BYTE)(g_st.tmM / 10);
    idx[4] = (BYTE)(g_st.tmM % 10);
    np_run(456 - np_run_width(np_clk, idx, 5), 118, np_clk, idx, 5, NPC_GREY);
}

/* CPU, GPU, RAM: label, value, and a bar for the load */
static void np_draw_tiles(void)
{
    int i;
    for (i = 0; i < 3; i++) {
        int x = 8 + 86 * i, n;
        int temp = (i == 0) ? g_st.ct : (i == 1) ? g_st.gt : -1;
        int load = (i == 0) ? g_st.cl : (i == 1) ? g_st.gl : g_st.rm;
        WORD col = NPC_WHITE;
        BYTE idx[5];

        fb_fill(x, 180, x + 80, 264, g_npBg);
        fb_round(x, 180, x + 80, 264, 12, NPC_BLACK);
        fb_img(x + 8, 188, &np_lbl[i], NPC_GREY);

        if (temp >= 0) {
            n = np_digits(idx, temp, 10);
            if (temp >= 85)
                col = NPC_HOT;
            else if (temp >= 70)
                col = NPC_AMBER;
        } else if (load >= 0) {
            /* no temperature (no sensor program on the PC): the load as a number */
            n = np_digits(idx, load, 12);
        } else {
            idx[0] = 11;
            idx[1] = 11;
            n = 2;
            col = NPC_DIM;
        }
        np_run(x + 8, 213, np_val, idx, n, col);

        fb_round(x + 8, 252, x + 72, 256, 2, NPC_TRACK);
        if (load > 0) {
            int bar = (64 * load) / 100;
            fb_round(x + 8, 252, x + 8 + (bar < 4 ? 4 : bar), 256, 2, NPC_BAR);
        }
    }
}

/* quieter, mute, louder */
static void np_draw_volume(void)
{
    static const short edge[4] = { 266, 337, 407, 478 };
    int i;
    for (i = 0; i < 3; i++) {
        int x0 = edge[i], x1 = edge[i + 1] - 6;
        const NP_IMG *im = (i == 0) ? &np_i_vdn : (i == 1) ? &np_i_mute : &np_i_vup;
        fb_fill(x0, 180, x1, 264, g_npBg);
        fb_round(x0, 180, x1, 264, 12, g_pressed == BTN_VDN + i ? NPC_PRESS : NPC_BLACK);
        fb_img((x0 + x1) / 2 - 17, 205, im, NPC_WHITE);
    }
}

/* brings the picture up to date: everything, or only the parts that changed */
static void np_compose(void)
{
    unsigned d = g_npWas ? g_npDirty : NPD_ALL;
    g_npWas = 1;
    g_npDirty = 0;
    if (d & NPD_ALL) {
        fb_fill(0, 0, NP_W, NP_H, g_npBg);
        fb_round(8, 8, 472, 172, 18, NPC_BLACK);
        d = ~0u;
    }
    if (d & NPD_COVER)
        np_draw_cover();
    if (d & NPD_TEXT)
        np_draw_text();
    if (d & NPD_CLOSE)
        np_draw_close();
    if (d & NPD_PLAYER)
        np_draw_player();
    if (d & NPD_CLOCK)
        np_draw_clock();
    if (d & NPD_TILES)
        np_draw_tiles();
    if (d & NPD_VOLUME)
        np_draw_volume();
}

/*
 * The screen to show right now: one of V_..., or -1 for the plain screen
 * (drawn with the system's functions: waiting for the PC, closing, or a
 * device that cannot show pictures of its own). The music, Discord and
 * mixer modes need the PC; without it the waiting screen is shown, which
 * has a button for the menu. The focus timer and the clock work alone.
 */
static int screen_now(void)
{
    if (!g_npOn)
        return -1;
    if (g_state != ST_RUNNING)
        return V_LINK;          /* starting, closing, unplug the cable */
    if (g_setupOpen)
        return V_SETUP;
    if (g_menuOpen)
        return V_MENU;
    if (g_view == V_FOCUS || g_view == V_CLOCK)
        return g_view;
    if (!g_connected)
        return V_LINK;          /* waiting for the PC */
    if (g_lkSplash && GetTickCount() - g_lkConnAt < LK_SPLASH_MS)
        return V_LINK;          /* "Connected", for a moment */
    if (g_view == V_MUSIC && g_lyOpen)
        return V_LYRICS;
    if (g_view == V_MUSIC && g_idleClock)
        return V_CLOCK;
    if (g_view == V_HUB && g_grOpen)
        return V_GRAPH;
    if (g_view == V_GAME && g_tmOpen)
        return V_TMAP;
    return g_view;
}

/* which of the link's screens V_LINK shows */
static int link_state(void)
{
    if (g_state == ST_STARTING)
        return LK_STARTING;
    if (g_state == ST_CLOSING)
        return LK_CLOSING;
    if (g_state == ST_UNPLUG)
        return LK_UNPLUG;
    if (g_connected)
        return LK_CONNECTED;
    if (g_errText[0])
        return LK_ERROR;
    if (g_lastAc == 0)
        return LK_NOCABLE;
    return LK_WAITING;
}


/* has the system copy the picture to dc; 0 if it did not */
static int np_copy(HDC dc)
{
    if (g_fbMode == 1)
        return BitBlt(dc, 0, 0, NP_W, NP_H, g_fbDC, 0, 0, SRCCOPY) != 0;
    if (g_fbMode == 2)
        return g_pSetDib(dc, 0, 0, NP_W, NP_H, 0, 0, 0, NP_H, g_fb, &g_fbInfo, 0) > 0;
    if (g_fbMode == 3)
        return g_pStretchDib(dc, 0, 0, NP_W, NP_H, 0, 0, NP_W, NP_H, g_fb, &g_fbInfo, 0, SRCCOPY) > 0;
    return 0;
}

/* The system would not show the picture: back to the plain screen for good. */
static void np_off(const char *why)
{
    if (!g_npOn)
        return;
    g_npOn = 0;
    g_xfOn = 0;
    g_dirty = 1;
    g_lastHello = GetTickCount() - 60000;       /* tell the PC at once */
    lg("screen: %s; the plain screen is used from here on", why);
}

static int np_is(COLORREF c, int r, int g, int b)
{
    int cr = (int)(c & 255u), cg = (int)((c >> 8) & 255u), cb = (int)((c >> 16) & 255u);
    if (c == 0xFFFFFFFFu)
        return 0;
    return (r ? cr >= 200 : cr < 60) && (g ? cg >= 200 : cg < 60) && (b ? cb >= 200 : cb < 60);
}

/*
 * Which way round does the system read the picture? By the book, the
 * first line in memory is the bottom line and red sits in the upper bits.
 * To be sure, two marked pixels are put into the picture and read back
 * through the system, off the screen.
 */
static void np_selftest(void)
{
    HDC dc = NULL;
    COLORREF first, last, red;
    int i;

    g_fbFlip = 1;
    g_fbSwap = 0;
    for (i = 0; i < NP_W * NP_H; i++)
        g_fb[i] = 0;
    if (!g_pGetPixel) {
        lg("screen: the picture cannot be checked; the usual layout is assumed");
        return;
    }
    g_fb[1] = 0xF800u;          /* in the first line in memory: red and green */
    g_fb[3] = 0x07E0u;
    if (g_fbMode == 1) {
        dc = g_fbDC;
    } else if (g_memDC) {
        if (np_copy(g_memDC)) {
            dc = g_memDC;
        } else if (g_fbMode == 2 && g_pStretchDib) {
            g_fbMode = 3;
            if (np_copy(g_memDC))
                dc = g_memDC;
        }
        if (!dc) {
            lg("screen: the system does not copy the picture (error %u)", GetLastError());
            g_fbMode = 0;
            return;
        }
    }
    if (dc) {
        first = g_pGetPixel(dc, 3, NP_H - 1);       /* where the first line in memory should be */
        last = g_pGetPixel(dc, 3, 0);
        if (np_is(first, 0, 1, 0) && !np_is(last, 0, 1, 0)) {
            red = g_pGetPixel(dc, 1, NP_H - 1);
        } else if (np_is(last, 0, 1, 0) && !np_is(first, 0, 1, 0)) {
            g_fbFlip = 0;
            red = g_pGetPixel(dc, 1, 0);
        } else {
            lg("screen: picture check without a clear answer (%x, %x); the usual layout is assumed",
               first, last);
            red = 0x000000FFu;
        }
        if (np_is(red, 0, 0, 1))
            g_fbSwap = 1;
        else if (!np_is(red, 1, 0, 0))
            lg("screen: colour check without a clear answer (%x); the usual order is assumed", red);
    } else {
        lg("screen: the picture cannot be checked off the screen; the usual layout is assumed");
    }
    g_fb[1] = 0;
    g_fb[3] = 0;
}

/* Sets up the picture; leaves g_npOn at 0 if this device cannot show it. */
static void np_init(HWND hwnd)
{
    HDC hdc;

    if (g_w != NP_W || g_h != NP_H) {
        lg("screen: not %d x %d; the plain screen is used", NP_W, NP_H);
        return;
    }
    nl_zero(&g_fbInfo, sizeof(g_fbInfo));
    g_fbInfo.biSize = 40;
    g_fbInfo.biWidth = NP_W;
    g_fbInfo.biHeight = NP_H;
    g_fbInfo.biPlanes = 1;
    g_fbInfo.biBitCount = 16;
    g_fbInfo.biCompression = 3;             /* three colour masks follow */
    g_fbInfo.biSizeImage = NP_W * NP_H * 2;
    g_fbInfo.mask[0] = 0xF800u;
    g_fbInfo.mask[1] = 0x07E0u;
    g_fbInfo.mask[2] = 0x001Fu;
    g_npBg = NPC_IDLE;

    hdc = GetDC(hwnd);
    if (!hdc)
        return;
    if (g_pDibSection) {
        g_fbDC = CreateCompatibleDC(hdc);
        if (g_fbDC) {
            void *bits = NULL;
            g_fbBmp = g_pDibSection(hdc, &g_fbInfo, 0, &bits, NULL, 0);
            if (g_fbBmp && bits) {
                g_fbOldBmp = SelectObject(g_fbDC, g_fbBmp);
                g_fb = (WORD *)bits;
                g_fbMode = 1;
            } else {
                lg("screen: the system gives no picture memory (error %u)", GetLastError());
                if (g_fbBmp)
                    DeleteObject(g_fbBmp);
                g_fbBmp = NULL;
                DeleteDC(g_fbDC);
                g_fbDC = NULL;
            }
        }
    }
    if (!g_fbMode && (g_pSetDib || g_pStretchDib)) {
        g_fb = g_fbOwn;
        g_fbMode = g_pSetDib ? 2 : 3;
    }
    ReleaseDC(hwnd, hdc);
    if (g_fbMode)
        np_selftest();
    if (!g_fbMode) {
        lg("screen: no way to show a picture of its own; the plain screen is used");
        return;
    }
    g_npOn = 1;
    lg("screen: now-playing picture ready (way %d, first line in memory is the %s one, colours %s)",
       g_fbMode, g_fbFlip ? "bottom" : "top", g_fbSwap ? "swapped" : "as usual");
}

static void np_done(void)
{
    if (g_fbDC) {
        if (g_fbOldBmp)
            SelectObject(g_fbDC, g_fbOldBmp);
        DeleteDC(g_fbDC);
        g_fbDC = NULL;
    }
    if (g_fbBmp) {
        DeleteObject(g_fbBmp);
        g_fbBmp = NULL;
    }
    g_npOn = 0;
}

static void md_reset(void);

/* a new connection starts without cover and text: the PC sends them again */
static void np_reset(void)
{
    g_haveCover = 0;
    g_haveText = 0;
    g_coverId = 0;
    g_textId = 0;
    g_xfOn = 0;
    g_npBg = NPC_IDLE;
    g_pcMedia = 0;
    g_pcOld = 0;
    g_npDirty = NPD_ALL;
    md_reset();
}

/* ---- cover and text arriving from the PC --------------------------- */

/*
 *   I <number> c 132 132 132 <rrggbb>
 *       a cover begins: width, height, lines that follow, colour for the
 *       area around the card. "I <number> c 0 0 0 <rrggbb>": no cover.
 *   I <number> t 240 70 <lines> <rrggbb> <rrggbb> <rrggbb> <y2> <y3>
 *       a block of text begins: three colours, for the lines 0..y2-1,
 *       y2..y3-1 and y3..69. Lines that are not sent are empty.
 *   R <number> <y> <base64>
 *       line y. Cover: 132 pixels, 2 bytes each (5-6-5, low byte first).
 *       Text: 4 bits per pixel (0 = nothing, 15 = full), left pixel in
 *       the upper half of each byte; pixels that are not sent are empty.
 *   Q <number> <count> <check>
 *       sent after every few lines: count lines so far, with this
 *       checksum (8 hex digits, CRC-32 over the line number as two bytes
 *       and the bytes of each line). The answer is
 *   A <number> <count here> <0 | 1 | 2>
 *       0: not the same - start again; 1: the same so far; 2: the same
 *       and complete - the picture is on the screen now.
 * The PC waits for the answer before it sends more, so that it never
 * sends faster than this program reads.
 */

/* the next word of a line (words are separated by blanks); its length, 0 at the end */
static int tok_next(const char **p, const char *end, const char **tok)
{
    const char *s = *p;
    int n = 0;
    while (s < end && *s == ' ')
        s++;
    *tok = s;
    while (s < end && *s != ' ') {
        s++;
        n++;
    }
    *p = s;
    return n;
}

/* exactly 'digits' hex digits */
static int tok_hex(const char *s, int len, int digits, DWORD *out)
{
    DWORD v = 0;
    int i;
    if (len != digits)
        return 0;
    for (i = 0; i < len; i++) {
        char c = s[i];
        DWORD d;
        if (c >= '0' && c <= '9')
            d = (DWORD)(c - '0');
        else if (c >= 'a' && c <= 'f')
            d = (DWORD)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F')
            d = (DWORD)(c - 'A' + 10);
        else
            return 0;
        v = (v << 4) | d;
    }
    *out = v;
    return 1;
}

/* Base64 text to bytes; -1 if it is not valid or longer than cap bytes. */
static int b64_decode(const char *s, int len, BYTE *out, int cap)
{
    DWORD acc = 0;
    int bits = 0, n = 0, i;
    for (i = 0; i < 2 && len > 0 && s[len - 1] == '='; i++)
        len--;
    for (i = 0; i < len; i++) {
        char c = s[i];
        DWORD v;
        if (c >= 'A' && c <= 'Z')
            v = (DWORD)(c - 'A');
        else if (c >= 'a' && c <= 'z')
            v = (DWORD)(c - 'a' + 26);
        else if (c >= '0' && c <= '9')
            v = (DWORD)(c - '0' + 52);
        else if (c == '+')
            v = 62;
        else if (c == '/')
            v = 63;
        else
            return -1;
        acc = (acc << 6) | v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            if (n >= cap)
                return -1;
            out[n++] = (BYTE)(acc >> bits);
        }
    }
    return n;
}

/* CRC-32 as zlib computes it, continued from crc (0 at the start) */
static DWORD crc_add(DWORD crc, const BYTE *p, int n)
{
    int i, k;
    crc = ~crc;
    for (i = 0; i < n; i++) {
        crc ^= p[i];
        for (k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

static void np_on_image(const char *p, const char *end)
{
    const char *t;
    DWORD c[3] = { 0, 0, 0 };
    int n, id, kind, w, h, rows, y2 = 0, y3 = 0, i;

    g_xfOn = 0;                 /* whatever was arriving is dropped */
    n = tok_next(&p, end, &t);
    id = parse_num(t, n);
    n = tok_next(&p, end, &t);
    kind = (n == 1) ? t[0] : 0;
    n = tok_next(&p, end, &t);
    w = parse_num(t, n);
    n = tok_next(&p, end, &t);
    h = parse_num(t, n);
    n = tok_next(&p, end, &t);
    rows = parse_num(t, n);
    if (id < 1 || w < 0 || h < 0 || rows < 0) {
        g_rxBad++;
        return;
    }
    if (kind == 'c') {
        n = tok_next(&p, end, &t);
        if (!tok_hex(t, n, 6, &c[0]) ||
            !((w == NP_COVER && h == NP_COVER && rows == NP_COVER) || (w == 0 && h == 0 && rows == 0))) {
            g_rxBad++;
            return;
        }
    } else if (kind == 'p' || kind == 'a') {
        /* 1.3: "I <n> p <slot> <w> <h> <lines> <c1> <c2> <y2>" a text slot,
         *      "I <n> a <slot> <w> <h> <lines> <rrggbb>" a picture of a person
         * (w, h and lines are read again: the slot number came first) */
        int slot = w;
        w = h;
        h = rows;
        n = tok_next(&p, end, &t);
        rows = parse_num(t, n);
        if (kind == 'p') {
            if (slot < 1 || slot > PS_COUNT || w != g_psW[slot] || h != g_psH[slot] || rows < 0 || rows > h) {
                g_rxBad++;
                return;
            }
            for (i = 0; i < 2; i++) {
                n = tok_next(&p, end, &t);
                if (!tok_hex(t, n, 6, &c[i])) {
                    g_rxBad++;
                    return;
                }
            }
            n = tok_next(&p, end, &t);
            y2 = parse_num(t, n);
            if (y2 < 0 || y2 > h) {
                g_rxBad++;
                return;
            }
            for (i = 0; i < w * h; i++)
                g_psIn[i] = 0;
        } else {
            n = tok_next(&p, end, &t);
            if (slot < 0 || slot >= AV_SLOTS || !tok_hex(t, n, 6, &c[0]) ||
                !((w == AV_SIZE && h == AV_SIZE && rows == AV_SIZE) || (w == 0 && h == 0 && rows == 0))) {
                g_rxBad++;
                return;
            }
        }
        g_xfSlot = slot;
    } else if (kind == 'm') {
        /* 2.5: "I <n> m <w> <h> <lines> <16 colours: 96 hex digits>" the Tarkov map */
        n = tok_next(&p, end, &t);
        if (w != TM_SIZE || h != TM_SIZE || rows > TM_SIZE || n != 96) {
            g_rxBad++;
            return;
        }
        for (i = 0; i < 16; i++) {
            DWORD rgb;
            if (!tok_hex(t + 6 * i, 6, 6, &rgb)) {
                g_rxBad++;
                return;
            }
            g_tmPalIn[i] = np_c(np_from_rgb(rgb));
        }
        for (i = 0; i < TM_SIZE * TM_SIZE; i++)
            g_tmIn[i] = 0;
    } else if (kind == 't') {
        for (i = 0; i < 3; i++) {
            n = tok_next(&p, end, &t);
            if (!tok_hex(t, n, 6, &c[i])) {
                g_rxBad++;
                return;
            }
        }
        n = tok_next(&p, end, &t);
        y2 = parse_num(t, n);
        n = tok_next(&p, end, &t);
        y3 = parse_num(t, n);
        if (w != NP_TW || h != NP_TH || rows > NP_TH || y2 < 0 || y3 < y2 || y3 > NP_TH) {
            g_rxBad++;
            return;
        }
        for (i = 0; i < NP_TW * NP_TH; i++)
            g_textIn[i] = 0;
    } else {
        g_rxBad++;
        return;
    }
    g_xfOn = 1;
    g_xfId = id;
    g_xfKind = kind;
    g_xfW = w;
    g_xfRows = rows;
    g_xfCount = 0;
    g_xfBroken = 0;
    g_xfCrc = 0;
    g_xfBg = np_from_rgb(c[0]);
    for (i = 0; i < 3; i++)
        g_xfCol[i] = np_from_rgb(c[i]);
    g_xfY2 = y2;
    g_xfY3 = y3;
    g_xfLast = GetTickCount();
    rx_good();
}

static void np_on_row(const char *p, const char *end)
{
    const char *t;
    BYTE head[2];
    int n, id, y, len, x;

    n = tok_next(&p, end, &t);
    id = parse_num(t, n);
    n = tok_next(&p, end, &t);
    y = parse_num(t, n);
    len = tok_next(&p, end, &t);
    if (id < 1 || y < 0) {
        g_rxBad++;
        return;
    }
    rx_good();
    if (!g_xfOn || id != g_xfId || g_xfBroken)
        return;                 /* a line of a picture that was given up */
    g_xfLast = GetTickCount();
    if (g_xfCount >= g_xfRows) {
        g_xfBroken = 1;
        return;
    }
    n = b64_decode(t, len, g_xfRow, (int)sizeof(g_xfRow));
    if (g_xfKind == 'c') {
        if (y >= NP_COVER || n != NP_COVER * 2) {
            g_xfBroken = 1;
            return;
        }
        for (x = 0; x < NP_COVER; x++)
            g_coverIn[y * NP_COVER + x] = (WORD)(g_xfRow[2 * x] | (g_xfRow[2 * x + 1] << 8));
    } else if (g_xfKind == 'a') {
        if (y >= AV_SIZE || n != AV_SIZE * 2) {
            g_xfBroken = 1;
            return;
        }
        for (x = 0; x < AV_SIZE; x++)
            g_avIn[y * AV_SIZE + x] = (WORD)(g_xfRow[2 * x] | (g_xfRow[2 * x + 1] << 8));
    } else if (g_xfKind == 'm') {
        if (y >= TM_SIZE || n != TM_SIZE / 2) {
            g_xfBroken = 1;
            return;
        }
        for (x = 0; x < TM_SIZE; x += 2) {
            g_tmIn[y * TM_SIZE + x] = (BYTE)(g_xfRow[x / 2] >> 4);
            g_tmIn[y * TM_SIZE + x + 1] = (BYTE)(g_xfRow[x / 2] & 15u);
        }
    } else if (g_xfKind == 'p') {
        int pw = g_psW[g_xfSlot];
        if (y >= g_psH[g_xfSlot] || n < 0 || n > (pw + 1) / 2) {
            g_xfBroken = 1;
            return;
        }
        for (x = 0; x < pw; x++) {
            unsigned a = 0;
            if (x / 2 < n)
                a = (x & 1) ? ((unsigned)g_xfRow[x / 2] & 15u) : ((unsigned)g_xfRow[x / 2] >> 4);
            g_psIn[y * pw + x] = (BYTE)(a + (a >> 3));
        }
    } else {
        if (y >= NP_TH || n < 0 || n > NP_TW / 2) {
            g_xfBroken = 1;
            return;
        }
        for (x = 0; x < NP_TW; x++) {
            unsigned a = 0;
            if (x / 2 < n)
                a = (x & 1) ? ((unsigned)g_xfRow[x / 2] & 15u) : ((unsigned)g_xfRow[x / 2] >> 4);
            g_textIn[y * NP_TW + x] = (BYTE)(a + (a >> 3));
        }
    }
    head[0] = (BYTE)(y & 255);
    head[1] = (BYTE)(y >> 8);
    g_xfCrc = crc_add(crc_add(g_xfCrc, head, 2), g_xfRow, n);
    g_xfCount++;
}

/* the picture that arrived goes onto the screen */
static void np_commit(void)
{
    int i;
    if (g_xfKind == 'm') {
        for (i = 0; i < TM_SIZE * TM_SIZE; i++)
            g_tm[i] = g_tmIn[i];
        for (i = 0; i < 16; i++)
            g_tmPal[i] = g_tmPalIn[i];
        g_tmHave = 1;
        g_tmId = g_xfId;
        g_mdDirty = 1;
    } else if (g_xfKind == 'p') {
        int k = g_xfSlot;
        for (i = 0; i < g_psW[k] * g_psH[k]; i++)
            g_psBuf[k][i] = g_psIn[i];
        g_psCol[k][0] = g_xfCol[0];
        g_psCol[k][1] = g_xfCol[1];
        g_psY2[k] = g_xfY2;
        g_psHave[k] = 1;
        g_psId[k] = g_xfId;
        g_mdDirty = 1;
    } else if (g_xfKind == 'a') {
        int k = g_xfSlot;
        if (g_xfW) {
            for (i = 0; i < AV_SIZE * AV_SIZE; i++)
                g_av[k][i] = np_c(g_avIn[i]);
        }
        g_avHave[k] = g_xfW != 0;
        g_avCol[k] = g_xfBg;
        g_avId[k] = g_xfId;
        g_mdDirty = 1;
    } else if (g_xfKind == 'c') {
        if (g_xfW) {
            for (i = 0; i < NP_COVER * NP_COVER; i++)
                g_cover[i] = np_c(g_coverIn[i]);
            g_haveCover = 1;
        } else {
            g_haveCover = 0;
        }
        g_coverId = g_xfId;
        if (g_xfBg != g_npBg) {
            g_npBg = g_xfBg;
            g_npDirty |= NPD_ALL;
        } else {
            g_npDirty |= NPD_COVER;
        }
    } else {
        for (i = 0; i < NP_TW * NP_TH; i++)
            g_text[i] = g_textIn[i];
        for (i = 0; i < 3; i++)
            g_textCol[i] = g_xfCol[i];
        g_textY2 = g_xfY2;
        g_textY3 = g_xfY3;
        g_haveText = 1;
        g_textId = g_xfId;
        g_npDirty |= NPD_TEXT;
    }
    g_xfOn = 0;
    g_dirty = 1;
}

/* appends text / a number to a short line for the PC; n is its length so far */
static int a_cat(char *d, int n, int cap, const char *s)
{
    while (*s && n < cap - 1)
        d[n++] = *s++;
    d[n] = 0;
    return n;
}

static int a_cat_uint(char *d, int n, int cap, DWORD v)
{
    char t[12];
    int k = 0;
    do {
        t[k++] = (char)('0' + v % 10u);
        v /= 10u;
    } while (v && k < 11);
    while (k && n < cap - 1)
        d[n++] = t[--k];
    d[n] = 0;
    return n;
}

/* is a picture with this number on the screen of a mode? */
static int md_has_picture(int id)
{
    int i;
    if (id == g_tmId)
        return 1;
    for (i = 1; i <= PS_COUNT; i++)
        if (g_psId[i] == id)
            return 1;
    for (i = 0; i < AV_SLOTS; i++)
        if (g_avId[i] == id)
            return 1;
    return 0;
}

static void np_on_query(const char *p, const char *end)
{
    const char *t;
    char b[40];
    DWORD crc = 0;
    int n, id, count, have = 0, flag = 0;

    n = tok_next(&p, end, &t);
    id = parse_num(t, n);
    n = tok_next(&p, end, &t);
    count = parse_num(t, n);
    n = tok_next(&p, end, &t);
    if (id < 1 || count < 0 || !tok_hex(t, n, 8, &crc)) {
        g_rxBad++;
        return;
    }
    rx_good();
    if (g_xfOn && id == g_xfId) {
        g_xfLast = GetTickCount();
        have = g_xfCount;
        if (!g_xfBroken && count == g_xfCount && crc == g_xfCrc) {
            flag = 1;
            if (g_xfCount == g_xfRows) {
                np_commit();
                flag = 2;
            }
        }
    } else if (id == g_coverId || id == g_textId || md_has_picture(id)) {
        /* asked again about a picture that is on the screen already */
        have = count;
        flag = 2;
    }
    n = a_cat(b, 0, (int)sizeof(b), "A ");
    n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)id);
    n = a_cat(b, n, (int)sizeof(b), " ");
    n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)have);
    n = a_cat(b, n, (int)sizeof(b), flag == 2 ? " 2\n" : flag == 1 ? " 1\n" : " 0\n");
    port_write(b);
}

/* "H NaviLink 1.3 np=1 cv=132 tw=240 th=70 ti=<text> ci=<cover>": who we
 * are, whether cover and text are wanted and in what size, and which ones
 * are on the screen. Since 1.3 also "md=<screen> p1=.. p4=<text slots>
 * a0=.. a7=<pictures of people>". */
static void send_hello(void)
{
    char b[400];                /* 2.3.1: p7, p8 too; 2.4: ob; the longest is about 260 */
    int i;
    int n = a_cat(b, 0, (int)sizeof(b), "H NaviLink " NL_VERSION);
    if (g_npOn) {
        n = a_cat(b, n, (int)sizeof(b), " np=1 cv=");
        n = a_cat_uint(b, n, (int)sizeof(b), NP_COVER);
        n = a_cat(b, n, (int)sizeof(b), " tw=");
        n = a_cat_uint(b, n, (int)sizeof(b), NP_TW);
        n = a_cat(b, n, (int)sizeof(b), " th=");
        n = a_cat_uint(b, n, (int)sizeof(b), NP_TH);
        n = a_cat(b, n, (int)sizeof(b), " ti=");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)g_textId);
        n = a_cat(b, n, (int)sizeof(b), " ci=");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)g_coverId);
        n = a_cat(b, n, (int)sizeof(b), " md=");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)(screen_now() < 0 ? 0 : screen_now()));
        for (i = 1; i <= PS_COUNT; i++) {
            n = a_cat(b, n, (int)sizeof(b), " p");
            n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)i);
            n = a_cat(b, n, (int)sizeof(b), "=");
            n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)g_psId[i]);
        }
        for (i = 0; i < AV_SLOTS; i++) {
            n = a_cat(b, n, (int)sizeof(b), " a");
            n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)i);
            n = a_cat(b, n, (int)sizeof(b), "=");
            n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)g_avId[i]);
        }
        n = a_cat(b, n, (int)sizeof(b), " m=");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)g_tmId);
        n = a_cat(b, n, (int)sizeof(b), " hb=1 mn=1 gm=1 ob=1 gr=1 tk=1 ts=2");  /* 2.0: PC hub; 2.2: "L" (menu); 2.3: game, messages; 2.4: OBS; 2.5: Tarkov map; 2.6: Tasks; 2.7: its two lists */
    } else {
        n = a_cat(b, n, (int)sizeof(b), " np=0");
    }
    a_cat(b, n, (int)sizeof(b), "\n");
    port_write(b);
}

/* ------------------------------------------------------------------ */
/* NaviLink 1.3: the menu and the other modes                          */
/* ------------------------------------------------------------------ */

/*
 * The menu is opened with the button at the top right of every screen
 * (it was the X in 1.2; closing the program is now a tile of the menu).
 *
 *   Music     the now-playing screen of 1.2. After three minutes without
 *             music it shows the clock, until something plays again.
 *   Discord   the voice channel the PC is in: who is there, who talks,
 *             who is muted; mute, deafen and leave
 *   Mixer     volume of the PC and of its programs, with sliders
 *   Focus     a focus timer (25 minutes of work, 5 of rest, a long rest
 *             after four rounds; or 50 / 10). Runs on the Navigon.
 *   Clock     date and time, and the weather when the PC sends it
 *
 * The mode chosen last is kept in navilink_mode.txt.
 *
 * Lines from the PC (since 1.3), all optional:
 *
 *   D <state> <mute> <deaf> <count> <speaking> <muted> <deafened>
 *       Discord. state: 0 not available (the text slot says why),
 *       1 no voice channel, 2 in a voice channel. mute, deaf: this PC's
 *       own. count: people shown (up to 8). The last three are bit masks
 *       over the people, bit 0 = the first one.
 *   X <list> <page> <pages> <rows> <volume> <mute> ...
 *       the mixer: up to 5 rows (the first one of every page is the
 *       PC's own volume), volume 0..100 and mute 0/1 for each. list is a
 *       number that changes when the rows change; the Navigon sends it
 *       back with its commands, so that a command meant for one row
 *       never reaches another.
 *   W <icon> <temp> <high> <low> [<icon> <high> <low>] x 3
 *       the weather now and for the next three days; icon 0..8 (sun,
 *       moon, sun and cloud, moon and cloud, cloud, fog, rain, snow,
 *       storm), temperatures in whole degrees, "-" when not known.
 *   T <year> <month> <day> <weekday> <hour> <minute> <second>
 *       the PC's local time; weekday 0 = Monday.
 *
 * and pictures as before (I/R/Q), of two new kinds:
 *
 *   I <n> p <slot> <w> <h> <lines> <c1> <c2> <y2>   text of a slot (PS_...)
 *   I <n> a <slot> <w> <h> <lines> <rrggbb>          picture of a person
 *
 * Lines to the PC (since 1.3):
 *
 *   M <screen>                      the screen shown now (V_...)
 *   C dc mute | deaf | leave        Discord buttons
 *   C mx <list> <row> <volume>      a mixer slider was moved
 *   C mm <list> <row>               a mixer mute button was tapped
 *   C mp <list> <page>              another page of the mixer
 *   C fc <phase>                    the focus timer finished a phase
 *                                   (0 focus, 1 short break, 2 long break)
 */


#define NPC_GREEN   NPC(0x3B, 0xC4, 0x6E)
#define NPC_RED     NPC(0xF2, 0x3F, 0x43)
#define NPC_REDBTN  NPC(0x5A, 0x1A, 0x1C)
#define NPC_BLUE    NPC(0x4A, 0x9E, 0xFF)
#define NPC_TILE    NPC(0x0E, 0x10, 0x14)
#define NPC_SEL     NPC(0x24, 0x2A, 0x34)

#define IDLE_MS     180000u     /* music mode: the clock after this long without music */

/* ---- state ---------------------------------------------------------- */

/* Discord */
static int   g_dcSt = -1, g_dcMu, g_dcDf, g_dcN, g_dcSp, g_dcUm, g_dcUd;

/* mixer */
static int   g_mxList = -1, g_mxPage, g_mxPages, g_mxN;
static int   g_mxVol[MX_ROWS], g_mxMute[MX_ROWS];
static int   g_mxDrag = -1;             /* the row whose slider is held */
static int   g_mxDragVol;
static int   g_mxSentVol = -1;
static DWORD g_mxSentAt;
static DWORD g_mxHold[MX_ROWS];         /* until then the row shows what was set here, not what the PC says */
static int   g_mxHoldVol[MX_ROWS];

/* buttons (1.5): the page shown, how many, and the colour of each (index into g_btPal) */
static int   g_btHeard;                 /* a "B" line came on this connection */
static int   g_btPage, g_btPages = 1, g_btN;
static BYTE  g_btCol[BT_N];
static int   g_btFlash = -1;            /* the button just sent: lit for a moment */
static DWORD g_btFlashUntil;

/* power (1.5): which of lock, sleep, restart, shut down the PC allows (-1: not heard yet) */
static int   g_pwMask = -1;
static int   g_pwArmed = -1;            /* waiting for the second tap */
static DWORD g_pwArmedUntil;
static int   g_pwSent = -1;             /* just sent: "Sent to the PC" for a moment */
static DWORD g_pwSentUntil;
#define PW_CONFIRM_MS 3000u

/* weather: icon, now, high, low, then icon, high, low for three days */
static int   g_wxOk;
static int   g_wx[13];

/* time from the PC: seconds since 1 January 2000, local time, and when it came */
static int   g_tmOk;
static int   g_mdHeard;                 /* lines of the modes came on this connection */
static long  g_tmSecs;
static DWORD g_tmTick;

/* focus timer */
enum { FC_FOCUS, FC_SHORT, FC_LONG };
static int   g_fcPhase = FC_FOCUS;
static int   g_fcRun;
static DWORD g_fcEnd;                   /* while it runs: when the phase ends */
static DWORD g_fcLeft;                  /* while it waits: ms that are left */
static int   g_fcRounds;                /* focus phases finished since the last long break */
static int   g_fcPreset;                /* 0: 25 / 5 / 15, 1: 50 / 10 / 20 */
static int   g_fcNew = 1;               /* the phase has not been started yet */
static DWORD g_fcFlashUntil;            /* a phase has just ended: the ring flashes */

static DWORD g_mdSecond;                /* the second last drawn on a screen with a clock */

/* 2.0, the PC hub: the numbers of the last "G" line (HB_ below; -9999 = not known),
 * the names of the "N" line, a minute of history, the fan boosts */
enum { HB_CL, HB_CT, HB_CMHZ, HB_CW, HB_GL, HB_GT, HB_GFAN, HB_GW, HB_RAM, HB_RAMT, HB_VRAM, HB_VRAMT,
       HB_DOWN, HB_UP, HB_DR, HB_DW, HB_DT, HB_CRPM, HB_GRPM, HB_CB, HB_GB, HB_CBT, HB_GBT,
       HB_GAME, HB_FPS, HB_LOW, HB_FT, HB_N };     /* 2.3: game mode: on, fps and 1 % low (tenths), ms (hundredths) */
#define HB_N_20 23              /* the fields of the 2.0 PC: enough for the hub */
#define HB_HIST 60
#define HB_NAMES 5              /* CPU, GPU, board, disk; 2.3: the game */
static int   g_hbHeard;
static int   g_hb[HB_N];
static int   g_hbHist[4][HB_HIST];      /* CPU load, GPU load, download (KB/s); 2.3: frames per second */
static int   g_hbHistN;
static char  g_hbName[HB_NAMES][32];
static DWORD g_hbEnd[2];                /* a boost runs until then (CPU fan, GPU fans) */
static int   g_hbLen[2];                /* ... and was this long (s); 0 = none */
static int   g_hbPick = -1;             /* the time picker is open for this fan */
static DWORD g_hbFrame;
/* 2.3: game mode: the game is on (as last heard), and the mode shown before it switched to the Game screen */
static int   g_gameOn = -1;
static int   g_gamePrev;
/* 2.3: Discord messages: the last four, newest first; the numbers seen; the banner */
#define MS_KEEP 4
typedef struct { int id; DWORD tick; int fresh; char who[26]; char where[42]; char body[122]; } NL_MSG;
static NL_MSG g_msg[MS_KEEP];
static int    g_msgN;
static int    g_msgUnread;
static int    g_msgSeen[16];
static int    g_msgSeenN;
static int    g_msgBanners = 1, g_msgInGames = 1, g_msgHeard;
static int    g_bnId = -1;              /* the message of the banner */
static int    g_bnPending, g_bnShown;
static DWORD  g_bnUntil;
#define BN_MS 6000
static int   g_awakeAlone;              /* the screen is kept on without the PC */
static DWORD g_lastAwakeAlone;

typedef BOOL (WINAPI *NL_PFN_BEEP)(UINT);
static void begin_exit(HWND hwnd);
static NL_PFN_BEEP g_pBeep;

/* ---- small helpers ---------------------------------------------------- */

static void md_dirty(void)
{
    g_mdDirty = 1;
    g_dirty = 1;
}

static int md_screen(void)
{
    return screen_now();
}

/* connected for a while and nothing of the modes came: a PC program older than 1.3 */
static int md_old_pc(void)
{
    return GetTickCount() - g_connSince > 6000 && !g_mdHeard;
}

/* a number that may be negative; "-" (or anything else) = not known */
static int parse_signed(const char *s, int len, int *out)
{
    int v;
    if (len >= 2 && s[0] == '-') {
        v = parse_num(s + 1, len - 1);
        if (v < 0)
            return 0;
        *out = -v;
        return 1;
    }
    v = parse_num(s, len);
    if (v < 0)
        return 0;
    *out = v;
    return 1;
}

static void send_cmd2(const char *a, int x, int y, int z, int count)
{
    char b[60];
    int n = a_cat(b, 0, (int)sizeof(b), a);
    if (count >= 1) {
        n = a_cat(b, n, (int)sizeof(b), " ");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)x);
    }
    if (count >= 2) {
        n = a_cat(b, n, (int)sizeof(b), " ");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)y);
    }
    if (count >= 3) {
        n = a_cat(b, n, (int)sizeof(b), " ");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)z);
    }
    a_cat(b, n, (int)sizeof(b), "\n");
    if (g_connected)
        port_write(b);
}

/* ---- dates ------------------------------------------------------------ */

/* days since 1 January 1970 (H. Hinnant's formulas) */
static long days_from_civil(int y, int m, int d)
{
    long era, yoe, doy, doe;
    y -= m <= 2;
    era = (y >= 0 ? y : y - 399) / 400;
    yoe = y - era * 400;
    doy = (153L * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097L + doe - 719468L;
}

static void civil_from_days(long z, int *y, int *m, int *d)
{
    long era, doe, yoe, doy, mp;
    z += 719468L;
    era = (z >= 0 ? z : z - 146096L) / 146097L;
    doe = z - era * 146097L;
    yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    mp = (5 * doy + 2) / 153;
    *d = (int)(doy - (153 * mp + 2) / 5 + 1);
    *m = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = (int)(yoe + era * 400 + (*m <= 2));
}

#define DAYS_2000 10957L        /* days from 1970 to 2000 */

typedef struct {
    int y, mo, d, wd, h, mi, s;         /* wd: 0 = Monday */
} NL_TIME;

/* the time now: the PC's when it has sent it, else the Navigon's own */
static void time_now(NL_TIME *t)
{
    if (g_tmOk) {
        long secs = g_tmSecs + (long)((GetTickCount() - g_tmTick) / 1000u);
        long days = secs / 86400L, rest = secs % 86400L;
        civil_from_days(days + DAYS_2000, &t->y, &t->mo, &t->d);
        t->wd = (int)((days + DAYS_2000 + 3) % 7);      /* 1 January 1970 was a Thursday */
        t->h = (int)(rest / 3600);
        t->mi = (int)(rest / 60 % 60);
        t->s = (int)(rest % 60);
    } else {
        SYSTEMTIME st;
        GetLocalTime(&st);
        t->y = st.wYear;
        t->mo = st.wMonth;
        t->d = st.wDay;
        t->wd = (st.wDayOfWeek + 6) % 7;
        t->h = st.wHour;
        t->mi = st.wMinute;
        t->s = st.wSecond;
        if (t->mo < 1 || t->mo > 12)
            t->mo = 1;
        if (t->d < 1 || t->d > 31)
            t->d = 1;
        if (t->wd < 0 || t->wd > 6)
            t->wd = 0;
    }
}

/* ---- focus timer -------------------------------------------------------- */

static DWORD fc_length(int phase)
{
    static const DWORD mins[2][3] = { { 25, 5, 15 }, { 50, 10, 20 } };
    return mins[g_fcPreset & 1][phase] * 60000u;
}

/* ms left in the current phase */
static DWORD fc_left(void)
{
    if (g_fcRun) {
        DWORD now = GetTickCount();
        return (int)(g_fcEnd - now) > 0 ? g_fcEnd - now : 0;
    }
    return g_fcLeft;
}

static void fc_set_phase(int phase)
{
    g_fcPhase = phase;
    g_fcRun = 0;
    g_fcLeft = fc_length(phase);
    g_fcNew = 1;
}

static void fc_start_stop(void)
{
    if (g_fcRun) {
        g_fcLeft = fc_left();
        g_fcRun = 0;
        lg("focus: paused, %u s left", g_fcLeft / 1000u);
    } else {
        if (!g_fcLeft)
            g_fcLeft = fc_length(g_fcPhase);
        g_fcEnd = GetTickCount() + g_fcLeft;
        g_fcRun = 1;
        g_fcNew = 0;
        lg("focus: phase %d running, %u s left", g_fcPhase, g_fcLeft / 1000u);
    }
}

/* a phase is over (or skipped): the next one. A break that follows a
 * focus phase starts by itself; after a break the timer waits. */
static void fc_next(int finished)
{
    int was = g_fcPhase;
    if (finished) {
        if (g_pBeep) {
            g_pBeep(0);         /* MB_OK: the system's sound */
        }
        send_cmd2("C fc", was, 0, 0, 1);
        g_fcFlashUntil = GetTickCount() + 4000;
        lg("focus: phase %d finished", was);
    }
    if (was == FC_FOCUS) {
        g_fcRounds++;
        fc_set_phase(g_fcRounds >= 4 ? FC_LONG : FC_SHORT);
        if (g_fcRounds >= 4)
            g_fcRounds = 0;
        if (finished)
            fc_start_stop();
    } else {
        fc_set_phase(FC_FOCUS);
    }
}

/* ---- lines from the PC ---------------------------------------------- */

/* ---- 2.2: the menu as set (order, hidden), kept in navilink_menu.txt ---------- */

/* the tiles of the menu: the modes in their order, without the hidden ones */
static void menu_rebuild(void)
{
    int i, n = 0;
    for (i = 0; i < MENU_MODES; i++)
        if (!((g_menuHidden >> g_menuOrder[i]) & 1u))
            g_menuList[n++] = g_menuOrder[i];
    g_menuN = n;
}

/* order (n modes) and hidden: every mode once, at least one shown; then taken */
static int menu_set(const int *order, int n, unsigned hidden)
{
    int i, seen = 0;
    unsigned all = 0;
    if (n != MENU_MODES)
        return 0;
    for (i = 0; i < n; i++) {
        if (order[i] < 1 || order[i] > MENU_MODES || ((seen >> order[i]) & 1))
            return 0;
        seen |= 1 << order[i];
        all |= 1u << order[i];
    }
    hidden &= all;
    if (hidden == all)
        return 0;
    for (i = 0; i < n; i++)
        g_menuOrder[i] = order[i];
    g_menuHidden = hidden;
    menu_rebuild();
    return 1;
}

/* "1 2 10 3 4 5 6 7 8 9 h0": the order, then the hidden ones as a number (bit 1 << mode); before 2.3:
 * "12345678 0" (eight modes, one digit each) */
static void menu_save(void)
{
    char t[64];
    int i, n = 0;
    for (i = 0; i < MENU_MODES; i++) {
        n = a_cat_uint(t, n, (int)sizeof(t), (DWORD)g_menuOrder[i]);
        n = a_cat(t, n, (int)sizeof(t), " ");
    }
    n = a_cat(t, n, (int)sizeof(t), "h");
    n = a_cat_uint(t, n, (int)sizeof(t), g_menuHidden);
    a_cat(t, n, (int)sizeof(t), "\r\n");
    if (g_menuPath[0])
        file_put(g_menuPath, t);
    g_menuSent = 0;             /* the PC hears of it */
}

static void menu_load(void)
{
    char t[80];
    int order[MENU_MODES], k = 0, i, j, n = file_get_text(g_menuPath, t, (int)sizeof(t));
    unsigned hidden = 0;
    if (n < 8)
        return;
    if (t[8] == ' ' && t[1] >= '1' && t[1] <= '9' && t[2] != ' ') {
        /* before 2.3: "12345678 0" */
        for (i = 0; i < 8; i++)
            order[k++] = t[i] - '0';
        for (i = 9; t[i] >= '0' && t[i] <= '9' && i < 15; i++)
            hidden = hidden * 10u + (unsigned)(t[i] - '0');
    } else {
        for (i = 0; t[i] && t[i] != 'h' && k < MENU_MODES; ) {
            int v = 0, d = 0;
            while (t[i] == ' ')
                i++;
            while (t[i] >= '0' && t[i] <= '9' && d < 3) {
                v = v * 10 + (t[i++] - '0');
                d++;
            }
            if (!d)
                break;
            order[k++] = v;
        }
        while (t[i] && t[i] != 'h')
            i++;
        if (t[i] == 'h')
            for (i++; t[i] >= '0' && t[i] <= '9'; i++)
                hidden = hidden * 10u + (unsigned)(t[i] - '0');
    }
    /* modes that came later (2.3: game, messages): after the others, shown */
    for (i = 0; i < MENU_MODES; i++) {
        int v = g_menuFirst[i], have = 0;
        for (j = 0; j < k; j++)
            if (order[j] == v)
                have = 1;
        if (!have && k < MENU_MODES)
            order[k++] = v;
    }
    if (menu_set(order, k, hidden))
        lg("menu: as set before (%s)", t);
    else
        lg("menu: navilink_menu.txt not understood; the usual menu");
}

/* "L 1 2 3 4 5 6 7 8 0" to the PC: the menu as it is */
static void menu_send(void)
{
    char b[60];
    int i, n = a_cat(b, 0, (int)sizeof(b), "L");
    for (i = 0; i < MENU_MODES; i++) {
        n = a_cat(b, n, (int)sizeof(b), " ");
        n = a_cat_uint(b, n, (int)sizeof(b), (DWORD)g_menuOrder[i]);
    }
    n = a_cat(b, n, (int)sizeof(b), " ");
    n = a_cat_uint(b, n, (int)sizeof(b), g_menuHidden);
    a_cat(b, n, (int)sizeof(b), "\n");
    if (g_connected)
        port_write(b);
    g_menuSent = 1;
}

/* from the PC: "L <order> <hidden>" */
static int menu_take(const int *v, int k)
{
    int order[MENU_MODES], n = k - 1, i, j;
    /* 2.4: a PC that knows fewer modes (2.3: ten) sends fewer; the others go at the end */
    if (k < 9 || k > MENU_MODES + 1 || v[k - 1] < 0)
        return 0;
    for (i = 0; i < n; i++)
        order[i] = v[i];
    for (j = 0; j < MENU_MODES && n < MENU_MODES; j++) {
        for (i = 0; i < k - 1 && v[i] != g_menuFirst[j]; i++)
            ;
        if (i == k - 1)
            order[n++] = g_menuFirst[j];
    }
    if (!menu_set(order, n, (unsigned)v[k - 1]))
        return 0;
    lg("menu: set on the PC");
    menu_save();                /* and told back, so that the PC shows what the Navigon took */
    g_setupSel = -1;
    md_dirty();
    return 1;
}

static void md_open_view(int view);
static void send_key(int i);

/* 2.3: game mode: when a game starts, the Game screen; when it ends, back to the screen before
 * (only if the Game screen is still shown: what was chosen meanwhile stays) */
static void game_follow(int on)
{
    int was = g_gameOn;
    g_gameOn = on;
    if (was == on)
        return;
    if (on) {
        if (g_view == V_GAME || g_setupOpen || g_hbPick >= 0)
            return;
        g_gamePrev = g_view;
        lg("game mode: the Game screen");
        g_menuOpen = 0;
        g_view = V_GAME;        /* not saved as the mode to start with */
        md_dirty();
    } else if (was == 1 && g_view == V_GAME && g_gamePrev >= V_MUSIC && g_gamePrev < V_COUNT &&
               g_gamePrev != V_GAME) {
        lg("game mode: over, back to mode %d", g_gamePrev);
        g_view = g_gamePrev;
        md_dirty();
    }
}

/* 2.3: "E <number> <banner> <minutes ago> who|where|text": a Discord message */
static void ms_copy(char *d, int cap, const char *p, const char *end)
{
    int n = 0;
    for (; p < end && n < cap - 1; p++)
        if ((unsigned char)*p >= 32 && (unsigned char)*p < 127)
            d[n++] = *p;
    d[n] = 0;
}

static int ms_on_line(const char *p, const char *end)
{
    int nums[3], k, i, id, fresh, seen = 0;
    const char *f[4];
    NL_MSG m;
    DWORD now = GetTickCount();
    for (k = 0; k < 3; k++) {
        int v = 0, d = 0;
        while (p < end && *p == ' ')
            p++;
        while (p < end && *p >= '0' && *p <= '9' && d < 9) {
            v = v * 10 + (*p++ - '0');
            d++;
        }
        if (!d || p >= end || *p != ' ')
            return 0;
        nums[k] = v;
    }
    p++;
    f[0] = p;
    for (k = 1; k < 3; k++) {
        while (p < end && *p != '|')
            p++;
        if (p >= end)
            return 0;
        f[k] = ++p;
    }
    f[3] = end;
    id = nums[0];
    memset(&m, 0, sizeof(m));
    m.id = id;
    ms_copy(m.who, (int)sizeof(m.who), f[0], f[1] - 1);
    ms_copy(m.where, (int)sizeof(m.where), f[1], f[2] - 1);
    ms_copy(m.body, (int)sizeof(m.body), f[2], f[3]);
    m.tick = now - (DWORD)(nums[2] > 600 ? 600 : nums[2]) * 60000u;
    for (i = 0; i < g_msgSeenN; i++)
        if (g_msgSeen[i] == id)
            seen = 1;
    for (i = 0; i < g_msgN; i++) {
        if (g_msg[i].id == id) {
            m.tick = g_msg[i].tick;     /* known: its time and its "new" stay */
            m.fresh = g_msg[i].fresh;
            g_msg[i] = m;
            return 1;
        }
    }
    fresh = !seen;
    if (!seen) {
        if (g_msgSeenN < 16) {
            g_msgSeen[g_msgSeenN++] = id;
        } else {
            memmove(g_msgSeen, g_msgSeen + 1, 15 * sizeof(int));
            g_msgSeen[15] = id;
        }
    }
    /* in its place by number: newest first */
    for (i = 0; i < g_msgN && g_msg[i].id > id; i++)
        ;
    if (i >= MS_KEEP)
        return 1;
    memmove(g_msg + i + 1, g_msg + i, (size_t)(MS_KEEP - 1 - i) * sizeof(NL_MSG));
    m.fresh = fresh && nums[2] < 60;
    g_msg[i] = m;
    if (g_msgN < MS_KEEP)
        g_msgN++;
    if (m.fresh) {
        if (md_screen() == V_MSGS) {
            md_dirty();
        } else {
            g_msgUnread++;
            if (nums[1] & 1) {
                g_bnId = id;
                g_bnPending = 1;
            }
        }
    }
    if (md_screen() == V_MSGS || md_screen() == V_MENU)
        md_dirty();
    return 1;
}

/* 2.0: "G <HB_N numbers>", a minus or anything else for what is not known */
static void hb_push(int h, int v)
{
    memmove(g_hbHist[h], g_hbHist[h] + 1, (HB_HIST - 1) * sizeof(int));
    g_hbHist[h][HB_HIST - 1] = v;
}

static int hb_on_line(const int *v, int k)
{
    int i;
    DWORD now = GetTickCount();
    if (k < HB_N_20)
        return 0;
    for (i = 0; i < HB_N; i++)
        g_hb[i] = (i >= k || v[i] < -999 || v[i] > 9999999) ? -9999 : v[i];
    for (i = 0; i < 2; i++) {
        int left = g_hb[HB_CB + i], len = g_hb[HB_CBT + i];
        if (left > 0 && len >= left) {
            g_hbEnd[i] = now + (DWORD)left * 1000u;
            g_hbLen[i] = len;
        } else {
            g_hbLen[i] = 0;
        }
    }
    hb_push(0, g_hb[HB_CL] < 0 ? 0 : g_hb[HB_CL]);
    hb_push(1, g_hb[HB_GL] < 0 ? 0 : g_hb[HB_GL]);
    hb_push(2, g_hb[HB_DOWN] < 0 ? 0 : g_hb[HB_DOWN]);
    hb_push(3, g_hb[HB_FPS] < 0 ? 0 : g_hb[HB_FPS] / 10);
    game_follow(g_hb[HB_GAME] == 1);
    if (g_hbHistN < HB_HIST)
        g_hbHistN++;
    g_hbHeard = 1;
    if (md_screen() == V_HUB)
        md_dirty();
    return 1;
}

/* "N cpu|gpu|board|disk": names, ASCII */
static void hb_on_names(const char *p, const char *end)
{
    int f = 0, n = 0;
    memset(g_hbName, 0, sizeof(g_hbName));
    for (; p < end && f < HB_NAMES; p++) {
        if (*p == '|') {
            f++;
            n = 0;
        } else if (n < (int)sizeof(g_hbName[0]) - 1 && (unsigned char)*p >= 32 && (unsigned char)*p < 127) {
            g_hbName[f][n++] = *p;
        }
    }
    if (md_screen() == V_HUB)
        md_dirty();
}

static int ob_on_line(const char *p, const char *end);     /* 2.4: OBS, below */
static int gr_on_line(const char *p, const char *end);     /* ... the graphs */
static int ly_on_line(const char *p, const char *end);     /* ... the lyrics */
static int tm_on_line(const char *p, const char *end);     /* 2.5: the Tarkov map */
static int tm_on_extracts(const char *p, const char *end); /* ... its extracts */
static int tm_on_maps(const char *p, const char *end);     /* ... the maps */
static int ts_on_line(const char *p, const char *end);     /* 2.6: the apps on the PC */

static void md_on_line(char kind, const char *p, const char *end)
{
    const char *t;
    int v[26], n, k = 0, i;

    if (kind == 'K') {                  /* 2.6: the apps on the PC */
        if (!ts_on_line(p, end)) {
            g_rxBad++;
            return;
        }
        rx_good();
        return;
    }
    if (kind == 'J' || kind == 'Z' || kind == 'F') {   /* 2.5: the Tarkov map, its extracts, the maps */
        if (!(kind == 'J' ? tm_on_line(p, end) : kind == 'Z' ? tm_on_extracts(p, end) : tm_on_maps(p, end))) {
            g_rxBad++;
            return;
        }
        rx_good();
        return;
    }
    if (kind == 'U') {                  /* 2.4: the words of the song */
        if (!ly_on_line(p, end)) {
            g_rxBad++;
            return;
        }
        rx_good();
        return;
    }
    if (kind == 'Y') {                  /* 2.4: the PC's last minutes */
        if (!gr_on_line(p, end)) {
            g_rxBad++;
            return;
        }
        rx_good();
        return;
    }
    if (kind == 'V') {                  /* 2.4: OBS */
        if (!ob_on_line(p, end)) {
            g_rxBad++;
            return;
        }
        g_mdHeard = 1;
        rx_good();
        return;
    }
    if (kind == 'E') {
        if (!ms_on_line(p, end)) {
            g_rxBad++;
            return;
        }
        g_msgHeard = 1;
        g_mdHeard = 1;
        rx_good();
        return;
    }
    if (kind == 'N' || kind == 'G') {
        /* 2.0, the PC hub: its names, and numbers that may be larger than 9999 */
        if (kind == 'N') {
            hb_on_names(p, end);
        } else {
            int hv[HB_N];
            while (k < HB_N && (n = tok_next(&p, end, &t)) > 0) {      /* fewer from a 2.0 PC */
                int neg = n >= 2 && t[0] == '-', j, ok = n - neg >= 1 && n - neg <= 7;
                hv[k] = 0;
                for (j = neg; ok && j < n; j++) {
                    if (t[j] < '0' || t[j] > '9')
                        ok = 0;
                    else
                        hv[k] = hv[k] * 10 + (t[j] - '0');
                }
                hv[k] = !ok ? -9999 : neg ? -hv[k] : hv[k];
                k++;
            }
            if (!hb_on_line(hv, k)) {
                g_rxBad++;
                return;
            }
        }
        g_mdHeard = 1;
        rx_good();
        return;
    }
    for (i = 0; i < 26; i++)
        v[i] = -9999;
    while (k < 26 && (n = tok_next(&p, end, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            v[k] = -9999;
        k++;
    }

    if (kind == 'D') {
        if (k < 7 || v[0] < 0 || v[0] > 2 || v[3] < 0 || v[3] > DC_MAX || v[4] < 0 || v[5] < 0 || v[6] < 0) {
            g_rxBad++;
            return;
        }
        if (v[0] != g_dcSt || (v[1] == 1) != g_dcMu || (v[2] == 1) != g_dcDf || v[3] != g_dcN ||
            v[4] != g_dcSp || v[5] != g_dcUm || v[6] != g_dcUd) {
            g_dcSt = v[0];
            g_dcMu = v[1] == 1;
            g_dcDf = v[2] == 1;
            g_dcN = v[3];
            g_dcSp = v[4];
            g_dcUm = v[5];
            g_dcUd = v[6];
            if (md_screen() == V_DISCORD)
                md_dirty();
        }
    } else if (kind == 'X') {
        int rows = v[3];
        if (k < 4 || v[0] < 0 || v[1] < 0 || v[2] < 1 || v[1] >= v[2] || rows < 0 || rows > MX_ROWS ||
            k < 4 + 2 * rows) {
            g_rxBad++;
            return;
        }
        if (v[0] != g_mxList)
            g_mxDrag = -1;      /* the rows are others now */
        g_mxList = v[0];
        g_mxPage = v[1];
        g_mxPages = v[2];
        g_mxN = rows;
        for (i = 0; i < rows; i++) {
            int vol = v[4 + 2 * i];
            g_mxVol[i] = vol < 0 ? 0 : vol > 100 ? 100 : vol;
            g_mxMute[i] = v[5 + 2 * i] == 1;
        }
        if (md_screen() == V_MIXER)
            md_dirty();
    } else if (kind == 'W') {
        if (k < 4 || v[0] < 0 || v[0] > 8) {
            g_rxBad++;
            return;
        }
        for (i = 0; i < 13; i++) {
            g_wx[i] = i < k ? v[i] : -9999;
            if (g_wx[i] != -9999 && (g_wx[i] < -99 || g_wx[i] > 199))
                g_wx[i] = -9999;        /* not a temperature of this world */
        }
        for (i = 4; i < 13; i += 3)
            if (g_wx[i] < 0 || g_wx[i] > 8)
                g_wx[i] = -9999;
        g_wxOk = 1;
        if (md_screen() == V_CLOCK)
            md_dirty();
    } else if (kind == 'T') {
        if (k < 7 || v[0] < 2000 || v[0] > 2199 || v[1] < 1 || v[1] > 12 || v[2] < 1 || v[2] > 31 ||
            v[4] < 0 || v[4] > 23 || v[5] < 0 || v[5] > 59 || v[6] < 0 || v[6] > 60) {
            g_rxBad++;
            return;
        }
        g_tmSecs = (days_from_civil(v[0], v[1], v[2]) - DAYS_2000) * 86400L + v[4] * 3600L + v[5] * 60L + v[6];
        g_tmTick = GetTickCount();
        if (!g_tmOk)
            lg("clock: the PC's time arrived");
        g_tmOk = 1;
    } else if (kind == 'B') {
        /* 1.5: "B <page> <pages> <n> <colour 0..9> ..." the buttons of the page shown */
        int nb = v[2];
        if (k < 3 || v[1] < 1 || v[1] > 99 || v[0] < 0 || v[0] >= v[1] || nb < 0 || nb > BT_N || k < 3 + nb) {
            g_rxBad++;
            return;
        }
        g_btPage = v[0];
        g_btPages = v[1];
        g_btN = nb;
        for (i = 0; i < nb; i++)
            g_btCol[i] = (BYTE)(v[3 + i] >= 0 && v[3 + i] <= 9 ? v[3 + i] : 0);
        g_btHeard = 1;
        if (md_screen() == V_BUTTONS)
            md_dirty();
    } else if (kind == 'O') {
        /* 2.3: "O <banners> <banners in games>" */
        if (k < 2 || v[0] < 0 || v[0] > 1 || v[1] < 0 || v[1] > 1) {
            g_rxBad++;
            return;
        }
        g_msgBanners = v[0];
        g_msgInGames = v[1];
        g_msgHeard = 1;
        if (md_screen() == V_MSGS)
            md_dirty();
    } else if (kind == 'L') {
        /* 2.2: "L <the modes in their order> <hidden>": the menu, set on the PC */
        if (!menu_take(v, k)) {
            g_rxBad++;
            return;
        }
    } else if (kind == 'P') {
        /* 1.5: "P <mask>": 1 lock, 2 sleep, 4 restart, 8 shut down */
        if (k < 1 || v[0] < 0 || v[0] > 15) {
            g_rxBad++;
            return;
        }
        if (v[0] != g_pwMask) {
            g_pwMask = v[0];
            if (md_screen() == V_POWER)
                md_dirty();
        }
    }
    g_mdHeard = 1;
    rx_good();
}

/* a new connection: the PC sends everything again */
static void md_reset(void)
{
    int i;
    for (i = 1; i <= PS_COUNT; i++) {
        g_psId[i] = 0;
        g_psHave[i] = 0;
    }
    for (i = 0; i < AV_SLOTS; i++) {
        g_avId[i] = 0;
        g_avHave[i] = 0;
    }
    g_tmId = 0;
    g_tmHave = 0;
    g_dcSt = -1;
    g_mdHeard = 0;
    g_mxList = -1;
    g_mxN = 0;
    g_mxDrag = -1;
    g_btHeard = 0;
    g_btN = 0;
    g_pwMask = -1;
    g_pwArmed = -1;
    g_menuSent = 0;
    g_gameOn = -1;
    g_msgHeard = 0;
    g_bnPending = g_bnShown = 0;
    g_hbHeard = 0;
    g_hbHistN = 0;
    g_hbLen[0] = g_hbLen[1] = 0;
    g_hbPick = -1;
    memset(g_hbHist, 0, sizeof(g_hbHist));
    memset(g_hbName, 0, sizeof(g_hbName));
    g_mdShown = -2;
    g_mdDirty = 1;
}

/* ---- drawing ---------------------------------------------------------- */

/* integer square root */
static unsigned isqrt(unsigned v)
{
    unsigned r = 0, bit = 1u << 30;
    while (bit > v)
        bit >>= 2;
    while (bit) {
        if (v >= r + bit) {
            v -= r + bit;
            r = (r >> 1) + bit;
        } else {
            r >>= 1;
        }
        bit >>= 2;
    }
    return r;
}

/* angle of (dx, dy) in tenths of a degree, 0 = up, clockwise (y grows downwards) */
static int angle10(int dx, int dy)
{
    int ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy, a, r;
    if (!ax && !ay)
        return 0;
    /* atan(r) ~ r * (pi/4) + 0.273 r (1 - r), r in 0..1 (fixed point / 1024) */
    if (ax <= ay) {
        r = (ax * 1024) / ay;
        a = (450 * r + (156 * r / 1024) * (1024 - r)) / 1024;     /* angle from the vertical */
    } else {
        r = (ay * 1024) / ax;
        a = 900 - (450 * r + (156 * r / 1024) * (1024 - r)) / 1024;
    }
    /* a: 0..900 from the vertical axis towards the horizontal one */
    if (dx >= 0 && dy < 0)
        return a;
    if (dx >= 0)
        return 1800 - a;
    if (dy >= 0)
        return 1800 + a;
    return 3600 - a;
}

/*
 * A ring (or a disc, ri = 0) around (cx, cy), radii in pixels times 16,
 * with smooth edges. Only the part from the angle a0 to a1 (tenths of a
 * degree, 0 = up, clockwise) is drawn when a1 - a0 < 3600.
 */
static void fb_ring(int cx, int cy, int ro, int ri, WORD col, int a0, int a1)
{
    WORD c = np_c(col);
    int x0 = cx - ro / 16 - 1, x1 = cx + ro / 16 + 2, y0 = cy - ro / 16 - 1, y1 = cy + ro / 16 + 2, x, y;
    int part = (a1 - a0) < 3600;
    /* only pixels near the edges or in the band need the square root */
    unsigned out2 = (unsigned)((ro + 8) * (ro + 8)), in2 = ri > 8 ? (unsigned)((ri - 8) * (ri - 8)) : 0u;
    for (y = y0; y < y1; y++) {
        int dy = (y - cy) * 16;
        for (x = x0; x < x1; x++) {
            int dx = (x - cx) * 16, d, a;
            unsigned cov, d2 = (unsigned)(dx * dx + dy * dy);
            if (d2 >= out2 || (in2 && d2 <= in2))
                continue;
            d = (int)isqrt(d2);
            if (d >= ro + 8 || d <= ri - 8)
                continue;
            a = ro + 8 - d;
            if (a > 16)
                a = 16;
            if (ri > 0) {
                int b = d - (ri - 8);
                if (b < a)
                    a = b;
            }
            if (a <= 0)
                continue;
            if (part) {
                int an = angle10(dx, dy);
                if (an < a0 || an >= a1)
                    continue;
            }
            cov = (unsigned)a;
            fb_blend(x, y, c, cov);
        }
    }
}

static void fb_disc(int cx, int cy, int r16, WORD col)
{
    fb_ring(cx, cy, r16, 0, col, 0, 3600);
}

/* lines y0..y1-1 of a text slot at (x, y), in one colour */
static void fb_slot(int x, int y, int slot, int y0, int y1, WORD col)
{
    WORD c = np_c(col);
    int w = g_psW[slot], i, j;
    if (!g_psHave[slot])
        return;
    for (j = y0; j < y1 && j < g_psH[slot]; j++) {
        const BYTE *src = g_psBuf[slot] + j * w;
        int yy = y + j - y0;
        if (yy < 0 || yy >= NP_H)
            continue;
        for (i = 0; i < w; i++) {
            if (src[i])
                fb_blend(x + i, yy, c, src[i]);
        }
    }
}

/* a picture of a person as a circle, top left at (x, y) */
static void fb_avatar(int x, int y, int k)
{
    int i, j;
    const int r = AV_SIZE * 8;          /* radius times 16 */
    if (!g_avHave[k]) {
        fb_disc(x + AV_SIZE / 2, y + AV_SIZE / 2, r, g_avId[k] ? g_avCol[k] : NPC_TRACK);
        return;
    }
    for (j = 0; j < AV_SIZE; j++) {
        for (i = 0; i < AV_SIZE; i++) {
            int dx = i * 16 + 8 - r, dy = j * 16 + 8 - r, a;
            a = r + 8 - (int)isqrt((unsigned)(dx * dx + dy * dy));
            if (a <= 0)
                continue;
            fb_blend(x + i, y + j, g_av[k][j * AV_SIZE + i], (unsigned)(a > 16 ? 16 : a));
        }
    }
}

static void fb_img_c(int cx, int y, const NP_IMG *im, WORD col)
{
    fb_img(cx - im->w / 2, y, im, col);
}

/* a set of pictures side by side, centred on cx */
static void np_run_c(int cx, int y, const NP_IMG *set, const BYTE *idx, int n, WORD col)
{
    np_run(cx - np_run_width(set, idx, n) / 2, y, set, idx, n, col);
}

/* the card all modes are drawn on, and the menu button */
static void md_card(void)
{
    fb_fill(0, 0, NP_W, NP_H, NPC_IDLE);
    fb_round(8, 8, 472, 264, 18, NPC_BLACK);
}

static void md_menu_button(void)
{
    fb_round(420, 24, 456, 56, 8, g_pressed == PRESS_MENU ? NPC_PRESS : NPC_BUTTON);
    fb_img(429, 31, &np_i_grid, NPC_GREY);
}

/* a button: rounded box, picture and word side by side, centred */
static void md_button(int x0, int y0, int x1, int y1, WORD bg, const NP_IMG *im, const NP_IMG *word, WORD fg)
{
    int w = (im ? im->w : 0) + (im && word ? 8 : 0) + (word ? word->w : 0), x;
    fb_round(x0, y0, x1, y1, 12, bg);
    x = (x0 + x1 - w) / 2;
    if (im) {
        fb_img(x, (y0 + y1 - im->h) / 2, im, fg);
        x += im->w + 8;
    }
    if (word)
        fb_img(x, (y0 + y1 - word->h) / 2, word, fg);
}

/* mm:ss */
static int md_mmss(BYTE *idx, DWORD ms)
{
    DWORD s = (ms + 999u) / 1000u, m = s / 60u;
    int n = 0;
    s %= 60u;
    if (m >= 100)
        m = 99;
    idx[n++] = (BYTE)(m / 10);
    idx[n++] = (BYTE)(m % 10);
    idx[n++] = 10;
    idx[n++] = (BYTE)(s / 10);
    idx[n++] = (BYTE)(s % 10);
    return n;
}

static void lk_text_c(int cx, int y, const NP_IMG *font, const WCHAR *s, WORD col);
static void lk_text(int x, int y, const NP_IMG *font, const WCHAR *s, WORD col);
static int lk_width(const NP_IMG *font, const WCHAR *s);
static int hb_wint(WCHAR *d, int v);

/* the menu */
static int md_menu_pages(void)
{
    return (g_menuN + MENU_PER_PAGE - 1) / MENU_PER_PAGE;
}

/* the place of a tile on the page */
#define MENU_TILE_W 110
#define MENU_TILE_H 100
#define MENU_BAR_Y0 224
static int md_menu_x(int i) { return 8 + (i % MENU_COLS) * 118; }
static int md_menu_y(int i) { return 8 + (i / MENU_COLS) * 108; }

/* the menu opens on the page of the mode shown */
static void md_menu_open(void)
{
    int i;
    g_menuOpen = 1;
    g_menuPage = 0;
    for (i = 0; i < g_menuN; i++) {
        if (g_menuList[i] == g_view) {
            g_menuPage = i / MENU_PER_PAGE;
            break;
        }
    }
}

static void md_draw_menu(void)
{
    int i, pages = md_menu_pages(), cx0 = 8;
    fb_fill(0, 0, NP_W, NP_H, NPC_IDLE);
    if (g_menuPage >= pages)
        g_menuPage = pages - 1;
    if (g_menuPage < 0)
        g_menuPage = 0;
    for (i = 0; i < MENU_PER_PAGE; i++) {
        int k = g_menuPage * MENU_PER_PAGE + i, view, pic;
        int x0 = md_menu_x(i), y0 = md_menu_y(i), x1 = x0 + MENU_TILE_W, y1 = y0 + MENU_TILE_H;
        int cx = (x0 + x1) / 2;
        int note = -1;
        WORD bg = NPC_TILE, fg = NPC_WHITE;
        if (k >= g_menuN)
            break;
        view = g_menuList[k];
        pic = view - 1;         /* the pictures of the modes: 0..7 */
        if (g_pressed == PRESS_TILE + i)
            bg = NPC_PRESS;
        else if (view == g_view)
            bg = NPC_SEL;
        fb_round(x0, y0, x1, y1, 16, bg);
        if (view == g_view && g_pressed != PRESS_TILE + i)
            fb_round(x0 + 16, y1 - 6, x1 - 16, y1 - 3, 1, NPC_BLUE);
        if ((view == V_MUSIC || view == V_DISCORD || view == V_MIXER || view == V_BUTTONS || view == V_POWER ||
             view == V_HUB || view == V_TASKS) && !g_connected) {
            fg = NPC_DIM;
            note = 0;           /* PC not connected */
        }
        fb_img_c(cx, y0 + 11, &np_menu_icon[pic], fg);
        fb_img_c(cx, y0 + 54, &np_menu_word[pic], fg == NPC_DIM ? NPC_GREY : NPC_WHITE);
        if (view == V_FOCUS && (g_fcRun || !g_fcNew)) {
            BYTE idx[5];
            int n = md_mmss(idx, fc_left());
            np_run_c(cx, y0 + 74, np_clk, idx, n, g_fcRun ? (g_fcPhase == FC_FOCUS ? NPC_HOT : NPC_GREEN) : NPC_DIM);
        } else if (view == V_CLOCK) {
            NL_TIME t;
            BYTE idx[5];
            time_now(&t);
            idx[0] = (BYTE)(t.h / 10);
            idx[1] = (BYTE)(t.h % 10);
            idx[2] = 10;
            idx[3] = (BYTE)(t.mi / 10);
            idx[4] = (BYTE)(t.mi % 10);
            np_run_c(cx, y0 + 74, np_clk, idx, 5, NPC_DIM);
        }
        if (note >= 0)
            lk_text_c(cx, y0 + 79, np_fs, L"not connected", NPC_DIM);
    }
    /* the bar: the pages (when there are several), Settings, then Close */
    if (pages > 1) {
        WCHAR w[16];
        int n = hb_wint(w, g_menuPage + 1);
        w[n++] = L' ';
        w[n++] = L'/';
        w[n++] = L' ';
        hb_wint(w + n, pages);
        fb_round(8, MENU_BAR_Y0, 56, 264, 12, g_pressed == PRESS_MPREV ? NPC_PRESS : NPC_TILE);
        fb_img_c(32, MENU_BAR_Y0 + 10, &np_i_left, g_menuPage > 0 ? NPC_WHITE : NPC_DIM);
        lk_text_c(88, MENU_BAR_Y0 + 11, np_fb, w, NPC_GREY);
        fb_round(120, MENU_BAR_Y0, 168, 264, 12, g_pressed == PRESS_MNEXT ? NPC_PRESS : NPC_TILE);
        fb_img_c(144, MENU_BAR_Y0 + 10, &np_i_right, g_menuPage + 1 < pages ? NPC_WHITE : NPC_DIM);
        cx0 = 176;
    }
    {
        int sx1 = cx0 + (pages > 1 ? 110 : 150), tw = lk_width(np_fb, L"Settings");
        int x = (cx0 + sx1 - (np_i_lk_gear.w + 8 + tw)) / 2;
        fb_round(cx0, MENU_BAR_Y0, sx1, 264, 12, g_pressed == PRESS_MSETUP ? NPC_PRESS : NPC_TILE);
        fb_img(x, MENU_BAR_Y0 + 11, &np_i_lk_gear, NPC_GREY);
        lk_text(x + np_i_lk_gear.w + 8, MENU_BAR_Y0 + 11, np_fb, L"Settings", NPC_GREY);
        cx0 = sx1 + 8;
    }
    fb_round(cx0, MENU_BAR_Y0, 472, 264, 12, g_pressed == PRESS_MCLOSE ? NPC_PRESS : NPC_TILE);
    {
        int tw = lk_width(np_fb, L"Close NaviLink"), x = (cx0 + 472 - (np_i_lk_exit.w + 8 + tw)) / 2;
        fb_img(x, MENU_BAR_Y0 + 11, &np_i_lk_exit, NPC_GREY);
        lk_text(x + np_i_lk_exit.w + 8, MENU_BAR_Y0 + 11, np_fb, L"Close NaviLink", NPC_GREY);
    }
}

static int md_menu_hit(int x, int y)
{
    int i, pages = md_menu_pages();
    if (y >= MENU_BAR_Y0 - 4) {
        int sx0 = pages > 1 ? 176 : 8, sx1 = sx0 + (pages > 1 ? 110 : 150);
        if (pages > 1 && x < 62)
            return PRESS_MPREV;
        if (pages > 1 && x < 172)
            return x >= 114 ? PRESS_MNEXT : PRESS_NONE;
        if (x < sx1 + 4)
            return x >= sx0 - 2 ? PRESS_MSETUP : PRESS_NONE;
        return PRESS_MCLOSE;
    }
    for (i = 0; i < MENU_PER_PAGE && g_menuPage * MENU_PER_PAGE + i < g_menuN; i++) {
        int x0 = md_menu_x(i), y0 = md_menu_y(i);
        if (x >= x0 - 4 && x < x0 + MENU_TILE_W + 4 && y >= y0 - 4 && y < y0 + MENU_TILE_H + 4)
            return PRESS_TILE + i;
    }
    return PRESS_NONE;
}


/* ---- 2.2: the menu's settings: the modes as tiles, in their order ------------------ */

#define ST_TILE_W 66
#define ST_TILE_H 70
static int st_x(int i) { return 24 + (i % 6) * 72; }       /* 2.4: eleven modes, 6 x 2; 2.6: twelve */
static int st_y(int i) { return 62 + (i / 6) * 78; }
static const WCHAR *const g_modeName[V_COUNT] = { L"Menu", L"Music", L"Discord", L"Mixer", L"Focus", L"Clock",
                                                  L"Buttons", L"Power", L"PC", L"Game", L"Messages", L"OBS",
                                                  L"Tasks" };
#define ST_BTN_Y0 222
#define ST_BTN_Y1 256
static const int g_stBtnX[5] = { 24, 130, 236, 350, 456 };  /* the four buttons: x0 of each, and the end */

static void st_button(int i, int press, const WCHAR *text, int enabled)
{
    int x0 = g_stBtnX[i], x1 = g_stBtnX[i + 1] - 8;
    fb_round(x0, ST_BTN_Y0, x1, ST_BTN_Y1, 10, g_pressed == press && enabled ? NPC_PRESS : NPC_BUTTON);
    lk_text_c((x0 + x1) / 2, ST_BTN_Y0 + 8, np_fb, text, enabled ? NPC_WHITE : NPC_DIM);
}

static void md_draw_setup(void)
{
    int i, sel = g_setupSel, hidden = sel >= 0 && ((g_menuHidden >> g_menuOrder[sel]) & 1u);
    unsigned shown = 0;
    md_card();
    lk_text(24, 24, np_fh, L"Menu", NPC_WHITE);
    lk_text(24 + lk_width(np_fh, L"Menu") + 12, 32, np_fs, sel < 0 ? L"Tap a screen to move or hide it." : L"Move it, or hide it from the menu.",
            NPC_GREY);
    fb_round(390, 20, 456, 52, 8, g_pressed == PRESS_SDONE ? NPC(0x2A, 0x5F, 0xB4) : NPC(0x1E, 0x4F, 0x9C));
    lk_text_c(423, 27, np_fb, L"Done", NPC_WHITE);
    for (i = 0; i < MENU_MODES; i++) {
        int view = g_menuOrder[i], off = (g_menuHidden >> view) & 1u;
        int x0 = st_x(i), y0 = st_y(i), x1 = x0 + ST_TILE_W, y1 = y0 + ST_TILE_H, cx = (x0 + x1) / 2;
        WORD fg = off ? NPC_DIM : NPC_WHITE;
        if (!off)
            shown++;
        if (i == sel) {
            fb_round(x0 - 3, y0 - 3, x1 + 3, y1 + 3, 15, NPC_BLUE);
            fb_round(x0, y0, x1, y1, 12, NPC_SEL);
        } else {
            fb_round(x0, y0, x1, y1, 12, g_pressed == PRESS_STILE + i ? NPC_PRESS : off ? NPC_IDLE : NPC_TILE);
        }
        fb_img_c(cx, y0 + 6, &np_menu_icon[view - 1], fg);
        lk_text_c(cx, y0 + 50, np_fs, g_modeName[view], off ? NPC_DIM : NPC_WHITE);   /* 2.4: six a row */
        if (off) {
            /* hidden: a stroke through the picture */
            int t, c = np_c(NPC_GREY);
            for (t = 0; t <= 40; t++) {
                int xx = cx - 20 + t * 40 / 40, yy = y0 + 4 + t;
                fb_blend(xx, yy, (WORD)c, 16);
                fb_blend(xx + 1, yy, (WORD)c, 16);
                fb_blend(xx + 2, yy, (WORD)c, 8);
            }
        }
    }
    st_button(0, PRESS_SLEFT, L"\x2190 Move", sel > 0);
    st_button(1, PRESS_SRIGHT, L"Move \x2192", sel >= 0 && sel < MENU_MODES - 1);
    st_button(2, PRESS_SHIDE, hidden ? L"Show" : L"Hide", sel >= 0 && (hidden || shown > 1));
    st_button(3, PRESS_SRESET, L"Reset", 1);
}

static int st_hit(int x, int y)
{
    int i;
    if (y < 58)
        return x >= 384 ? PRESS_SDONE : PRESS_NONE;
    if (y >= ST_BTN_Y0 - 4) {
        for (i = 0; i < 4; i++)
            if (x >= g_stBtnX[i] - 3 && x < g_stBtnX[i + 1] - 5)
                return PRESS_SLEFT + i;
        return PRESS_NONE;
    }
    for (i = 0; i < MENU_MODES; i++) {
        int x0 = st_x(i), y0 = st_y(i);
        if (x >= x0 - 4 && x < x0 + ST_TILE_W + 4 && y >= y0 - 4 && y < y0 + ST_TILE_H + 4)
            return PRESS_STILE + i;
    }
    return PRESS_NONE;
}

static void st_up(int was)
{
    int sel = g_setupSel, order[MENU_MODES], i;
    unsigned hidden = g_menuHidden;
    for (i = 0; i < MENU_MODES; i++)
        order[i] = g_menuOrder[i];
    if (was >= PRESS_STILE && was < PRESS_STILE + MENU_MODES) {
        i = was - PRESS_STILE;
        g_setupSel = g_setupSel == i ? -1 : i;
        return;
    }
    if (was == PRESS_SDONE) {
        g_setupOpen = 0;
        g_setupSel = -1;
        md_menu_open();
        return;
    }
    if (was == PRESS_SRESET) {
        if (menu_set(g_menuFirst, MENU_MODES, 0))
            menu_save();
        g_setupSel = -1;
        return;
    }
    if (sel < 0)
        return;
    if ((was == PRESS_SLEFT && sel > 0) || (was == PRESS_SRIGHT && sel < MENU_MODES - 1)) {
        int to = was == PRESS_SLEFT ? sel - 1 : sel + 1, t = order[to];
        order[to] = order[sel];
        order[sel] = t;
        if (menu_set(order, MENU_MODES, hidden)) {
            g_setupSel = to;
            menu_save();
        }
    } else if (was == PRESS_SHIDE) {
        if (menu_set(order, MENU_MODES, hidden ^ (1u << order[sel])))
            menu_save();
    }
}

/* Discord */
static void md_draw_discord(void)
{
    int i, live = g_dcSt == 2, any = g_dcSt >= 1;
    md_card();
    md_menu_button();
    if (g_psHave[PS_DHEAD])
        fb_slot(24, 27, PS_DHEAD, 0, g_psH[PS_DHEAD], g_dcSt == 2 ? NPC_WHITE : NPC_GREY);
    else
        fb_img(24, 32, &np_note[g_dcSt >= 0 ? 8 : md_old_pc() ? 9 : 1], NPC_GREY);

    if (!live || g_dcN == 0) {
        fb_img_c(240, 92, &np_i_bigheadset, NPC_NOTE);
    } else {
        for (i = 0; i < g_dcN && i < DC_MAX; i++) {
            int x = 24 + (i % 2) * 222, y = 66 + (i / 2) * 34;
            int talk = (g_dcSp >> i) & 1, mu = (g_dcUm >> i) & 1, df = (g_dcUd >> i) & 1;
            if (talk)
                fb_ring(x + 14, y + 14, 17 * 16, 15 * 16, NPC_GREEN, 0, 3600);
            fb_avatar(x, y, i);
            fb_slot(x + 38, y + 4, PS_DNAMES, i * PS_ROW, (i + 1) * PS_ROW,
                    talk ? NPC_WHITE : (mu || df) ? NPC_DIM : NPC_GREY);
            if (df)
                fb_img(x + 190, y + 5, &np_i_sphonesoff, NPC_RED);
            else if (mu)
                fb_img(x + 190, y + 5, &np_i_smicoff, NPC_RED);
        }
    }

    /* mute, deafen, leave */
    for (i = 0; i < 3; i++) {
        int x0 = 24 + i * 148, x1 = x0 + 136;
        int on = (i == 0 && g_dcMu) || (i == 1 && g_dcDf);
        int usable = (i == 2) ? live : any;
        WORD bg = g_pressed == PRESS_DC + i ? NPC_PRESS : on ? NPC_REDBTN : NPC_BUTTON;
        WORD fg = !usable ? NPC_DIM : on ? NPC_RED : NPC_WHITE;
        const NP_IMG *im = i == 0 ? (g_dcMu ? &np_i_micoff : &np_i_mic) :
                           i == 1 ? (g_dcDf ? &np_i_phonesoff : &np_i_phones) : &np_i_hangup;
        const NP_IMG *word = &np_dc_word[i == 0 ? (g_dcMu ? 3 : 0) : i == 1 ? (g_dcDf ? 4 : 1) : 2];
        if (i == 2 && usable && g_pressed != PRESS_DC + i)
            bg = NPC_REDBTN;
        md_button(x0, 204, x1, 252, bg, im, word, fg);
    }
}

/* the mixer: the slider of row i goes from x MX_X0 to MX_X1 */
#define MX_X0 160
#define MX_X1 344
#define MX_Y(i) (68 + (i) * 38)

static int mx_shown_vol(int i)
{
    if (i == g_mxDrag)
        return g_mxDragVol;
    if ((int)(g_mxHold[i] - GetTickCount()) > 0)
        return g_mxHoldVol[i];
    return g_mxVol[i];
}

static void md_draw_mixer(void)
{
    int i;
    md_card();
    md_menu_button();
    fb_img(24, 25, &np_i_w_mixer, NPC_WHITE);
    if (g_psHave[PS_AOUT]) {
        /* 1.5: the sound output; a tap switches to the next one */
        fb_round(104, 24, 292, 56, 8, g_pressed == PRESS_AOUT ? NPC_PRESS : NPC_BUTTON);
        fb_img(110, 29, &np_i_spk, NPC_GREY);
        fb_slot(138, 30, PS_AOUT, 0, g_psH[PS_AOUT], NPC_WHITE);
    }
    if (g_mxPages > 1) {
        BYTE idx[5];
        int n = 0;
        fb_round(300, 24, 336, 56, 8, g_pressed == PRESS_MXPREV ? NPC_PRESS : NPC_BUTTON);
        fb_img(308, 30, &np_i_left, g_mxPage > 0 ? NPC_WHITE : NPC_DIM);
        fb_round(376, 24, 412, 56, 8, g_pressed == PRESS_MXNEXT ? NPC_PRESS : NPC_BUTTON);
        fb_img(384, 30, &np_i_right, g_mxPage + 1 < g_mxPages ? NPC_WHITE : NPC_DIM);
        idx[n++] = (BYTE)((g_mxPage + 1) % 10);
        idx[n++] = 10;
        idx[n++] = (BYTE)(g_mxPages % 10);
        np_run_c(356, 32, np_sdig, idx, n, NPC_GREY);
    }
    if (g_mxList < 0 || g_mxN == 0) {
        fb_img(24, 120, &np_note[g_mxList >= 0 ? 10 : md_old_pc() ? 9 : 2], NPC_GREY);
        return;
    }
    for (i = 0; i < g_mxN; i++) {
        int y = MX_Y(i), vol = mx_shown_vol(i), x;
        WORD bar = g_mxMute[i] ? NPC_DIM : (i == 0 ? NPC_BLUE : NPC_BAR);
        BYTE idx[4];
        int n;
        if (i == 0 && g_mxPage == 0)
            fb_fill(24, y + 34, 456, y + 35, NPC_TRACK);       /* a line under the PC's own volume */
        fb_slot(24, y + 6, PS_MNAMES, i * PS_ROW, (i + 1) * PS_ROW, g_mxMute[i] ? NPC_DIM : NPC_WHITE);
        fb_round(MX_X0, y + 14, MX_X1, y + 20, 3, NPC_TRACK);
        x = MX_X0 + ((MX_X1 - MX_X0) * vol) / 100;
        if (x > MX_X0 + 3)
            fb_round(MX_X0, y + 14, x, y + 20, 3, bar);
        fb_disc(x, y + 17, i == g_mxDrag ? 11 * 16 : 9 * 16, g_mxMute[i] ? NPC_GREY : NPC_WHITE);
        n = np_digits(idx, vol, 11);
        np_run(406 - np_run_width(np_sdig, idx, n), y + 9, np_sdig, idx, n, g_mxMute[i] ? NPC_DIM : NPC_GREY);
        fb_round(418, y + 1, 456, y + 33, 8, g_pressed == PRESS_MXMUTE + i ? NPC_PRESS :
                                              g_mxMute[i] ? NPC_REDBTN : NPC_BUTTON);
        fb_img(426, y + 6, g_mxMute[i] ? &np_i_spkoff : &np_i_spk, g_mxMute[i] ? NPC_RED : NPC_WHITE);
    }
}

/* the focus timer */
static void md_draw_focus(void)
{
    static const WORD phase_col[3] = { NPC_HOT, NPC_GREEN, NPC_BLUE };
    DWORD left = fc_left(), all = fc_length(g_fcPhase);
    int a, i, cx = 132, cy = 136;
    WORD col = phase_col[g_fcPhase];
    BYTE idx[5];
    int n, flash = (int)(g_fcFlashUntil - GetTickCount()) > 0;

    md_card();
    md_menu_button();
    /* the ring: what is left of the phase */
    a = all ? (int)((3600u * (DWORD)((left > all ? all : left) / 100u)) / (all / 100u)) : 0;
    fb_ring(cx, cy, 104 * 16, 94 * 16, NPC_TRACK, 0, 3600);
    if (a > 0)
        fb_ring(cx, cy, 104 * 16, 94 * 16, (g_fcRun || flash) ? col : NPC_GREY, 3600 - a, 3600);
    fb_img_c(cx, 84, &np_fc_word[g_fcNew && !g_fcRun && g_fcPhase == FC_FOCUS ? 3 : g_fcPhase],
             g_fcRun ? col : NPC_GREY);
    n = md_mmss(idx, left);
    np_run_c(cx, 104, np_tdig, idx, n, g_fcRun ? NPC_WHITE : NPC_GREY);
    /* the rounds before the long break */
    for (i = 0; i < 4; i++)
        fb_disc(cx - 24 + i * 16, 176, 4 * 16, i < g_fcRounds ? NPC_HOT : NPC_TRACK);

    /* preset, start / pause, reset, skip */
    md_button(264, 24, 410, 56, g_pressed == PRESS_FC + 3 ? NPC_PRESS : NPC_BUTTON, NULL,
              &np_fc_btn[4 + (g_fcPreset & 1)], NPC_GREY);
    md_button(264, 76, 456, 152, g_pressed == PRESS_FC ? NPC_PRESS : g_fcRun ? NPC_BUTTON : NPC_SEL,
              g_fcRun ? &np_i_pause24 : &np_i_play24, &np_fc_btn[g_fcRun ? 1 : 0], NPC_WHITE);
    md_button(264, 164, 354, 236, g_pressed == PRESS_FC + 1 ? NPC_PRESS : NPC_BUTTON, &np_i_reset,
              &np_fc_btn[2], NPC_WHITE);
    md_button(366, 164, 456, 236, g_pressed == PRESS_FC + 2 ? NPC_PRESS : NPC_BUTTON, &np_i_skip,
              &np_fc_btn[3], NPC_WHITE);
}

/* a temperature: digits, a minus in front when below 0, the degree sign after */
static int md_temp(BYTE *idx, int t, int deg, int minus)
{
    int n = 0;
    if (t < 0) {
        idx[n++] = (BYTE)minus;
        t = -t;
    }
    if (t > 199)
        t = 199;
    return n + np_digits(idx + n, t, deg);
}

/* the clock and the weather */
static void md_draw_clock(void)
{
    NL_TIME t;
    BYTE idx[16];                       /* "-99°/-99°" at most: 9 */
    int n, x, i;

    time_now(&t);
    md_card();
    md_menu_button();

    /* the time, the colon blinking */
    idx[0] = (BYTE)(t.h / 10);
    idx[1] = (BYTE)(t.h % 10);
    idx[2] = 10;
    idx[3] = (BYTE)(t.mi / 10);
    idx[4] = (BYTE)(t.mi % 10);
    np_run(22, 26, np_cdig, idx, 2, NPC_WHITE);
    x = 22 + np_run_width(np_cdig, idx, 2);
    fb_img(x, 26, &np_cdig[10], (t.s & 1) ? NPC_DIM : NPC_WHITE);
    np_run(x + np_cdig[10].w, 26, np_cdig, idx + 3, 2, NPC_WHITE);

    /* the date: "Wednesday, 18 November" */
    x = 26;
    fb_img(x, 126, &np_wday[t.wd], NPC_GREY);
    x += np_wday[t.wd].w + 6;
    n = np_digits(idx, t.d, -1);
    np_run(x, 126, np_ddig, idx, n, NPC_GREY);
    x += np_run_width(np_ddig, idx, n) + 6;
    fb_img(x, 126, &np_month[t.mo - 1], NPC_GREY);

    /* the weather now */
    if (!g_wxOk) {
        fb_img(300, 96, &np_note[g_connected ? 3 : 2], NPC_DIM);
    } else {
        fb_img(300, 66, &np_wico[g_wx[0]], NPC_WHITE);
        if (g_wx[1] != -9999) {
            n = md_temp(idx, g_wx[1], 10, 11);
            np_run(368, 70, np_wdig, idx, n, NPC_WHITE);
        }
        if (g_wx[2] != -9999 && g_wx[3] != -9999) {
            n = md_temp(idx, g_wx[2], 10, 11);
            idx[n++] = 12;
            n += md_temp(idx + n, g_wx[3], 10, 11);
            np_run(370, 116, np_hdig, idx, n, NPC_GREY);
        }
        fb_slot(300, 140, PS_WTEXT, 0, g_psY2[PS_WTEXT], NPC_WHITE);
        fb_slot(300, 140 + g_psY2[PS_WTEXT], PS_WTEXT, g_psY2[PS_WTEXT], g_psH[PS_WTEXT], NPC_GREY);

        /* the next three days */
        fb_fill(24, 184, 456, 185, NPC_TRACK);
        for (i = 0; i < 3; i++) {
            int ic = g_wx[4 + 3 * i], hi = g_wx[5 + 3 * i], lo = g_wx[6 + 3 * i];
            int x0 = 24 + i * 148;
            if (ic < 0)
                continue;
            fb_img(x0 + 4, 200, &np_wshort[(t.wd + 1 + i) % 7], NPC_GREY);
            fb_img(x0 + 4, 218, &np_wico_s[ic], NPC_WHITE);
            if (hi != -9999 && lo != -9999) {
                n = md_temp(idx, hi, 10, 11);
                idx[n++] = 12;
                n += md_temp(idx + n, lo, 10, 11);
                np_run(x0 + 44, 224, np_hdig, idx, n, NPC_WHITE);
            }
        }
    }
}

/* colours of the buttons (index from the PC): dark enough for white on them */
static const WORD g_btPal[10] = {
    NPC(0x26, 0x2B, 0x33),      /* 0 the usual */
    NPC(0x1E, 0x4F, 0x9C),      /* 1 blue */
    NPC(0x1D, 0x6B, 0x3F),      /* 2 green */
    NPC(0x8E, 0x24, 0x28),      /* 3 red */
    NPC(0xA0, 0x55, 0x10),      /* 4 orange */
    NPC(0x5B, 0x34, 0x9E),      /* 5 purple */
    NPC(0x9A, 0x2C, 0x6A),      /* 6 pink */
    NPC(0x13, 0x6B, 0x72),      /* 7 teal */
    NPC(0x8A, 0x74, 0x10),      /* 8 yellow */
    NPC(0x4A, 0x50, 0x5A),      /* 9 grey */
};

static int bt_x(int i) { return BT_X0 + (i % BT_COLS) * (BT_W + BT_GAP); }
static int bt_y(int i) { return BT_Y0 + (i / BT_COLS) * (BT_H + BT_GAP); }

/* page arrows at the top (as in the mixer) */
static void md_pages(int page, int pages, int prev, int next)
{
    BYTE idx[5];
    int n = 0;
    fb_round(300, 24, 336, 56, 8, g_pressed == prev ? NPC_PRESS : NPC_BUTTON);
    fb_img(308, 30, &np_i_left, page > 0 ? NPC_WHITE : NPC_DIM);
    fb_round(376, 24, 412, 56, 8, g_pressed == next ? NPC_PRESS : NPC_BUTTON);
    fb_img(384, 30, &np_i_right, page + 1 < pages ? NPC_WHITE : NPC_DIM);
    if (pages >= 10)
        idx[n++] = (BYTE)((page + 1) / 10 % 10);
    idx[n++] = (BYTE)((page + 1) % 10);
    idx[n++] = 10;
    if (pages >= 10)
        idx[n++] = (BYTE)(pages / 10 % 10);
    idx[n++] = (BYTE)(pages % 10);
    np_run_c(356, 32, np_sdig, idx, n, NPC_GREY);
}

/* Buttons (1.5): the PC chose them; it draws their pictures and names */
static void md_draw_buttons(void)
{
    int i, flash = g_btFlash >= 0 && (int)(g_btFlashUntil - GetTickCount()) > 0;
    md_card();
    md_menu_button();
    fb_img(24, 25, &np_i_w_buttons, NPC_WHITE);
    if (g_btPages > 1)
        md_pages(g_btPage, g_btPages, PRESS_BTPREV, PRESS_BTNEXT);
    if (!g_btHeard || g_btN == 0) {
        fb_img(24, 120, &np_note[g_btHeard ? 11 : GetTickCount() - g_connSince > 6000 ? 12 : 2], NPC_GREY);
        return;
    }
    for (i = 0; i < g_btN; i++) {
        int x = bt_x(i), y = bt_y(i);
        WORD bg = g_btPal[g_btCol[i] <= 9 ? g_btCol[i] : 0];
        if (g_pressed == PRESS_BT + i)
            bg = np_mix(bg, NPC_WHITE, 5);
        else if (flash && g_btFlash == i)
            bg = np_mix(bg, NPC_WHITE, 3);
        fb_round(x, y, x + BT_W, y + BT_H, 14, bg);
    }
    if (g_psHave[PS_BGRID])
        fb_slot(BT_X0, BT_Y0, PS_BGRID, 0, g_psH[PS_BGRID], NPC_WHITE);
}

/* Power (1.5): lock, sleep, restart, shut down; all but lock want a second tap */
static void md_draw_power(void)
{
    int i, now_armed = g_pwArmed >= 0 && (int)(g_pwArmedUntil - GetTickCount()) > 0;
    int sent = g_pwSent >= 0 && (int)(g_pwSentUntil - GetTickCount()) > 0;
    md_card();
    md_menu_button();
    fb_img(24, 25, &np_i_w_power, NPC_WHITE);
    for (i = 0; i < 4; i++) {
        int x0 = 24 + (i % 2) * 220, y0 = 68 + (i / 2) * 94, x1 = x0 + 212, y1 = y0 + 86;
        int allowed = g_pwMask > 0 && ((g_pwMask >> i) & 1);
        int armed = now_armed && g_pwArmed == i;
        WORD bg = g_pressed == PRESS_PW + i ? NPC_PRESS : armed ? NPC_REDBTN : NPC_BUTTON;
        WORD fg = !allowed ? NPC_DIM : armed ? NPC_RED : (i == 3 ? NPC_HOT : NPC_WHITE);
        md_button(x0, y0, x1, y1, bg, &np_pw_icon[i], &np_pw_word[armed ? 4 : i], fg);
    }
    if (sent)
        fb_img(24, 252 - 2, &np_note[14], NPC_GREEN);
    else if (g_pwMask == 0)
        fb_img(24, 250, &np_note[13], NPC_GREY);
    else if (g_pwMask < 0 && GetTickCount() - g_connSince > 6000)
        fb_img(24, 250, &np_note[12], NPC_GREY);
}

/* ---- 1.6: the screens around the link ------------------------------------ */

#define NPC_LOGO    NPC(0x2D, 0x6C, 0xDF)
#define NPC_LKBTN   NPC(0x1E, 0x4F, 0x9C)       /* Restart USB */
#define NPC_LKBTN2  NPC(0x2A, 0x5F, 0xB4)       /* ... pressed */
#define NPC_LKSOFT  NPC(0xC9, 0xDB, 0xFA)
#define NPC_PCGREY  NPC(0x8A, 0x91, 0x9B)
#define NPC_PCDIM   NPC(0x5C, 0x64, 0x70)
#define NPC_DOTS    NPC(0x3A, 0x3F, 0x47)
#define NPC_OK      NPC(0x26, 0xA6, 0x5B)
#define NPC_OKTEXT  NPC(0x6F, 0xD3, 0x9B)
#define NPC_ERRTEXT NPC(0xFF, 0x8A, 0x80)
#define NPC_OKTRACK NPC(0x1B, 0x2A, 0x22)
#define NPC_SPINBG  NPC(0x1A, 0x2A, 0x44)

/* the diagram: Navigon - cable - plug - cable - PC */
#define LK_NAV_X  106
#define LK_ICON_Y 57
#define LK_SEG_Y  78
#define LK_PLUG_X 233
#define LK_PLUG_Y 79
#define LK_PC_X   317

/* a triangle wave 0..n..0 over period ms */
static int lk_wave(DWORD t, DWORD period, int n)
{
    DWORD p = t % period;
    int half = (int)(period / 2u);
    int v = (int)(p < (DWORD)half ? p : period - p);
    return v * n / half;
}

/* the characters of s as places in the font tables; '?' for what they lack */
static int lk_idx(BYTE *idx, const WCHAR *s, int max)
{
    int n = 0;
    for (; *s && n < max; s++) {
        unsigned c = (unsigned)*s;
        idx[n++] = (BYTE)(c >= 32u && c < 127u ? c - 32u : c == 0xB7u ? 95u : c == 0x2026u ? 96u :
                          c == 0xB0u ? 97u : c == 0x2193u ? 98u : c == 0x2191u ? 99u :
                          c == 0x2190u ? 100u : c == 0x2192u ? 101u : '?' - 32u);
    }
    return n;
}

static int lk_width(const NP_IMG *font, const WCHAR *s)
{
    BYTE idx[100];
    return np_run_width(font, idx, lk_idx(idx, s, 100));
}

static void lk_text(int x, int y, const NP_IMG *font, const WCHAR *s, WORD col)
{
    BYTE idx[100];
    np_run(x, y, font, idx, lk_idx(idx, s, 100), col);
}

static void lk_text_c(int cx, int y, const NP_IMG *font, const WCHAR *s, WORD col)
{
    lk_text(cx - lk_width(font, s) / 2, y, font, s, col);
}


/* ---- 2.0: the PC hub ------------------------------------------------------ */

#define NPC_HBTILE  NPC(0x16, 0x18, 0x1C)
#define NPC_HBCPU   NPC(0x7F, 0xA8, 0xF0)
#define NPC_HBCPUL  NPC(0x5B, 0x8F, 0xEA)
#define NPC_HBGPU   NPC(0x7F, 0xD3, 0x9B)
#define NPC_HBGPUL  NPC(0x4C, 0xC4, 0x7D)
#define NPC_HBMEM   NPC(0xC9, 0xA8, 0xF0)
#define NPC_HBMEMB  NPC(0xA4, 0x7B, 0xE0)
#define NPC_HBNET   NPC(0xF0, 0xB8, 0x6A)
#define NPC_HBNETL  NPC(0xF0, 0xA6, 0x46)
#define NPC_HBDISK  NPC(0x6F, 0xCF, 0xE0)
#define NPC_HBFAN   NPC(0xE0, 0x8A, 0xA8)
#define NPC_HBFANS  NPC(0xF2, 0xC4, 0xD4)
#define NPC_HBPINK  NPC(0xF0, 0x6A, 0x98)
#define NPC_HBBOOST NPC(0x2A, 0x15, 0x20)
#define NPC_HBEDGE  NPC(0xE0, 0x60, 0x8A)
#define NPC_HBRING  NPC(0x4A, 0x22, 0x32)
#define NPC_HBTRACK NPC(0x2A, 0x2E, 0x35)
#define NPC_HBPANEL NPC(0x1C, 0x1E, 0x23)
#define NPC_HBPICK  NPC(0x3A, 0x1A, 0x28)
#define NPC_HBPICK2 NPC(0x5A, 0x2A, 0x3E)
#define NPC_HBSUB   NPC(0x8A, 0x91, 0x9B)
#define NPC_HBWARM  NPC(0xFF, 0xBE, 0x40)

#define HB_X0 20
#define HB_Y0 64
#define HB_W  142
#define HB_H  92
#define HB_GAP 7
#define HB_FAN_H 43
#define HB_BOOST_MS 160         /* a running boost: a new picture this often (the fan turns) */

static int hb_tx(int col) { return HB_X0 + col * (HB_W + HB_GAP); }
static int hb_ty(int row) { return HB_Y0 + row * (HB_H + HB_GAP); }

/* text of numbers */
static int hb_wint(WCHAR *d, int v)
{
    WCHAR t[12];
    int n = 0, i = 0;
    if (v < 0) {
        d[i++] = L'-';
        v = -v;
    }
    do {
        t[n++] = (WCHAR)(L'0' + v % 10);
        v /= 10;
    } while (v && n < 11);
    while (n)
        d[i++] = t[--n];
    d[i] = 0;
    return i;
}

/* v tenths as "12.3" */
static int hb_wdec(WCHAR *d, int tenths)
{
    int n = hb_wint(d, tenths / 10);
    d[n++] = L'.';
    d[n++] = (WCHAR)(L'0' + tenths % 10);
    d[n] = 0;
    return n;
}

static void hb_wcat(WCHAR *d, const WCHAR *s)
{
    int n = nl_wlen(d);
    while (*s && n < 63)
        d[n++] = *s++;
    d[n] = 0;
}

static void hb_wascii(WCHAR *d, const char *s, int cap)
{
    int n = 0;
    while (s[n] && n < cap - 1) {
        d[n] = (WCHAR)(unsigned char)s[n];
        n++;
    }
    d[n] = 0;
}

/* KB/s as MB/s: "12.4", "0.8", "135" */
static void hb_speed(WCHAR *d, int kb)
{
    int tenths;
    if (kb < 0) {
        d[0] = L'-';
        d[1] = L'-';
        d[2] = 0;
        return;
    }
    tenths = (kb * 10 + 512) / 1024;
    if (tenths >= 1000)
        hb_wint(d, tenths / 10);
    else
        hb_wdec(d, tenths);
}

/* text cut to fit max pixels, an ellipsis at the end when cut */
static void hb_fit(WCHAR *s, const NP_IMG *font, int max)
{
    int n = nl_wlen(s);
    if (lk_width(font, s) <= max)
        return;
    while (n > 1) {
        s[--n] = 0x2026;
        s[n + 1] = 0;
        if (lk_width(font, s) <= max)
            return;
        s[n] = 0;
    }
}

static void hb_text_r(int xr, int y, const NP_IMG *font, const WCHAR *s, WORD col)
{
    lk_text(xr - lk_width(font, s), y, font, s, col);
}

static WORD hb_heat(int t)
{
    return t >= 85 ? NPC_HOT : t >= 70 ? NPC_HBWARM : NPC_OKTEXT;
}

/* the corners of a box of radius r at the bottom, given back to the colour col (what
 * was drawn into the box afterwards stays inside its round corners) */
static void hb_bottom_corners(int x0, int y1, int x1, int r, WORD col)
{
    WORD c = np_c(col);
    int i, j;
    for (j = 0; j < r; j++) {
        for (i = 0; i < r; i++) {
            unsigned a = 16u - np_corner(r, i, j);
            fb_blend(x0 + i, y1 - 1 - j, c, a);
            fb_blend(x1 - 1 - i, y1 - 1 - j, c, a);
        }
    }
}

/* a minute of history as a filled line along the bottom of a tile: top..bottom-1 */
static void hb_graph(int x0, int x1, int top, int bottom, const int *h, int max, WORD fill, WORD line)
{
    WORD cf = np_c(np_mix(NPC_HBTILE, fill, 5)), cl = np_c(line);
    int w = x1 - x0, x, prev = -1, n = g_hbHistN;
    if (n < 2 || max <= 0)
        return;
    for (x = 0; x < w; x++) {
        /* the newest value at the right; fewer than a minute: only the right part */
        int span = (HB_HIST - 1) * 16, pos = x * span / (w - 1), i = pos / 16, f = pos % 16, v, y, yy;
        int first = HB_HIST - n;
        if (i < first)
            continue;
        v = h[i] * (16 - f) + (i + 1 < HB_HIST ? h[i + 1] : h[i]) * f;
        v /= 16;
        if (v > max)
            v = max;
        y = bottom - 1 - v * (bottom - top - 2) / max;
        for (yy = y + 1; yy < bottom; yy++)
            fb_blend(x0 + x, yy, cf, 16);
        if (prev < 0)
            prev = y;
        /* the line: from the last height to this one, 2 pixels thick */
        for (yy = (prev < y ? prev : y); yy <= (prev < y ? y : prev); yy++) {
            fb_blend(x0 + x, yy, cl, 16);
            fb_blend(x0 + x, yy + 1, cl, 10);
        }
        prev = y;
    }
}

/* a fan of 4 blades around (cx, cy), turned by a tenths of a degree */
static void hb_fan(int cx, int cy, int r, int a, WORD col)
{
    int i;
    for (i = 0; i < 4; i++) {
        int a0 = (a + i * 900) % 3600, a1 = a0 + 520;
        if (a1 <= 3600) {
            fb_ring(cx, cy, r * 16, 3 * 16 / 2, col, a0, a1);
        } else {
            fb_ring(cx, cy, r * 16, 3 * 16 / 2, col, a0, 3600);
            fb_ring(cx, cy, r * 16, 3 * 16 / 2, col, 0, a1 - 3600);
        }
    }
    fb_disc(cx, cy, 2 * 16, col);
}

static int hb_boost_left(int fan)
{
    int ms;
    if (!g_hbLen[fan])
        return 0;
    ms = (int)(g_hbEnd[fan] - GetTickCount());
    if (ms <= 0)
        return 0;
    return (ms + 999) / 1000;
}

/* the name of a part: the PC's, or a word */
static void hb_name(WCHAR *d, int i, const WCHAR *otherwise)
{
    if (g_hbName[i][0])
        hb_wascii(d, g_hbName[i], 32);
    else
        nl_wcpy(d, otherwise, 32);
}

/* CPU or GPU: name, load, temperature, a line of details, the history */
static void hb_chip_tile(int col, int which)
{
    int x = hb_tx(col), y = hb_ty(0), load = g_hb[which ? HB_GL : HB_CL], t = g_hb[which ? HB_GT : HB_CT];
    WCHAR w[64], v[16];
    BYTE idx[8];
    int n, lw;
    fb_round(x, y, x + HB_W, y + HB_H, 11, NPC_HBTILE);
    lk_text(x + 9, y + 6, np_fb, which ? L"GPU" : L"CPU", which ? NPC_HBGPU : NPC_HBCPU);
    hb_name(w, which ? 1 : 0, L"");
    hb_fit(w, np_fs, HB_W - 52);
    hb_text_r(x + HB_W - 9, y + 9, np_fs, w, NPC_HBSUB);
    /* load in big digits, the temperature beside it */
    if (load >= 0) {
        n = np_digits(idx, load > 100 ? 100 : load, 12);
    } else {
        idx[0] = idx[1] = 11;
        n = 2;
    }
    np_run(x + 9, y + 23, np_val, idx, n, NPC_WHITE);
    lw = np_run_width(np_val, idx, n);
    if (t > -999) {
        n = hb_wint(w, t);
        w[n++] = 0xB0;
        w[n] = 0;
        lk_text(x + 9 + lw + 7, y + 32, np_fb, w, hb_heat(t));
    }
    /* details */
    w[0] = 0;
    if (!which) {
        if (g_hb[HB_CMHZ] > 0) {
            hb_wdec(v, (g_hb[HB_CMHZ] + 50) / 100);
            hb_wcat(w, v);
            hb_wcat(w, L" GHz");
        }
        if (g_hb[HB_CW] >= 0) {
            if (w[0])
                hb_wcat(w, L" \x00B7 ");
            hb_wint(v, g_hb[HB_CW]);
            hb_wcat(w, v);
            hb_wcat(w, L" W");
        }
    } else {
        if (g_hb[HB_GFAN] >= 0) {
            hb_wcat(w, L"fans ");
            hb_wint(v, g_hb[HB_GFAN]);
            hb_wcat(w, v);
            hb_wcat(w, L"%");
        }
        if (g_hb[HB_GW] >= 0) {
            if (w[0])
                hb_wcat(w, L" \x00B7 ");
            hb_wint(v, g_hb[HB_GW]);
            hb_wcat(w, v);
            hb_wcat(w, L" W");
        }
    }
    hb_fit(w, np_fs, HB_W - 18);
    lk_text(x + 9, y + 53, np_fs, w, NPC_GREY);
    hb_graph(x, x + HB_W, y + 68, y + HB_H, g_hbHist[which], 100,
             which ? NPC_OK : NPC_LOGO, which ? NPC_HBGPUL : NPC_HBCPUL);
    hb_bottom_corners(x, y + HB_H, x + HB_W, 11, NPC_BLACK);
}

/* "5.3 / 8 GB" and a bar */
static void hb_mem_row(int x, int y, const WCHAR *label, int used, int total)
{
    WCHAR w[64], v[16];
    lk_text(x + 9, y, np_fm, label, NPC_GREY);
    if (used >= 0 && total > 0) {
        hb_wdec(w, used);
        hb_wcat(w, L" / ");
        if (total % 10)
            hb_wdec(v, total);
        else
            hb_wint(v, total / 10);
        hb_wcat(w, v);
        hb_wcat(w, L" GB");
    } else {
        nl_wcpy(w, L"--", 64);
    }
    hb_text_r(x + HB_W - 9, y, np_fm, w, NPC_WHITE);
    fb_round(x + 9, y + 18, x + HB_W - 9, y + 24, 3, NPC_HBTRACK);
    if (used > 0 && total > 0) {
        int len = (HB_W - 18) * (used > total ? total : used) / total;
        if (len >= 4)
            fb_round(x + 9, y + 18, x + 9 + len, y + 24, 3, NPC_HBMEMB);
    }
}

static void hb_mem_tile(void)
{
    int x = hb_tx(2), y = hb_ty(0);
    fb_round(x, y, x + HB_W, y + HB_H, 11, NPC_HBTILE);
    lk_text(x + 9, y + 6, np_fb, L"Memory", NPC_HBMEM);
    hb_mem_row(x, y + 28, L"RAM", g_hb[HB_RAM], g_hb[HB_RAMT]);
    hb_mem_row(x, y + 58, L"VRAM", g_hb[HB_VRAM], g_hb[HB_VRAMT]);
}

static void hb_net_tile(void)
{
    int x = hb_tx(0), y = hb_ty(1), i, max = 64;
    WCHAR w[64], v[16];
    fb_round(x, y, x + HB_W, y + HB_H, 11, NPC_HBTILE);
    lk_text(x + 9, y + 6, np_fb, L"Network", NPC_HBNET);
    w[0] = 0x2193;
    w[1] = L' ';
    hb_speed(w + 2, g_hb[HB_DOWN]);
    lk_text(x + 9, y + 22, np_fh, w, NPC_WHITE);
    lk_text(x + 9 + lk_width(np_fh, w) + 4, y + 30, np_fs, L"MB/s", NPC_GREY);
    w[0] = 0x2191;
    w[1] = L' ';
    hb_speed(w + 2, g_hb[HB_UP]);
    lk_text(x + 9, y + 46, np_fb, w, NPC_BAR);
    lk_text(x + 9 + lk_width(np_fb, w) + 4, y + 50, np_fs, L"MB/s", NPC_GREY);
    (void)v;
    for (i = 0; i < HB_HIST; i++)
        if (g_hbHist[2][i] > max)
            max = g_hbHist[2][i];
    hb_graph(x, x + HB_W, y + 68, y + HB_H, g_hbHist[2], max, NPC_HBNETL, NPC_HBNETL);
    hb_bottom_corners(x, y + HB_H, x + HB_W, 11, NPC_BLACK);
}

static void hb_disk_tile(void)
{
    int x = hb_tx(1), y = hb_ty(1), n;
    WCHAR w[64], v[16];
    fb_round(x, y, x + HB_W, y + HB_H, 11, NPC_HBTILE);
    lk_text(x + 9, y + 6, np_fb, L"Disk", NPC_HBDISK);
    hb_name(w, 3, L"");
    if (g_hb[HB_DT] > -999) {
        if (w[0])
            hb_wcat(w, L" \x00B7 ");
        n = hb_wint(v, g_hb[HB_DT]);
        v[n++] = 0xB0;
        v[n] = 0;
        hb_wcat(w, v);
    }
    hb_fit(w, np_fs, HB_W - 52);
    hb_text_r(x + HB_W - 9, y + 9, np_fs, w, NPC_HBSUB);
    lk_text(x + 9, y + 34, np_fm, L"read", NPC_GREY);
    hb_speed(w, g_hb[HB_DR]);
    hb_wcat(w, L" MB/s");
    hb_text_r(x + HB_W - 9, y + 33, np_fb, w, NPC_WHITE);
    lk_text(x + 9, y + 60, np_fm, L"write", NPC_GREY);
    hb_speed(w, g_hb[HB_DW]);
    hb_wcat(w, L" MB/s");
    hb_text_r(x + HB_W - 9, y + 59, np_fb, w, NPC_WHITE);
}

/* one of the two fan buttons */
static void hb_fan_button(int fan)
{
    int x0 = hb_tx(2), x1 = x0 + HB_W, y0 = hb_ty(1) + fan * (HB_FAN_H + 6), y1 = y0 + HB_FAN_H;
    int cy = (y0 + y1) / 2, rpm = g_hb[fan ? HB_GRPM : HB_CRPM], left = hb_boost_left(fan);
    int can = g_hb[fan ? HB_GB : HB_CB] >= 0;
    WCHAR w[64], v[16];
    if (left > 0) {
        int len = g_hbLen[fan], a = (int)(GetTickCount() / 4u % 3600u);
        fb_round(x0, y0, x1, y1, 9, NPC_HBEDGE);
        fb_round(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 8, g_pressed == PRESS_HBFAN + fan ? NPC_HBPICK2 : NPC_HBBOOST);
        fb_ring(x0 + 20, cy, 14 * 16, 11 * 16, NPC_HBRING, 0, 3600);
        fb_ring(x0 + 20, cy, 14 * 16, 11 * 16, NPC_HBPINK, 0, len > 0 ? 3600 * left / len : 0);
        hb_fan(x0 + 20, cy, 8, a, NPC_WHITE);
        lk_text(x0 + 40, y0 + 6, np_fs, L"MAX", NPC_HBPINK);
        hb_wint(w, left / 60);
        hb_wcat(w, L":");
        v[0] = (WCHAR)(L'0' + left % 60 / 10);
        v[1] = (WCHAR)(L'0' + left % 10);
        v[2] = 0;
        hb_wcat(w, v);
        hb_text_r(x1 - 9, y0 + 4, np_fb, w, NPC_WHITE);
    } else {
        fb_round(x0, y0, x1, y1, 9, g_pressed == PRESS_HBFAN + fan ? NPC_PRESS : NPC_HBTILE);
        hb_fan(x0 + 17, cy, 8, 200, can ? NPC_HBFAN : NPC_DIM);
        lk_text(x0 + 33, y0 + 6, np_fs, fan ? L"GPU fans" : L"CPU fan", NPC_GREY);
        if (can)
            hb_text_r(x1 - 9, cy - 6, np_fs, L"BOOST", NPC_HBFANS);
    }
    if (rpm >= 0) {
        hb_wint(w, rpm);
        lk_text(left > 0 ? x0 + 40 : x0 + 33, y0 + 21, np_fb, w, NPC_WHITE);
        lk_text((left > 0 ? x0 + 40 : x0 + 33) + lk_width(np_fb, w) + 3, y0 + 25, np_fs, L"rpm", NPC_GREY);
    } else {
        lk_text(left > 0 ? x0 + 40 : x0 + 33, y0 + 21, np_fb, L"--", NPC_GREY);
    }
}

/* the whole screen a little darker (under the time picker) */
static void hb_dim(void)
{
    int x, y;
    for (y = 0; y < NP_H; y++) {
        WORD *row = fb_row(y);
        for (x = 0; x < NP_W; x++)
            row[x] = np_mix(row[x], 0, 11);
    }
}

#define HB_PK_X0 85
#define HB_PK_X1 395
#define HB_PK_Y0 58
#define HB_PK_BY 112            /* the three buttons */
#define HB_PK_BH 42
#define HB_PK_CY 163            /* Cancel */
static const int g_hbPickSecs[3] = { 30, 60, 300 };

static int hb_pick_x(int i) { return 99 + i * 96; }

static void hb_draw_picker(void)
{
    static const WCHAR *const word[3] = { L"30 s", L"1 min", L"5 min" };
    int i;
    hb_dim();
    fb_round(HB_PK_X0, HB_PK_Y0, HB_PK_X1, 214, 14, NPC_HBPANEL);
    lk_text(99, 70, np_fb, g_hbPick ? L"GPU fans at full speed" : L"CPU fan at full speed", NPC_WHITE);
    lk_text(99, 92, np_fs, L"Afterwards back to automatic.", NPC_GREY);
    for (i = 0; i < 3; i++) {
        int x = hb_pick_x(i);
        fb_round(x, HB_PK_BY, x + 90, HB_PK_BY + HB_PK_BH, 10,
                 g_pressed == PRESS_HBPICK + i ? NPC_HBPICK2 : NPC_HBPICK);
        lk_text_c(x + 45, HB_PK_BY + 9, np_fh, word[i], NPC_WHITE);
    }
    fb_round(99, HB_PK_CY, 381, HB_PK_CY + 34, 9, g_pressed == PRESS_HBCANCEL ? NPC_PRESS : NPC_HBTRACK);
    lk_text_c(240, HB_PK_CY + 8, np_fb, L"Cancel", NPC_BAR);
}

static void md_draw_hub(void)
{
    WCHAR w[64];
    md_card();
    md_menu_button();
    lk_text(24, 26, np_fh, L"PC", NPC_WHITE);
    hb_name(w, 2, L"");
    hb_fit(w, np_fm, 300);
    hb_text_r(408, 33, np_fm, w, NPC_GREY);
    if (!g_hbHeard) {
        const WCHAR *say = !g_connected ? L"PC not connected" :
                           (GetTickCount() - g_connSince > 6000) ? L"Needs NaviLink PC 2.0 or newer" :
                           L"Waiting for the PC\x2026";
        lk_text_c(240, 150, np_fm, say, NPC_GREY);
        return;
    }
    hb_chip_tile(0, 0);
    hb_chip_tile(1, 1);
    hb_mem_tile();
    hb_net_tile();
    hb_disk_tile();
    hb_fan_button(0);
    hb_fan_button(1);
    if (g_hbPick >= 0)
        hb_draw_picker();
}

static int hb_hit(int x, int y)
{
    int i;
    if (g_hbPick >= 0) {
        if (y >= HB_PK_BY - 3 && y < HB_PK_BY + HB_PK_BH + 3)
            for (i = 0; i < 3; i++)
                if (x >= hb_pick_x(i) - 3 && x < hb_pick_x(i) + 93)
                    return PRESS_HBPICK + i;
        return PRESS_HBCANCEL;          /* Cancel, or anywhere else */
    }
    if (!g_hbHeard)
        return PRESS_NONE;
    if (x >= hb_tx(2) - 3 && x < hb_tx(2) + HB_W + 3 && y >= hb_ty(1) - 3) {
        int fan = y >= hb_ty(1) + HB_FAN_H + 3 ? 1 : 0;
        return g_hb[fan ? HB_GB : HB_CB] >= 0 ? PRESS_HBFAN + fan : PRESS_NONE;
    }
    /* 2.4: CPU, GPU: their last minutes (a PC that sends them) */
    if (y >= hb_ty(0) && y < hb_ty(0) + HB_H)
        for (i = 0; i < 2; i++)
            if (x >= hb_tx(i) && x < hb_tx(i) + HB_W)
                return PRESS_HBGRAPH + i;
    return PRESS_NONE;
}

/* the fan button was tapped: a running boost stops, else the time picker opens */
static void hb_tap_fan(int fan)
{
    if (hb_boost_left(fan) > 0) {
        send_cmd2("C fb", fan, 0, 0, 2);
        g_hbLen[fan] = 0;
    } else {
        g_hbPick = fan;
    }
}

static void hb_pick(int i)
{
    int fan = g_hbPick;
    g_hbPick = -1;
    if (fan < 0 || i < 0 || i > 2)
        return;
    send_cmd2("C fb", fan, g_hbPickSecs[i], 0, 2);
    g_keysSent++;
    /* at once; the PC's lines confirm it */
    g_hbLen[fan] = g_hbPickSecs[i];
    g_hbEnd[fan] = GetTickCount() + (DWORD)g_hbPickSecs[i] * 1000u;
}


/* ---- 2.3: the Game screen: frames per second, CPU and GPU with their fan boost, the music ---- */

#define NPC_GMGREEN NPC(0x26, 0xA6, 0x5B)
#define NPC_GMDARK  NPC(0x04, 0x15, 0x0B)
#define NPC_GMBTN   NPC(0x22, 0x24, 0x2A)
#define GM_BAR_Y0 180
#define GM_KEY_X(i) (336 + (i) * 41)

/* "low 1%: 98 · 7.0 ms a frame" */
static void gm_detail(WCHAR *w)
{
    WCHAR v[16];
    w[0] = 0;
    if (g_hb[HB_LOW] > 0) {
        hb_wcat(w, L"low 1%: ");
        hb_wint(v, (g_hb[HB_LOW] + 5) / 10);
        hb_wcat(w, v);
    }
    if (g_hb[HB_FT] > 0) {
        if (w[0])
            hb_wcat(w, L" \x00B7 ");
        hb_wdec(v, (g_hb[HB_FT] + 5) / 10);
        hb_wcat(w, v);
        hb_wcat(w, L" ms a frame");
    }
}

static void gm_fps_tile(void)
{
    int x0 = 20, y0 = 62, x1 = 236, y1 = 174, fps = g_hb[HB_FPS], on = g_hb[HB_GAME] == 1, i, max = 60;
    WCHAR w[64];
    BYTE idx[8];
    fb_round(x0, y0, x1, y1, 11, NPC_HBTILE);
    if (on && fps == -1) {
        lk_text(x0 + 12, y0 + 30, np_fm, L"No FPS counter", NPC_WHITE);
        lk_text(x0 + 12, y0 + 52, np_fs, L"Install it with NaviLink's", NPC_GREY);
        lk_text(x0 + 12, y0 + 66, np_fs, L"installer (\"FPS counter\").", NPC_GREY);
        return;
    }
    if (on && fps >= 0) {
        int v = (fps + 5) / 10, n = np_digits(idx, v > 999 ? 999 : v, -1);
        np_run(x0 + 12, y0 + 4, np_tdig, idx, n, NPC_WHITE);
        lk_text(x0 + 16 + np_run_width(np_tdig, idx, n), y0 + 31, np_fb, L"FPS", NPC_GREY);
        gm_detail(w);
        lk_text(x0 + 12, y0 + 60, np_fs, w, NPC_HBSUB);
    } else {
        lk_text(x0 + 12, y0 + 14, np_fh, L"-- FPS", NPC_DIM);
        lk_text(x0 + 12, y0 + 44, np_fs, on ? L"Waiting for the game's frames" : L"No game running",
                NPC_GREY);
    }
    for (i = 0; i < HB_HIST; i++)
        if (g_hbHist[3][i] > max)
            max = g_hbHist[3][i];
    if (on)
        hb_graph(x0, x1, y0 + 80, y1, g_hbHist[3], max, NPC_OK, NPC_HBGPUL);
    hb_bottom_corners(x0, y1, x1, 11, NPC_BLACK);
}

/* CPU or GPU, with the BOOST button of its fan(s) */
static void gm_chip_row(int which, int y0)
{
    int load = g_hb[which ? HB_GL : HB_CL], t = g_hb[which ? HB_GT : HB_CT], n, lw;
    int can = g_hb[which ? HB_GB : HB_CB] >= 0, left = hb_boost_left(which);
    int bx0 = 392, bx1 = 452, by0 = y0 + 2, by1 = y0 + 48, cx = (bx0 + bx1) / 2;
    WCHAR w[16];
    BYTE idx[8];
    lk_text(254, y0 + 2, np_fb, which ? L"GPU" : L"CPU", which ? NPC_HBGPU : NPC_HBCPU);
    if (load >= 0) {
        n = np_digits(idx, load > 100 ? 100 : load, 12);
    } else {
        idx[0] = idx[1] = 11;
        n = 2;
    }
    np_run(254, y0 + 19, np_val, idx, n, NPC_WHITE);
    lw = np_run_width(np_val, idx, n);
    if (t > -999) {
        n = hb_wint(w, t);
        w[n++] = 0xB0;
        w[n] = 0;
        lk_text(254 + lw + 6, y0 + 28, np_fb, w, hb_heat(t));
    }
    if (left > 0) {
        int len = g_hbLen[which];
        fb_round(bx0, by0, bx1, by1, 9, NPC_HBEDGE);
        fb_round(bx0 + 2, by0 + 2, bx1 - 2, by1 - 2, 8, g_pressed == PRESS_HBFAN + which ? NPC_HBPICK2 : NPC_HBBOOST);
        fb_ring(cx, by0 + 16, 12 * 16, 9 * 16, NPC_HBRING, 0, 3600);
        fb_ring(cx, by0 + 16, 12 * 16, 9 * 16, NPC_HBPINK, 0, len > 0 ? 3600 * left / len : 0);
        hb_fan(cx, by0 + 16, 7, (int)(GetTickCount() / 4u % 3600u), NPC_WHITE);
        n = hb_wint(w, left / 60);
        w[n++] = L':';
        w[n++] = (WCHAR)(L'0' + left % 60 / 10);
        w[n++] = (WCHAR)(L'0' + left % 10);
        w[n] = 0;
        lk_text_c(cx, by0 + 31, np_fs, w, NPC_WHITE);
    } else if (can) {
        fb_round(bx0, by0, bx1, by1, 9, g_pressed == PRESS_HBFAN + which ? NPC_PRESS : NPC_GMBTN);
        hb_fan(cx, by0 + 16, 8, 200, NPC_HBFAN);
        lk_text_c(cx, by0 + 30, np_fs, L"BOOST", NPC_HBFANS);
    }
}

/* the cover, made smaller (every n-th pixel) */
static void gm_cover(int x0, int y0, int size)
{
    int x, y;
    if (!g_haveCover) {
        fb_round(x0, y0, x0 + size, y0 + size, 8, NPC_HOLE);
        fb_img_c(x0 + size / 2, y0 + (size - np_menu_icon[0].h) / 2, &np_menu_icon[0], NPC_NOTE);
        return;
    }
    for (y = 0; y < size; y++) {
        WORD *row = fb_row(y0 + y) + x0;
        const WORD *src = g_cover + (y * NP_COVER / size) * NP_COVER;
        for (x = 0; x < size; x++)
            row[x] = src[x * NP_COVER / size];
    }
    for (y = 0; y < 6; y++) {
        for (x = 0; x < 6; x++) {
            unsigned a = 16u - np_corner(6, x, y);
            WORD c = np_c(NPC_HBTILE);
            fb_blend(x0 + x, y0 + y, c, a);
            fb_blend(x0 + size - 1 - x, y0 + y, c, a);
            fb_blend(x0 + x, y0 + size - 1 - y, c, a);
            fb_blend(x0 + size - 1 - x, y0 + size - 1 - y, c, a);
        }
    }
}

/* the music: cover, title and artist (the picture of the music screen), the three buttons */
static void gm_music_bar(void)
{
    int x0 = 20, y0 = GM_BAR_Y0, x1 = 460, y1 = 256, i, x, y;
    fb_round(x0, y0, x1, y1, 11, NPC_HBTILE);
    gm_cover(28, y0 + 10, 56);
    if (g_haveText) {
        for (y = 0; y < NP_TH && y0 + 4 + y < y1 - 2; y++) {
            WORD c = np_c(y < g_textY2 ? g_textCol[0] : y < g_textY3 ? g_textCol[1] : g_textCol[2]);
            const BYTE *src = g_text + y * NP_TW;
            WORD *row = fb_row(y0 + 4 + y) + 92;
            for (x = 0; x < NP_TW && 92 + x < GM_KEY_X(0) - 4; x++) {
                unsigned a = src[x];
                if (a)
                    row[x] = (a >= 16u) ? c : np_mix(row[x], c, a);
            }
        }
    } else {
        lk_text(92, y0 + 28, np_fm, L"Nothing playing", NPC_GREY);
    }
    for (i = 0; i < 3; i++) {
        int bx = GM_KEY_X(i);
        const NP_IMG *im = (i == 0) ? &np_i_prev : (i == 2) ? &np_i_next : (g_st.pl == 1) ? &np_i_pause : &np_i_play;
        WORD col = NPC_WHITE;
        if ((i == 0 && !(g_st.cn & 1)) || (i == 2 && !(g_st.cn & 2)))
            col = NPC_DIM;
        fb_round(bx, y0 + 12, bx + 38, y1 - 12, 9,
                 g_pressed == PRESS_GMKEY + i ? NPC_PRESS : i == 1 ? NPC(0x2D, 0x6C, 0xDF) : NPC_GMBTN);
        fb_img_c(bx + 19, y0 + 38 - im->h / 2, im, col);
    }
}

static void md_draw_game(void)
{
    WCHAR w[64];
    md_card();
    md_menu_button();
    {
        int pw = lk_width(np_fb, L"GAME") + 16;
        fb_round(24, 27, 24 + pw, 49, 11, NPC_GMGREEN);
        lk_text_c(24 + pw / 2, 30, np_fb, L"GAME", NPC_GMDARK);
    }
    if (g_hb[HB_GAME] == 1 && g_hbName[4][0])
        hb_wascii(w, g_hbName[4], 40);
    else
        nl_wcpy(w, g_hbHeard ? L"No game running" : L"Waiting for the PC", 64);
    hb_fit(w, np_fb, g_tmSt > 0 ? 230 : 300);
    lk_text(34 + lk_width(np_fb, L"GAME") + 16, 29, np_fb, w, g_hb[HB_GAME] == 1 ? NPC_WHITE : NPC_GREY);
    if (g_tmSt > 0) {
        /* 2.5: the Tarkov map */
        fb_round(332, 24, 404, 56, 8, g_pressed == PRESS_TMOPEN ? NPC_PRESS : g_tmSt >= 2 ? NPC_GMGREEN : NPC_GMBTN);
        lk_text_c(368, 31, np_fb, L"MAP", g_tmSt >= 2 ? NPC_GMDARK : NPC_WHITE);
    }
    gm_fps_tile();
    fb_round(244, 62, 460, 174, 11, NPC_HBTILE);
    gm_chip_row(0, 64);
    gm_chip_row(1, 120);
    gm_music_bar();
    if (g_hbPick >= 0)
        hb_draw_picker();
}

static int gm_hit(int x, int y)
{
    int i;
    if (g_tmSt > 0 && x >= 326 && x < 404 && y < 60)
        return PRESS_TMOPEN;
    if (y >= GM_BAR_Y0 && y < 260) {
        for (i = 0; i < 3; i++)
            if (x >= GM_KEY_X(i) - 2 && x < GM_KEY_X(i) + 40)
                return PRESS_GMKEY + i;
        return PRESS_NONE;
    }
    for (i = 0; i < 2; i++) {
        int y0 = i ? 120 : 64;
        if (x >= 388 && x < 458 && y >= y0 && y < y0 + 52 && g_hb[i ? HB_GB : HB_CB] >= 0)
            return PRESS_HBFAN + i;
    }
    return PRESS_NONE;
}

/* ---- 2.3: Discord messages: the Messages screen, the banner ----------------------------------- */

#define NPC_MSROW   NPC(0x1B, 0x20, 0x40)
#define NPC_MSBLUE  NPC(0x58, 0x65, 0xF2)
#define NPC_MSBN    NPC(0x1E, 0x23, 0x50)
#define NPC_MSSUB   NPC(0xAE, 0xB4, 0xF7)
#define NPC_MSBODY  NPC(0xD7, 0xDA, 0xE0)
#define NPC_MSON    NPC(0x2A, 0x33, 0x7A)

static WORD ms_colour(const char *who)
{
    static const WORD pal[6] = { NPC(0xC2, 0x41, 0x6B), NPC(0x2D, 0x8F, 0x6F), NPC(0xB0, 0x7A, 0x1E),
                                 NPC(0x58, 0x65, 0xF2), NPC(0x8E, 0x44, 0xAD), NPC(0x1E, 0x88, 0xA8) };
    unsigned h = 0;
    while (*who)
        h = h * 31u + (unsigned char)*who++;
    return pal[h % 6u];
}

/* a round picture with the first letter of the name */
static void ms_avatar(int cx, int cy, int r, const char *who)
{
    WCHAR w[2];
    w[0] = (WCHAR)(who[0] >= 'a' && who[0] <= 'z' ? who[0] - 32 : (unsigned char)who[0]);
    w[1] = 0;
    if (!w[0])
        w[0] = L'?';
    fb_disc(cx, cy, r * 16, ms_colour(who));
    lk_text_c(cx, cy - (r > 16 ? 10 : 9), r > 16 ? np_fh : np_fb, w, NPC_WHITE);
}

/* "now", "5 min", "2 h" */
static void ms_age(WCHAR *w, DWORD tick)
{
    DWORD s = (GetTickCount() - tick) / 1000u;
    WCHAR v[12];
    if (s < 60) {
        nl_wcpy(w, L"now", 16);
        return;
    }
    hb_wint(v, (int)(s < 3600 ? s / 60 : s / 3600));
    nl_wcpy(w, v, 16);
    hb_wcat(w, s < 3600 ? L" min" : L" h");
}

static void ms_chip(int x0, int x1, int press, const WCHAR *label, int on)
{
    WCHAR w[32];
    nl_wcpy(w, label, 32);
    hb_wcat(w, on ? L" on" : L" off");
    fb_round(x0, 24, x1, 56, 9, g_pressed == press ? NPC_PRESS : on ? NPC_MSON : NPC_BUTTON);
    lk_text_c((x0 + x1) / 2, 33, np_fs, w, on ? NPC_WHITE : NPC_GREY);
}

static void md_draw_msgs(void)
{
    int i, tw;
    WCHAR w[130], v[16];
    md_card();
    md_menu_button();
    lk_text(24, 26, np_fh, L"Messages", NPC_WHITE);
    tw = lk_width(np_fh, L"Messages");
    {
        int fresh = 0;
        for (i = 0; i < g_msgN; i++)
            fresh += g_msg[i].fresh;
        if (fresh) {
            int n = hb_wint(v, fresh);
            nl_wcpy(v + n, L" new", 8);
            fb_round(32 + tw, 31, 40 + tw + lk_width(np_fs, v) + 8, 49, 9, NPC_MSBLUE);
            lk_text(36 + tw + 4, 33, np_fs, v, NPC_WHITE);
        }
    }
    ms_chip(220, 312, PRESS_MSBAN, L"Banners", g_msgBanners);
    ms_chip(318, 412, PRESS_MSGAME, L"In games", g_msgBanners && g_msgInGames);
    if (!g_msgN) {
        lk_text_c(240, 128, np_fm, g_msgHeard || g_hbHeard ? L"No messages yet" : L"Waiting for the PC",
                  NPC_GREY);
        lk_text_c(240, 152, np_fs, L"Discord mentions and direct messages show here.", NPC_DIM);
        return;
    }
    for (i = 0; i < g_msgN; i++) {
        const NL_MSG *m = &g_msg[i];
        int y0 = 64 + i * 48, ww;
        fb_round(20, y0, 460, y0 + 44, 10, m->fresh ? NPC_MSROW : NPC_HBTILE);
        if (g_psHave[PS_MSGS]) {
            /* 2.3.1: drawn by the PC (any language): the first letter, name and place, the text */
            fb_disc(42, y0 + 22, 15 * 16, ms_colour(m->who));
            fb_slot(26, y0, PS_MSGS, i * MS_ROW, i * MS_ROW + 22, NPC_WHITE);
            fb_slot(26, y0 + 22, PS_MSGS, i * MS_ROW + 22, (i + 1) * MS_ROW, NPC_MSBODY);
            if (g_avHave[DC_MAX + i])
                fb_avatar(42 - AV_SIZE / 2, y0 + 22 - AV_SIZE / 2, DC_MAX + i);     /* the sender's picture */
            ms_age(v, m->tick);
            hb_text_r(452, y0 + 7, np_fs, v, NPC_GREY);
            continue;
        }
        ms_avatar(42, y0 + 22, 15, m->who);
        hb_wascii(w, m->who, 26);
        hb_fit(w, np_fb, 140);
        lk_text(64, y0 + 4, np_fb, w, NPC_WHITE);
        ww = lk_width(np_fb, w);
        ms_age(v, m->tick);
        hb_text_r(452, y0 + 7, np_fs, v, NPC_GREY);
        hb_wascii(w, m->where, 42);
        hb_fit(w, np_fs, 452 - lk_width(np_fs, v) - 12 - (72 + ww));
        lk_text(72 + ww, y0 + 7, np_fs, w, NPC_HBSUB);
        hb_wascii(w, m->body, 122);
        hb_fit(w, np_fm, 388);
        lk_text(64, y0 + 23, np_fm, w, NPC_MSBODY);
    }
}

static int ms_hit(int x, int y)
{
    if (y < 60 && x >= 216 && x < 315)
        return PRESS_MSBAN;
    if (y < 60 && x >= 315 && x < 415)
        return PRESS_MSGAME;
    return PRESS_NONE;
}

static void ms_toggle(int which)
{
    if (which == 0) {
        g_msgBanners = !g_msgBanners;
        send_cmd2("C mb", g_msgBanners, 0, 0, 1);
    } else {
        g_msgInGames = !(g_msgBanners && g_msgInGames);
        if (g_msgInGames && !g_msgBanners) {
            g_msgBanners = 1;
            send_cmd2("C mb", 1, 0, 0, 1);
        }
        send_cmd2("C mg", g_msgInGames, 0, 0, 1);
    }
}

static const NL_MSG *ms_find(int id)
{
    int i;
    for (i = 0; i < g_msgN; i++)
        if (g_msg[i].id == id)
            return &g_msg[i];
    return NULL;
}

/* the banner of a new message, over the screen */
static void ms_draw_banner(void)
{
    const NL_MSG *m = ms_find(g_bnId);
    WCHAR w[130];
    int ww;
    if (!m)
        return;
    fb_round(18, 10, 462, 80, 16, NPC_MSBLUE);
    fb_round(20, 12, 460, 78, 14, NPC_MSBN);
    if (g_psHave[PS_MBAN] && g_msgN && g_msg[0].id == m->id) {
        /* 2.3.1: drawn by the PC (any language) */
        fb_disc(48, 45, 19 * 16, ms_colour(m->who));
        fb_slot(30, 14, PS_MBAN, 0, 28, NPC_WHITE);
        fb_slot(30, 42, PS_MBAN, 28, 60, NPC_WHITE);
        if (g_avHave[DC_MAX])
            fb_avatar(48 - AV_SIZE / 2, 45 - AV_SIZE / 2, DC_MAX);
        hb_text_r(452, 22, np_fs, L"tap: read", NPC_MSSUB);
        return;
    }
    ms_avatar(48, 45, 19, m->who);
    hb_wascii(w, m->who, 26);
    hb_fit(w, np_fb, 150);
    lk_text(76, 19, np_fb, w, NPC_WHITE);
    ww = lk_width(np_fb, w);
    hb_text_r(452, 22, np_fs, L"tap: read", NPC_MSSUB);
    hb_wascii(w, m->where, 42);
    hb_fit(w, np_fs, 452 - lk_width(np_fs, L"tap: read") - 12 - (84 + ww));
    lk_text(84 + ww, 22, np_fs, w, NPC_MSSUB);
    hb_wascii(w, m->body, 122);
    hb_fit(w, np_fm, 372);
    lk_text(76, 44, np_fm, w, NPC_WHITE);
}

/* may the banner come now? Not while a finger is down, a choice is open, or a countdown runs */
static int ms_banner_may(int screen)
{
    return screen != V_LINK && screen != V_SETUP && screen != V_MSGS && g_pressed == PRESS_NONE &&
           g_hbPick < 0 && g_pwArmed < 0 && g_mxDrag < 0;
}

/* the logo: the blue square and its symbol */
static void lk_logo(int x, int y, int size, int r, const NP_IMG *sym)
{
    fb_round(x, y, x + size, y + size, r, NPC_LOGO);
    fb_img(x + (size - sym->w) / 2, y + (size - sym->h) / 2, sym, NPC_WHITE);
}

/* the top of the card: logo, name, creator; the menu and close buttons */
static void lk_header(int menu, int close)
{
    lk_logo(24, 20, 30, 8, &np_i_lk_logo);
    lk_text(62, 18, np_fb, L"NaviLink", NPC_WHITE);
    lk_text(62, 36, np_fs, L"by RedZone02", NPC_GREY);
    if (menu) {
        fb_round(376, 20, 412, 52, 8, g_pressed == PRESS_MENU ? NPC_PRESS : NPC_BUTTON);
        fb_img(385, 27, &np_i_grid, NPC_BAR);
    }
    if (close) {
        fb_round(420, 20, 456, 52, 8, g_pressed == PRESS_EXIT ? NPC_PRESS : NPC_BUTTON);
        fb_img(431, 29, &np_i_lk_x, NPC_BAR);
    }
}

/* a dashed line, the dashes moving right by shift pixels */
static void lk_dashes(int x0, int x1, int y, int on, int period, int shift, WORD col)
{
    int x;
    for (x = x0 - period + shift % period; x < x1; x += period) {
        int a = x < x0 ? x0 : x, b = x + on > x1 ? x1 : x + on;
        if (b > a)
            fb_round(a, y, b, y + 3, 1, col);
    }
}

/* the picture of the link; dy/dx: where the plug is moved to */
static void lk_diagram(int st, DWORD t)
{
    WORD scr = NPC_LOGO, seg1 = NPC_WHITE, plug = NPC_AMBER, pc = NPC_PCGREY;
    int px = 0, py = 0, s2 = LK_PLUG_X + 12, e2 = LK_PC_X + 3;

    if (st == LK_WAITING || st == LK_CONNECTED)
        scr = NPC_OK, seg1 = NPC_OK, plug = NPC_OK;
    else if (st == LK_ERROR)
        scr = NPC_HOT, seg1 = NPC_HOT;
    if (st == LK_NOCABLE || st == LK_ERROR)
        pc = NPC_PCDIM;
    else if (st == LK_CONNECTED)
        pc = NPC_WHITE;

    /* the Navigon, its screen in the colour of the state */
    fb_img(LK_NAV_X, LK_ICON_Y, &np_i_lk_navscr, np_mix(NPC_BLACK, scr, 6));
    fb_img(LK_NAV_X, LK_ICON_Y, &np_i_lk_nav, NPC_WHITE);
    lk_text_c(LK_NAV_X + 29, LK_ICON_Y + 47, np_fs, L"Navigon", NPC_GREY);
    fb_round(LK_NAV_X + 55, LK_SEG_Y, LK_PLUG_X - 12, LK_SEG_Y + 3, 1, seg1);

    /* the cable to the PC */
    if (st == LK_WAITING) {
        lk_dashes(s2, e2, LK_SEG_Y, 9, 20, (int)(t / 50u), NPC_AMBER);
    } else if (st == LK_CONNECTED) {
        DWORD since = t - g_lkConnAt;
        int fill = since >= 550u ? e2 - s2 : (int)((DWORD)(e2 - s2) * since / 550u);
        fb_round(s2, LK_SEG_Y, e2, LK_SEG_Y + 3, 1, NPC_OKTRACK);
        if (fill > 0)
            fb_round(s2, LK_SEG_Y, s2 + fill, LK_SEG_Y + 3, 1, NPC_OK);
    } else if (st == LK_UNPLUG) {
        fb_round(s2, LK_SEG_Y, e2, LK_SEG_Y + 3, 1, np_mix(NPC_BLACK, NPC_OK, (unsigned)(4 + lk_wave(t, 1600, 12))));
    } else {
        int x;
        for (x = s2; x + 3 <= e2; x += 6)
            fb_disc(x + 1, LK_SEG_Y + 1, 24, NPC_DOTS);
    }

    /* the plug: in, loose, being pulled out, or broken */
    if (st == LK_NOCABLE) {
        px = lk_wave(t, 2400, 8) - 4;
        py = 13;
    } else if (st == LK_UNPLUG) {
        py = lk_wave(t, 1600, 11);
    } else if (st == LK_ERROR) {
        DWORD p = t % 3000u;
        px = p >= 2580u ? (p < 2640u ? -3 : p < 2700u ? 3 : p < 2760u ? -2 : p < 2820u ? 2 : 0) : 0;
    }
    if (st == LK_ERROR) {
        fb_disc(LK_PLUG_X + px, LK_PLUG_Y, 15 * 16, NPC_HOT);
        fb_img(LK_PLUG_X + px - 7, LK_PLUG_Y - 7, &np_i_lk_xbold, NPC_BLACK);
    } else {
        fb_ring(LK_PLUG_X + px, LK_PLUG_Y + py, 15 * 16, 13 * 16, plug, 0, 3600);
        fb_img(LK_PLUG_X + px - 7, LK_PLUG_Y + py - 7, &np_i_lk_plug, plug);
    }

    /* the PC, with a sign on its corner */
    fb_img(LK_PC_X, LK_ICON_Y, &np_i_lk_pc, pc);
    lk_text_c(LK_PC_X + 29, LK_ICON_Y + 47, np_fs, L"PC", NPC_GREY);
    if (st == LK_WAITING) {
        fb_disc(LK_PC_X + 53, LK_ICON_Y + 5, 10 * 16, NPC_AMBER);
        lk_text_c(LK_PC_X + 53, LK_ICON_Y - 4, np_fb, L"?", NPC_BLACK);
    } else if (st == LK_CONNECTED && t - g_lkConnAt >= 550u) {
        int r = t - g_lkConnAt < 700u ? 12 : 10;
        fb_disc(LK_PC_X + 53, LK_ICON_Y + 5, r * 16, NPC_OK);
        fb_img(LK_PC_X + 47, LK_ICON_Y - 1, &np_i_lk_check, NPC_WHITE);
    }
}

/* a button of the bottom row: picture, text and (dimmer) more text */
static void lk_button(int x0, int x1, int press, WORD bg, WORD bgDown, const NP_IMG *im, const WCHAR *text,
                      const WCHAR *more)
{
    int w = (im ? im->w + 6 : 0) + lk_width(np_fb, text) + (more ? 6 + lk_width(np_fm, more) : 0), x;
    fb_round(x0, 208, x1, 248, 10, g_pressed == press ? bgDown : bg);
    x = (x0 + x1 - w) / 2;
    if (im) {
        fb_img(x, 228 - im->h / 2, im, NPC_WHITE);
        x += im->w + 6;
    }
    lk_text(x, 219, np_fb, text, NPC_WHITE);
    if (more)
        lk_text(x + lk_width(np_fb, text) + 6, 220, np_fm, more, NPC_LKSOFT);
}

/* the buttons of the waiting screens: [Restart USB,] Clock, Focus */
static int lk_usb_button(int st)
{
    return st == LK_WAITING && g_usbOk;
}

static void lk_buttons_waiting(int st)
{
    if (lk_usb_button(st)) {
        WCHAR more[12];
        int secs = auto_pending_secs();
        more[0] = 0;
        if (secs >= 0) {
            nl_wcat_uint(more, (DWORD)secs, 12);
            nl_wcat(more, L" s", 12);
        }
        lk_button(24, 204, PRESS_USB, NPC_LKBTN, NPC_LKBTN2, &np_i_lk_usb, L"Restart USB", more[0] ? more : NULL);
        lk_button(211, 330, PRESS_LKCLOCK, NPC_BUTTON, NPC_PRESS, &np_i_lk_clock, L"Clock", NULL);
        lk_button(337, 456, PRESS_LKFOCUS, NPC_BUTTON, NPC_PRESS, &np_i_lk_focus, L"Focus", NULL);
    } else {
        lk_button(24, 236, PRESS_LKCLOCK, NPC_BUTTON, NPC_PRESS, &np_i_lk_clock, L"Clock", NULL);
        lk_button(243, 456, PRESS_LKFOCUS, NPC_BUTTON, NPC_PRESS, &np_i_lk_focus, L"Focus", NULL);
    }
}

/* the second line under the heading, or the message of the moment instead */
static void lk_sub(const WCHAR *text, WORD col)
{
    if (g_flashOn)
        lk_text_c(240, 152, np_fm, g_flashText, NPC_AMBER);
    else
        lk_text_c(240, 152, np_fm, text, col);
}

/* "Starting" and three dots that light up one after the other */
static void lk_dots(int x, int y, DWORD t)
{
    int i;
    for (i = 0; i < 3; i++) {
        unsigned a = (unsigned)(4 + lk_wave(t + (DWORD)(1200 - i * 200), 1200, 12));
        fb_disc(x + i * 9, y, 40, np_mix(NPC_BLACK, NPC_WHITE, a));
    }
}

static void lk_draw_starting(DWORD t)
{
    WCHAR msg[64];
    int n, w, ring = 36 + lk_wave(t, 1800, 12);
    unsigned fade = (unsigned)(12 - lk_wave(t, 1800, 12));
    fb_ring(240, 87, ring * 16 + 24, ring * 16 - 8, np_mix(NPC_BLACK, NPC_LOGO, fade), 0, 3600);
    lk_logo(208, 55, 64, 17, &np_i_lk_logo_big);
    fb_img_c(240, 124, &np_i_lk_title, NPC_WHITE);
    lk_text_c(240, 160, np_fm, L"by RedZone02", NPC_GREY);
    /* the step of the start, without its dots: they are drawn moving */
    nl_wcpy(msg, g_startMsg, 64);
    n = nl_wlen(msg);
    while (n > 0 && msg[n - 1] == L'.')
        msg[--n] = 0;
    w = lk_width(np_fb, msg) + 30;
    lk_text(240 - w / 2, 188, np_fb, msg, NPC_WHITE);
    lk_dots(240 - w / 2 + w - 22, 200, t);
    lk_text_c(240, 238, np_fs, L"Version " NL_VERSION_W L"  \x00B7  github.com/RedZone02", NPC_PCGREY);
}

static void lk_draw_closing(DWORD t)
{
    int a0 = (int)(t % 1000u) * 36 / 10;
    fb_ring(240, 92, 37 * 16, 34 * 16, NPC_SPINBG, 0, 3600);
    fb_ring(240, 92, 37 * 16, 34 * 16, NPC_LOGO, a0, a0 + 900 > 3600 ? 3600 : a0 + 900);
    if (a0 + 900 > 3600)
        fb_ring(240, 92, 37 * 16, 34 * 16, NPC_LOGO, 0, a0 + 900 - 3600);
    lk_logo(215, 67, 50, 14, &np_i_lk_logo_mid);
    lk_text_c(240, 142, np_fh, L"Closing\x2026", NPC_WHITE);
    lk_text_c(240, 172, np_fm, L"Putting the normal USB mode back.", NPC_GREY);
    lk_text_c(240, 238, np_fs, L"NaviLink by RedZone02", NPC_PCGREY);
}

static void lk_compose(void)
{
    DWORD t = GetTickCount();
    int st = link_state();
    md_card();
    switch (st) {
    case LK_STARTING:
        lk_draw_starting(t);
        return;
    case LK_CLOSING:
        lk_draw_closing(t);
        return;
    case LK_NOCABLE:
        lk_header(1, 1);
        lk_diagram(st, t);
        lk_text_c(240, 124, np_fh, L"Plug the USB cable into the PC", NPC_WHITE);
        lk_sub(L"NaviLink is ready on the Navigon.", NPC_GREY);
        lk_buttons_waiting(st);
        return;
    case LK_WAITING:
        lk_header(1, 1);
        lk_diagram(st, t);
        lk_text_c(240, 124, np_fh, L"Start NaviLink on your PC", NPC_WHITE);
        lk_sub(L"The cable is in. It connects by itself.", NPC_GREY);
        lk_buttons_waiting(st);
        return;
    case LK_CONNECTED:
        lk_header(0, 0);
        lk_diagram(st, t);
        lk_text_c(240, 124, np_fh, L"Connected", NPC_OKTEXT);
        lk_text_c(240, 152, np_fm, L"Opening the music screen\x2026", NPC_GREY);
        return;
    case LK_ERROR:
        lk_header(0, 1);
        lk_diagram(st, t);
        lk_text_c(240, 124, np_fh, L"The USB link is not working", NPC_WHITE);
        lk_sub(g_errText, NPC_ERRTEXT);
        lk_text_c(240, 172, np_fs, L"Details are in navilink_log.txt on the Navigon.", NPC_GREY);
        lk_button(24, 456, PRESS_EXIT, NPC_BUTTON, NPC_PRESS, &np_i_lk_x, L"Close NaviLink", NULL);
        return;
    case LK_UNPLUG:
        lk_header(0, 0);
        lk_diagram(st, t);
        lk_text_c(240, 124, np_fh, L"Unplug the USB cable to finish", NPC_WHITE);
        lk_text_c(240, 152, np_fm, L"NaviLink then closes and the Navigon is back to normal.", NPC_GREY);
        lk_button(24, 214, PRESS_EXIT, NPC_BUTTON, NPC_PRESS, &np_i_lk_x, L"Close right now", NULL);
        lk_text(228, 214, np_fs, L"The Navigon then connects", NPC_GREY);
        lk_text(228, 228, np_fs, L"to the PC as a drive.", NPC_GREY);
        return;
    }
}

/* what a finger on the link's screen means */
static int lk_hit(int x, int y)
{
    int st = link_state();
    if (y < 60) {
        if (x >= 370 && x < 416 && (st == LK_NOCABLE || st == LK_WAITING))
            return PRESS_MENU;
        if (x >= 416 && (st == LK_NOCABLE || st == LK_WAITING || st == LK_ERROR))
            return PRESS_EXIT;
        return PRESS_NONE;
    }
    if (y < 200)
        return PRESS_NONE;
    switch (st) {
    case LK_NOCABLE:
    case LK_WAITING:
        if (lk_usb_button(st))
            return x < 208 ? PRESS_USB : x < 334 ? PRESS_LKCLOCK : PRESS_LKFOCUS;
        return x < 240 ? PRESS_LKCLOCK : PRESS_LKFOCUS;
    case LK_ERROR:
        return PRESS_EXIT;
    case LK_UNPLUG:
        return x < 220 ? PRESS_EXIT : PRESS_NONE;
    }
    return PRESS_NONE;
}

/* ---- 2.4: the words of the song (tap the cover on the music screen) ----------------------------- */

#define NPC_LYDIM  NPC(0x4A, 0x50, 0x5A)
#define NPC_LYMID  NPC(0x7E, 0x85, 0x90)
static int      g_lySt = -1, g_lyPos, g_lyDur, g_lyPlay;   /* "U": -1 not heard */
static DWORD    g_lyTick, g_lyAsked;
static const short g_lyRow[6] = { 0, 32, 66, 114, 148, 180 };  /* the five lines of the picture (slot 9) */

static void ly_open(void)
{
    g_lyOpen = 1;
    g_lyAsked = GetTickCount();
    md_dirty();
}

/* "U st pos dur playing" */
static int ly_on_line(const char *p, const char *end)
{
    const char *t;
    int v[4], k = 0, n;
    while (k < 4 && (n = tok_next(&p, end, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            return 0;
        k++;
    }
    if (k < 4 || v[0] < 0 || v[0] > 6 || v[1] < 0 || v[2] < 0)
        return 0;
    g_lySt = v[0];
    g_lyPos = v[1];
    g_lyDur = v[2];
    g_lyPlay = v[3] == 1;
    g_lyTick = GetTickCount();
    if (md_screen() == V_LYRICS)
        md_dirty();
    return 1;
}

static void md_draw_lyrics(void)
{
    int i, x, y;
    md_card();
    /* the cover, small: a tap goes back to the music screen */
    gm_cover(20, 20, 40);
    if (g_haveText) {
        for (y = 0; y < NP_TH && y < 44; y++) {
            WORD c = np_c(y < g_textY2 ? g_textCol[0] : y < g_textY3 ? g_textCol[1] : g_textCol[2]);
            const BYTE *src = g_text + y * NP_TW;
            WORD *row = fb_row(18 + y) + 70;
            for (x = 0; x < NP_TW && 70 + x < 408; x++) {
                unsigned a = src[x];
                if (a)
                    row[x] = (a >= 16u) ? c : np_mix(row[x], c, a);
            }
        }
    } else {
        lk_text(70, 30, np_fm, L"Nothing playing", NPC_GREY);
    }
    md_menu_button();
    if (g_lySt == 3 || g_lySt == 4) {
        static const WORD col[5] = { NPC_LYDIM, NPC_LYMID, NPC_WHITE, NPC_LYMID, NPC_LYDIM };
        if (g_psHave[PS_LYR]) {
            for (i = 0; i < 5; i++)
                fb_slot(28, 62 + g_lyRow[i], PS_LYR, g_lyRow[i], g_lyRow[i + 1], g_lySt == 4 ? NPC_MSBODY : col[i]);
        }
        if (g_lySt == 4)
            hb_text_r(452, 62, np_fs, L"not timed", NPC_DIM);
    } else {
        const WCHAR *a;
        switch (g_lySt) {
        case 0:  a = L"Nothing playing"; break;
        case 1:  a = L"Looking for the words\x2026"; break;
        case 2:  a = L"No words found for this song"; break;
        case 5:  a = L"Lyrics not reachable (is the PC online?)"; break;
        case 6:  a = L"Lyrics are off (NaviLink settings on the PC)"; break;
        default: a = GetTickCount() - g_lyAsked < 5000 ? L"Asking the PC\x2026" : L"Needs NaviLink PC 2.4 or newer"; break;
        }
        lk_text_c(240, 140, np_fm, a, NPC_GREY);
    }
    /* the bar of the song and the three keys */
    if (g_lyDur > 0) {
        int pos = g_lyPos + (g_lyPlay ? (int)((GetTickCount() - g_lyTick) / 1000u) : 0), w = 300 - 24;
        if (pos > g_lyDur)
            pos = g_lyDur;
        fb_round(24, 244, 300, 248, 2, NPC(0x2A, 0x2E, 0x35));
        fb_round(24, 244, 24 + w * pos / g_lyDur, 248, 2, NPC(0xC9, 0xCD, 0xD3));
    }
    for (i = 0; i < 3; i++) {
        int bx = 320 + i * 46;
        const NP_IMG *im = (i == 0) ? &np_i_prev : (i == 2) ? &np_i_next : (g_st.pl == 1) ? &np_i_pause : &np_i_play;
        WORD c = ((i == 0 && !(g_st.cn & 1)) || (i == 2 && !(g_st.cn & 2))) ? NPC_DIM : NPC_WHITE;
        fb_round(bx, 228, bx + 40, 260, 8, g_pressed == BTN_PREV + i ? NPC_PRESS : NPC_BUTTON);
        fb_img_c(bx + 20, 244 - im->h / 2, im, c);
    }
}

static int ly_hit(int x, int y)
{
    if (x < 64 && y < 64)
        return PRESS_LYBACK;
    if (y >= 222 && x >= 316 && x < 460)
        return x < 362 ? BTN_PREV : x < 408 ? BTN_PLAY : BTN_NEXT;
    return PRESS_NONE;
}

/* ---- 2.4: the PC's last 10 or 30 minutes: CPU, GPU, fans (opened from the PC screen) ------------ */

#define GR_MAX     90           /* points a line */
#define GR_LEVELS  88           /* a point: 0..88 between lo and hi ("Y" line: one letter each) */
#define NPC_GRTEMP NPC(0x6F, 0xD3, 0x9B)
#define NPC_GRLOAD NPC(0x2D, 0x6C, 0xDF)
#define NPC_GRFAN1 NPC(0xF0, 0xB8, 0x6A)
#define NPC_GRGRID NPC(0x2A, 0x2E, 0x35)
#define NPC_GRSEL  NPC(0x12, 0x20, 0x3A)
static int      g_grWhich, g_grSpan = 30;
static int      g_grHave = -1;          /* which (x 100 + span) the lines below are of; -1 none */
static DWORD    g_grAsked;              /* when the PC was asked */
static int      g_grN;
static signed char g_grS[2][GR_MAX];    /* -1: not known */
static int      g_grLo[2], g_grHi[2];

static void gr_ask(void)
{
    send_cmd2("C gr", g_grWhich, g_grSpan, 0, 2);
    g_grAsked = GetTickCount();
}

static void gr_open(int which)
{
    g_grOpen = 1;
    g_grWhich = which;
    gr_ask();
    md_dirty();
}

/* "Y which span lo1 hi1 lo2 hi2|<line 1>|<line 2>": a letter a point, '#' (0) .. '{' (88), '"' not known */
static int gr_on_line(const char *p, const char *end)
{
    const char *bar = p, *t;
    int v[6], k = 0, n, i, j;
    while (bar < end && *bar != '|')
        bar++;
    while (k < 6 && (n = tok_next(&p, bar, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            return 0;
        k++;
    }
    if (k < 6 || v[0] < 0 || v[0] > 2 || (v[1] != 10 && v[1] != 30) || v[3] <= v[2] || v[5] <= v[4])
        return 0;
    p = bar;
    for (j = 0; j < 2; j++) {
        const char *q;
        if (p >= end || *p != '|')
            return 0;
        q = ++p;
        while (p < end && *p != '|')
            p++;
        if (p - q > GR_MAX)
            return 0;
        if (j == 0)
            g_grN = (int)(p - q);
        else if ((int)(p - q) != g_grN)
            return 0;
        for (i = 0; i < g_grN; i++) {
            int c = (unsigned char)q[i];
            g_grS[j][i] = (signed char)(c >= '#' && c <= '#' + GR_LEVELS ? c - '#' : -1);
        }
    }
    g_grLo[0] = v[2];
    g_grHi[0] = v[3];
    g_grLo[1] = v[4];
    g_grHi[1] = v[5];
    g_grHave = v[0] * 100 + v[1];
    if (md_screen() == V_GRAPH)
        md_dirty();
    return 1;
}

static int gr_value(int j, int q)
{
    return g_grLo[j] + (q * (g_grHi[j] - g_grLo[j]) + GR_LEVELS / 2) / GR_LEVELS;
}

/* a line of the chart; fill: the area below it too */
static void gr_line(int j, int x0, int x1, int y0, int y1, WORD col, int fill)
{
    int i, prev = -9999, w = x1 - x0;
    WORD cf = np_c(np_mix(NPC_HBTILE, col, 6)), cl = np_c(col);
    if (g_grN < 2)
        return;
    for (i = 0; i < w; i++) {
        int pos = i * (g_grN - 1) * 16 / (w - 1), a = pos / 16, f = pos % 16, qa, qb, q, y, yy;
        qa = g_grS[j][a];
        qb = a + 1 < g_grN ? g_grS[j][a + 1] : qa;
        if (qa < 0 || qb < 0) {
            prev = -9999;
            continue;
        }
        q = (qa * (16 - f) + qb * f) / 16;
        y = y1 - 1 - q * (y1 - y0 - 2) / GR_LEVELS;
        if (fill)
            for (yy = y + 1; yy < y1; yy++)
                fb_blend(x0 + i, yy, cf, 16);
        if (prev == -9999)
            prev = y;
        for (yy = (prev < y ? prev : y); yy <= (prev < y ? y : prev); yy++) {
            fb_blend(x0 + i, yy, cl, 16);
            fb_blend(x0 + i, yy + 1, cl, 12);
        }
        prev = y;
    }
}

/* the highest point and the average of a line; 0 when none known */
static int gr_stats(int j, int *max, int *avg)
{
    int i, n = 0, sum = 0, m = -1;
    for (i = 0; i < g_grN; i++) {
        int q = g_grS[j][i];
        if (q < 0)
            continue;
        if (q > m)
            m = q;
        sum += q;
        n++;
    }
    if (!n)
        return 0;
    *max = gr_value(j, m);
    *avg = gr_value(j, (sum + n / 2) / n);
    return 1;
}

static void gr_sel_tile(int i)
{
    static const WCHAR *const name[3] = { L"CPU", L"GPU", L"Fans" };
    int y0 = 62 + i * 66, y1 = y0 + 60, v = i == 0 ? g_hb[HB_CT] : i == 1 ? g_hb[HB_GT] : g_hb[HB_CRPM], n;
    WCHAR w[16];
    WORD col = i == 0 ? NPC_HBCPU : i == 1 ? NPC_HBGPU : NPC_GRFAN1;
    if (i == g_grWhich) {
        fb_round(20, y0, 108, y1, 10, NPC_HBCPUL);
        fb_round(22, y0 + 2, 106, y1 - 2, 9, NPC_GRSEL);
    } else {
        fb_round(20, y0, 108, y1, 10, g_pressed == PRESS_GRSEL + i ? NPC_PRESS : NPC_HBTILE);
    }
    lk_text(30, y0 + 7, np_fb, name[i], col);
    if (v > -999) {
        n = hb_wint(w, v);
        if (i < 2) {
            w[n++] = 0xB0;
            w[n] = 0;
        }
        lk_text(30, y0 + 28, np_fm, w, NPC_WHITE);
    } else {
        lk_text(30, y0 + 28, np_fm, L"--", NPC_DIM);
    }
}

static void md_draw_graph(void)
{
    static const WCHAR *const title[3] = { L"CPU", L"GPU", L"Fans" };
    int x0 = 150, x1 = 450, y0 = 94, y1 = 228, i, max, avg, have = g_grHave == g_grWhich * 100 + g_grSpan;
    WCHAR w[48], v[16];
    md_card();
    fb_round(20, 22, 52, 54, 9, g_pressed == PRESS_GRBACK ? NPC_PRESS : NPC_BUTTON);
    fb_img_c(36, 28, &np_i_left, NPC_WHITE);
    lk_text(64, 26, np_fh, title[g_grWhich], NPC_WHITE);
    lk_text(70 + lk_width(np_fh, title[g_grWhich]), 33, np_fm, g_grSpan == 10 ? L"last 10 minutes" : L"last 30 minutes", NPC_GREY);
    fb_round(334, 22, 456, 54, 9, NPC_BUTTON);
    for (i = 0; i < 2; i++) {
        int sx0 = 337 + i * 60, on = (i ? 30 : 10) == g_grSpan;
        if (on || g_pressed == PRESS_GRSPAN + i)
            fb_round(sx0, 25, sx0 + 56, 51, 7, on ? NPC_PRESS : NPC_SEL);
        lk_text_c(sx0 + 28, 31, on ? np_fb : np_fm, i ? L"30 min" : L"10 min", on ? NPC_WHITE : NPC_GREY);
    }
    for (i = 0; i < 3; i++)
        gr_sel_tile(i);
    fb_round(116, 62, 460, 254, 10, NPC_HBTILE);
    if (!have) {
        lk_text_c(288, 150, np_fm, GetTickCount() - g_grAsked < 5000 ? L"Asking the PC\x2026" :
                  L"Needs NaviLink PC 2.4 or newer", NPC_GREY);
        return;
    }
    /* the legend and the numbers */
    if (g_grWhich < 2) {
        fb_round(126, 75, 142, 78, 1, NPC_GRTEMP);
        lk_text(146, 69, np_fs, L"temperature", NPC_MSBODY);
        fb_round(226, 71, 236, 81, 2, NPC_GRLOAD);
        lk_text(240, 69, np_fs, L"load", NPC_MSBODY);
    } else {
        fb_round(126, 75, 142, 78, 1, NPC_GRFAN1);
        lk_text(146, 69, np_fs, L"CPU fan", NPC_MSBODY);
        fb_round(210, 75, 226, 78, 1, NPC_GRTEMP);
        lk_text(230, 69, np_fs, L"GPU fans", NPC_MSBODY);
    }
    if (gr_stats(0, &max, &avg)) {
        nl_wcpy(w, L"max ", 48);
        hb_wint(v, max);
        hb_wcat(w, v);
        hb_wcat(w, g_grWhich < 2 ? L"\xB0  avg " : L"  avg ");
        hb_wint(v, avg);
        hb_wcat(w, v);
        if (g_grWhich < 2)
            hb_wcat(w, L"\xB0");
        hb_text_r(452, 69, np_fs, w, NPC_WHITE);
    }
    /* the grid: four lines, the left axis */
    for (i = 0; i < 4; i++) {
        int y = y0 + i * (y1 - 1 - y0) / 3, x;
        for (x = x0; x < x1; x++)
            fb_blend(x, y, np_c(NPC_GRGRID), 16);
        hb_wint(v, g_grHi[0] - i * (g_grHi[0] - g_grLo[0]) / 3);
        if (g_grWhich < 2)
            hb_wcat(v, L"\xB0");
        hb_text_r(x0 - 4, y - 6, np_fs, v, NPC_DIM);
    }
    lk_text(x0, y1 + 4, np_fs, g_grSpan == 10 ? L"-10 min" : L"-30 min", NPC_DIM);
    hb_text_r(x1, y1 + 4, np_fs, L"now", NPC_DIM);
    if (g_grWhich < 2) {
        gr_line(1, x0, x1, y0, y1, NPC_GRLOAD, 1);
        gr_line(0, x0, x1, y0, y1, NPC_GRTEMP, 0);
    } else {
        gr_line(1, x0, x1, y0, y1, NPC_GRTEMP, 0);
        gr_line(0, x0, x1, y0, y1, NPC_GRFAN1, 0);
    }
}

static int gr_hit(int x, int y)
{
    int i;
    if (y < 58)
        return x < 60 ? PRESS_GRBACK : x >= 334 && x < 397 ? PRESS_GRSPAN : x >= 397 ? PRESS_GRSPAN + 1 : PRESS_NONE;
    if (x < 112)
        for (i = 0; i < 3; i++)
            if (y >= 58 + i * 66 && y < 126 + i * 66)
                return PRESS_GRSEL + i;
    return PRESS_NONE;
}

static void gr_up(int was)
{
    if (was == PRESS_GRBACK) {
        g_grOpen = 0;
        return;
    }
    if (was >= PRESS_GRSPAN && was <= PRESS_GRSPAN + 1)
        g_grSpan = was == PRESS_GRSPAN ? 10 : 30;
    else if (was >= PRESS_GRSEL && was <= PRESS_GRSEL + 2)
        g_grWhich = was - PRESS_GRSEL;
    gr_ask();
}

/* ---- 2.4: OBS: recording, stream, mic, scenes ------------------------------------------------- */

#define OB_SCENES   6
#define NPC_OBRED   NPC(0xF0, 0x47, 0x4F)
#define NPC_OBREDBG NPC(0x2A, 0x0F, 0x12)
#define NPC_OBREDTX NPC(0xFF, 0x9C, 0x9C)
#define NPC_OBAMBER NPC(0xF0, 0xB8, 0x6A)
#define NPC_OBAMBBG NPC(0x2B, 0x21, 0x10)
#define NPC_OBSCENE NPC(0x12, 0x20, 0x3A)
#define NPC_OBSCEN2 NPC(0x5B, 0x8F, 0xEA)
#define OB_HOLD_MS  800         /* going live (or off) needs a press this long */
static int      g_obSt = -1;    /* -1 not heard; 0 OBS not open; 1 password wanted or wrong; 2 connected; 3 off in OBS */
static int      g_obRec, g_obRecS, g_obLive, g_obLiveS, g_obMic = -1, g_obCur = -1, g_obN;
static DWORD    g_obTick;       /* when the seconds above were heard */
static char     g_obScene[OB_SCENES][24];

/* "V st rec recsecs live livesecs mic cur n|scene|scene..." */
static int ob_on_line(const char *p, const char *end)
{
    const char *bar = p, *t;
    int v[8], k = 0, n, i;
    while (bar < end && *bar != '|')
        bar++;
    while (k < 8 && (n = tok_next(&p, bar, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            return 0;
        k++;
    }
    if (k < 8 || v[0] < 0 || v[0] > 3 || v[7] < 0 || v[7] > 99 || v[2] < 0 || v[4] < 0)
        return 0;
    g_obSt = v[0];
    g_obRec = v[1] == 1;
    g_obRecS = v[2];
    g_obLive = v[3] == 1;
    g_obLiveS = v[4];
    g_obMic = v[5] < 0 ? -1 : v[5] == 1;
    g_obCur = v[6];
    g_obTick = GetTickCount();
    g_obN = 0;
    p = bar;
    for (i = 0; i < v[7] && p < end && g_obN < OB_SCENES; i++) {
        const char *q = ++p;
        while (p < end && *p != '|')
            p++;
        ms_copy(g_obScene[g_obN++], 24, q, p);
    }
    if (md_screen() == V_OBS)
        md_dirty();
    return 1;
}

/* "12:47", "1:02:03" */
static void ob_time(WCHAR *w, int s)
{
    int n = 0;
    if (s >= 3600) {
        n = hb_wint(w, s / 3600);
        w[n++] = L':';
        w[n++] = (WCHAR)(L'0' + s / 600 % 6);
    } else {
        n = hb_wint(w, s / 60);
    }
    if (s >= 3600)
        w[n++] = (WCHAR)(L'0' + s / 60 % 10);
    w[n++] = L':';
    w[n++] = (WCHAR)(L'0' + s % 60 / 10);
    w[n++] = (WCHAR)(L'0' + s % 10);
    w[n] = 0;
}

static int ob_secs(int base)
{
    return base + (int)((GetTickCount() - g_obTick) / 1000u);
}

/* one of the three big tiles: the picture is drawn by the caller */
static void ob_tile(int i, WORD bg, WORD edge, const WCHAR *big, const WCHAR *sub, WORD subCol)
{
    int x0 = 20 + i * 148, x1 = x0 + 140, y0 = 62, y1 = 170;
    if (edge != bg) {
        fb_round(x0, y0, x1, y1, 11, edge);
        fb_round(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 10, g_pressed == PRESS_OB + i ? NPC_PRESS : bg);
    } else {
        fb_round(x0, y0, x1, y1, 11, g_pressed == PRESS_OB + i ? NPC_PRESS : bg);
    }
    lk_text(x0 + 10, y0 + 62, np_fm, big, NPC_WHITE);
    lk_text(x0 + 10, y0 + 84, np_fs, sub, subCol);
}

static void md_draw_obs(void)
{
    WCHAR w[40], v[16];
    int i, on = g_obSt == 2;
    md_card();
    md_menu_button();
    lk_text(24, 26, np_fh, L"OBS", NPC_WHITE);
    if (on && (g_obRec || g_obLive)) {
        int x0 = 24 + lk_width(np_fh, L"OBS") + 14, pw;
        nl_wcpy(w, g_obRec ? L"REC " : L"LIVE ", 40);
        ob_time(v, ob_secs(g_obRec ? g_obRecS : g_obLiveS));
        hb_wcat(w, v);
        pw = lk_width(np_fb, w) + 30;
        fb_round(x0, 27, x0 + pw, 51, 12, NPC_OBREDBG);
        fb_disc(x0 + 13, 39, 4 * 16, NPC_OBRED);
        lk_text(x0 + 22, 31, np_fb, w, NPC_OBREDTX);
    }
    if (!on) {
        const WCHAR *a, *b;
        switch (g_obSt) {
        case 0:  a = L"OBS is not open";           b = L"Start OBS on the PC."; break;
        case 1:  a = L"OBS wants its password";    b = L"Copy it from OBS (WebSocket Server Settings) to NaviLink."; break;
        case 3:  a = L"OBS remote control is off"; b = L"OBS: Tools > WebSocket Server Settings > Enable."; break;
        default: a = g_mdHeard ? L"Needs NaviLink PC 2.4" : L"Waiting for the PC"; b = L""; break;
        }
        lk_text_c(240, 120, np_fm, a, NPC_WHITE);
        lk_text_c(240, 146, np_fs, b, NPC_GREY);
        return;
    }
    /* record */
    if (g_obRec) {
        ob_time(v, ob_secs(g_obRecS));
        nl_wcpy(w, v, 40);
        hb_wcat(w, L" - tap: stop");
        ob_tile(0, NPC_OBREDBG, NPC_OBRED, L"Recording", w, NPC_OBREDTX);
    } else {
        ob_tile(0, NPC_HBTILE, NPC_HBTILE, L"Record", L"tap: start", NPC_GREY);
    }
    fb_ring(42, 92, 14 * 16, 10 * 16, g_obRec ? NPC_OBRED : NPC_GREY, 0, 3600);
    fb_disc(42, 92, 6 * 16, g_obRec ? NPC_OBRED : NPC_GREY);
    /* stream */
    if (g_obLive) {
        ob_time(v, ob_secs(g_obLiveS));
        nl_wcpy(w, v, 40);
        hb_wcat(w, L" - hold: stop");
        ob_tile(1, NPC_OBREDBG, NPC_OBRED, L"Live", w, NPC_OBREDTX);
    } else {
        ob_tile(1, NPC_HBTILE, NPC_HBTILE, L"Not live", L"hold: go live", NPC_GREY);
    }
    fb_ring(190, 92, 14 * 16, 11 * 16, g_obLive ? NPC_OBRED : NPC_GREY, 2400, 3600 + 300);
    fb_ring(190, 92, 14 * 16, 11 * 16, g_obLive ? NPC_OBRED : NPC_GREY, 600, 1500);
    fb_disc(190, 92, 4 * 16, g_obLive ? NPC_OBRED : NPC_GREY);
    /* mic */
    if (g_obMic < 0)
        ob_tile(2, NPC_HBTILE, NPC_HBTILE, L"No mic", L"none in OBS", NPC_DIM);
    else if (g_obMic)
        ob_tile(2, NPC_OBAMBBG, NPC_OBAMBBG, L"Mic muted", L"tap: unmute", NPC_OBAMBER);
    else
        ob_tile(2, NPC_HBTILE, NPC_HBTILE, L"Mic on", L"tap: mute", NPC_GREY);
    fb_img(316, 74, g_obMic == 1 ? &np_i_micoff : &np_i_mic, g_obMic == 1 ? NPC_OBAMBER : NPC_GREY);
    /* scenes */
    lk_text(24, 178, np_fs, g_obN ? L"Scenes" : L"No scenes", NPC_GREY);
    for (i = 0; i < g_obN; i++) {
        int gap = 8, tw = (440 - (g_obN - 1) * gap) / g_obN, x0 = 20 + i * (tw + gap), x1 = x0 + tw;
        WORD bg = g_pressed == PRESS_OBSCENE + i ? NPC_PRESS : i == g_obCur ? NPC_OBSCENE : NPC_HBTILE;
        if (i == g_obCur) {
            fb_round(x0, 196, x1, 256, 10, NPC_OBSCEN2);
            fb_round(x0 + 2, 198, x1 - 2, 254, 9, bg);
        } else {
            fb_round(x0, 196, x1, 256, 10, bg);
        }
        hb_wascii(w, g_obScene[i], 24);
        hb_fit(w, i == g_obCur ? np_fb : np_fm, tw - 12);
        lk_text_c((x0 + x1) / 2, 216, i == g_obCur ? np_fb : np_fm, w, i == g_obCur ? NPC_WHITE : NPC_MSBODY);
    }
}

static int ob_hit(int x, int y)
{
    int i;
    if (g_obSt != 2)
        return PRESS_NONE;
    if (y >= 58 && y < 174) {
        for (i = 0; i < 3; i++)
            if (x >= 16 + i * 148 && x < 164 + i * 148)
                return i == 2 && g_obMic < 0 ? PRESS_NONE : PRESS_OB + i;
        return PRESS_NONE;
    }
    if (y >= 192 && y < 262 && g_obN > 0) {
        int gap = 8, tw = (440 - (g_obN - 1) * gap) / g_obN;
        for (i = 0; i < g_obN; i++) {
            int x0 = 20 + i * (tw + gap);
            if (x >= x0 - 4 && x < x0 + tw + 4)
                return PRESS_OBSCENE + i;
        }
    }
    return PRESS_NONE;
}

/* "C ob 0" record, "C ob 1" stream (after a hold), "C ob 2" mic, "C ob 3 <scene>" */
static void ob_up(int was)
{
    if (was == PRESS_OB + 1 && (int)(GetTickCount() - g_pressTick) < OB_HOLD_MS)
        return;                 /* going live (or off) needs a hold */
    if (was >= PRESS_OBSCENE)
        send_cmd2("C ob", 3, was - PRESS_OBSCENE, 0, 2);
    else
        send_cmd2("C ob", was - PRESS_OB, 0, 0, 1);
}

/* ---- 2.5: the Tarkov map (opened from the Game screen) --------------------------------------- */

/*
 * The PC draws the map (picture 'm', 256 x 256, 16 colours) with your place, the route through
 * your quests and the extracts, and the text beside it (slot 10). "J st zoom zmax age stops undo
 * auto|map|floor": st 0 off, 1 waiting for a raid, 2 no screenshot yet, 3 your place is shown;
 * age: seconds since the screenshot (-1 none); auto: open the map when a raid starts.
 */
#define TM_X0      8
#define TM_Y0      8
#define TM_PX      280          /* the panel beside the map */
#define NPC_TMBLUE NPC(0x2D, 0x6C, 0xDF)
#define NPC_TMCHIP NPC(0x0B, 0x0F, 0x14)

static int tm_on_line(const char *p, const char *end)
{
    const char *t, *bar = p;
    int v[12], k = 0, n, was = g_tmSt;
    while (bar < end && *bar != '|')
        bar++;
    while (k < 12 && (n = tok_next(&p, bar, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            return 0;
        k++;
    }
    if ((k != 7 && k != 12) || v[0] < 0 || v[0] > 3 || v[1] < 0 || v[2] < 0 || v[2] > 9 || v[4] < 0)
        return 0;
    if (k == 12) {
        g_tmX = v[7];
        g_tmY = v[8];
        g_tmDir = ((v[9] % 360) + 360) % 360;
        g_tmNx = v[10];
        g_tmNy = v[11];
    } else {
        g_tmX = g_tmY = g_tmNx = g_tmNy = -9999;
    }
    g_tmSt = v[0];
    g_tmZoom = v[1];
    g_tmZmax = v[2];
    g_tmAge = v[3];
    g_tmStops = v[4];
    g_tmUndo = v[5] == 1;
    g_tmTick = GetTickCount();
    g_tmName[0] = g_tmFloor[0] = 0;
    if (bar < end) {
        const char *a = bar + 1, *b = a;
        char tmp[40];
        while (b < end && *b != '|')
            b++;
        n = (int)(b - a) < (int)sizeof(tmp) - 1 ? (int)(b - a) : (int)sizeof(tmp) - 1;
        memcpy(tmp, a, (size_t)n);
        tmp[n] = 0;
        hb_wascii(g_tmName, tmp, 32);
        if (b < end) {
            a = b + 1;
            n = (int)(end - a) < (int)sizeof(tmp) - 1 ? (int)(end - a) : (int)sizeof(tmp) - 1;
            memcpy(tmp, a, (size_t)n);
            tmp[n] = 0;
            hb_wascii(g_tmFloor, tmp, 24);
        }
    }
    /* a raid starts while the Game screen is shown: the map opens by itself (if wanted) */
    if (v[6] == 1 && was <= 1 && was >= 0 && g_tmSt >= 2 && g_view == V_GAME && !g_menuOpen && !g_setupOpen) {
        g_tmOpen = 1;
        g_tmPick = 0;
    }
    if (md_screen() == V_TMAP || md_screen() == V_GAME)
        md_dirty();
    return 1;
}

/* "Z chosen n|P:name|S:name|B:name..." the extracts: P a PMC's, S a scav's, B both */
static int tm_on_extracts(const char *p, const char *end)
{
    const char *t, *bar = p;
    int v[2], k = 0, n, i;
    while (bar < end && *bar != '|')
        bar++;
    while (k < 2 && (n = tok_next(&p, bar, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            return 0;
        k++;
    }
    if (k != 2 || v[1] < 0 || v[1] > TM_EX_MAX - 1 || v[0] < 0 || v[0] > v[1])
        return 0;
    g_tmExN = 1;
    nl_wcpy(g_tmEx[0], L"The shortest way", 24);
    g_tmExSide[0] = 'R';
    for (i = 0; i < v[1] && bar < end; i++) {
        const char *a = bar + 1, *b = a;
        char tmp[30];
        while (b < end && *b != '|')
            b++;
        if (b - a < 3 || a[1] != ':')
            return 0;
        g_tmExSide[g_tmExN] = a[0];
        n = (int)(b - a - 2) < (int)sizeof(tmp) - 1 ? (int)(b - a - 2) : (int)sizeof(tmp) - 1;
        memcpy(tmp, a + 2, (size_t)n);
        tmp[n] = 0;
        hb_wascii(g_tmEx[g_tmExN], tmp, 23);
        g_tmExN++;
        bar = b;
    }
    g_tmExChosen = v[0];
    if (md_screen() == V_TMAP)
        md_dirty();
    return 1;
}

/* "F chosen n|name|name..." the maps; the list starts with "from the game" */
static int tm_on_maps(const char *p, const char *end)
{
    const char *t, *bar = p;
    int v[2], k = 0, n, i;
    while (bar < end && *bar != '|')
        bar++;
    while (k < 2 && (n = tok_next(&p, bar, &t)) > 0) {
        if (!parse_signed(t, n, &v[k]))
            return 0;
        k++;
    }
    if (k != 2 || v[1] < 0 || v[1] > TM_EX_MAX - 1 || v[0] < 0 || v[0] > v[1])
        return 0;
    g_tmMapN = 1;
    nl_wcpy(g_tmMap[0], L"From the game", 24);
    for (i = 0; i < v[1] && bar < end; i++) {
        const char *a = bar + 1, *b = a;
        char tmp[30];
        while (b < end && *b != '|')
            b++;
        n = (int)(b - a) < (int)sizeof(tmp) - 1 ? (int)(b - a) : (int)sizeof(tmp) - 1;
        memcpy(tmp, a, (size_t)n);
        tmp[n] = 0;
        hb_wascii(g_tmMap[g_tmMapN], tmp, 23);
        g_tmMapN++;
        bar = b;
    }
    g_tmMapChosen = v[0];
    if (md_screen() == V_TMAP)
        md_dirty();
    return 1;
}

/* sin of 0..90 degrees, x 1024 */
static const short g_sin1024[91] = {
    0, 18, 36, 54, 71, 89, 107, 125, 143, 160, 178, 195, 213, 230, 248, 265, 282, 299, 316, 333, 350, 367, 384,
    400, 416, 433, 449, 465, 481, 496, 512, 527, 543, 558, 573, 587, 602, 616, 630, 644, 658, 672, 685, 698, 711,
    724, 737, 749, 761, 773, 784, 796, 807, 818, 828, 839, 849, 859, 868, 878, 887, 896, 904, 912, 920, 928, 935,
    943, 949, 956, 962, 968, 974, 979, 984, 989, 994, 998, 1002, 1005, 1008, 1011, 1014, 1016, 1018, 1020, 1022,
    1023, 1023, 1024, 1024 };

static int tm_sin(int deg)
{
    deg = ((deg % 360) + 360) % 360;
    if (deg <= 90)
        return g_sin1024[deg];
    if (deg <= 180)
        return g_sin1024[180 - deg];
    if (deg <= 270)
        return -g_sin1024[deg - 180];
    return -g_sin1024[360 - deg];
}

/* a point of the map picture (x, y: its pixels), drawn only inside it */
static void tm_px(int x, int y, WORD c, unsigned a)
{
    if (x < 0 || y < 0 || x >= TM_SIZE || y >= TM_SIZE)
        return;
    if (a >= 16)
        fb_row(TM_Y0 + y)[TM_X0 + x] = c;
    else
        fb_blend(TM_X0 + x, TM_Y0 + y, c, a);
}

/* the way to the next objective: 2 pixels wide (the far end may be well off the picture) */
static void tm_line(int x0, int y0, int x1, int y1, WORD c)
{
    int dx = x1 > x0 ? x1 - x0 : x0 - x1, dy = y1 > y0 ? y1 - y0 : y0 - y1;
    int sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1, err = dx - dy, n = 0;
    while (n++ < 40000) {
        tm_px(x0, y0, c, 16);
        tm_px(x0 + 1, y0, c, 16);
        tm_px(x0, y0 + 1, c, 16);
        if ((x0 == x1 && y0 == y1) || ((x0 < -2 || x0 > TM_SIZE + 2 || y0 < -2 || y0 > TM_SIZE + 2) &&
                                        ((sx > 0 && x0 > TM_SIZE) || (sx < 0 && x0 < 0) ||
                                         (sy > 0 && y0 > TM_SIZE) || (sy < 0 && y0 < 0))))
            break;              /* there, or gone off the picture for good */
        {
            int e2 = 2 * err;
            if (e2 > -dy) {
                err -= dy;
                x0 += sx;
            }
            if (e2 < dx) {
                err += dx;
                y0 += sy;
            }
        }
    }
}

static void tm_disc(int cx, int cy, int r, WORD c)
{
    int x, y;
    for (y = -r; y <= r; y++)
        for (x = -r; x <= r; x++)
            if (x * x + y * y <= r * r + r / 2)
                tm_px(cx + x, cy + y, c, 16);
}

/* you: where you look (a cone, half see-through), the dot over it */
static void tm_you(void)
{
    int ux = tm_sin(g_tmDir), uy = -tm_sin(g_tmDir + 90), x, y;
    WORD white = np_c(NPC_WHITE), blue = np_c(NPC_TMBLUE), cone = np_c(NPC(0x8F, 0xB4, 0xF4));
    if (g_tmX < -40 || g_tmY < -40 || g_tmX > TM_SIZE + 40 || g_tmY > TM_SIZE + 40)
        return;
    for (y = -34; y <= 34; y++) {
        for (x = -34; x <= 34; x++) {
            long d2 = (long)x * x + (long)y * y;
            long long dot = (long long)x * ux + (long long)y * uy;
            if (d2 > 34 * 34 || d2 < 9 || dot <= 0)
                continue;
            /* within 25 degrees of the way you look: dot >= cos(25) |v| */
            if (dot * dot * 100 >= 82LL * d2 * 1024 * 1024)
                tm_px(g_tmX + x, g_tmY + y, cone, d2 > 26 * 26 ? 4u : 7u);
        }
    }
    tm_disc(g_tmX, g_tmY, 7, white);
    tm_disc(g_tmX, g_tmY, 5, blue);
}

/* the map picture, its left corners rounded like the card's */
static void tm_picture(void)
{
    int x, y;
    for (y = 0; y < TM_SIZE; y++) {
        WORD *row = fb_row(TM_Y0 + y) + TM_X0;
        const BYTE *src = g_tm + y * TM_SIZE;
        for (x = 0; x < TM_SIZE; x++)
            row[x] = g_tmPal[src[x] & 15];
    }
    for (y = 0; y < 18; y++) {
        for (x = 0; x < 18; x++) {
            unsigned a = 16u - np_corner(18, x, y);
            WORD c = np_c(NPC_IDLE);
            fb_blend(TM_X0 + x, TM_Y0 + y, c, a);
            fb_blend(TM_X0 + x, TM_Y0 + TM_SIZE - 1 - y, c, a);
        }
    }
}

static void tm_chip(int x0, int y0, int x1, int y1, int press, const WCHAR *label, int on)
{
    fb_round(x0, y0, x1, y1, 8, g_pressed == press ? NPC_PRESS : NPC_TMCHIP);
    lk_text_c((x0 + x1) / 2, (y0 + y1) / 2 - 9, np_fb, label, on ? NPC_WHITE : NPC_DIM);
}

/* the list of extracts: tap one, the route ends there */
static void tm_draw_pick(void)
{
    int i, maps = g_tmPick == 2, count = maps ? g_tmMapN : g_tmExN, chosen = maps ? g_tmMapChosen : g_tmExChosen;
    WCHAR w[24];
    md_card();
    tm_chip(16, 16, 92, 46, PRESS_TMPBACK, L"\x2190 Map", 1);
    lk_text(104, 22, np_fb, maps ? L"Which map are you on?" : L"Where to extract", NPC_WHITE);
    md_menu_button();
    for (i = 0; i < count; i++) {
        int x0 = 16 + (i % 3) * 150, y0 = 60 + (i / 3) * 34;
        WORD dot = maps ? (i ? NPC_GREY : NPC(0xF0, 0xB8, 0x6A)) :
                   g_tmExSide[i] == 'S' ? NPC(0xC4, 0x80, 0xEC) : g_tmExSide[i] == 'R' ? NPC(0xF0, 0xB8, 0x6A) :
                   NPC(0x4C, 0xC4, 0x7D);
        fb_round(x0, y0, x0 + 144, y0 + 30, 8, g_pressed == PRESS_TMPICK + i ? NPC_PRESS :
                 i == chosen ? NPC_TMBLUE : NPC_BUTTON);
        fb_round(x0 + 9, y0 + 11, x0 + 17, y0 + 19, 2, dot);
        nl_wcpy(w, maps ? g_tmMap[i] : g_tmEx[i], 24);
        hb_fit(w, np_fs, 118);
        lk_text(x0 + 23, y0 + 8, np_fs, w, NPC_WHITE);
    }
    if (maps) {
        lk_text(16, 239, np_fs, L"Until the next raid; then the game says again.", NPC_GREY);
        return;
    }
    /* what the colours mean */
    fb_round(20, 243, 28, 251, 2, NPC(0x4C, 0xC4, 0x7D));
    lk_text(34, 239, np_fs, L"PMC (and both)", NPC_GREY);
    fb_round(150, 243, 158, 251, 2, NPC(0xC4, 0x80, 0xEC));
    lk_text(164, 239, np_fs, L"Scav only", NPC_GREY);
}

static void md_draw_tmap(void)
{
    WCHAR w[80], v[16];
    md_card();
    if (g_tmPick) {
        tm_draw_pick();
        return;
    }
    if (g_tmHave && g_tmSt >= 1) {
        tm_picture();
        if (g_tmSt == 3 && g_tmX > -9999) {
            if (g_tmNx > -9999)
                tm_line(g_tmX, g_tmY, g_tmNx, g_tmNy, np_c(NPC(0xF0, 0xB8, 0x6A)));
            tm_you();
        }
    } else {
        const WCHAR *a = g_tmSt < 0 ? L"Needs NaviLink PC 2.5" : g_tmSt == 0 ? L"The map is off" :
                         g_tmSt == 1 ? L"Waiting for a raid" : L"Drawing the map\x2026";
        fb_round(TM_X0, TM_Y0, TM_X0 + TM_SIZE, TM_Y0 + TM_SIZE, 18, NPC_HOLE);
        lk_text_c(TM_X0 + TM_SIZE / 2, TM_Y0 + TM_SIZE / 2 - 10, np_fm, a, NPC_GREY);
    }
    /* over the map: back to the Game screen, zoom */
    tm_chip(16, 16, 92, 46, PRESS_TMBACK, L"\x2190 Game", 1);
    if (g_tmSt >= 1 && g_tmMapN > 1)
        tm_chip(TM_X0 + TM_SIZE - 66, 16, TM_X0 + TM_SIZE - 8, 46, PRESS_TMMAPS, L"Map", 1);
    if (g_tmSt >= 2) {
        tm_chip(TM_X0 + TM_SIZE - 76, TM_Y0 + TM_SIZE - 40, TM_X0 + TM_SIZE - 44, TM_Y0 + TM_SIZE - 8,
                PRESS_TMZOOM, L"-", g_tmZoom > 0);
        tm_chip(TM_X0 + TM_SIZE - 40, TM_Y0 + TM_SIZE - 40, TM_X0 + TM_SIZE - 8, TM_Y0 + TM_SIZE - 8,
                PRESS_TMZOOM + 1, L"+", g_tmZoom < g_tmZmax);
    }
    md_menu_button();
    /* beside it: the map, the floor and how old your place is */
    nl_wcpy(w, g_tmName[0] ? g_tmName : L"Tarkov map", 80);
    hb_fit(w, np_fb, 404 - TM_PX);
    lk_text(TM_PX, 20, np_fb, w, NPC_WHITE);
    w[0] = 0;
    if (g_tmFloor[0])
        nl_wcpy(w, g_tmFloor, 80);
    if (g_tmSt == 3 && g_tmAge >= 0) {
        int age = g_tmAge + (int)((GetTickCount() - g_tmTick) / 1000u);
        if (w[0])
            hb_wcat(w, L" \x00B7 ");
        hb_wcat(w, L"seen ");
        if (age < 120) {
            hb_wint(v, age);
            hb_wcat(w, v);
            hb_wcat(w, L" s ago");
        } else {
            hb_wint(v, age / 60);
            hb_wcat(w, v);
            hb_wcat(w, L" min ago");
        }
    }
    hb_fit(w, np_fs, 404 - TM_PX);
    lk_text(TM_PX, 42, np_fs, w, NPC_GREY);
    fb_slot(TM_PX + 2, 66, PS_TMAP, 0, g_psY2[PS_TMAP], g_psCol[PS_TMAP][0]);
    fb_slot(TM_PX + 2, 66 + g_psY2[PS_TMAP], PS_TMAP, g_psY2[PS_TMAP], g_psH[PS_TMAP], g_psCol[PS_TMAP][1]);
    /* the next objective done, or not after all; the extract */
    if (g_tmSt >= 2) {
        int done = g_tmSt == 3 && g_tmStops > 0;
        fb_round(TM_PX, 220, 346, 256, 10, g_pressed == PRESS_TMDONE ? NPC_PRESS : done ? NPC_TMBLUE : NPC_BUTTON);
        lk_text_c((TM_PX + 346) / 2, 228, np_fb, L"Done", done ? NPC_WHITE : NPC_DIM);
        fb_round(352, 220, 404, 256, 10, g_pressed == PRESS_TMUNDO ? NPC_PRESS : NPC_BUTTON);
        lk_text_c(378, 228, np_fb, L"Undo", g_tmUndo ? NPC_WHITE : NPC_DIM);
        fb_round(410, 220, 466, 256, 10, g_pressed == PRESS_TMEXT ? NPC_PRESS : NPC_BUTTON);
        lk_text_c(438, 229, np_fm, L"Extract", g_tmExN > 1 ? NPC_WHITE : NPC_DIM);
    }
}

static int tm_hit(int x, int y)
{
    if (g_tmPick) {
        int i, count = g_tmPick == 2 ? g_tmMapN : g_tmExN;
        if (x < 96 && y < 54)
            return PRESS_TMPBACK;
        for (i = 0; i < count; i++) {
            int x0 = 16 + (i % 3) * 150, y0 = 60 + (i / 3) * 34;
            if (x >= x0 - 3 && x < x0 + 147 && y >= y0 - 2 && y < y0 + 32)
                return PRESS_TMPICK + i;
        }
        return PRESS_NONE;
    }
    if (x < 96 && y < 54)
        return PRESS_TMBACK;
    if (g_tmSt >= 1 && g_tmMapN > 1 && y < 54 && x >= TM_X0 + TM_SIZE - 72 && x < TM_X0 + TM_SIZE)
        return PRESS_TMMAPS;
    if (g_tmSt >= 2 && y >= TM_Y0 + TM_SIZE - 46 && y < TM_Y0 + TM_SIZE && x >= TM_X0 + TM_SIZE - 80 &&
        x < TM_X0 + TM_SIZE)
        return PRESS_TMZOOM + (x >= TM_X0 + TM_SIZE - 42 ? 1 : 0);
    if (g_tmSt >= 2 && y >= 214) {
        if (x >= TM_PX - 4 && x < 349)
            return PRESS_TMDONE;
        if (x >= 349 && x < 407)
            return PRESS_TMUNDO;
        if (x >= 407 && x < 472)
            return PRESS_TMEXT;
    }
    return PRESS_NONE;
}

static void tm_up(int was)
{
    if (was == PRESS_TMOPEN) {
        g_tmOpen = 1;
        g_tmPick = 0;
    } else if (was == PRESS_TMBACK) {
        g_tmOpen = 0;
    } else if (was == PRESS_TMZOOM && g_tmZoom > 0) {
        send_cmd2("C tk", 0, 0, 0, 1);
    } else if (was == PRESS_TMZOOM + 1 && g_tmZoom < g_tmZmax) {
        send_cmd2("C tk", 1, 0, 0, 1);
    } else if (was == PRESS_TMEXT && g_tmExN > 1) {
        g_tmPick = 1;
    } else if (was == PRESS_TMMAPS && g_tmMapN > 1) {
        g_tmPick = 2;
    } else if (was == PRESS_TMPBACK) {
        g_tmPick = 0;
    } else if (g_tmPick == 1 && was >= PRESS_TMPICK && was < PRESS_TMPICK + g_tmExN) {
        g_tmExChosen = was - PRESS_TMPICK;
        g_tmPick = 0;
        send_cmd2("C tk", 4, g_tmExChosen, 0, 2);
    } else if (g_tmPick == 2 && was >= PRESS_TMPICK && was < PRESS_TMPICK + g_tmMapN) {
        g_tmMapChosen = was - PRESS_TMPICK;
        g_tmPick = 0;
        send_cmd2("C tk", 5, g_tmMapChosen, 0, 2);
    } else if (was == PRESS_TMDONE && g_tmSt == 3 && g_tmStops > 0) {
        send_cmd2("C tk", 2, 0, 0, 1);
        g_keysSent++;
    } else if (was == PRESS_TMUNDO && g_tmUndo) {
        send_cmd2("C tk", 3, 0, 0, 1);
    }
    md_dirty();
}

/* ---- 2.6, 2.7: Tasks: what runs on the PC, as Task Manager shows it --------------------------- */

/*
 * "K n|message|cpu used total list sort count|pid:flags:MB:cpu:processes:name|..." from the PC (only
 * while this screen is shown): the first n of a list, Apps (those with a window, each with all its
 * processes) or Background (every other process, by its file), sorted by memory or CPU; cpu in tenths of
 * a percent, the PC's and each one's; used/total the PC's memory in MB. flags f in front, h not
 * responding, x NaviLink may not end it, w part of Windows. "C ts 1 pid" ends one (held), "C ts 2 pid"
 * minimises it, "C ts 3 view" (list + 2 * sort) chooses what the PC sends.
 */
#define TS_MAX      15
#define TS_ROWS     5
#define TS_HOLD_MS  800
#define TS_Y0       94              /* the first row */
#define NPC_TSHUNG  NPC(0x4A, 0x1A, 0x1E)
static int   g_tsN = -1, g_tsPid[TS_MAX], g_tsMb[TS_MAX], g_tsCpu[TS_MAX], g_tsProcs[TS_MAX], g_tsPage, g_tsSel;
static int   g_tsPcCpu, g_tsUsed, g_tsTotal, g_tsList, g_tsSort, g_tsCount;
static int   g_tsWantList, g_tsWantSort;           /* what the chips say; the PC follows */
static char  g_tsFlags[TS_MAX][5];
static WCHAR g_tsName[TS_MAX][28], g_tsMsg[64];
static DWORD g_tsMsgAt, g_tsHintAt, g_tsAskedAt;

/* a number of up to 9 digits (process ids and MB go past parse_num's four) */
static int ts_num(const char *s, int len, int *out)
{
    int v = 0, i;
    if (len < 1 || len > 9)
        return 0;
    for (i = 0; i < len; i++) {
        if (s[i] < '0' || s[i] > '9')
            return 0;
        v = v * 10 + (s[i] - '0');
    }
    *out = v;
    return 1;
}

static int ts_flag(int i, char f)
{
    return strchr(g_tsFlags[i], f) != NULL;
}

static void ts_ask_view(void)
{
    g_tsAskedAt = GetTickCount();
    send_cmd2("C ts", 3, g_tsWantList + 2 * g_tsWantSort, 0, 2);
}

/* the next field up to sep (or the end); *p moves past it */
static int ts_field(const char **p, const char *end, char sep, int *out)
{
    const char *e = *p;
    while (e < end && *e != sep)
        e++;
    if (!ts_num(*p, (int)(e - *p), out))
        return 0;
    *p = e < end ? e + 1 : e;
    return 1;
}

static int ts_on_line(const char *p, const char *end)
{
    const char *bar = p, *a, *b;
    int n = 0, k = 0, i, d = 0, head[6];
    char tmp[70];
    WCHAR was[64];
    while (bar < end && *bar != '|')
        bar++;
    for (a = p; a < bar && *a == ' '; a++)
        ;
    for (; a < bar && *a >= '0' && *a <= '9' && d < 3; a++, d++)
        n = n * 10 + (*a - '0');
    if (!d || n > TS_MAX || bar >= end)
        return 0;
    /* the message */
    a = bar + 1;
    for (b = a; b < end && *b != '|'; b++)
        ;
    if (b >= end)
        return 0;
    i = (int)(b - a) < (int)sizeof(tmp) - 1 ? (int)(b - a) : (int)sizeof(tmp) - 1;
    memcpy(tmp, a, (size_t)i);
    tmp[i] = 0;
    /* the PC's CPU and memory, and which list this is */
    a = b + 1;
    for (b = a; b < end && *b != '|'; b++)
        ;
    for (i = 0; i < 6; i++)
        if (!ts_field(&a, b, ' ', &head[i]))
            return 0;
    if (a != b || head[3] > 1 || head[4] > 1)
        return 0;
    /* the list */
    while (k < n && b < end) {
        int v[5], f = 0, j;
        const char *c;
        a = b + 1;
        for (b = a; b < end && *b != '|'; b++)
            ;
        c = a;      /* pid:flags:MB:cpu:processes:name */
        for (j = 0; j < 5; j++) {
            const char *e = c;
            while (e < b && *e != ':')
                e++;
            if (e >= b)
                return 0;
            if (j == 1) {
                int m = (int)(e - c) < 4 ? (int)(e - c) : 4;
                memcpy(g_tsFlags[k], c, (size_t)m);
                g_tsFlags[k][m] = 0;
            } else if (!ts_num(c, (int)(e - c), &v[f++])) {
                return 0;
            }
            c = e + 1;
        }
        g_tsPid[k] = v[0];
        g_tsMb[k] = v[1];
        g_tsCpu[k] = v[2];
        g_tsProcs[k] = v[3];
        i = (int)(b - c) < (int)sizeof(tmp) - 1 ? (int)(b - c) : (int)sizeof(tmp) - 1;
        {
            char nm[70];
            memcpy(nm, c, (size_t)i);
            nm[i] = 0;
            hb_wascii(g_tsName[k], nm, 27);
        }
        k++;
    }
    if (k != n || b != end)
        return 0;
    /* all well: taken */
    nl_wcpy(was, g_tsMsg, 64);
    hb_wascii(g_tsMsg, tmp, 63);
    for (i = 0; was[i] && was[i] == g_tsMsg[i]; i++)
        ;
    if (was[i] != g_tsMsg[i] && g_tsMsg[0])
        g_tsMsgAt = GetTickCount();     /* a new message: shown for 10 s */
    g_tsPcCpu = head[0];
    g_tsUsed = head[1];
    g_tsTotal = head[2];
    g_tsList = head[3];
    g_tsSort = head[4];
    g_tsCount = head[5];
    /* the one chosen stays chosen (by its pid); gone: none */
    if (g_tsSel) {
        for (i = 0; i < k && g_tsPid[i] != g_tsSel; i++)
            ;
        if (i == k)
            g_tsSel = 0;
    }
    if (g_tsN >= 0 && (g_tsList != g_tsWantList || g_tsSort != g_tsWantSort) &&
        GetTickCount() - g_tsAskedAt > 2000u)
        ts_ask_view();                  /* the PC started again, or missed a tap: what the chips say */
    if (g_tsN < 0 && (g_tsWantList || g_tsWantSort))
        ts_ask_view();
    g_tsN = k;
    if (g_tsPage * TS_ROWS >= g_tsN)
        g_tsPage = 0;
    if (md_screen() == V_TASKS)
        md_dirty();
    return 1;
}

/* 512 MB, 6.1 GB */
static void ts_mem(WCHAR *w, int mb)
{
    WCHAR v[12];
    w[0] = 0;
    if (mb < 0)
        return;
    if (mb < 1024) {
        hb_wint(v, mb);
        hb_wcat(w, v);
        hb_wcat(w, L" MB");
    } else {
        hb_wint(v, mb / 1024);
        hb_wcat(w, v);
        hb_wcat(w, L".");
        hb_wint(v, (mb % 1024) * 10 / 1024);
        hb_wcat(w, v);
        hb_wcat(w, L" GB");
    }
}

/* 12.3% (tenths of a percent); 100% without tenths */
static void ts_pct(WCHAR *w, int tenths)
{
    WCHAR v[12];
    hb_wint(w, tenths / 10);
    if (tenths < 1000) {
        hb_wcat(w, L".");
        hb_wint(v, tenths % 10);
        hb_wcat(w, v);
    }
    hb_wcat(w, L"%");
}

static int ts_selected(void)
{
    int i;
    for (i = 0; i < g_tsN; i++)
        if (g_tsPid[i] == g_tsSel)
            return i;
    return -1;
}

static void ts_chip(int x0, int x1, int press, int on, const WCHAR *s)
{
    fb_round(x0, 60, x1, 86, 13, g_pressed == press ? NPC_PRESS : on ? NPC_BLUE : NPC_BUTTON);
    lk_text_c((x0 + x1) / 2, 65, np_fs, s, on ? NPC_WHITE : NPC_GREY);
}

static void md_draw_tasks(void)
{
    int i, pages = g_tsN > 0 ? (g_tsN + TS_ROWS - 1) / TS_ROWS : 1, sel = ts_selected();
    WCHAR w[80], v[24];
    DWORD now = GetTickCount();
    md_card();
    lk_text(24, 24, np_fh, L"Tasks", NPC_WHITE);
    md_menu_button();
    if (!g_connected || g_tsN < 0) {
        lk_text_c(240, 126, np_fm, !g_connected ? L"PC not connected" : L"Needs NaviLink PC 2.7", NPC_GREY);
        return;
    }
    /* the PC: its CPU and memory, or what the last button did */
    if (g_tsMsg[0] && now - g_tsMsgAt < 10000u) {
        nl_wcpy(w, g_tsMsg, 80);
        hb_fit(w, np_fs, 404 - 112);
        lk_text(112, 32, np_fs, w, NPC_WHITE);
    } else {
        nl_wcpy(w, L"CPU ", 80);
        hb_wint(v, (g_tsPcCpu + 5) / 10);
        hb_wcat(w, v);
        hb_wcat(w, L"%");
        lk_text(112, 32, np_fs, w, g_tsPcCpu >= 900 ? NPC_HOT : NPC_WHITE);
        nl_wcpy(w, L"Memory ", 80);
        ts_mem(v, g_tsUsed);
        hb_wcat(w, v);
        hb_wcat(w, L" of ");
        ts_mem(v, g_tsTotal);
        hb_wcat(w, v);
        lk_text(186, 32, np_fs, w, g_tsTotal > 0 && g_tsUsed * 10 >= g_tsTotal * 9 ? NPC_HOT : NPC_WHITE);
    }
    /* which list, how it is sorted, its pages */
    ts_chip(16, 72, PRESS_TSAPPS, g_tsWantList == 0, L"Apps");
    ts_chip(76, 172, PRESS_TSBG, g_tsWantList == 1, L"Background");
    ts_chip(184, 248, PRESS_TSBYMEM, g_tsWantSort == 0, L"Memory");
    ts_chip(252, 296, PRESS_TSBYCPU, g_tsWantSort == 1, L"CPU");
    if (pages > 1) {
        fb_round(336, 60, 376, 86, 8, g_pressed == PRESS_TSPREV ? NPC_PRESS : NPC_BUTTON);
        lk_text_c(356, 63, np_fb, L"\x2190", g_tsPage > 0 ? NPC_WHITE : NPC_DIM);
        hb_wint(w, g_tsPage + 1);
        hb_wcat(w, L"/");
        hb_wint(v, pages);
        hb_wcat(w, v);
        lk_text_c(400, 65, np_fs, w, NPC_GREY);
        fb_round(424, 60, 464, 86, 8, g_pressed == PRESS_TSNEXT ? NPC_PRESS : NPC_BUTTON);
        lk_text_c(444, 63, np_fb, L"\x2192", g_tsPage < pages - 1 ? NPC_WHITE : NPC_DIM);
    }
    if (g_tsList != g_tsWantList || g_tsSort != g_tsWantSort) {
        lk_text_c(156, 160, np_fs, L"Asking the PC...", NPC_GREY);
        return;
    }
    if (g_tsN == 0) {
        lk_text_c(156, 160, np_fs, g_tsList ? L"Nothing in the background" : L"No apps with a window", NPC_GREY);
        return;
    }
    /* the list: five a page */
    for (i = 0; i < TS_ROWS; i++) {
        int k = g_tsPage * TS_ROWS + i, y0 = TS_Y0 + i * 33, hung;
        WORD bg;
        if (k >= g_tsN)
            break;
        hung = ts_flag(k, 'h');
        bg = g_pressed == PRESS_TSROW + i ? NPC_PRESS : g_tsPid[k] == g_tsSel ? NPC_SEL : hung ? NPC_TSHUNG :
             NPC_HBTILE;
        fb_round(16, y0, 292, y0 + 30, 9, bg);
        if (g_tsPid[k] == g_tsSel)
            fb_round(16, y0 + 6, 19, y0 + 24, 1, NPC_BLUE);
        if (ts_flag(k, 'f'))
            fb_round(25, y0 + 12, 31, y0 + 18, 3, NPC_BLUE);       /* in front */
        nl_wcpy(w, g_tsName[k], 80);
        hb_fit(w, np_fb, 150);
        lk_text(36, y0 + 6, np_fb, w, ts_flag(k, 'x') || ts_flag(k, 'w') ? NPC_GREY : NPC_WHITE);
        if (hung) {
            fb_round(190, y0 + 7, 236, y0 + 23, 8, NPC_RED);
            lk_text_c(213, y0 + 7, np_fs, L"Stuck", NPC_WHITE);
        } else {
            ts_pct(w, g_tsCpu[k]);
            hb_text_r(236, y0 + 8, np_fs, w, g_tsCpu[k] >= 500 ? NPC_HOT : g_tsSort == 1 ? NPC_WHITE : NPC_GREY);
        }
        ts_mem(w, g_tsMb[k]);
        hb_text_r(284, y0 + 8, np_fs, w, g_tsSort == 0 ? NPC_WHITE : NPC_GREY);
    }
    /* beside it: the one chosen */
    fb_round(300, TS_Y0, 464, 256, 12, NPC_HBTILE);
    if (sel < 0) {
        lk_text(312, 104, np_fs, L"Tap one in the list.", NPC_GREY);
        lk_text(312, 128, np_fs, L"Stuck: Windows says", NPC_GREY);
        lk_text(312, 144, np_fs, L"it is not responding.", NPC_GREY);
        lk_text(312, 168, np_fs, g_tsList ? L"The whole list:" : L"Apps with a window:", NPC_GREY);
        hb_wint(w, g_tsCount);
        hb_wcat(w, g_tsList ? L" programs" : L" apps");
        lk_text(312, 184, np_fs, w, NPC_GREY);
        return;
    }
    nl_wcpy(w, g_tsName[sel], 80);
    hb_fit(w, np_fb, 144);
    lk_text(312, 100, np_fb, w, NPC_WHITE);
    lk_text(312, 122, np_fs, ts_flag(sel, 'h') ? L"Not responding" : ts_flag(sel, 'w') ? L"Part of Windows" :
            g_tsList ? L"In the background" : L"Running",
            ts_flag(sel, 'h') ? NPC_HOT : ts_flag(sel, 'w') ? NPC_GREY : NPC_GREEN);
    nl_wcpy(w, L"Memory ", 80);
    ts_mem(v, g_tsMb[sel]);
    hb_wcat(w, v[0] ? v : L"?");
    lk_text(312, 138, np_fs, w, NPC_GREY);
    nl_wcpy(w, L"CPU ", 80);
    ts_pct(v, g_tsCpu[sel]);
    hb_wcat(w, v);
    lk_text(312, 154, np_fs, w, NPC_GREY);
    if (now - g_tsHintAt < 2500u && !ts_flag(sel, 'x') && !ts_flag(sel, 'w')) {
        lk_text(312, 170, np_fs, L"Hold to end it", NPC_WHITE);
    } else if (ts_flag(sel, 'w')) {
        lk_text(312, 170, np_fs, L"Not ended from here", NPC_DIM);
    } else if (ts_flag(sel, 'x')) {
        lk_text(312, 170, np_fs, L"Needs administrator", NPC_DIM);
    } else if (g_tsProcs[sel] > 1) {
        hb_wint(w, g_tsProcs[sel]);
        hb_wcat(w, L" processes");
        lk_text(312, 170, np_fs, w, NPC_GREY);
    }
    if (!g_tsList) {
        fb_round(308, 190, 456, 216, 10, g_pressed == PRESS_TSMIN ? NPC_PRESS : NPC_SEL);
        lk_text_c(382, 194, np_fb, L"Minimise", NPC_WHITE);
    }
    i = ts_flag(sel, 'x') || ts_flag(sel, 'w');
    fb_round(308, 222, 456, 250, 10, i ? NPC_BUTTON : g_pressed == PRESS_TSEND ? NPC_RED : NPC_REDBTN);
    lk_text_c(382, 227, np_fb, L"End task", i ? NPC_DIM : NPC_WHITE);
}

static int ts_hit(int x, int y)
{
    int i, sel = ts_selected();
    if (y < 56)
        return PRESS_NONE;
    if (y < 90) {
        if (x >= 12 && x < 74)
            return PRESS_TSAPPS;
        if (x >= 74 && x < 178)
            return PRESS_TSBG;
        if (x >= 180 && x < 250)
            return PRESS_TSBYMEM;
        if (x >= 250 && x < 300)
            return PRESS_TSBYCPU;
        if (x >= 330 && x < 384)
            return PRESS_TSPREV;
        if (x >= 418)
            return PRESS_TSNEXT;
        return PRESS_NONE;
    }
    if (x < 296) {
        for (i = 0; i < TS_ROWS; i++) {
            int y0 = TS_Y0 + i * 33;
            if (g_tsPage * TS_ROWS + i < g_tsN && y >= y0 - 1 && y < y0 + 32)
                return PRESS_TSROW + i;
        }
        return PRESS_NONE;
    }
    if (sel >= 0 && !g_tsList && y >= 186 && y < 219)
        return PRESS_TSMIN;
    if (sel >= 0 && y >= 219)
        return PRESS_TSEND;
    return PRESS_NONE;
}

static void ts_up(int was)
{
    int sel = ts_selected(), pages = g_tsN > 0 ? (g_tsN + TS_ROWS - 1) / TS_ROWS : 1;
    if (was >= PRESS_TSROW && was < PRESS_TSROW + TS_ROWS) {
        int k = g_tsPage * TS_ROWS + (was - PRESS_TSROW);
        if (k < g_tsN)
            g_tsSel = g_tsPid[k] == g_tsSel ? 0 : g_tsPid[k];
    } else if (was == PRESS_TSPREV && g_tsPage > 0) {
        g_tsPage--;
    } else if (was == PRESS_TSNEXT && g_tsPage < pages - 1) {
        g_tsPage++;
    } else if (was >= PRESS_TSAPPS && was <= PRESS_TSBYCPU) {
        int list = was == PRESS_TSAPPS ? 0 : was == PRESS_TSBG ? 1 : g_tsWantList;
        int sort = was == PRESS_TSBYMEM ? 0 : was == PRESS_TSBYCPU ? 1 : g_tsWantSort;
        if (list != g_tsWantList || sort != g_tsWantSort) {
            g_tsWantList = list;
            g_tsWantSort = sort;
            g_tsPage = 0;
            g_tsSel = 0;
            ts_ask_view();
        }
    } else if (was == PRESS_TSMIN && sel >= 0 && !g_tsList) {
        send_cmd2("C ts", 2, g_tsPid[sel], 0, 2);
    } else if (was == PRESS_TSEND && sel >= 0 && !ts_flag(sel, 'x') && !ts_flag(sel, 'w')) {
        if ((int)(GetTickCount() - g_pressTick) < TS_HOLD_MS) {
            g_tsHintAt = GetTickCount();        /* ending needs a hold */
        } else {
            send_cmd2("C ts", 1, g_tsPid[sel], 0, 2);
            g_keysSent++;
        }
    }
    md_dirty();
}

static void md_compose(int screen)
{
    g_mdDirty = 0;
    switch (screen) {
    case V_MENU:
        md_draw_menu();
        break;
    case V_DISCORD:
        md_draw_discord();
        break;
    case V_MIXER:
        md_draw_mixer();
        break;
    case V_FOCUS:
        md_draw_focus();
        break;
    case V_CLOCK:
        md_draw_clock();
        break;
    case V_BUTTONS:
        md_draw_buttons();
        break;
    case V_POWER:
        md_draw_power();
        break;
    case V_HUB:
        md_draw_hub();
        break;
    case V_SETUP:
        md_draw_setup();
        break;
    case V_GAME:
        md_draw_game();
        break;
    case V_MSGS:
        md_draw_msgs();
        g_msgUnread = 0;
        break;
    case V_OBS:
        md_draw_obs();
        break;
    case V_TASKS:
        md_draw_tasks();
        break;
    case V_GRAPH:
        md_draw_graph();
        break;
    case V_LYRICS:
        md_draw_lyrics();
        break;
    case V_TMAP:
        md_draw_tmap();
        break;
    case V_LINK:
        lk_compose();
        break;
    }
    if (g_bnShown && screen != V_LINK)
        ms_draw_banner();
}

/* ---- touch -------------------------------------------------------------- */

static int md_hit(int screen, int x, int y)
{
    int i;
    if (screen == V_LINK)
        return lk_hit(x, y);
    if (screen == V_SETUP)
        return st_hit(x, y);
    if (g_bnShown && screen != V_LINK && screen != V_SETUP && y < 82)
        return PRESS_BANNER;
    if ((screen == V_HUB || screen == V_GAME) && g_hbPick >= 0)
        return hb_hit(x, y);
    if (screen == V_GRAPH)
        return gr_hit(x, y);            /* 2.4: no menu button there */
    if (screen == V_LYRICS && !(x >= 404 && y < 60))
        return ly_hit(x, y);
    if (screen != V_MENU && x >= 404 && y < 60)
        return PRESS_MENU;
    if (screen == V_TMAP)
        return tm_hit(x, y);
    if (screen == V_HUB)
        return hb_hit(x, y);
    if (screen == V_GAME)
        return gm_hit(x, y);
    if (screen == V_MSGS)
        return ms_hit(x, y);
    if (screen == V_OBS)
        return ob_hit(x, y);
    if (screen == V_TASKS)
        return ts_hit(x, y);
    if (screen == V_GRAPH)
        return gr_hit(x, y);
    switch (screen) {
    case V_MENU:
        return md_menu_hit(x, y);
    case V_BUTTONS:
        if (g_btPages > 1 && y < 64) {
            if (x >= 292 && x < 344)
                return PRESS_BTPREV;
            if (x >= 368 && x < 404)
                return PRESS_BTNEXT;
        }
        for (i = 0; i < g_btN; i++) {
            int x0 = bt_x(i), y0 = bt_y(i);
            if (x >= x0 - 4 && x < x0 + BT_W + 4 && y >= y0 - 4 && y < y0 + BT_H + 4)
                return PRESS_BT + i;
        }
        return PRESS_NONE;
    case V_POWER:
        for (i = 0; i < 4; i++) {
            int x0 = 24 + (i % 2) * 220, y0 = 68 + (i / 2) * 94;
            if (x >= x0 - 4 && x < x0 + 216 && y >= y0 - 4 && y < y0 + 90)
                return PRESS_PW + i;
        }
        return PRESS_NONE;
    case V_DISCORD:
        if (y >= 196)
            return PRESS_DC + (x < 166 ? 0 : x < 314 ? 1 : 2);
        return PRESS_NONE;
    case V_MIXER:
        if (g_psHave[PS_AOUT] && y < 64 && x >= 98 && x < 296)
            return PRESS_AOUT;
        if (g_mxPages > 1 && y < 64) {
            if (x >= 292 && x < 344)
                return PRESS_MXPREV;
            if (x >= 368 && x < 404)
                return PRESS_MXNEXT;
        }
        for (i = 0; i < g_mxN; i++) {
            int y0 = MX_Y(i);
            if (y < y0 - 2 || y >= y0 + 36)
                continue;
            if (x >= MX_X0 - 20 && x < MX_X1 + 30)
                return PRESS_MXROW + i;
            if (x >= 412)
                return PRESS_MXMUTE + i;
        }
        return PRESS_NONE;
    case V_FOCUS:
        if (x >= 258 && y < 64)
            return PRESS_FC + 3;
        if (x >= 258 && y >= 68 && y < 158)
            return PRESS_FC;
        if (x >= 258 && y >= 158)
            return PRESS_FC + (x < 360 ? 1 : 2);
        if (x < 250 && y >= 40)
            return PRESS_FC;        /* the ring: start / pause too */
        return PRESS_NONE;
    case V_CLOCK:
        if (g_view == V_MUSIC)
            return PRESS_BACK;      /* the idle clock: a tap brings the music back */
        return PRESS_NONE;
    }
    return PRESS_NONE;
}

static void mx_send(int row, int vol)
{
    g_mxSentVol = vol;
    g_mxSentAt = GetTickCount();
    send_cmd2("C mx", g_mxList, row, vol, 3);
}

static void mx_drag(int x)
{
    int vol = ((x - MX_X0) * 100 + (MX_X1 - MX_X0) / 2) / (MX_X1 - MX_X0);
    vol = vol < 0 ? 0 : vol > 100 ? 100 : vol;
    if (vol != g_mxDragVol) {
        g_mxDragVol = vol;
        md_dirty();
    }
}

static void md_save_view(void)
{
    char t[4];
    t[0] = (char)('0' + g_view);
    t[1] = '\r';
    t[2] = '\n';
    t[3] = 0;
    if (g_modePath[0])
        file_put(g_modePath, t);
}

static void md_open_view(int view)
{
    int i;
    g_menuOpen = 0;
    g_lyOpen = 0;               /* 2.4: from the menu: the screen itself, not its lyrics or graph */
    g_grOpen = 0;
    g_tmOpen = 0;
    g_tmPick = 0;
    if (g_view == V_MSGS && view != V_MSGS)
        for (i = 0; i < g_msgN; i++)
            g_msg[i].fresh = 0;
    if (view != g_view) {
        g_view = view;
        lg("mode: %d", view);
        md_save_view();
    }
    g_idleClock = 0;
    g_idleSince = GetTickCount();
    g_npDirty = NPD_ALL;
    md_dirty();
}

/* a finger came down on a button of a mode */
static void md_down(int hit, int x)
{
    if (hit >= PRESS_MXROW && hit < PRESS_MXROW + MX_ROWS) {
        g_mxDrag = hit - PRESS_MXROW;
        g_mxDragVol = g_mxVol[g_mxDrag];
        mx_drag(x);
        mx_send(g_mxDrag, g_mxDragVol);
    }
    md_dirty();
}

static void md_move(int x)
{
    if (g_mxDrag >= 0)
        mx_drag(x);
}

/* the finger was lifted; inside: still on the button it came down on */
static void md_up(HWND hwnd, int was, int inside)
{
    md_dirty();
    if (was >= PRESS_MXROW && was < PRESS_MXROW + MX_ROWS) {
        int row = was - PRESS_MXROW;
        if (g_mxDrag == row) {
            mx_send(row, g_mxDragVol);
            g_mxHold[row] = GetTickCount() + 1500;      /* until the PC has heard it */
            g_mxHoldVol[row] = g_mxDragVol;
        }
        g_mxDrag = -1;
        return;
    }
    if (!inside)
        return;
    if (was == PRESS_MENU) {
        md_menu_open();
        g_mxDrag = -1;
        g_hbPick = -1;
    } else if (was == PRESS_MCLOSE) {
        begin_exit(hwnd);
    } else if (was == PRESS_BANNER) {
        g_bnShown = 0;
        g_setupOpen = 0;
        md_open_view(V_MSGS);
    } else if (was >= PRESS_GMKEY && was < PRESS_GMKEY + 3) {
        send_key(BTN_PREV + (was - PRESS_GMKEY));
    } else if (was == PRESS_MSBAN || was == PRESS_MSGAME) {
        ms_toggle(was - PRESS_MSBAN);
    } else if (was == PRESS_MSETUP) {
        g_setupOpen = 1;
        g_setupSel = -1;
    } else if ((was >= PRESS_SLEFT && was <= PRESS_SDONE) || (was >= PRESS_STILE && was < PRESS_STILE + MENU_MODES)) {
        st_up(was);
    } else if (was >= PRESS_TSROW && was <= PRESS_TSBYCPU) {
        ts_up(was);
    } else if (was >= PRESS_OB && was < PRESS_OBSCENE + OB_SCENES) {
        ob_up(was);
    } else if (was == PRESS_HBGRAPH || was == PRESS_HBGRAPH + 1) {
        gr_open(was - PRESS_HBGRAPH);
    } else if (was >= PRESS_GRBACK && was <= PRESS_GRSPAN + 1) {
        gr_up(was);
    } else if (was == PRESS_LYOPEN) {
        ly_open();
    } else if (was == PRESS_LYBACK) {
        g_lyOpen = 0;
    } else if (was >= PRESS_TMOPEN && was < PRESS_TMPICK + TM_EX_MAX) {
        tm_up(was);
    } else if (was == PRESS_MPREV || was == PRESS_MNEXT) {
        int page = g_menuPage + (was == PRESS_MNEXT ? 1 : -1);
        if (page >= 0 && page < md_menu_pages())
            g_menuPage = page;
    } else if (was == PRESS_HBFAN || was == PRESS_HBFAN + 1) {
        hb_tap_fan(was - PRESS_HBFAN);
    } else if (was >= PRESS_HBPICK && was < PRESS_HBPICK + 3) {
        hb_pick(was - PRESS_HBPICK);
    } else if (was == PRESS_HBCANCEL) {
        g_hbPick = -1;
    } else if (was >= PRESS_TILE && was < PRESS_TILE + MENU_PER_PAGE) {
        int k = g_menuPage * MENU_PER_PAGE + (was - PRESS_TILE);
        if (k < g_menuN)
            md_open_view(g_menuList[k]);
    } else if (was >= PRESS_DC && was < PRESS_DC + 3) {
        static const char *const cmd[3] = { "C dc mute", "C dc deaf", "C dc leave" };
        if (g_dcSt >= 1 && (was != PRESS_DC + 2 || g_dcSt == 2)) {
            send_cmd2(cmd[was - PRESS_DC], 0, 0, 0, 0);
            g_keysSent++;
        }
    } else if (was >= PRESS_MXMUTE && was < PRESS_MXMUTE + MX_ROWS) {
        int row = was - PRESS_MXMUTE;
        if (row < g_mxN) {
            send_cmd2("C mm", g_mxList, row, 0, 2);
            g_mxMute[row] = !g_mxMute[row];         /* at once; the PC confirms */
        }
    } else if (was == PRESS_MXPREV || was == PRESS_MXNEXT) {
        int page = g_mxPage + (was == PRESS_MXNEXT ? 1 : -1);
        if (page >= 0 && page < g_mxPages)
            send_cmd2("C mp", g_mxList, page, 0, 2);
    } else if (was >= PRESS_BT && was < PRESS_BT + BT_N) {
        int i = was - PRESS_BT;
        if (i < g_btN) {
            send_cmd2("C bt", g_btPage, i, 0, 2);
            g_keysSent++;
            g_btFlash = i;
            g_btFlashUntil = GetTickCount() + 350;
        }
    } else if (was == PRESS_BTPREV || was == PRESS_BTNEXT) {
        int page = g_btPage + (was == PRESS_BTNEXT ? 1 : -1);
        if (page >= 0 && page < g_btPages)
            send_cmd2("C bp", page, 0, 0, 1);
    } else if (was >= PRESS_PW && was < PRESS_PW + 4) {
        int i = was - PRESS_PW;
        DWORD now = GetTickCount();
        if (g_pwMask > 0 && ((g_pwMask >> i) & 1)) {
            if (i == 0 || (g_pwArmed == i && (int)(g_pwArmedUntil - now) > 0)) {
                static const char *const cmd[4] = { "C pw lock", "C pw sleep", "C pw restart", "C pw shutdown" };
                send_cmd2(cmd[i], 0, 0, 0, 0);
                lg("power: %s sent to the PC", cmd[i] + 5);
                g_keysSent++;
                g_pwArmed = -1;
                g_pwSent = i;
                g_pwSentUntil = now + 2500;
            } else {
                g_pwArmed = i;
                g_pwArmedUntil = now + PW_CONFIRM_MS;
            }
        }
    } else if (was == PRESS_AOUT) {
        send_cmd2("C ao next", 0, 0, 0, 0);
        g_keysSent++;
    } else if (was == PRESS_FC) {
        fc_start_stop();
    } else if (was == PRESS_FC + 1) {
        fc_set_phase(g_fcPhase);
        lg("focus: reset");
    } else if (was == PRESS_FC + 2) {
        fc_next(0);
        lg("focus: skipped to phase %d", g_fcPhase);
    } else if (was == PRESS_FC + 3) {
        g_fcPreset ^= 1;
        g_fcRounds = 0;
        fc_set_phase(FC_FOCUS);
    } else if (was == PRESS_LKCLOCK) {
        md_open_view(V_CLOCK);
    } else if (was == PRESS_LKFOCUS) {
        md_open_view(V_FOCUS);
    } else if (was == PRESS_BACK) {
        g_idleClock = 0;
        g_idleSince = GetTickCount();
        g_npDirty = NPD_ALL;
    }
}

/* ---- every 50 ms -------------------------------------------------------- */

static void md_tick(void)
{
    DWORD now = GetTickCount();
    int screen;

    /* the focus timer */
    if (g_fcRun && (int)(now - g_fcEnd) >= 0) {
        fc_next(1);
        md_dirty();
    }

    /* the music mode: the clock while nothing plays */
    if (g_view == V_MUSIC && !g_menuOpen) {
        if (!g_connected || g_st.pl == 1 || g_pressed != PRESS_NONE) {
            g_idleSince = now;
            if (g_idleClock && g_connected) {
                g_idleClock = 0;
                g_npDirty = NPD_ALL;
                g_dirty = 1;
            }
        } else if (!g_idleClock && now - g_idleSince >= IDLE_MS) {
            g_idleClock = 1;
            md_dirty();
        }
    }

    screen = md_screen();

    /* 1.6: the link's screen moves; "Connected" gives way to the music */
    if (g_lkSplash && now - g_lkConnAt >= LK_SPLASH_MS) {
        g_lkSplash = 0;
        g_npDirty = NPD_ALL;
        md_dirty();
        screen = md_screen();
    }
    if (screen == V_LINK && now - g_lkFrame >= LK_FRAME_MS) {
        g_lkFrame = now;
        md_dirty();
    }

    /* screens with a clock or a running timer change every second */
    if (screen == V_CLOCK || screen == V_MENU || (screen == V_FOCUS && (g_fcRun || g_fcFlashUntil)) ||
        (screen == V_BUTTONS && !g_btHeard) || (screen == V_POWER && g_pwMask < 0) ||
        (screen == V_TMAP && g_tmSt == 3)) {
        DWORD sec = now / 1000u;
        if (sec != g_mdSecond) {
            g_mdSecond = sec;
            md_dirty();
        }
        if (g_fcFlashUntil && (int)(now - g_fcFlashUntil) >= 0)
            g_fcFlashUntil = 0;
    }

    /* 1.5: what lights up for a moment goes out again */
    if (g_btFlash >= 0 && (int)(now - g_btFlashUntil) >= 0) {
        g_btFlash = -1;
        if (screen == V_BUTTONS)
            md_dirty();
    }
    /* 2.3: the banner of a new message: when it may come, and for 6 seconds */
    if (g_bnPending && g_connected && ms_banner_may(screen)) {
        g_bnPending = 0;
        g_bnShown = 1;
        g_bnUntil = now + BN_MS;
        md_dirty();
    } else if (g_bnPending && screen == V_MSGS) {
        g_bnPending = 0;
    }
    if (g_bnShown && ((int)(now - g_bnUntil) >= 0 || screen == V_LINK || screen == V_MSGS)) {
        g_bnShown = 0;
        md_dirty();
    }
    /* 2.0: the hub's fans turn while a boost runs; the countdown ends by itself (2.3: also the Game screen) */
    if (screen == V_HUB || screen == V_GAME) {
        int i, run = 0;
        for (i = 0; i < 2; i++) {
            if (g_hbLen[i] && (int)(now - g_hbEnd[i]) >= 0) {
                g_hbLen[i] = 0;
                md_dirty();
            } else if (g_hbLen[i]) {
                run = 1;
            }
        }
        if (run && now - g_hbFrame >= HB_BOOST_MS) {
            g_hbFrame = now;
            md_dirty();
        }
        if (!g_hbHeard) {
            DWORD sec = now / 1000u;
            if (sec != g_mdSecond) {
                g_mdSecond = sec;
                md_dirty();
            }
        }
    }
    if (g_pwArmed >= 0 && (int)(now - g_pwArmedUntil) >= 0) {
        g_pwArmed = -1;
        if (screen == V_POWER)
            md_dirty();
    }
    if (g_pwSent >= 0 && (int)(now - g_pwSentUntil) >= 0) {
        g_pwSent = -1;
        if (screen == V_POWER)
            md_dirty();
    }

    /* the mixer: a slider that is held sends now and then */
    if (g_mxDrag >= 0 && g_mxDragVol != g_mxSentVol && now - g_mxSentAt >= 90)
        mx_send(g_mxDrag, g_mxDragVol);

    /* tell the PC which screen is shown (the mixer is only asked while it is);
     * for the moment of "Connected", the screen that comes after it */
    if (screen == V_LINK && g_connected)
        screen = (g_view == V_MUSIC && g_idleClock) ? V_CLOCK : g_view;
    if (screen == V_SETUP)
        screen = V_MENU;
    if (g_connected && g_mdHeard && !g_menuSent)
        menu_send();
    if (g_connected && screen != g_mdShown) {
        g_mdShown = screen;
        send_cmd2("M", screen < 0 || screen == V_LINK ? 0 : screen, 0, 0, 1);
    }

    /* the clock and the running timer keep the screen on while the cable is in */
    if (!g_connected) {
        int want = g_lastAc == 1 && (screen == V_CLOCK || (screen == V_FOCUS && g_fcRun));
        if (want && (!g_awakeAlone || now - g_lastAwakeAlone >= 10000)) {
            g_awakeAlone = 1;
            g_lastAwakeAlone = now;
            keep_awake(1);
        } else if (!want && g_awakeAlone) {
            g_awakeAlone = 0;
            keep_awake(0);
        }
    } else {
        g_awakeAlone = 0;
    }
}

/* at the start: the mode chosen last time */
static void md_init(void)
{
    int d = file_get_digit(g_modePath);
    if (d >= V_MUSIC && d < V_COUNT)
        g_view = d;
    menu_load();
    fc_set_phase(FC_FOCUS);
    g_idleSince = GetTickCount();
    g_pBeep = (NL_PFN_BEEP)nl_proc(g_coredll, L"MessageBeep");
    lg("mode: %d at the start", g_view);
}

/* the picture of a screen of NaviLink (not the plain one), in the frame buffer */
static void screen_compose(int screen)
{
    static int bnOnMusic;
    if (screen == V_MUSIC) {
        /* 2.3.1: the banner of a message over the Music screen too (it is drawn by np_compose, not
           md_compose); while it is there, and once after, the screen is drawn whole */
        if (g_bnShown || bnOnMusic)
            g_npWas = 0;
        np_compose();
        if (g_bnShown)
            ms_draw_banner();
        bnOnMusic = g_bnShown;
    } else {
        g_npWas = 0;            /* the now-playing screen is drawn whole next time */
        md_compose(screen);
    }
}

static void paint(HWND hwnd)
{
    PAINTSTRUCT ps;
    HDC hdc = BeginPaint(hwnd, &ps);
    int screen = screen_now();
    if (screen >= 0) {
        screen_compose(screen);
        if (!np_copy(hdc))
            np_off("the system did not copy the picture to the screen");
    }
    if (screen_now() < 0) {
        g_npWas = 0;
        if (g_memDC) {
            draw_scene(g_memDC);
            BitBlt(hdc, 0, 0, g_w, g_h, g_memDC, 0, 0, SRCCOPY);
        } else {
            draw_scene(hdc);
        }
    }
    EndPaint(hwnd, &ps);
}

/* ------------------------------------------------------------------ */
/* Touch                                                               */
/* ------------------------------------------------------------------ */

static int hit_test(int x, int y)
{
    int i, screen = screen_now();
    if (screen >= 0 && screen != V_MUSIC)
        return md_hit(screen, x, y);
    if (screen == V_MUSIC) {
        if (g_bnShown && y < 82)
            return PRESS_BANNER;            /* 2.3.1 */
        /* generous areas: a finger is wider than the symbols */
        if (x >= 404 && y < 68)
            return PRESS_MENU;
        if (x < 160 && y < 160)
            return PRESS_LYOPEN;        /* 2.4: the cover: the words of the song */
        if (y >= 96 && y < 172 && x >= 164 && x < 368)
            return x < 234 ? BTN_PREV : x < 298 ? BTN_PLAY : BTN_NEXT;
        if (y >= 176 && x >= 263)
            return x < 334 ? BTN_VDN : x < 404 ? BTN_MUTE : BTN_VUP;
        return PRESS_NONE;
    }
    if (x >= PX(416) && y < PY(42))
        return PRESS_EXIT;
    if (g_state != ST_RUNNING)
        return PRESS_NONE;
    if (g_npOn && x >= PX(356) && x < PX(416) && y < PY(42))
        return PRESS_MENU;      /* the waiting screen: the menu of the modes */
    if (!g_connected && g_usbOk && !g_errText[0]) {
        RECT r;
        usb_btn_rect(&r);
        if (x >= r.left - PX(6) && x < r.right + PX(6) && y >= r.top - PY(6) && y < r.bottom + PY(6))
            return PRESS_USB;
    }
    for (i = 0; i < BTN_COUNT; i++) {
        RECT r;
        btn_rect(i, &r);
        /* the gaps between the buttons belong to the nearer button */
        if (x >= r.left - PX(3) && x < r.right + PX(3) && y >= r.top - PY(3) && y < g_h)
            return i;
    }
    return PRESS_NONE;
}

static void send_key(int i)
{
    if (!g_connected) {
        set_flash(L"PC not connected", 1500);
        return;
    }
    if (port_write(g_btnCmd[i]))
        g_keysSent++;
    else
        set_flash(L"Not sent - the PC is not answering", 1500);
}

static void begin_exit(HWND hwnd);

/* The "Restart USB" button: start the link over, with the next method
 * if the current one was already used since the cable went in. */
static void usb_user_restart(void)
{
    WCHAR msg[40];

    lg("user: restart of the USB link asked for (cable %d, method %d, used %d)",
       g_lastAc, g_method, g_acKicked);
    if (g_lastAc != 1) {
        /* perhaps plugged in a moment ago: look again */
        int ac = power_ac(NULL, 1);
        if (ac != g_lastAc) {
            lg("power: external power now %d (was %d)", ac, g_lastAc);
            g_lastAc = ac;
            if (ac == 1) {
                g_acOnSince = GetTickCount();
                g_autoWait = NL_PLUG_WAIT;
                g_acKicked = 0;
                g_autoSkip = 0;
            }
        }
    }
    if (g_lastAc == 0) {
        set_flash(L"Plug in the USB cable first", 2500);
        return;
    }
    if (usb_taken_over()) {
        usb_yield();
        return;
    }
    if (g_acKicked)
        g_method = g_method % NL_METHODS + 1;
    apply_method("asked for on the screen");
    nl_wcpy(msg, L"USB restarted with method ", 40);
    nl_wcat_uint(msg, (DWORD)g_method, 40);
    set_flash(msg, 2500);
}

static void on_down(HWND hwnd, int x, int y)
{
    int hit;
    if (g_state != ST_RUNNING && g_state != ST_UNPLUG)
        return;
    hit = hit_test(x, y);
    if (hit == PRESS_NONE)
        return;
    g_pressed = hit;
    g_pressTick = GetTickCount();
    g_repeatTick = g_pressTick;
    g_dirty = 1;
    g_npDirty |= NPD_CLOSE | NPD_PLAYER | NPD_VOLUME;
    SetCapture(hwnd);
    if (hit >= 0 && hit < BTN_COUNT)
        send_key(hit);
    else if (hit >= PRESS_MENU)
        md_down(hit, x);
}

static void on_move(int x, int y)
{
    (void)y;
    if (g_pressed != PRESS_NONE)
        md_move(x);
}

static void on_up(HWND hwnd, int x, int y)
{
    int was = g_pressed;
    if (was == PRESS_NONE)
        return;
    g_pressed = PRESS_NONE;
    g_dirty = 1;
    g_npDirty |= NPD_CLOSE | NPD_PLAYER | NPD_VOLUME;
    ReleaseCapture();
    if (was >= PRESS_MENU && g_state == ST_RUNNING)
        md_up(hwnd, was, hit_test(x, y) == was);
    else if (was == PRESS_EXIT && (g_state == ST_RUNNING || g_state == ST_UNPLUG) &&
        hit_test(x, y) == PRESS_EXIT)
        begin_exit(hwnd);
    else if (was == PRESS_USB && g_state == ST_RUNNING && hit_test(x, y) == PRESS_USB)
        usb_user_restart();
}

/* ------------------------------------------------------------------ */
/* Periodic work                                                       */
/* ------------------------------------------------------------------ */

/* Once a second: power, port state, and whether the link must be started over. */
static void monitor(void)
{
    DWORD now = GetTickCount(), st = 0;
    int fresh, ac;

    /* Only a full power reading counts. It holds everything up for its
     * duration (a third of a second and more on a Navigon 40), so it is
     * done every other second when it is slow - sooner when the system's
     * own last reading, which costs nothing, says something new - and not
     * at all while the PC is sending: the cable is certainly in then. */
    fresh = (g_state == ST_UNPLUG) || (!g_connected && (int)(now - g_acNextFresh) >= 0);
    if (!fresh) {
        /* the system's own last reading costs nothing: looked at also
         * while the PC is heard, so that an unplugging is seen at once */
        int quick = power_ac(NULL, 0);
        if (quick != g_lastAc) {
            if (g_acQuickNotes < 6) {
                g_acQuickNotes++;
                lg("power: the quick reading says %d (the last full one said %d)", quick, g_lastAc);
            }
            fresh = 1;
        }
    }
    if (fresh) {
        ac = power_ac(NULL, 1);
        g_acCost = GetTickCount() - now;
        g_acNextFresh = GetTickCount() + (g_acCost < 25 ? 900u : 1900u);
    } else {
        ac = g_lastAc;
    }
    now = GetTickCount();
    if (g_settling && (int)(now - g_settleUntil) >= 0)
        g_settling = 0;
    if (ac != g_lastAc) {
        lg("power: external power now %d (was %d)", ac, g_lastAc);
        g_lastAc = ac;
        g_dirty = 1;
        g_fastWatch = 1;
        g_fastWatchUntil = now + 60000;
        if (ac == 0 && g_pcThisPlug) {
            /* what the Navigon's own software does next is written down
             * closely: on a Navigon this is when it may restart itself */
            g_pcThisPlug = 0;
            g_quickWatch = 1;
            g_quickWatchUntil = now + 15000;
            lg("power: the cable went out after a PC connection (PC heard now: %d); watching the "
               "Navigon's own programs closely for 15 s", g_connected);
            watch_all();
            g_lastWatch = GetTickCount();
        }
        if (ac == 1) {
            g_acOnSince = now;
            g_autoWait = NL_PLUG_WAIT;
            g_autoWhy = "the cable was plugged in";
            if (!g_settling) {
                g_acKicked = 0;
                g_autoSkip = 0;
            }
        }
    }
    /* The flag does not stay at 0 once the cable is seen to be out: the
     * Navigon's own software may look at it when the cable goes in again.
     * The restart after the next plugging-in sets it once more. */
    if (g_flagChanged && g_lastAc == 0 && !g_settling)
        flag_restore("the cable is out");
    if (g_flagBackPending && (int)(now - g_flagBackAt) >= 0) {
        flag_restore("a few seconds after the restart");
        g_flagWentBack = 1;
        g_flagWentBackAt = GetTickCount();
    }

    if (g_portOpen && g_pModemStatus && g_pModemStatus(g_port, &st) && st != g_lastModem) {
        lg("port: line state now 0x%02x (was 0x%02x)", st, g_lastModem);
        g_lastModem = st;
    }

    /* The cable went in a moment ago and the PC is not heard: start the
     * USB link over, which is what makes the PC notice the Navigon. */
    if (auto_pending_secs() > 0)
        g_dirty = 1;            /* the seconds are counted down on the screen */
    if (auto_pending_secs() == 0) {
        now = GetTickCount();
        if (usb_taken_over()) {
            usb_yield();
        } else if (g_autoN >= NL_AUTO_MAX && now - g_autoAt[0] < 120000u) {
            /* Five times in two minutes already. Should a restart ever
             * make the power reading flicker, this is what keeps the
             * program from restarting over and over; and this plugging-in
             * gets no late restart either, which could hit the PC in the
             * middle of setting the Navigon up. */
            g_autoSkip = 1;
            lg("usb: this would be restart number %d without a tap in two minutes (%s): left out; "
               "the button still works", NL_AUTO_MAX + 1, g_autoWhy);
            set_flash(L"Tap Restart USB", 4000);
        } else {
            if (g_autoN >= NL_AUTO_MAX) {
                int i;
                for (i = 1; i < NL_AUTO_MAX; i++)
                    g_autoAt[i - 1] = g_autoAt[i];
                g_autoN = NL_AUTO_MAX - 1;
            }
            g_autoAt[g_autoN++] = now;
            apply_method(g_autoWhy);
        }
    }

    /* what the rest of the system is doing: often for a minute after the
     * cable or the USB link changed, otherwise now and then */
    now = GetTickCount();
    if (g_fastWatch && (int)(now - g_fastWatchUntil) >= 0)
        g_fastWatch = 0;
    if (!g_quickWatch && now - g_lastWatch >= (g_fastWatch ? 900u : 5000u)) {
        g_lastWatch = now;
        watch_all();
    }
}

/* For 15 s after the cable went out following a PC connection: what the
 * rest of the system does, four times a second (see monitor). */
static void quick_watch(void)
{
    static DWORD gdAt;
    DWORD now = GetTickCount();
    if (now - gdAt >= 250u) {
        gdAt = now;
        gd_watch();
    }
    if (!g_quickWatch)
        return;
    if ((int)(now - g_quickWatchUntil) >= 0) {
        g_quickWatch = 0;
        lg("power: close watching ended");
        return;
    }
    if (now - g_lastWatch >= 240u) {
        g_lastWatch = now;
        watch_all();
    }
}

static void finish_exit(HWND hwnd);

#define NL_TIMER_ID 1

/* While a picture is arriving, the port is looked at every 10 ms instead
 * of every 50, so that the PC gets its answers quickly. */
static int g_fastPace;

static void set_pace(HWND hwnd, int fast)
{
    if (fast == g_fastPace)
        return;
    g_fastPace = fast;
    SetTimer(hwnd, NL_TIMER_ID, fast ? 10 : 50, NULL);
}

static void tick(HWND hwnd)
{
    DWORD now = GetTickCount();
    int connected;

    if (g_xfOn && (g_state != ST_RUNNING || now - g_xfLast > 3000)) {
        g_xfOn = 0;             /* the rest of that picture is not coming */
        if (g_state == ST_RUNNING)
            lg("link: a picture from the PC stopped half way (%d of %d lines)", g_xfCount, g_xfRows);
    }
    set_pace(hwnd, g_xfOn);

    if (g_state == ST_UNPLUG) {
        /* closing was asked for with the cable in: wait until it is out */
        quick_watch();
        if (now - g_lastMonitor >= 1000) {
            g_lastMonitor = now;
            monitor();
            if (g_lastAc == 1) {
                g_unplugSeen = 0;
            } else if (++g_unplugSeen >= 2) {
                lg("exit: the cable is out");
                finish_exit(hwnd);
                return;
            }
        }
        if (screen_now() == V_LINK && now - g_lkFrame >= LK_FRAME_MS) {
            g_lkFrame = now;            /* the plug moves */
            g_mdDirty = 1;
            g_dirty = 1;
        }
        if (g_dirty) {
            g_dirty = 0;
            InvalidateRect(hwnd, NULL, FALSE);
            UpdateWindow(hwnd);
        }
        return;
    }
    if (g_state != ST_RUNNING)
        return;

    if (g_portOpen) {
        port_poll();
        set_pace(hwnd, g_xfOn);
    } else if (g_openFast) {
        if (now - g_lastFastLook >= 250) {
            NL_COM c;
            g_lastFastLook = now;
            if (com_find_usb(&c)) {
                g_openFast = 0;
                try_open_port();
            } else if ((int)(now - g_openFastUntil) >= 0) {
                g_openFast = 0;
            }
        }
    } else if (now - g_lastOpenTry >= 2000) {
        link_retry();
    }

    now = GetTickCount();
    connected = g_haveRx && (now - g_lastRx) < 3500;
    if (connected != g_connected) {
        g_connected = connected;
        g_dirty = 1;
        lg("link: %s", connected ? "PC connected" : "PC no longer heard");
        if (connected) {
            g_lastHello = now - 60000;
            g_lastAwake = now - 60000;
            g_reswitches = 0;
            g_connSince = now;
            g_lkConnAt = now;
            g_lkSplash = 1;
            np_reset();
            if (g_lastAc != 1) {
                /* no power reading is needed to know this */
                lg("power: the PC is heard, so the cable is in (the reading said %d)", g_lastAc);
                g_lastAc = 1;
            }
            g_acKicked = 1;
            g_pcThisPlug = 1;
            if (g_method != g_methodSaved) {
                char t[4];
                t[0] = (char)('0' + g_method);
                t[1] = '\r';
                t[2] = '\n';
                t[3] = 0;
                if (file_put(g_methodPath, t))
                    g_methodSaved = g_method;
                lg("usb: method %d was in use when the PC connected%s", g_method,
                   g_methodSaved == g_method ? "; remembered for the next start" : "");
            }
        } else {
            keep_awake(0);
            if (g_method == 2 && g_flagWentBack && now - g_flagWentBackAt < 10000u) {
                /* the link came up with the flag at 0 and went away when
                 * the flag went back: the next method keeps it at 0 */
                lg("usb: the PC went silent right after the disk mode flag was put back; "
                   "method 3 is used from here on");
                g_method = 3;
            }
            g_flagWentBack = 0;
            /* 1.3.1: the USB link is NOT started over here any more.
             * Starting it over unloads the USB client for a moment, which
             * the Navigon's own software takes for the cable being pulled
             * after a PC connection - and it restarts the whole device for
             * that. With the cable still in, the PC program simply opens
             * the same port again when it comes back. A real unplugging
             * is seen by the power reading (see monitor). */
            lg("link: the USB link is left as it is; the PC can come back on the same port");
        }
    }

    if (g_connected) {
        if (now - g_lastHello >= 5000) {
            g_lastHello = now;
            send_hello();
        }
        if (!g_pcMedia && !g_pcOld && now - g_connSince >= 4000) {
            /* an older PC program: it sends the values but no cover or text */
            g_pcOld = 1;
            g_npDirty |= NPD_TEXT;
            g_dirty = 1;
            lg("link: the PC program sends no track information (older than 1.2?)");
        }
        if (now - g_lastAwake >= 10000) {
            g_lastAwake = now;
            keep_awake(1);
        }
        /* holding a volume button repeats it */
        if ((g_pressed == BTN_VDN || g_pressed == BTN_VUP) &&
            now - g_pressTick >= 450 && now - g_repeatTick >= 150) {
            g_repeatTick = now;
            send_key(g_pressed);
        }
    }

    if (now - g_lastMonitor >= 1000) {
        g_lastMonitor = now;
        monitor();
    }
    quick_watch();

    now = GetTickCount();
    if (g_flashOn && (int)(now - g_flashUntil) >= 0) {
        g_flashOn = 0;
        g_dirty = 1;
    }

    if (g_npOn)
        md_tick();

    if (g_dirty) {
        g_dirty = 0;
        InvalidateRect(hwnd, NULL, FALSE);
        UpdateWindow(hwnd);
    }
}

static void finish_exit(HWND hwnd)
{
    g_state = ST_CLOSING;
    InvalidateRect(hwnd, NULL, FALSE);
    UpdateWindow(hwnd);
    link_stop();
    g_hwnd = NULL;
    DestroyWindow(hwnd);
}

/*
 * The X was tapped. With the cable in, the normal USB client is not put
 * back at once: loading it makes the Navigon a drive for the PC straight
 * away. The program asks for the cable to be unplugged first, which is
 * the tidy way; a second tap on the X closes it right away all the same.
 */
static void begin_exit(HWND hwnd)
{
    int ac;

    if (g_state == ST_CLOSING)
        return;
    if (g_state == ST_UNPLUG) {
        lg("exit: closing with the cable in, as asked");
        finish_exit(hwnd);
        return;
    }
    lg("exit requested");
    flag_restore("closing");
    ac = power_ac(NULL, 1);
    if (ac != g_lastAc) {
        lg("power: external power now %d (was %d)", ac, g_lastAc);
        g_lastAc = ac;
    }
    if (g_usbOk && ac == 1) {
        lg("exit: the cable is in; waiting for it to be unplugged");
        port_close();
        keep_awake(0);
        g_connected = 0;
        g_haveRx = 0;
        g_unplugSeen = 0;
        g_state = ST_UNPLUG;
        g_dirty = 0;
        InvalidateRect(hwnd, NULL, FALSE);
        UpdateWindow(hwnd);
        return;
    }
    finish_exit(hwnd);
}

/* ------------------------------------------------------------------ */
/* Window                                                              */
/* ------------------------------------------------------------------ */

static LRESULT CALLBACK wnd_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    switch (msg) {
    case WM_PAINT:
        paint(hwnd);
        return 0;
    case WM_ERASEBKGND:
        return 1;
    case WM_LBUTTONDOWN:
        on_down(hwnd, (int)(short)LOWORD(lp), (int)(short)HIWORD(lp));
        return 0;
    case WM_LBUTTONUP:
        on_up(hwnd, (int)(short)LOWORD(lp), (int)(short)HIWORD(lp));
        return 0;
    case WM_MOUSEMOVE:
        on_move((int)(short)LOWORD(lp), (int)(short)HIWORD(lp));
        return 0;
    case WM_TIMER:
        if (wp == NL_TIMER_ID) {
            /* the program that started us may pull itself to the front
             * again during the first seconds */
            if (g_state == ST_RUNNING && GetTickCount() - g_startTick < 3000)
                SetForegroundWindow(hwnd);
            tick(hwnd);
        }
        return 0;
    case WM_CLOSE:
        begin_exit(hwnd);
        return 0;
    case WM_DESTROY:
        link_stop();
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static HFONT make_font(int height, int weight, const WCHAR *face, int smooth)
{
    LOGFONTW lf;
    nl_zero(&lf, sizeof(lf));
    lf.lfHeight = height;
    lf.lfWeight = weight;
    lf.lfCharSet = DEFAULT_CHARSET;
    lf.lfQuality = (BYTE)(smooth ? ANTIALIASED_QUALITY : DEFAULT_QUALITY);
    nl_wcpy(lf.lfFaceName, face, 32);
    return CreateFontIndirectW(&lf);
}

static void load_dynamic(void)
{
    g_coredll = LoadLibraryW(L"coredll.dll");
    g_pFindFirstDevice = (NL_PFN_FINDFIRSTDEVICE)nl_proc(g_coredll, L"FindFirstDevice");
    g_pFindNextDevice  = (NL_PFN_FINDNEXTDEVICE)nl_proc(g_coredll, L"FindNextDevice");
    g_pPowerStatus     = (NL_PFN_POWERSTATUS)nl_proc(g_coredll, L"GetSystemPowerStatusEx");
    g_pIdleReset       = (NL_PFN_IDLERESET)nl_proc(g_coredll, L"SystemIdleTimerReset");
    g_pSetPowerReq     = (NL_PFN_SETPOWERREQ)nl_proc(g_coredll, L"SetPowerRequirement");
    g_pRelPowerReq     = (NL_PFN_RELPOWERREQ)nl_proc(g_coredll, L"ReleasePowerRequirement");
    g_pGetCommState    = (NL_PFN_GETCOMMSTATE)nl_proc(g_coredll, L"GetCommState");
    g_pSetCommState    = (NL_PFN_SETCOMMSTATE)nl_proc(g_coredll, L"SetCommState");
    g_pSetCommTimeouts = (NL_PFN_SETCOMMTIMEOUTS)nl_proc(g_coredll, L"SetCommTimeouts");
    g_pPurgeComm       = (NL_PFN_PURGECOMM)nl_proc(g_coredll, L"PurgeComm");
    g_pModemStatus     = (NL_PFN_MODEMSTATUS)nl_proc(g_coredll, L"GetCommModemStatus");
    g_pEscapeComm      = (NL_PFN_ESCAPECOMM)nl_proc(g_coredll, L"EscapeCommFunction");
    g_pOpenEvent       = (NL_PFN_OPENEVENT)nl_proc(g_coredll, L"OpenEventW");
    g_pLoadLibEx       = (NL_PFN_LOADLIBEX)nl_proc(g_coredll, L"LoadLibraryExW");
    g_pFreeLib         = (NL_PFN_FREELIB)nl_proc(g_coredll, L"FreeLibrary");
    g_pReadMem         = (NL_PFN_READMEM)nl_proc(g_coredll, L"ReadProcessMemory");
    g_pSetDevPower     = (NL_PFN_SETDEVPOWER)nl_proc(g_coredll, L"SetDevicePower");
    g_pGetFront        = (NL_PFN_GETFRONT)nl_proc(g_coredll, L"GetForegroundWindow");
    g_pGetClass        = (NL_PFN_GETCLASS)nl_proc(g_coredll, L"GetClassNameW");
    g_pGetText         = (NL_PFN_GETCLASS)nl_proc(g_coredll, L"GetWindowTextW");
    g_pDiskFree        = (NL_PFN_DISKFREE)nl_proc(g_coredll, L"GetDiskFreeSpaceExW");
    g_pDibSection      = (NL_PFN_DIBSECTION)nl_proc(g_coredll, L"CreateDIBSection");
    g_pGetPixel        = (NL_PFN_GETPIXEL)nl_proc(g_coredll, L"GetPixel");
    g_pSetDib          = (NL_PFN_SETDIB)nl_proc(g_coredll, L"SetDIBitsToDevice");
    g_pStretchDib      = (NL_PFN_STRETCHDIB)nl_proc(g_coredll, L"StretchDIBits");
    g_pCreateThread    = (NL_PFN_CREATETHREAD)nl_proc(g_coredll, L"CreateThread");
    g_pWaitMulti       = (NL_PFN_WAITMULTI)nl_proc(g_coredll, L"WaitForMultipleObjects");
    g_pWaitOne         = (NL_PFN_WAITONE)nl_proc(g_coredll, L"WaitForSingleObject");
    g_pThreadPrio      = (NL_PFN_THREADPRIO)nl_proc(g_coredll, L"CeSetThreadPriority");
    g_pOpenProcess     = (NL_PFN_OPENPROCESS)nl_proc(g_coredll, L"OpenProcess");
    if (GetFileAttributesW(L"\\Windows\\toolhelp.dll") != 0xFFFFFFFFu) {
        HINSTANCE hTh = LoadLibraryW(L"\\Windows\\toolhelp.dll");
        g_pSnapshot  = (NL_PFN_SNAPSHOT)nl_proc(hTh, L"CreateToolhelp32Snapshot");
        g_pProcFirst = (NL_PFN_PROCESSWALK)nl_proc(hTh, L"Process32First");
        g_pProcNext  = (NL_PFN_PROCESSWALK)nl_proc(hTh, L"Process32Next");
        g_pCloseSnap = (NL_PFN_CLOSESNAP)nl_proc(hTh, L"CloseToolhelp32Snapshot");
        g_pModFirst  = (NL_PFN_MODULEWALK)nl_proc(hTh, L"Module32First");
        g_pModNext   = (NL_PFN_MODULEWALK)nl_proc(hTh, L"Module32Next");
    }
    if (!g_pFindFirstDevice || !g_pFindNextDevice)
        g_pFindFirstDevice = NULL;
    /* a power requirement is only made when it can be given back */
    if (!g_pSetPowerReq || !g_pRelPowerReq)
        g_pSetPowerReq = NULL;
}

static int app_main(HINSTANCE hInst)
{
    WNDCLASSW wc;
    HWND hwnd;
    MSG msg;
    HDC hdc;

    /* already running: show that copy and leave */
    hwnd = FindWindowW(L"NaviLinkWindow", NULL);
    if (hwnd) {
        SetForegroundWindow(hwnd);
        return 0;
    }

    g_t0 = GetTickCount();
    g_startTick = g_t0;
    load_dynamic();
    find_exe_dir();
    log_open();

    g_w = GetSystemMetrics(SM_CXSCREEN);
    g_h = GetSystemMetrics(SM_CYSCREEN);
    if (g_w < 200 || g_w > 2000)
        g_w = 480;
    if (g_h < 120 || g_h > 2000)
        g_h = 272;

    nl_zero(&wc, sizeof(wc));
    wc.lpfnWndProc = wnd_proc;
    wc.hInstance = hInst;
    wc.lpszClassName = L"NaviLinkWindow";
    RegisterClassW(&wc);

    hwnd = CreateWindowExW(WS_EX_TOPMOST, L"NaviLinkWindow", L"NaviLink",
                           WS_POPUP | WS_VISIBLE, 0, 0, g_w, g_h,
                           NULL, NULL, hInst, NULL);
    if (!hwnd) {
        lg("window: cannot create, error %u", GetLastError());
        wr_close(&g_log);
        return 1;
    }
    g_hwnd = hwnd;

    /* no smoothing is asked for: plain text drawing is what every display
     * driver can do; the device's own setting still applies */
    g_fBig = make_font(PF(58), 700, L"Arial", 0);
    g_fMid = make_font(PF(22), 700, L"Arial", 0);
    g_fSmall = make_font(PF(16), 400, L"Tahoma", 0);

    /* off-screen picture, so that the screen never shows a half drawn state */
    hdc = GetDC(hwnd);
    if (hdc) {
        g_memDC = CreateCompatibleDC(hdc);
        if (g_memDC) {
            g_memBmp = CreateCompatibleBitmap(hdc, g_w, g_h);
            if (g_memBmp) {
                g_memOldBmp = SelectObject(g_memDC, g_memBmp);
            } else {
                DeleteDC(g_memDC);
                g_memDC = NULL;
            }
        }
        ReleaseDC(hwnd, hdc);
    }
    if (!g_memDC)
        lg("window: no off-screen picture, drawing directly");
    np_init(hwnd);
    md_init();

    ShowWindow(hwnd, SW_SHOW);
    SetForegroundWindow(hwnd);
    UpdateWindow(hwnd);

    link_start();
    g_state = ST_RUNNING;
    g_startTick = GetTickCount();
    g_lastOpenTry = g_startTick;
    g_dirty = 0;
    InvalidateRect(hwnd, NULL, FALSE);
    UpdateWindow(hwnd);
    SetTimer(hwnd, NL_TIMER_ID, 50, NULL);

    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    link_stop();
    np_done();
    if (g_memDC) {
        if (g_memOldBmp)
            SelectObject(g_memDC, g_memOldBmp);
        DeleteDC(g_memDC);
    }
    if (g_memBmp)
        DeleteObject(g_memBmp);
    if (g_fBig)
        DeleteObject(g_fBig);
    if (g_fMid)
        DeleteObject(g_fMid);
    if (g_fSmall)
        DeleteObject(g_fSmall);
    return 0;
}

#ifndef NL_MOCK

/*
 * Process entry point. Windows CE calls it with the WinMain arguments.
 * It must not return: the process is ended explicitly.
 */
void WINAPI WinMainCRTStartup(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR cmdLine, int show);
void WINAPI WinMainCRTStartup(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR cmdLine, int show)
{
    int rc;
    (void)hPrev;
    (void)cmdLine;
    (void)show;
    rc = app_main(hInst);
    TerminateProcess(GetCurrentProcess(), (UINT)rc);
    for (;;)
        Sleep(1000);
}

#else

int nl_mock_main(void);
int nl_mock_main(void)
{
    return app_main(NULL);
}

#endif
