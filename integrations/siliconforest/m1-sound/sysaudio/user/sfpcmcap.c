/* SPDX-License-Identifier: MIT */
/*
 * sfpcmcap: a silent output device for coreaudiod, and the check of what arrived there. For a
 * machine without sound hardware (QEMU); nothing here opens a sound device.
 *
 *   sfpcmcap capture -o <new file.wav> [-s seconds kept, 1..60] [-t seconds to run, 1..600]
 *   sfpcmcap verify -l <left Hz> -r <right Hz> -s <seconds> [-d dB below full scale]
 *                   [-g faults allowed per channel] <file.wav>
 *
 * capture makes a raw pseudo-terminal and prints "sfpcmcap: node <path>": a character device that
 * coreaudiod takes as COREAUDIOD_SPEAKER_DEVICE and writes signed 16-bit little-endian stereo
 * frames at 48000 Hz to. The first -s seconds of them (default 20) go into the file; later ones
 * are read and dropped, so that the server never blocks on a full queue. It ends on SIGINT or
 * SIGTERM, or after -t seconds (default 120), with what is still queued. Exit status: 0 frames
 * captured, 1 error, 2 usage, 3 nothing arrived, 4 the stream ended inside a frame.
 *
 * verify expects one sine per channel, each of them anywhere in the file, and fits it in blocks of
 * 100 ms from the channel's first sample that is not zero. A fault is a block with another level
 * (1 dB) or anything else in it (40 dB below the tone), or a phase step between two good blocks.
 * Exit status: 0 both channels are as asked, 1 they are not, 2 usage or not a file of capture's.
 */
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define RATE 48000
#define FRAME 4
#define HEADER 44
#define MAX_KEPT 60
#define BLOCK (RATE / 10)
#define TWO_PI 6.283185307179586

static volatile sig_atomic_t sStop;

static void
stop(int sig)
{
    (void)sig;
    sStop = 1;
}

static int
usage(void)
{
    fprintf(stderr, "usage: sfpcmcap capture -o new.wav [-s 1..60] [-t 1..600]\n"
            "       sfpcmcap verify -l hertz -r hertz -s seconds [-d dB] [-g faults] file.wav\n");
    return 2;
}

/* the whole argument as a number in [low, high] */
static int
number(const char *s, double low, double high, double *out)
{
    char *end;

    errno = 0;
    *out = strtod(s, &end);
    return end != s && *end == 0 && errno == 0 && *out >= low && *out <= high;
}

static double
seconds(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void
put32(uint8_t *p, uint32_t v)
{
    for (int i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (8 * i));
}

static uint32_t
get32(const uint8_t *p)
{
    return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* the only header written and the only one read: PCM, 2 channels, RATE, 16 bits */
static void
header(uint8_t h[HEADER], uint32_t bytes)
{
    memcpy(h, "RIFF\0\0\0\0WAVEfmt \20\0\0\0\1\0\2\0", 24);
    put32(h + 4, bytes + HEADER - 8);
    put32(h + 24, RATE);
    put32(h + 28, RATE * FRAME);
    memcpy(h + 32, "\4\0\20\0data", 8);
    put32(h + 40, bytes);
}

static int
writeAll(int fd, const uint8_t *p, size_t n)
{
    while (n > 0) {
        ssize_t w = write(fd, p, n);

        if (w < 0 && errno == EINTR)
            continue;
        if (w <= 0)
            return 0;
        p += w;
        n -= (size_t)w;
    }
    return 1;
}

/* a raw pty; the slave stays open here, so the writer may close and open it again */
static int
openPty(int *slave, const char **path)
{
    struct termios t;
    int master = posix_openpt(O_RDWR | O_NOCTTY);

    if (master < 0 || grantpt(master) != 0 || unlockpt(master) != 0 || !(*path = ptsname(master)))
        return -1;
    if ((*slave = open(*path, O_RDWR | O_NOCTTY)) < 0 || tcgetattr(*slave, &t) != 0)
        return -1;
    cfmakeraw(&t);
    if (tcsetattr(*slave, TCSANOW, &t) != 0 || fcntl(master, F_SETFL, O_NONBLOCK) != 0)
        return -1;
    return master;
}

static int
capture(int argc, char **argv)
{
    static uint8_t buf[65536];
    const char *out = NULL, *path = NULL;
    double keep = 20, limit = 120;
    uint64_t total = 0, kept = 0;
    uint8_t h[HEADER];
    int c, slave = -1;

    while ((c = getopt(argc, argv, "o:s:t:")) != -1) {
        if (c == 'o')
            out = optarg;
        else if (!(c == 's' && number(optarg, 1, MAX_KEPT, &keep)) && !(c == 't' && number(optarg, 1, 600, &limit)))
            return usage();
    }
    if (!out || optind != argc)
        return usage();

    struct sigaction sa = { .sa_handler = stop };
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);

    int fd = open(out, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    /* no data in the header until the end: verify refuses what an interrupted run left */
    header(h, 0);
    if (fd < 0 || !writeAll(fd, h, HEADER)) {
        fprintf(stderr, "sfpcmcap: %s: %s\n", out, strerror(errno));
        return 1;
    }
    int master = openPty(&slave, &path);
    if (master < 0) {
        fprintf(stderr, "sfpcmcap: no pseudo-terminal: %s\n", strerror(errno));
        return 1;
    }
    printf("sfpcmcap: node %s\n", path);
    fflush(stdout);

    uint64_t room = (uint64_t)(keep * RATE) * FRAME;
    double end = seconds() + limit, drain = 0;
    const char *why = NULL;
    for (;;) {
        struct timeval tv = { 0, 100000 };
        fd_set set;
        double now = seconds();

        if (!why && (sStop || now >= end)) {
            why = sStop ? "stopped" : "time limit";
            drain = now + 1;
        }
        /* a writer that goes on does not hold up the end */
        if (why && now >= drain)
            break;
        FD_ZERO(&set);
        FD_SET(master, &set);
        int ready = select(master + 1, &set, NULL, NULL, &tv);
        if (ready < 0 && errno != EINTR) {
            fprintf(stderr, "sfpcmcap: select: %s\n", strerror(errno));
            return 1;
        }
        if (ready == 0 && why)
            break;
        if (ready <= 0)
            continue;
        ssize_t n = read(master, buf, sizeof(buf));
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0) {
            fprintf(stderr, "sfpcmcap: reading the pseudo-terminal: %s\n", n ? strerror(errno) : "end of file");
            return 1;
        }
        size_t take = (uint64_t)n < room - kept ? (size_t)n : (size_t)(room - kept);
        if (!writeAll(fd, buf, take)) {
            fprintf(stderr, "sfpcmcap: writing %s: %s\n", out, strerror(errno));
            return 1;
        }
        kept += take;
        total += (uint64_t)n;
    }

    uint32_t tail = (uint32_t)(kept % FRAME);
    kept -= tail;
    header(h, (uint32_t)kept);
    if (ftruncate(fd, (off_t)(HEADER + kept)) != 0 || lseek(fd, 0, SEEK_SET) != 0 || !writeAll(fd, h, HEADER) ||
        close(fd) != 0) {
        fprintf(stderr, "sfpcmcap: finishing %s: %s\n", out, strerror(errno));
        return 1;
    }
    printf("sfpcmcap: %s: %llu bytes arrived, %llu frames (%.2f s) kept, %llu bytes dropped, %u left over\n", why,
           (unsigned long long)total, (unsigned long long)kept / FRAME, (double)kept / FRAME / RATE,
           (unsigned long long)(total - kept - tail), (unsigned)(total % FRAME));
    return total == 0 ? 3 : total % FRAME ? 4 : 0;
}

static int
sample(const uint8_t *pcm, size_t frame, int channel)
{
    const uint8_t *p = pcm + frame * FRAME + channel * 2;

    return (int16_t)(p[0] | p[1] << 8);
}

/* one channel against a sine of that frequency, level and length */
static int
channelOk(const uint8_t *pcm, size_t frames, int channel, double hertz, double db, double length, double allowed)
{
    const char *name = channel ? "right" : "left";
    double want = 32768.0 * pow(10, -db / 20), w = TWO_PI * hertz / RATE, sum = 0, last = 0;
    size_t first = 0, past = frames;
    unsigned blocks = 0, bad = 0, steps = 0;
    int follows = 0;

    while (first < frames && sample(pcm, first, channel) == 0)
        first++;
    if (first == frames) {
        printf("sfpcmcap: %s: FAIL, silent\n", name);
        return 0;
    }
    while (sample(pcm, past - 1, channel) == 0)
        past--;
    for (size_t at = first; at + BLOCK <= past; at += BLOCK) {
        double ss = 0, cc = 0, sc = 0, xs = 0, xc = 0, rest = 0;

        for (size_t i = 0; i < BLOCK; i++) {
            double a = w * (double)(at - first + i), s = sin(a), k = cos(a), x = sample(pcm, at + i, channel);

            ss += s * s; cc += k * k; sc += s * k; xs += x * s; xc += x * k;
        }
        double det = ss * cc - sc * sc, a = (xs * cc - xc * sc) / det, b = (xc * ss - xs * sc) / det;
        double amplitude = hypot(a, b), phase = atan2(b, a);
        for (size_t i = 0; i < BLOCK; i++) {
            double t = w * (double)(at - first + i), e = sample(pcm, at + i, channel) - a * sin(t) - b * cos(t);

            rest += e * e;
        }
        rest = sqrt(rest / BLOCK);
        blocks++;
        sum += amplitude;
        if (fabs(20 * log10((amplitude + 1e-9) / want)) > 1 || rest > amplitude / sqrt(2) / 100) {
            bad++;
            follows = 0;
            continue;
        }
        if (follows && fabs(remainder(phase - last, TWO_PI)) > 0.05)
            steps++;
        last = phase;
        follows = 1;
    }
    double span = (double)(past - first) / RATE;
    int ok = blocks > 0 && bad + steps <= allowed && fabs(span - length) <= 0.25;
    printf("sfpcmcap: %s: %s, %.0f Hz, %.3f s (asked %.3f), %.1f dBFS (asked %.1f), %u blocks, %u bad, %u phase steps\n",
           name, ok ? "ok" : "FAIL", hertz, span, length, blocks ? 20 * log10((sum / blocks + 1e-9) / 32768) : -999.0, -db,
           blocks, bad, steps);
    return ok;
}

static int
verify(int argc, char **argv)
{
    double left = 0, right = 0, length = 0, db = 20, allowed = 0;
    uint8_t h[HEADER], expected[HEADER];
    struct stat st;
    int c;

    while ((c = getopt(argc, argv, "l:r:s:d:g:")) != -1) {
        int ok = c == 'l' ? number(optarg, 20, 20000, &left) : c == 'r' ? number(optarg, 20, 20000, &right)
            : c == 's' ? number(optarg, 0.5, MAX_KEPT, &length) : c == 'd' ? number(optarg, 0, 60, &db)
            : c == 'g' ? number(optarg, 0, 1000, &allowed) : 0;
        if (!ok)
            return usage();
    }
    if (left == 0 || right == 0 || length == 0 || optind + 1 != argc)
        return usage();

    FILE *f = fopen(argv[optind], "rb");
    if (!f || fstat(fileno(f), &st) != 0 || !S_ISREG(st.st_mode) || fread(h, 1, HEADER, f) != HEADER) {
        fprintf(stderr, "sfpcmcap: cannot read %s\n", argv[optind]);
        return 2;
    }
    uint32_t bytes = get32(h + 40);
    header(expected, bytes);
    if (memcmp(h, expected, HEADER) != 0 || bytes == 0 || bytes % FRAME || bytes > MAX_KEPT * RATE * FRAME ||
        st.st_size != (off_t)bytes + HEADER) {
        fprintf(stderr, "sfpcmcap: %s is not a finished capture\n", argv[optind]);
        return 2;
    }
    uint8_t *pcm = malloc(bytes);
    if (!pcm || fread(pcm, 1, bytes, f) != bytes) {
        fprintf(stderr, "sfpcmcap: cannot read %s\n", argv[optind]);
        return 2;
    }
    fclose(f);
    /* both are always measured and printed */
    int ok = channelOk(pcm, bytes / FRAME, 0, left, db, length, allowed);
    ok &= channelOk(pcm, bytes / FRAME, 1, right, db, length, allowed);
    free(pcm);
    return ok ? 0 : 1;
}

int
main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "capture"))
        return capture(argc - 1, argv + 1);
    if (argc > 1 && !strcmp(argv[1], "verify"))
        return verify(argc - 1, argv + 1);
    return usage();
}
