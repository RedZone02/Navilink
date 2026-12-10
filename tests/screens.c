/*
 * Runs the screens of navilink.c on Linux from a script and writes
 * pictures of them. Lines of the script that start with '#' are
 * commands; all others are lines "from the PC".
 *
 *   #connected 0|1       #view N        #menu
 *   #tick MS             #down X Y      #move X Y      #up X Y
 *   #shot FILE.ppm       #tx            (prints what the Navigon sent)
 *   #time Y M D WD H MI S   (the Navigon's own clock; WD 0 = Sunday)
 *   #expect TEXT         (fails unless TEXT is in what the Navigon sent since the last #tx)
 *   #state               (prints some variables)
 * 1.6, the link's screen:
 *   #run starting|running|unplug|closing   (the program's state)
 *   #cable 0|1           #usbok 0|1          #splash   ("Connected" starts now)
 *   #error TEXT          (the USB link's error; "#error -" clears it)
 *   #flash TEXT          (a message of the moment; "#flash -" ends it)
 *   #startmsg TEXT       (the step shown while starting)
 *   #autorestart SECS    (the cable went in so long ago that the USB link restarts in SECS)
 * 2.1, the menu's pages:
 *   #menulist N          (N modes in the menu: the eight, then the same again)
 *   #menupage N          (fails unless page N is shown)
 * 2.3:
 *   #banner 0|1          (fails unless the banner of a message is (not) shown)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../navigon-src/navilink.c"

extern DWORD mock_tick;
extern char mock_tx[];
extern int mock_txn;
extern SYSTEMTIME mock_time;
extern char mock_dir[];

FARPROC mock_proc(LPCWSTR name);
FARPROC mock_proc(LPCWSTR name)
{
    (void)name;
    return NULL;
}

static int failures;
static WCHAR startmsg[64];

static void to_wide(WCHAR *d, const char *s, int cap)
{
    int i;
    for (i = 0; s[i] && i < cap - 1; i++)
        d[i] = (WCHAR)(unsigned char)s[i];
    d[i] = 0;
}

static void shot(const char *path)
{
    int screen = screen_now(), x, y;
    FILE *f;
    if (screen >= 0)
        screen_compose(screen);         /* as paint() does */
    else {
        printf("shot %s: the plain screen is shown (not drawn here)\n", path);
        return;
    }
    f = fopen(path, "wb");
    if (!f) {
        perror(path);
        exit(1);
    }
    fprintf(f, "P6\n%d %d\n255\n", NP_W, NP_H);
    for (y = 0; y < NP_H; y++) {
        WORD *row = fb_row(y);
        for (x = 0; x < NP_W; x++) {
            unsigned c = row[x];
            unsigned r = (c >> 11) & 31, g = (c >> 5) & 63, b = c & 31;
            fputc((int)((r * 255 + 15) / 31), f);
            fputc((int)((g * 255 + 31) / 63), f);
            fputc((int)((b * 255 + 15) / 31), f);
        }
    }
    fclose(f);
    printf("shot %s (screen %d)\n", path, screen);
}

static void set_connected(int on)
{
    g_connected = on;
    g_haveRx = on;
    g_lastRx = mock_tick;
    if (on) {
        g_pcMedia = 1;
        g_portOpen = 1;
        g_port = (HANDLE)(long)0x7001;
    }
    g_dirty = 1;
}

int main(int argc, char **argv)
{
    char line[70000];
    FILE *in = argc > 1 ? fopen(argv[1], "r") : stdin;
    int lineno = 0;
    if (!in) {
        perror(argv[1]);
        return 2;
    }
    if (argc > 2)
        snprintf(mock_dir, 512, "%s", argv[2]);

    g_t0 = mock_tick;
    find_exe_dir();
    log_open();
    g_npOn = 1;
    g_fb = g_fbOwn;
    g_fbMode = 2;
    g_fbFlip = 1;
    g_npBg = NPC_IDLE;
    g_state = ST_RUNNING;
    md_init();
    set_connected(1);

    while (fgets(line, sizeof(line), in)) {
        int n = (int)strlen(line), a, b, c, d, e, f2, g;
        char word[600];
        lineno++;
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r'))
            line[--n] = 0;
        if (!n)
            continue;
        if (line[0] != '#') {
            on_line(line, n);
            continue;
        }
        if (line[1] == ' ')
            continue;           /* a note */
        if (sscanf(line, "#connected %d", &a) == 1) {
            set_connected(a);
        } else if (sscanf(line, "#view %d", &a) == 1) {
            g_view = a;
            g_menuOpen = 0;
            g_idleClock = 0;
        } else if (sscanf(line, "#menulist %d", &a) == 1) {
            /* 2.1: a menu of a modes (the eight, then the same again), to try its pages */
            int k;
            for (k = 0; k < a && k < MENU_MAX; k++)
                g_menuList[k] = 1 + k % 8;
            g_menuN = k;
        } else if (sscanf(line, "#banner %d", &a) == 1) {
            if (g_bnShown != a) {
                printf("FAIL line %d: banner %s, expected %s\n", lineno, g_bnShown ? "shown" : "not shown",
                       a ? "shown" : "not shown");
                failures++;
            }
        } else if (sscanf(line, "#menupage %d", &a) == 1) {
            if (g_menuPage != a) {
                printf("FAIL line %d: menu page %d, expected %d\n", lineno, g_menuPage, a);
                failures++;
            }
        } else if (!strcmp(line, "#menu")) {
            md_menu_open();     /* as the menu button does */
        } else if (sscanf(line, "#tick %d", &a) == 1) {
            while (a > 0) {
                int step = a > 50 ? 50 : a;
                mock_tick += (DWORD)step;
                a -= step;
                if (g_connected)
                    g_lastRx = mock_tick;
                md_tick();
            }
        } else if (sscanf(line, "#down %d %d", &a, &b) == 2) {
            on_down(NULL, a, b);
        } else if (sscanf(line, "#move %d %d", &a, &b) == 2) {
            on_move(a, b);
        } else if (sscanf(line, "#up %d %d", &a, &b) == 2) {
            on_up(NULL, a, b);
        } else if (sscanf(line, "#shot %599s", word) == 1) {
            shot(word);
        } else if (!strcmp(line, "#tx")) {
            mock_tx[mock_txn] = 0;
            printf("--- sent:\n%s---\n", mock_tx);
            mock_txn = 0;
        } else if (!strncmp(line, "#expect ", 8)) {
            mock_tx[mock_txn] = 0;
            if (!strstr(mock_tx, line + 8)) {
                printf("FAIL line %d: expected \"%s\" in what was sent:\n%s\n", lineno, line + 8, mock_tx);
                failures++;
            }
        } else if (sscanf(line, "#time %d %d %d %d %d %d %d", &a, &b, &c, &d, &e, &f2, &g) == 7) {
            mock_time.wYear = (WORD)a;
            mock_time.wMonth = (WORD)b;
            mock_time.wDay = (WORD)c;
            mock_time.wDayOfWeek = (WORD)d;
            mock_time.wHour = (WORD)e;
            mock_time.wMinute = (WORD)f2;
            mock_time.wSecond = (WORD)g;
        } else if (sscanf(line, "#screen %d", &a) == 1) {
            if (screen_now() != a) {
                printf("FAIL line %d: screen %d, expected %d\n", lineno, screen_now(), a);
                failures++;
            }
        } else if (sscanf(line, "#focus %d %d %d", &a, &b, &c) == 3) {
            if (g_fcPhase != a || g_fcRun != b || g_fcRounds != c) {
                printf("FAIL line %d: focus phase %d run %d rounds %d, expected %d %d %d\n", lineno, g_fcPhase,
                       g_fcRun, g_fcRounds, a, b, c);
                failures++;
            }
        } else if (sscanf(line, "#viewis %d", &a) == 1) {
            if (g_view != a) {
                printf("FAIL line %d: view %d, expected %d\n", lineno, g_view, a);
                failures++;
            }
        } else if (sscanf(line, "#run %599s", word) == 1) {
            g_state = !strcmp(word, "starting") ? ST_STARTING : !strcmp(word, "unplug") ? ST_UNPLUG :
                      !strcmp(word, "closing") ? ST_CLOSING : ST_RUNNING;
        } else if (sscanf(line, "#cable %d", &a) == 1) {
            g_lastAc = a;
        } else if (sscanf(line, "#usbok %d", &a) == 1) {
            g_usbOk = a;
        } else if (!strcmp(line, "#splash")) {
            g_lkSplash = 1;
            g_lkConnAt = mock_tick;
        } else if (!strncmp(line, "#error ", 7)) {
            to_wide(g_errText, strcmp(line + 7, "-") ? line + 7 : "", 80);
        } else if (sscanf(line, "#autorestart %d", &a) == 1) {
            g_acKicked = 0;
            g_autoSkip = 0;
            g_acOnSince = mock_tick - (g_autoWait - (DWORD)a * 1000u) - 1;
        } else if (!strcmp(line, "#flash -")) {
            g_flashOn = 0;
        } else if (!strncmp(line, "#flash ", 7)) {
            WCHAR w[60];
            to_wide(w, line + 7, 60);
            set_flash(w, 2500);
        } else if (!strncmp(line, "#startmsg ", 10)) {
            to_wide(startmsg, line + 10, 64);
            g_startMsg = startmsg;
        } else if (!strcmp(line, "#restart")) {
            /* as a new start: the usual menu until the file says otherwise */
            menu_set(g_menuFirst, MENU_MODES, 0);
            g_view = V_MUSIC;
            md_init();
        } else if (!strcmp(line, "#state")) {
            printf("state: screen %d view %d menu %d idle %d fc phase %d run %d left %u rounds %d | dc %d n %d sp %d"
                   " | mx list %d n %d drag %d | rxbad %u\n",
                   screen_now(), g_view, g_menuOpen, g_idleClock, g_fcPhase, g_fcRun, fc_left(), g_fcRounds,
                   g_dcSt, g_dcN, g_dcSp, g_mxList, g_mxN, g_mxDrag, g_rxBad);
        } else {
            printf("unknown command at line %d: %s\n", lineno, line);
            failures++;
        }
    }
    printf("%s\n", failures ? "FAILED" : "ok");
    return failures ? 1 : 0;
}
