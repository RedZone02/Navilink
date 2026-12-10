/*
 * The Navigon program on a pseudo terminal, for tests with the real PC
 * program:  ./devsim LINKFILE MOCKDIR < script
 * It writes the name of the terminal for the PC side to LINKFILE, then
 * runs the program's timer every 10 ms in real time. The script (stdin)
 * has the commands of screens.c, and:
 *   #wait MS      let the program run for MS milliseconds
 *   #waitfor TEXT run until TEXT was received from the PC (at most 20 s)
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <termios.h>
#include <time.h>

#include "../navigon-src/navilink.c"

extern char mock_rxlog[];
extern int mock_rxlogn;

extern DWORD mock_tick;
extern char mock_tx[];
extern int mock_txn;
extern char mock_dir[];
extern int mock_port_fd;
extern int mock_invalid;

FARPROC mock_proc(LPCWSTR name);
FARPROC mock_proc(LPCWSTR name) { (void)name; return NULL; }


static DWORD now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (DWORD)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

static void shot(const char *path)
{
    int screen = screen_now(), x, y;
    FILE *f;
    if (screen == V_MUSIC)
        np_compose();
    else if (screen >= 0) {
        g_npWas = 0;
        md_compose(screen);
    } else {
        printf("shot %s: plain screen (connected %d)\n", path, g_connected);
        fflush(stdout);
        return;
    }
    f = fopen(path, "wb");
    fprintf(f, "P6\n%d %d\n255\n", NP_W, NP_H);
    for (y = 0; y < NP_H; y++) {
        WORD *row = fb_row(y);
        for (x = 0; x < NP_W; x++) {
            unsigned c = row[x];
            fputc((int)((((c >> 11) & 31) * 255 + 15) / 31), f);
            fputc((int)((((c >> 5) & 63) * 255 + 31) / 63), f);
            fputc((int)(((c & 31) * 255 + 15) / 31), f);
        }
    }
    fclose(f);
    printf("shot %s (screen %d)\n", path, screen);
    fflush(stdout);
}

/* on_line is wrapped to remember what came */
static void run(DWORD ms, const char *waitfor)
{
    DWORD end = now_ms() + ms;
    while ((int)(end - now_ms()) > 0) {
        mock_tick = now_ms();
        tick(NULL);
        if (waitfor && strstr(mock_rxlog, waitfor))
            return;
        usleep(10000);
    }
    if (waitfor) {
        printf("FAIL: \"%s\" did not arrive\n", waitfor);
        exit(1);
    }
}

int main(int argc, char **argv)
{
    char line[4096];
    int fd = posix_openpt(O_RDWR | O_NOCTTY), failures = 0;
    struct termios tio;
    FILE *lf;
    if (argc < 3 || fd < 0 || grantpt(fd) || unlockpt(fd))
        return 2;
    tcgetattr(fd, &tio);
    cfmakeraw(&tio);
    tcsetattr(fd, TCSANOW, &tio);
    fcntl(fd, F_SETFL, O_NONBLOCK);
    snprintf(mock_dir, 512, "%s", argv[2]);
    lf = fopen(argv[1], "w");
    fprintf(lf, "%s\n", ptsname(fd));
    fclose(lf);
    mock_port_fd = fd;

    mock_tick = now_ms();
    g_t0 = mock_tick;
    find_exe_dir();
    log_open();
    g_npOn = 1;
    g_fb = g_fbOwn;
    g_fbMode = 2;
    g_fbFlip = 1;
    g_npBg = NPC_IDLE;
    g_state = ST_RUNNING;
    g_usbOk = 1;
    g_portOpen = 1;
    g_port = (HANDLE)(long)0x7001;
    g_lastAc = 1;
    g_acKicked = 1;
    md_init();

    while (fgets(line, sizeof(line), stdin)) {
        int n = (int)strlen(line), a, b;
        char word[600];
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r'))
            line[--n] = 0;
        if (!n || line[0] != '#')
            continue;
        if (sscanf(line, "#wait %d", &a) == 1) {
            run((DWORD)a, NULL);
        } else if (!strncmp(line, "#waitfor ", 9)) {
            run(20000, line + 9);
        } else if (sscanf(line, "#view %d", &a) == 1) {
            md_open_view(a);
        } else if (!strcmp(line, "#menu")) {
            g_menuOpen = 1;
            g_dirty = 1;
        } else if (sscanf(line, "#down %d %d", &a, &b) == 2) {
            on_down(NULL, a, b);
        } else if (sscanf(line, "#move %d %d", &a, &b) == 2) {
            on_move(a, b);
        } else if (sscanf(line, "#up %d %d", &a, &b) == 2) {
            on_up(NULL, a, b);
        } else if (sscanf(line, "#shot %599s", word) == 1) {
            shot(word);
        } else if (!strncmp(line, "#expect ", 8)) {
            mock_tx[mock_txn] = 0;
            if (!strstr(mock_tx, line + 8)) {
                printf("FAIL: expected \"%s\" in what the Navigon sent\n", line + 8);
                failures++;
            }
        } else if (!strcmp(line, "#clear")) {
            mock_txn = 0;
            mock_rxlogn = 0;
            mock_rxlog[0] = 0;
        } else if (!strcmp(line, "#state")) {
            printf("state: connected %d screen %d view %d | dc %d n %d sp %d mu %d | mx list %d page %d/%d n %d"
                   " vol0 %d | wx %d | tm %d | pics t%d c%d p%d,%d,%d,%d a0 %d | rx ok %u bad %u\n",
                   g_connected, screen_now(), g_view, g_dcSt, g_dcN, g_dcSp, g_dcMu, g_mxList, g_mxPage,
                   g_mxPages, g_mxN, g_mxVol[0], g_wxOk, g_tmOk, g_textId, g_coverId, g_psHave[1], g_psHave[2],
                   g_psHave[3], g_psHave[4], g_avHave[0], g_rxOk, g_rxBad);
            fflush(stdout);
        }
    }
    mock_tx[mock_txn] = 0;
    printf("%s\n", failures ? "FAILED" : "ok");
    return failures ? 1 : 0;
}
