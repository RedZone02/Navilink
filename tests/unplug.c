/*
 * What the program does when the PC goes away (1.3.1):
 *   ./unplug MOCKDIR quiet    the PC program stops; the cable stays in
 *   ./unplug MOCKDIR unplug   the cable is pulled while the PC is heard,
 *                             later put back in with the PC silent
 * The USB link must not be started over while the cable stays in after a
 * PC connection (that is what made the Navigon restart itself). After a
 * real plugging-in it still is, as before.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../navigon-src/navilink.c"

extern DWORD mock_tick;
extern char mock_dir[];
extern char mock_rx[];
extern int mock_rxn, mock_rxpos;

static int g_ac = 1;            /* the cable, as the power reading has it */

static BOOL WINAPI fake_power(SYSTEM_POWER_STATUS_EX *ps, BOOL fresh)
{
    (void)fresh;
    ps->ACLineStatus = (BYTE)g_ac;
    ps->BatteryLifePercent = 90;
    return TRUE;
}

static char g_asked[4000];       /* the names the program looked up */

FARPROC mock_proc(LPCWSTR name);
FARPROC mock_proc(LPCWSTR name)
{
    static const WCHAR want[] = L"GetSystemPowerStatusEx";
    int i, n = (int)strlen(g_asked);
    for (i = 0; name[i] && n < (int)sizeof(g_asked) - 2; i++)
        g_asked[n++] = (char)name[i];
    g_asked[n++] = ' ';
    g_asked[n] = 0;
    for (i = 0; want[i] && name[i] == want[i]; i++)
        ;
    if (!want[i] && !name[i])
        return (FARPROC)fake_power;
    return NULL;
}

static int g_pc;                /* the PC sends a line every second */
static DWORD g_nextLine;

static void run(DWORD ms)
{
    DWORD end = mock_tick + ms;
    while ((int)(end - mock_tick) > 0) {
        mock_tick += 10;
        if (g_pc && (int)(mock_tick - g_nextLine) >= 0) {
            const char *l = "S ct=50 gt=60 cl=10 gl=20 rm=40 tm=1432\n";
            g_nextLine = mock_tick + 1000;
            if (mock_rxn + 64 > (1 << 20))
                mock_rxn = mock_rxpos = 0;
            memcpy(mock_rx + mock_rxn, l, strlen(l));
            mock_rxn += (int)strlen(l);
        }
        tick(NULL);
    }
}

static int failures;

static void expect(int ok, const char *what)
{
    printf("%s %s\n", ok ? "  ok  " : "  FAIL", what);
    if (!ok)
        failures++;
}

int main(int argc, char **argv)
{
    const char *what = argc > 2 ? argv[2] : "quiet";
    DWORD r0;
    static const char *const guardNeeds[] = { "OpenEventW", "CreateThread", "WaitForMultipleObjects",
                                              "WaitForSingleObject", "CeSetThreadPriority", "OpenProcess",
                                              "ReadProcessMemory", NULL };
    snprintf(mock_dir, 512, "%s", argc > 1 ? argv[1] : "/tmp");

    g_t0 = mock_tick;
    find_exe_dir();
    log_open();
    load_dynamic();
    for (r0 = 0; guardNeeds[r0]; r0++) {
        char w[64];
        snprintf(w, sizeof(w), "%s ", guardNeeds[r0]);
        if (!strstr(g_asked, w)) {
            printf("  FAIL the program does not look up %s\n", guardNeeds[r0]);
            failures++;
        }
    }
    g_pPowerStatus = (NL_PFN_POWERSTATUS)(void *)mock_proc(L"GetSystemPowerStatusEx");
    g_npOn = 1;
    g_fb = g_fbOwn;
    g_fbMode = 2;
    g_npBg = NPC_IDLE;
    md_init();
    /* the state after a start with the cable in and the link working */
    g_state = ST_RUNNING;
    g_usbOk = 1;
    g_portOpen = 1;
    g_port = (HANDLE)(long)0x7001;
    g_lastAc = 1;
    g_acKicked = 1;
    g_method = 1;

    g_pc = 1;
    g_nextLine = mock_tick;
    run(8000);
    expect(g_connected, "the PC is heard");
    r0 = g_reloads;

    if (!strcmp(what, "quiet")) {
        printf("the PC program stops, the cable stays in, 60 s\n");
        g_pc = 0;
        run(60000);
        expect(!g_connected, "the PC is no longer heard");
        expect(g_reloads == r0, "the USB link was not started over");
        expect(g_portOpen, "the port stays open for the PC to come back");
        printf("the PC program starts again\n");
        g_pc = 1;
        g_nextLine = mock_tick;
        run(5000);
        expect(g_connected, "the PC is heard again on the same port");
    } else {
        printf("the cable is pulled while the PC is heard\n");
        g_pc = 0;
        g_ac = 0;
        run(1500);
        expect(g_lastAc == 0, "the cable is seen to be out within 1.5 s");
        run(30000);
        expect(g_reloads == r0, "the USB link was not started over while the cable was out");
        printf("the cable goes back in, the PC stays silent\n");
        g_ac = 1;
        run(12000);
        expect(g_reloads == r0 + 1, "one restart after the plugging-in (as before)");
        run(30000);
        expect(g_reloads == r0 + 1, "and no more");
    }
    link_stop();
    printf("%s\n", failures ? "FAILED" : "ok");
    return failures ? 1 : 0;
}
