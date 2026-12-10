/*
 * The guard of 1.3.1 against a copy of the logic of the Navigon's menu
 * program (MainMenu_Onyx.exe), as read from its code:
 *   - a thread waits for "EVENT_USB_SHOW" (index 0) and
 *     "USB_DISMOUNT_EVENT" (index 1), both manual-reset; it sets its
 *     state to 1 or 2 and resets the event, under a critical section
 *   - timer 1 (every 500 ms): state 1 -> timer 1 off, timer 2 on
 *   - timer 2 (every 400 ms): state 2 -> "Reboot in 3 s" -> restart
 * The system's side: a PC enumerates the Navigon -> EVENT_USB_SHOW;
 * cable out / USB client unloaded -> USB_DISMOUNT_EVENT.
 * Real threads and real time; the menu program's thread waits a moment
 * after waking, as its lower priority makes it do on the device.
 *
 *   ./guardsim [RUNS]
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#include <unistd.h>

#include "../navigon-src/navilink.c"

extern char mock_dir[];

/* ---- time ---- */
static DWORD ms_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (DWORD)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}
DWORD GetTickCount(void) { return ms_now(); }
void Sleep(DWORD ms) { usleep(ms * 1000u); }

/* ---- events and threads ---- */
#define NEV 64
static struct { int used, manual, set; char name[40]; } ev[NEV];
static pthread_mutex_t evm = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t evc = PTHREAD_COND_INITIALIZER;
#define H(i) ((HANDLE)(long)(0x4000 + (i)))
static int idx(HANDLE h) { long v = (long)h - 0x4000; return (v >= 0 && v < NEV && ev[v].used) ? (int)v : -1; }

static HANDLE ev_new(int manual, const char *name)
{
    int i;
    pthread_mutex_lock(&evm);
    for (i = 0; i < NEV; i++)
        if (!ev[i].used) {
            ev[i].used = 1;
            ev[i].manual = manual;
            ev[i].set = 0;
            snprintf(ev[i].name, sizeof(ev[i].name), "%s", name ? name : "");
            break;
        }
    pthread_mutex_unlock(&evm);
    return i < NEV ? H(i) : NULL;
}
HANDLE CreateEventW(void *a, BOOL manual, BOOL init, LPCWSTR n)
{
    (void)a; (void)init; (void)n;
    return ev_new(manual, NULL);
}
BOOL EventModify(HANDLE h, DWORD f)
{
    int i = idx(h);
    if (i < 0)
        return TRUE;
    pthread_mutex_lock(&evm);
    ev[i].set = (f == 3);
    pthread_cond_broadcast(&evc);
    pthread_mutex_unlock(&evm);
    return TRUE;
}
static DWORD WINAPI sim_wait_multi(DWORD n, const HANDLE *h, BOOL all, DWORD ms)
{
    DWORD end = ms_now() + ms, k;
    (void)all;
    pthread_mutex_lock(&evm);
    for (;;) {
        for (k = 0; k < n; k++) {
            int i = idx(h[k]);
            if (i >= 0 && ev[i].set) {
                if (!ev[i].manual)
                    ev[i].set = 0;
                pthread_mutex_unlock(&evm);
                return k;
            }
        }
        if (ms == 0 || (ms != 0xFFFFFFFFu && (int)(end - ms_now()) <= 0)) {
            pthread_mutex_unlock(&evm);
            return 0x102;
        }
        {
            struct timespec ts;
            clock_gettime(CLOCK_REALTIME, &ts);
            ts.tv_nsec += 1000000;
            if (ts.tv_nsec >= 1000000000) {
                ts.tv_sec++;
                ts.tv_nsec -= 1000000000;
            }
            pthread_cond_timedwait(&evc, &evm, &ts);
        }
    }
}
static DWORD WINAPI sim_wait_one(HANDLE h, DWORD ms) { return sim_wait_multi(1, &h, FALSE, ms); }
static HANDLE WINAPI sim_open_event(DWORD acc, BOOL inh, const WCHAR *name)
{
    char n[40];
    int i;
    (void)acc; (void)inh;
    for (i = 0; name[i] && i < 39; i++)
        n[i] = (char)name[i];
    n[i] = 0;
    for (i = 0; i < NEV; i++)
        if (ev[i].used && !strcmp(ev[i].name, n))
            return H(i);
    return NULL;
}
struct thr { NL_PFN_THREADPROC fn; void *arg; HANDLE done; };
static void *thr_main(void *p)
{
    struct thr *t = p;
    t->fn(t->arg);
    SetEvent(t->done);
    free(t);
    return NULL;
}
static HANDLE WINAPI sim_create_thread(void *a, DWORD b, NL_PFN_THREADPROC fn, void *arg, DWORD c, DWORD *d)
{
    pthread_t th;
    struct thr *t = malloc(sizeof(*t));
    HANDLE done = ev_new(1, NULL);
    (void)a; (void)b; (void)c; (void)d;
    t->fn = fn;
    t->arg = arg;
    t->done = done;
    pthread_create(&th, NULL, thr_main, t);
    pthread_detach(th);
    return done;
}
static BOOL WINAPI sim_prio(HANDLE h, int p) { (void)h; (void)p; return TRUE; }

/* ---- the menu program ---- */
static HANDLE mmShow, mmOut;
static pthread_mutex_t mmCs = PTHREAD_MUTEX_INITIALIZER;
static volatile int mmState, mmT1, mmT2, mmReboot, mmQuit, mmDelayUs = 2000;

static void *mm_watcher(void *p)
{
    HANDLE h[2];
    (void)p;
    h[0] = mmShow;
    h[1] = mmOut;
    while (!mmQuit) {
        DWORD r = sim_wait_multi(2, h, FALSE, 50);
        if (r > 1)
            continue;
        usleep((useconds_t)mmDelayUs);      /* lower priority than the guard */
        pthread_mutex_lock(&mmCs);
        if (r == 0) {
            mmState = 1;
            EventModify(mmShow, 2);
        } else {
            mmState = 2;
            EventModify(mmOut, 2);
        }
        pthread_mutex_unlock(&mmCs);
    }
    return NULL;
}
static void *mm_ui(void *p)
{
    DWORD n1 = ms_now() + (DWORD)(rand() % 500), n2 = 0;
    (void)p;
    while (!mmQuit) {
        DWORD now = ms_now();
        pthread_mutex_lock(&mmCs);
        if (mmT1 && (int)(now - n1) >= 0) {
            n1 = now + 500;
            if (mmState == 1) {
                mmT1 = 0;
                mmT2 = 1;
                n2 = now + 400;
            }
        }
        if (mmT2 && (int)(now - n2) >= 0) {
            n2 = now + 400;
            if (mmState == 2 && !mmReboot)
                mmReboot = 1;       /* "Reboot in 3 s" */
        }
        pthread_mutex_unlock(&mmCs);
        usleep(1000);
    }
    return NULL;
}

/* ---- reading its memory ---- */
static BOOL WINAPI sim_read(HANDLE p, const void *at, void *out, DWORD n, DWORD *got)
{
    DWORD a = (DWORD)(NL_UPTR)at, v;
    (void)p;
    if (a == MM_CODE_AT) v = MM_CODE;
    else if (a == MM_LIT_AT) v = MM_BLOCK;
    else if (a == MM_STATE_AT) v = (DWORD)mmState;
    else return FALSE;
    memcpy(out, &v, 4);
    *got = n;
    return TRUE;
}
static HANDLE WINAPI sim_open_process(DWORD a, BOOL b, DWORD pid) { (void)a; (void)b; return pid == 42 ? (HANDLE)(long)0x7777 : NULL; }
static HANDLE WINAPI sim_snap(DWORD a, DWORD b) { (void)a; (void)b; return (HANDLE)(long)0x5555; }
static BOOL WINAPI sim_first(HANDLE s, NL_PROCESSENTRY *pe)
{
    static const WCHAR n[] = L"MainMenu_Onyx.exe";
    (void)s;
    memcpy(pe->szExeFile, n, sizeof(n));
    pe->th32ProcessID = 42;
    return TRUE;
}
static BOOL WINAPI sim_next(HANDLE s, NL_PROCESSENTRY *pe) { (void)s; (void)pe; return FALSE; }
static BOOL WINAPI sim_close(HANDLE s) { (void)s; return TRUE; }

FARPROC mock_proc(LPCWSTR name);
FARPROC mock_proc(LPCWSTR name) { (void)name; return NULL; }

/* ---- runs ---- */
static void run_ms(DWORD ms)
{
    DWORD end = ms_now() + ms;
    while ((int)(end - ms_now()) > 0) {
        gd_watch();
        usleep(50000);
    }
}

/* one plugging-in: the menu program starts as given; the PC takes the
 * Navigon, later the cable comes out (with "Restart USB" in between when
 * asked). Returns 1 if the menu program would have restarted the device. */
static int one(int guard, int startState, int restartUsb)
{
    pthread_t w, u;
    mmState = startState;
    mmT1 = startState != 1;
    mmT2 = startState == 1;
    mmReboot = 0;
    mmQuit = 0;
    EventModify(mmShow, 2);
    EventModify(mmOut, 2);
    pthread_create(&w, NULL, mm_watcher, NULL);
    pthread_create(&u, NULL, mm_ui, NULL);
    g_gdArmed = 0;
    g_mmOk = -1;
    g_mmState = -1;
    if (guard) {
        gd_start();
        mm_open();
    }
    run_ms((DWORD)(rand() % 600) + (startState == 1 ? 1000 : 0));
    if (startState != 1) {
        SetEvent(mmShow);           /* the PC enumerates the Navigon */
        run_ms(1500);
    }
    if (restartUsb) {
        SetEvent(mmOut);            /* client unloaded ... */
        run_ms(450);
        SetEvent(mmShow);           /* ... and loaded: the PC takes it again */
        run_ms(1500);
    }
    SetEvent(mmOut);                /* cable out */
    run_ms(1500);
    if (guard)
        gd_close();
    mmQuit = 1;
    pthread_join(w, NULL);
    pthread_join(u, NULL);
    return mmReboot;
}

int main(int argc, char **argv)
{
    int runs = argc > 1 ? atoi(argv[1]) : 10, i, bad = 0, n;
    snprintf(mock_dir, 512, "%s", argc > 2 ? argv[2] : "/tmp");
    srand(7);
    g_t0 = ms_now();
    find_exe_dir();
    log_open();
    g_pOpenEvent = sim_open_event;
    g_pCreateThread = sim_create_thread;
    g_pWaitMulti = sim_wait_multi;
    g_pWaitOne = sim_wait_one;
    g_pThreadPrio = sim_prio;
    g_pReadMem = sim_read;
    g_pOpenProcess = sim_open_process;
    g_pSnapshot = sim_snap;
    g_pProcFirst = sim_first;
    g_pProcNext = sim_next;
    g_pCloseSnap = sim_close;
    mmShow = ev_new(1, "EVENT_USB_SHOW");
    mmOut = ev_new(1, "USB_DISMOUNT_EVENT");

    for (n = 0, i = 0; i < 3; i++)
        n += one(0, 0, 0);
    printf("%s without the guard: the menu program restarted the Navigon %d of 3 times (expected 3)\n",
           n == 3 ? "  ok  " : "  FAIL", n);
    bad += n != 3;

    for (n = 0, i = 0; i < runs; i++)
        n += one(1, i % 2 ? 2 : 0, 0);
    printf("%s with the guard, plug in and out: restarted %d of %d times\n", n ? "  FAIL" : "  ok  ", n, runs);
    bad += n != 0;

    for (n = 0, i = 0; i < runs; i++)
        n += one(1, 0, 1);
    printf("%s with the guard and a USB restart in between: restarted %d of %d times\n", n ? "  FAIL" : "  ok  ",
           n, runs);
    bad += n != 0;

    for (n = 0, i = 0; i < runs; i++)
        n += one(1, 1, i % 2);
    printf("%s with the guard, menu program already in its USB mode: restarted %d of %d times\n",
           n ? "  FAIL" : "  ok  ", n, runs);
    bad += n != 0;

    printf("%s\n", bad ? "FAILED" : "ok");
    return bad ? 1 : 0;
}
