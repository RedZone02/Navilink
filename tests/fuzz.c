/*
 * Hostile input for the 1.3 parts of navilink.c: random and half-valid
 * lines from the PC, random touches, and every screen drawn in between.
 * Built with the address and undefined-behaviour sanitizers:
 *   ./fuzz SEED ROUNDS
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../navigon-src/navilink.c"

extern DWORD mock_tick;
extern char mock_dir[];

FARPROC mock_proc(LPCWSTR name);
FARPROC mock_proc(LPCWSTR name) { (void)name; return NULL; }

static unsigned g_seed;
static unsigned rnd(void)
{
    g_seed = g_seed * 1103515245u + 12345u;
    return (g_seed >> 8) & 0xFFFFFFu;
}

static const char *g_nums[] = { "0", "1", "2", "3", "5", "8", "9", "28", "120", "100", "152", "160", "156", "40",
                                "300", "26", "-", "-1", "-99", "9999", "99999", "4", "7", "255", "256", "x", "",
                                "-0", "--5", "132", "240", "70", "2026", "12", "31", "23", "59", "60" };

static int word_num(char *b, int n, int cap)
{
    const char *w = g_nums[rnd() % (sizeof(g_nums) / sizeof(g_nums[0]))];
    while (*w && n < cap - 1)
        b[n++] = *w++;
    return n;
}

static int word_hex(char *b, int n, int cap)
{
    static const char hex[] = "0123456789abcdefABCDEFgz";
    int k = (int)(rnd() % 9), i;
    for (i = 0; i < k && n < cap - 1; i++)
        b[n++] = hex[rnd() % (sizeof(hex) - 1)];
    return n;
}

static int word_b64(char *b, int n, int cap)
{
    static const char a[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=";
    int k = (int)(rnd() % 400), i;
    if (rnd() % 3 == 0)
        k = 4 * (int)(rnd() % 80);
    for (i = 0; i < k && n < cap - 1; i++)
        b[n++] = a[rnd() % (sizeof(a) - 1)];
    return n;
}

static int g_lastId = 1;

static void one_line(void)
{
    char b[1100];
    int n = 0, i, words;
    static const char kinds[] = "DXWTIRQSIRQRRRDDXWBPBBGGGNNEEEOLVVYYUUJJZZFFKKK";   /* 2.4: V, Y, U; 2.5: J, Z, F; 2.6: K */
    char k = kinds[rnd() % (sizeof(kinds) - 1)];
    b[n++] = k;
    b[n++] = ' ';
    if (k == 'I') {
        static const char *pk[] = { "p", "a", "c", "t", "q", "pp", "m" };   /* 2.5: m */
        n += snprintf(b + n, 700 - n, "%d ", (rnd() % 4) ? g_lastId : (int)(rnd() % 20000));
        n += snprintf(b + n, 700 - n, "%s", pk[rnd() % 7]);
        words = (int)(rnd() % 10);
    } else if (k == 'R' || k == 'Q') {
        n += snprintf(b + n, 700 - n, "%d ", (rnd() % 5) ? g_lastId : (int)(rnd() % 20000));
        words = 1;
    } else if (k == 'E') {
        /* 2.3: a message: three numbers (or not), then any bytes, with and without the bars */
        int len = (int)(rnd() % 220);
        for (i = 0; i < 3 && rnd() % 8; i++)
            n += sprintf(b + n, " %d", (int)(rnd() % 4 ? rnd() % 100 : rnd()));
        b[n++] = ' ';
        for (i = 0; i < len && n < 690; i++)
            b[n++] = (rnd() % 5 == 0) ? '|' : (char)(rnd() % 255 + 1);
        words = 0;
    } else if (k == 'V' || k == 'Y' || k == 'J' || k == 'Z' || k == 'F') {
        /* 2.4: OBS, the graphs: numbers (some wrong), then bars and any bytes */
        int len = (int)(rnd() % 200), nums = (int)(rnd() % 14);
        if ((k == 'Z' || k == 'F') && rnd() % 2) {
            /* 2.5: a list of extracts as the PC writes it (now and then a name too long or without its kind) */
            int m = (int)(rnd() % 19);
            n += sprintf(b + n, " %d %d", (int)(rnd() % (m + 2)), m);
            for (i = 0; i < m && n < 650; i++) {
                int j, w = (int)(rnd() % 30);
                n += sprintf(b + n, "|%c:", "PSBX"[rnd() % 4]);
                for (j = 0; j < w; j++)
                    b[n++] = (char)('A' + rnd() % 26);
            }
            b[n] = 0;
            on_line(b, n);
            return;
        }
        for (i = 0; i < nums; i++)
            n += sprintf(b + n, " %d", (int)(rnd() % 4 ? (int)(rnd() % 40) - 3 : (int)rnd()));
        b[n++] = ' ';
        for (i = 0; i < len && n < 690; i++)
            b[n++] = (rnd() % 7 == 0) ? '|' : (rnd() % 3 ? (char)('"' + rnd() % 92) : (char)(rnd() % 255 + 1));
        words = 0;
    } else if (k == 'K' && rnd() % 3) {
        /* 2.6, 2.7: what runs on the PC as the PC writes it (now and then a count, a number or a name wrong) */
        int m = (int)(rnd() % 18), j;
        n += sprintf(b + n, "%d|", rnd() % 6 ? m : (int)(rnd() % 1000));
        for (j = (int)(rnd() % 70); j > 0 && n < 120; j--)
            b[n++] = (char)(rnd() % 3 ? ' ' + rnd() % 94 : rnd() % 255 + 1);
        if (rnd() % 8)
            n += sprintf(b + n, "|%d %d %d %d %d %d", (int)(rnd() % 1200), (int)(rnd() % 70000), (int)(rnd() % 70000),
                         (int)(rnd() % 3), (int)(rnd() % 3), (int)(rnd() % 2000));
        for (i = 0; i < m && n < 960; i++) {
            int w = (int)(rnd() % 40);
            n += sprintf(b + n, "|%d:%s:%d:%d:%d:", rnd() % 9 ? (int)(rnd() % 100000) : (int)rnd(),
                         rnd() % 2 ? "-" : rnd() % 2 ? "fh" : "xhfwz", (int)(rnd() % 70000), (int)(rnd() % 1200),
                         (int)(rnd() % 1000));
            for (j = 0; j < w && n < 1010; j++)
                b[n++] = (char)(rnd() % 4 ? 'a' + rnd() % 26 : rnd() % 255 + 1);
        }
        b[n] = 0;
        on_line(b, n);
        return;
    } else if (k == 'N') {
        /* 2.0: names; any bytes, with and without the bars */
        int len = (int)(rnd() % 200);
        for (i = 0; i < len && n < 690; i++)
            b[n++] = (rnd() % 6 == 0) ? '|' : (char)(rnd() % 255 + 1);
        words = 0;
    } else if (k == 'G') {
        words = (int)(rnd() % 4 ? 23 : rnd() % 30);
    } else {
        words = (int)(rnd() % 28);
    }
    for (i = 0; i < words && n < 690; i++) {
        if (b[n - 1] != ' ')
            b[n++] = ' ';
        if (k == 'R' && i == 1)
            n = word_b64(b, n, 700);
        else if ((k == 'I' && i >= 5) || (k == 'Q' && i == 1))
            n = (rnd() % 6 == 0) ? word_b64(b, n, 700) : word_hex(b, n, 700);
        else
            n = word_num(b, n, 700);
    }
    if (rnd() % 50 == 0)
        n = (int)(rnd() % 680);
    b[n] = 0;
    on_line(b, n);
    if (k == 'I' && rnd() % 3 == 0)
        g_lastId = (int)(rnd() % 9999) + 1;
}

/* a valid text slot or picture of a person, so that the drawing gets real data */
static void valid_picture(void)
{
    char b[700];
    int slot = (int)(rnd() % (PS_COUNT + 2)), id = (int)(rnd() % 9000) + 1, y, rows, x;
    if (slot == PS_COUNT + 1) {
        /* 2.5: the Tarkov map: 16 colours, 256 lines of 128 bytes (some short or long: given up) */
        int n = snprintf(b, sizeof(b), "I %d m 256 256 256 ", id);
        for (x = 0; x < 96; x++)
            b[n++] = "0123456789abcdef"[rnd() % 16];
        b[n] = 0;
        on_line(b, n);
        rows = 256;
        slot = rnd() % 4 == 0;          /* now and then a picture with a wrong line */
        for (y = 0; y < rows; y++) {
            static const char a[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
            int len = (slot && rnd() % 40 == 0) ? (int)(rnd() % 200) : 172, m = snprintf(b, sizeof(b), "R %d %d ", id, y);
            for (x = 0; x < len; x++)
                b[m++] = a[rnd() % 64];
            if (len == 172) {
                b[m - 1] = '=';                 /* 128 bytes: 42 groups of 3, then 2 */
                b[m - 2] = a[(rnd() % 16) * 4];
            }
            b[m] = 0;
            on_line(b, m);
        }
        if (g_xfOn) {
            snprintf(b, sizeof(b), "Q %d %d %08x", id, g_xfCount, g_xfCrc);
            on_line(b, (int)strlen(b));
        }
        return;
    }
    if (slot == 0) {
        int k = (int)(rnd() % AV_SLOTS);
        snprintf(b, sizeof(b), "I %d a %d 28 28 28 123456", id, k);
        on_line(b, (int)strlen(b));
        rows = 28;
    } else {
        snprintf(b, sizeof(b), "I %d p %d %d %d %d ffffff 9aa0a8 %d", id, slot, g_psW[slot], g_psH[slot],
                 g_psH[slot], (int)(rnd() % (unsigned)(g_psH[slot] + 1)));
        on_line(b, (int)strlen(b));
        rows = g_psH[slot];
    }
    for (y = 0; y < rows; y++) {
        int bytes = slot == 0 ? 56 : (int)(rnd() % (unsigned)(g_psW[slot] / 2 + 1));
        int n = snprintf(b, sizeof(b), "R %d %d ", id, y);
        BYTE raw[300];
        static const char a[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        for (x = 0; x < bytes; x++)
            raw[x] = (BYTE)rnd();
        /* base64 */
        for (x = 0; x + 2 < bytes; x += 3) {
            unsigned v = (unsigned)raw[x] << 16 | (unsigned)raw[x + 1] << 8 | raw[x + 2];
            b[n++] = a[v >> 18];
            b[n++] = a[(v >> 12) & 63];
            b[n++] = a[(v >> 6) & 63];
            b[n++] = a[v & 63];
        }
        if (bytes - x == 1) {
            unsigned v = (unsigned)raw[x] << 16;
            b[n++] = a[v >> 18];
            b[n++] = a[(v >> 12) & 63];
            b[n++] = '=';
            b[n++] = '=';
        } else if (bytes - x == 2) {
            unsigned v = (unsigned)raw[x] << 16 | (unsigned)raw[x + 1] << 8;
            b[n++] = a[v >> 18];
            b[n++] = a[(v >> 12) & 63];
            b[n++] = a[(v >> 6) & 63];
            b[n++] = '=';
        }
        b[n] = 0;
        on_line(b, n);
    }
    /* the check: the right answer is computed by the program itself, so it is complete */
    if (g_xfOn) {
        snprintf(b, sizeof(b), "Q %d %d %08x", id, g_xfCount, g_xfCrc);
        on_line(b, (int)strlen(b));
    }
}

int main(int argc, char **argv)
{
    unsigned rounds, r;
    g_seed = argc > 1 ? (unsigned)atoi(argv[1]) : 1u;
    rounds = argc > 2 ? (unsigned)atoi(argv[2]) : 20000u;
    snprintf(mock_dir, 512, "%s", argc > 3 ? argv[3] : "/tmp");
    g_npOn = 1;
    g_fb = g_fbOwn;
    g_fbMode = 2;
    g_state = ST_RUNNING;
    g_npBg = NPC_IDLE;
    md_init();
    g_connected = 1;
    g_haveRx = 1;

    for (r = 0; r < rounds; r++) {
        unsigned what = rnd() % 100;
        mock_tick += rnd() % 2000;
        g_lastRx = mock_tick;
        g_connected = (rnd() % 40) != 0;
        if (what < 55) {
            one_line();
        } else if (what < 60) {
            valid_picture();
        } else if (what < 80) {
            int x = (int)(rnd() % 520) - 20, y = (int)(rnd() % 320) - 20;
            on_down(NULL, x, y);
            if (rnd() % 2)
                on_move((int)(rnd() % 600) - 60, y);
            on_up(NULL, (int)(rnd() % 520) - 20, (int)(rnd() % 320) - 20);
        } else if (what < 85) {
            g_view = (int)(rnd() % V_COUNT);
            g_menuOpen = rnd() % 4 == 0;
            g_idleClock = rnd() % 3 == 0;
            g_grOpen = rnd() % 3 == 0;          /* 2.4: the graph, the lyrics */
            g_lyOpen = rnd() % 3 == 0;
            g_tmOpen = rnd() % 3 == 0;          /* 2.5: the Tarkov map, its list of extracts */
            g_tmPick = rnd() % 4 == 0 ? (int)(rnd() % 3) : 0;
        } else {
            int s = screen_now();
            md_tick();
            if (s == V_MUSIC)
                np_compose();
            else if (s >= 0)
                md_compose(s);
        }
        if (g_state != ST_RUNNING)
            g_state = ST_RUNNING;       /* "Close" in the menu: carry on */
    }
    /* every screen once more, in every state reached */
    for (r = 0; r < V_COUNT; r++) {
        g_menuOpen = r == 0;
        g_view = (int)(r ? r : 1);
        g_idleClock = 0;
        if (screen_now() == V_MUSIC)
            np_compose();
        else if (screen_now() >= 0)
            md_compose(screen_now());
    }
    for (r = 0; r < 3; r++) {           /* 2.4: the graph and the lyrics, with what was heard; 2.5: the map */
        g_menuOpen = 0;
        g_view = r == 2 ? V_GAME : r ? V_MUSIC : V_HUB;
        g_grOpen = g_lyOpen = g_tmOpen = 1;
        md_compose(screen_now());
    }
    printf("seed %s: %u rounds, %u good lines, %u bad%s\n", argc > 1 ? argv[1] : "1", rounds, g_rxOk, g_rxBad,
           g_tmHave ? ", a map arrived" : "");
    return 0;
}
