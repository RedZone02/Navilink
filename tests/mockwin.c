/* The functions of mockwin.h: files go to a folder, the port to buffers. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <unistd.h>
#include <errno.h>
#include "mockwin.h"

DWORD mock_tick = 100000;
char mock_dir[512] = "/tmp/navilink-mock";
SYSTEMTIME mock_time = { 2026, 11, 3, 18, 14, 5, 30, 0 };

/* the serial port: what the program wrote, and what it will read */
char mock_tx[1 << 20];
int mock_txn;
char mock_rx[1 << 20];
int mock_rxn, mock_rxpos;

#define PORT_HANDLE ((HANDLE)(long)0x7001)

/* in the simulator the port is a real file (a pseudo terminal), not the buffers */
int mock_port_fd = -1;
char mock_rxlog[1 << 23];      /* what was read from the port, as text (2.4: 8 MB, more is sent) */
int mock_rxlogn;

static void to_path(LPCWSTR w, char *out, int cap)
{
    /* the last part of the name, in the mock folder */
    const WCHAR *base = w;
    int n, i;
    for (i = 0; w[i]; i++)
        if (w[i] == '\\')
            base = w + i + 1;
    n = snprintf(out, (size_t)cap, "%s/", mock_dir);
    for (i = 0; base[i] && n < cap - 1; i++)
        out[n++] = (char)base[i];
    out[n] = 0;
}

__attribute__((weak)) DWORD GetTickCount(void) { return mock_tick; }
DWORD GetLastError(void) { return 5; }
__attribute__((weak)) void Sleep(DWORD ms) { mock_tick += ms; }

HANDLE CreateFileW(LPCWSTR name, DWORD acc, DWORD share, void *sa, DWORD disp, DWORD fl, HANDLE t)
{
    char path[600];
    const char *mode;
    FILE *f;
    (void)share; (void)sa; (void)fl; (void)t;
    if (name[0] == 'C' && name[1] == 'O' && name[2] == 'M')
        return PORT_HANDLE;
    to_path(name, path, sizeof(path));
    if (disp == CREATE_ALWAYS)
        mode = "w+b";
    else if (disp == OPEN_ALWAYS)
        mode = (acc & GENERIC_WRITE) ? "a+b" : "rb";
    else
        mode = (acc & GENERIC_WRITE) ? "r+b" : "rb";
    f = fopen(path, mode);
    if (!f && disp == OPEN_ALWAYS)
        f = fopen(path, "w+b");
    return f ? (HANDLE)f : INVALID_HANDLE_VALUE;
}

BOOL ReadFile(HANDLE h, void *buf, DWORD n, DWORD *got, void *ov)
{
    (void)ov;
    if (h == PORT_HANDLE && mock_port_fd >= 0) {
        long k = read(mock_port_fd, buf, n);
        *got = k > 0 ? (DWORD)k : 0;
        if (k > 0) {
            if (mock_rxlogn + k + 1 >= (long)sizeof(mock_rxlog))
                mock_rxlogn = 0;
            memcpy(mock_rxlog + mock_rxlogn, buf, (size_t)k);
            mock_rxlogn += (int)k;
            mock_rxlog[mock_rxlogn] = 0;
        }
        return k >= 0 || errno == EAGAIN || errno == EWOULDBLOCK || errno == EIO;
    }
    if (h == PORT_HANDLE) {
        DWORD k = (DWORD)(mock_rxn - mock_rxpos);
        if (k > n)
            k = n;
        memcpy(buf, mock_rx + mock_rxpos, k);
        mock_rxpos += (int)k;
        *got = k;
        return TRUE;
    }
    *got = (DWORD)fread(buf, 1, n, (FILE *)h);
    return TRUE;
}

BOOL WriteFile(HANDLE h, const void *buf, DWORD n, DWORD *put, void *ov)
{
    (void)ov;
    if (h == PORT_HANDLE && mock_port_fd >= 0) {
        long k = write(mock_port_fd, buf, n);
        *put = k > 0 ? (DWORD)k : 0;
        if (mock_txn + (int)n < (int)sizeof(mock_tx)) {
            memcpy(mock_tx + mock_txn, buf, n);
            mock_txn += (int)n;
        }
        return k == (long)n;
    }
    if (h == PORT_HANDLE) {
        if (mock_txn + (int)n < (int)sizeof(mock_tx)) {
            memcpy(mock_tx + mock_txn, buf, n);
            mock_txn += (int)n;
        }
        *put = n;
        return TRUE;
    }
    *put = (DWORD)fwrite(buf, 1, n, (FILE *)h);
    return TRUE;
}

BOOL CloseHandle(HANDLE h)
{
    if (h && h != PORT_HANDLE && h != INVALID_HANDLE_VALUE && (long)h > 0x10000)
        fclose((FILE *)h);
    return TRUE;
}
BOOL FlushFileBuffers(HANDLE h) { if ((long)h > 0x10000) fflush((FILE *)h); return TRUE; }
DWORD SetFilePointer(HANDLE h, LONG d, LONG *hi, DWORD m) { (void)hi; fseek((FILE *)h, d, m == FILE_END ? SEEK_END : SEEK_SET); return (DWORD)ftell((FILE *)h); }
DWORD GetFileSize(HANDLE h, DWORD *hi)
{
    long pos = ftell((FILE *)h), end;
    (void)hi;
    fseek((FILE *)h, 0, SEEK_END);
    end = ftell((FILE *)h);
    fseek((FILE *)h, pos, SEEK_SET);
    return (DWORD)end;
}
DWORD GetFileAttributesW(LPCWSTR name)
{
    char path[600];
    FILE *f;
    to_path(name, path, sizeof(path));
    f = fopen(path, "rb");
    if (!f)
        return 0xFFFFFFFFu;
    fclose(f);
    return FILE_ATTRIBUTE_NORMAL;
}
BOOL DeleteFileW(LPCWSTR name) { char p[600]; to_path(name, p, sizeof(p)); return remove(p) == 0; }
BOOL MoveFileW(LPCWSTR a, LPCWSTR b) { char p[600], q[600]; to_path(a, p, sizeof(p)); to_path(b, q, sizeof(q)); return rename(p, q) == 0; }
BOOL FindClose(HANDLE h) { (void)h; return TRUE; }
BOOL DeviceIoControl(HANDLE h, DWORD c, void *i, DWORD in, void *o, DWORD on, DWORD *r, void *ov)
{ (void)h; (void)c; (void)i; (void)in; (void)o; (void)on; (void)r; (void)ov; return FALSE; }
DWORD GetModuleFileNameW(HMODULE m, LPWSTR out, DWORD cap)
{
    static const WCHAR name[] = L"\\My Flash Disk\\NaviLink\\ManualReader.exe";
    DWORD n = 0;
    (void)m;
    while (name[n] && n < cap - 1) {
        out[n] = name[n];
        n++;
    }
    out[n] = 0;
    return n;
}
HINSTANCE LoadLibraryW(LPCWSTR n) { (void)n; return (HINSTANCE)(long)0x5000; }
FARPROC mock_proc(LPCWSTR name);
FARPROC GetProcAddressW(HMODULE m, LPCWSTR n) { (void)m; return mock_proc(n); }
__attribute__((weak)) HANDLE CreateEventW(void *a, BOOL b, BOOL c, LPCWSTR n) { (void)a; (void)b; (void)c; (void)n; return (HANDLE)(long)0x6001; }
__attribute__((weak)) BOOL EventModify(HANDLE h, DWORD f) { (void)h; (void)f; return TRUE; }
void GetLocalTime(SYSTEMTIME *t) { *t = mock_time; }
BOOL GetVersionExW(OSVERSIONINFOW *v) { v->dwMajorVersion = 6; return TRUE; }
void GlobalMemoryStatus(MEMORYSTATUS *m) { m->dwTotalPhys = 64u << 20; m->dwAvailPhys = 20u << 20; }
BOOL SystemParametersInfoW(UINT a, UINT b, void *c, UINT d) { (void)a; (void)b; (void)c; (void)d; return FALSE; }
HANDLE GetCurrentProcess(void) { return (HANDLE)(long)-1; }
BOOL TerminateProcess(HANDLE h, UINT c) { (void)h; exit((int)c); }
__attribute__((weak)) LONG RegOpenKeyExW(HKEY a, LPCWSTR b, DWORD c, DWORD d, HKEY *e) { (void)a; (void)b; (void)c; (void)d; *e = NULL; return 2; }
__attribute__((weak)) LONG RegQueryValueExW(HKEY a, LPCWSTR b, DWORD *c, DWORD *d, BYTE *e, DWORD *f) { (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; return 2; }
__attribute__((weak)) LONG RegSetValueExW(HKEY a, LPCWSTR b, DWORD c, DWORD d, const BYTE *e, DWORD f) { (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; return 2; }
__attribute__((weak)) LONG RegCloseKey(HKEY a) { (void)a; return 0; }
__attribute__((weak)) LONG RegDeleteValueW(HKEY a, LPCWSTR b) { (void)a; (void)b; return 2; }

HWND FindWindowW(LPCWSTR a, LPCWSTR b) { (void)a; (void)b; return NULL; }
BOOL SetForegroundWindow(HWND h) { (void)h; return TRUE; }
int GetSystemMetrics(int i) { return i == SM_CXSCREEN ? 480 : 272; }
UINT RegisterClassW(const WNDCLASSW *w) { (void)w; return 1; }
HWND CreateWindowExW(DWORD a, LPCWSTR b, LPCWSTR c, DWORD d, int e, int f, int g, int h, HWND i, void *j, HINSTANCE k, void *l)
{ (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; (void)j; (void)k; (void)l; return (HWND)(long)0x8001; }
BOOL ShowWindow(HWND h, int c) { (void)h; (void)c; return TRUE; }
int mock_paints;
BOOL UpdateWindow(HWND h) { (void)h; return TRUE; }
int mock_invalid;
BOOL InvalidateRect(HWND h, const RECT *r, BOOL e) { (void)h; (void)r; (void)e; mock_invalid = 1; return TRUE; }
BOOL DestroyWindow(HWND h) { (void)h; return TRUE; }
void PostQuitMessage(int c) { (void)c; }
LRESULT DefWindowProcW(HWND a, UINT b, WPARAM c, LPARAM d) { (void)a; (void)b; (void)c; (void)d; return 0; }
BOOL GetMessageW(MSG *m, HWND a, UINT b, UINT c) { (void)m; (void)a; (void)b; (void)c; return FALSE; }
BOOL TranslateMessage(const MSG *m) { (void)m; return TRUE; }
LRESULT DispatchMessageW(const MSG *m) { (void)m; return 0; }
UINT SetTimer(HWND a, UINT b, UINT c, void *d) { (void)a; (void)b; (void)c; (void)d; return 1; }
HWND SetCapture(HWND h) { return h; }
BOOL ReleaseCapture(void) { return TRUE; }
HDC BeginPaint(HWND h, PAINTSTRUCT *p) { (void)h; (void)p; mock_paints++; return (HDC)(long)0x9001; }
BOOL EndPaint(HWND h, const PAINTSTRUCT *p) { (void)h; (void)p; return TRUE; }
HDC GetDC(HWND h) { (void)h; return (HDC)(long)0x9002; }
int ReleaseDC(HWND h, HDC d) { (void)h; (void)d; return 1; }
HDC CreateCompatibleDC(HDC d) { (void)d; return (HDC)(long)0x9003; }
HBITMAP CreateCompatibleBitmap(HDC d, int w, int h) { (void)d; (void)w; (void)h; return (HBITMAP)(long)0x9004; }
HGDIOBJ SelectObject(HDC d, HGDIOBJ o) { (void)d; return o; }
BOOL DeleteObject(HGDIOBJ o) { (void)o; return TRUE; }
BOOL DeleteDC(HDC d) { (void)d; return TRUE; }
BOOL BitBlt(HDC a, int b, int c, int d, int e, HDC f, int g, int h, DWORD i) { (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; return TRUE; }
HFONT CreateFontIndirectW(const LOGFONTW *l) { (void)l; return (HFONT)(long)0x9005; }
COLORREF SetBkColor(HDC d, COLORREF c) { (void)d; return c; }
int SetBkMode(HDC d, int m) { (void)d; return m; }
COLORREF SetTextColor(HDC d, COLORREF c) { (void)d; return c; }
UINT SetTextAlign(HDC d, UINT a) { (void)d; return a; }
BOOL ExtTextOutW(HDC a, int b, int c, UINT d, const RECT *e, LPCWSTR f, UINT g, const int *h) { (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; return TRUE; }
