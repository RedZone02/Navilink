/*
 * The USB serial number of 1.4 (NL_USB_SERIAL in navilink.c), against a
 * small fake registry: set before the serial mode is loaded, and taken
 * back on exit to exactly what was there.
 *   ./serialno MOCKDIR
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../navigon-src/navilink.c"

extern char mock_dir[];
extern DWORD mock_tick;

FARPROC mock_proc(LPCWSTR name);
FARPROC mock_proc(LPCWSTR name) { (void)name; return NULL; }

/* ---- one registry key, one value ---- */
static int g_keyThere = 1, g_has, g_opens, g_closes;
static DWORD g_type;
static BYTE g_val[512];
static DWORD g_len;

static int weq(LPCWSTR a, const char *b)
{
    while (*a && *b && *a == (WCHAR)*b) {
        a++;
        b++;
    }
    return !*a && !*b;
}

LONG RegOpenKeyExW(HKEY a, LPCWSTR b, DWORD c, DWORD d, HKEY *e)
{
    (void)a; (void)c; (void)d;
    *e = NULL;
    if (!g_keyThere || !weq(b, "Drivers\\USB\\FunctionDrivers\\USBSER_Class"))
        return 2;
    g_opens++;
    *e = (HKEY)(long)0x77;
    return 0;
}
LONG RegCloseKey(HKEY a)
{
    if (a == (HKEY)(long)0x77)
        g_closes++;
    return 0;
}
LONG RegQueryValueExW(HKEY a, LPCWSTR b, DWORD *c, DWORD *d, BYTE *e, DWORD *f)
{
    (void)a; (void)c;
    if (!weq(b, "SerialNumber") || !g_has)
        return 2;
    if (*f < g_len)
        return 234;     /* ERROR_MORE_DATA */
    memcpy(e, g_val, g_len);
    *f = g_len;
    *d = g_type;
    return 0;
}
LONG RegSetValueExW(HKEY a, LPCWSTR b, DWORD c, DWORD d, const BYTE *e, DWORD f)
{
    (void)a; (void)c;
    if (!weq(b, "SerialNumber") || f > sizeof(g_val))
        return 87;
    memcpy(g_val, e, f);
    g_len = f;
    g_type = d;
    g_has = 1;
    return 0;
}
LONG RegDeleteValueW(HKEY a, LPCWSTR b)
{
    (void)a;
    if (!weq(b, "SerialNumber") || !g_has)
        return 2;
    g_has = 0;
    return 0;
}

static int failures;
static void expect(int ok, const char *what)
{
    printf("%s %s\n", ok ? "  ok  " : "  FAIL", what);
    if (!ok)
        failures++;
}

static int value_is(const char *s)
{
    size_t i, n = strlen(s);
    const WCHAR *w = (const WCHAR *)g_val;
    if (!g_has || g_type != REG_SZ || g_len != (n + 1) * sizeof(WCHAR))
        return 0;
    for (i = 0; i <= n; i++)
        if (w[i] != (WCHAR)(unsigned char)s[i])
            return 0;
    return 1;
}

/* what serialusbfn.dll accepts (its check, read from its code) */
static int driver_accepts(const char *s)
{
    size_t i, n = strlen(s);
    if (n >= 0x7f)
        return 0;
    for (i = 0; i < n; i++)
        if (s[i] < 0x20 || s[i] > 0x7f || s[i] == ',')
            return 0;
    return 1;
}

int main(int argc, char **argv)
{
    char want[64];
    int i;
    snprintf(mock_dir, 512, "%s", argc > 1 ? argv[1] : "/tmp");
    g_t0 = mock_tick;
    find_exe_dir();
    log_open();
    for (i = 0; NL_USB_SERIAL[i] && i < 63; i++)
        want[i] = (char)NL_USB_SERIAL[i];
    want[i] = 0;
    expect(driver_accepts(want), "the serial number is one the Navigon's driver accepts");

    /* 1: none there -> set -> deleted again */
    serial_number_set();
    expect(value_is(want), "set while NaviLink runs (none before)");
    serial_number_restore();
    expect(!g_has, "deleted again on exit");

    /* 2: another one there -> set -> the old one back */
    RegSetValueExW(NULL, L"SerialNumber", 0, REG_SZ, (const BYTE *)L"OLD-1", sizeof(L"OLD-1"));
    serial_number_set();
    expect(value_is(want), "set while NaviLink runs (another one before)");
    serial_number_restore();
    expect(value_is("OLD-1"), "the old one back on exit");

    /* 3: left by a run that did not end properly -> taken away this time */
    RegSetValueExW(NULL, L"SerialNumber", 0, REG_SZ, (const BYTE *)NL_USB_SERIAL, sizeof(NL_USB_SERIAL));
    serial_number_set();
    expect(value_is(want), "kept when an earlier run left it");
    serial_number_restore();
    expect(!g_has, "and deleted on exit");

    /* 4: no registry key: nothing happens, nothing breaks */
    g_keyThere = 0;
    serial_number_set();
    serial_number_restore();
    expect(!g_has, "without the registry key nothing is written");
    expect(g_opens == g_closes, "every registry key opened is closed");

    printf("%s\n", failures ? "FAILED" : "ok");
    return failures ? 1 : 0;
}
