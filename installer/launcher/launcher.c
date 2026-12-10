/*
 * NaviLink.exe (2.5): starts NaviLink.pyw with the Python of NaviLink's own environment (env\), inside
 * this program, so that Windows (Task Manager, Alt+Tab, the firewall) sees "NaviLink" and not "Python".
 *
 * It reads env\pyvenv.cfg for the Python it was made from ("home", "version"), loads that Python's DLL
 * and runs it as pythonw.exe would: Py_Main(NaviLink.pyw, the arguments given). __PYVENV_LAUNCHER__ tells
 * Python to use env\ (its packages), as env\Scripts\pythonw.exe itself does.
 *
 * When that cannot be done (a 32-bit Python, a broken environment), it starts env\Scripts\pythonw.exe
 * NaviLink.pyw instead, as NaviLink did before.
 *
 * Built with: x86_64-w64-mingw32-gcc -municode -mwindows -O2 -o NaviLink.exe launcher.c launcher.res
 */
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>

typedef int (*py_main_t)(int, wchar_t **);

static wchar_t dir[MAX_PATH], home[MAX_PATH], version[32];

static void trim(wchar_t *s)
{
    size_t n = wcslen(s);
    while (n && (s[n - 1] == L' ' || s[n - 1] == L'\t' || s[n - 1] == L'\r' || s[n - 1] == L'\n'))
        s[--n] = 0;
}

/* "home" and "version" (or "version_info") of env\pyvenv.cfg */
static int read_cfg(void)
{
    wchar_t path[MAX_PATH];
    char buf[4096];
    DWORD got = 0;
    HANDLE h;
    char *line, *next;
    _snwprintf(path, MAX_PATH, L"%ls\\env\\pyvenv.cfg", dir);
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    ReadFile(h, buf, sizeof(buf) - 1, &got, NULL);
    CloseHandle(h);
    buf[got] = 0;
    for (line = buf; line && *line; line = next) {
        char *eq, *key, *value, *e;
        next = strchr(line, '\n');
        if (next)
            *next++ = 0;
        eq = strchr(line, '=');
        if (!eq)
            continue;
        *eq = 0;
        key = line;
        value = eq + 1;
        while (*key == ' ' || *key == '\t')
            key++;
        for (e = eq - 1; e >= key && (*e == ' ' || *e == '\t'); e--)
            *e = 0;
        while (*value == ' ' || *value == '\t')
            value++;
        if (!strcmp(key, "home"))
            MultiByteToWideChar(CP_UTF8, 0, value, -1, home, MAX_PATH);
        else if ((!strcmp(key, "version") || !strcmp(key, "version_info")) && !version[0])
            MultiByteToWideChar(CP_UTF8, 0, value, -1, version, 32);
    }
    trim(home);
    trim(version);
    return home[0] != 0;
}

/* home\python3XY.dll, from "version", else the first python3*.dll that is not python3.dll */
static HMODULE load_python(void)
{
    wchar_t path[MAX_PATH];
    int major = 0, minor = 0;
    HMODULE h = NULL;
    if (swscanf(version, L"%d.%d", &major, &minor) == 2) {
        _snwprintf(path, MAX_PATH, L"%ls\\python%d%d.dll", home, major, minor);
        h = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    }
    if (!h) {
        WIN32_FIND_DATAW f;
        HANDLE find;
        _snwprintf(path, MAX_PATH, L"%ls\\python3*.dll", home);
        find = FindFirstFileW(path, &f);
        if (find != INVALID_HANDLE_VALUE) {
            do {
                if (_wcsicmp(f.cFileName, L"python3.dll")) {
                    _snwprintf(path, MAX_PATH, L"%ls\\%ls", home, f.cFileName);
                    h = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
                }
            } while (!h && FindNextFileW(find, &f));
            FindClose(find);
        }
    }
    return h;
}

/* as before 2.5: env\Scripts\pythonw.exe NaviLink.pyw ... */
static int fall_back(int argc, wchar_t **argv)
{
    static wchar_t cmd[32768];
    wchar_t exe[MAX_PATH];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    int i;
    size_t n;
    _snwprintf(exe, MAX_PATH, L"%ls\\env\\Scripts\\pythonw.exe", dir);
    n = (size_t)_snwprintf(cmd, 32768, L"\"%ls\" \"%ls\\NaviLink.pyw\"", exe, dir);
    for (i = 1; i < argc && n < 32000; i++)
        n += (size_t)_snwprintf(cmd + n, 32768 - n, L" \"%ls\"", argv[i]);
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        MessageBoxW(NULL, L"NaviLink could not start: its Python (the folder env) is missing or broken.\n\n"
                          L"Run NaviLink-Setup.exe again to repair it.", L"NaviLink", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmdline, int show)
{
    int argc = 0, i, n;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    wchar_t self[MAX_PATH], script[MAX_PATH], launcher[MAX_PATH], *slash;
    wchar_t **pyargv;
    HMODULE py;
    py_main_t py_main;
    (void)inst; (void)prev; (void)cmdline; (void)show;

    GetModuleFileNameW(NULL, self, MAX_PATH);
    wcscpy(dir, self);
    slash = wcsrchr(dir, L'\\');
    if (slash)
        *slash = 0;
    if (!argv)
        return 1;
    if (!read_cfg())
        return fall_back(argc, argv);
    SetDllDirectoryW(home);
    py = load_python();
    py_main = py ? (py_main_t)(void *)GetProcAddress(py, "Py_Main") : NULL;
    if (!py_main)
        return fall_back(argc, argv);

    /* Python takes env\ as its environment, as from env\Scripts\pythonw.exe */
    _snwprintf(launcher, MAX_PATH, L"%ls\\env\\Scripts\\pythonw.exe", dir);
    SetEnvironmentVariableW(L"__PYVENV_LAUNCHER__", launcher);
    SetCurrentDirectoryW(dir);
    _snwprintf(script, MAX_PATH, L"%ls\\NaviLink.pyw", dir);
    pyargv = (wchar_t **)LocalAlloc(LPTR, sizeof(wchar_t *) * (size_t)(argc + 2));
    if (!pyargv)
        return fall_back(argc, argv);
    n = 0;
    pyargv[n++] = self;
    pyargv[n++] = script;
    for (i = 1; i < argc; i++)
        pyargv[n++] = argv[i];
    pyargv[n] = NULL;
    return py_main(n, pyargv);
}
