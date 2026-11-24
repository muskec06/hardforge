/*
 * Host implementation of hf_hal: every HAL call is a JSON-lines RPC to the
 * HardForge virtual board (hardforge/emu/bus.py) over TCP 127.0.0.1:$HF_BUS_PORT.
 * Time is virtual and owned by the board, so runs are deterministic and a
 * 60 s scenario finishes in milliseconds.
 */
#define _POSIX_C_SOURCE 200809L
#include "hf_hal.h"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static int  g_fd = -1;
static char g_resp[8192];

static void die(const char *msg) {
    fprintf(stderr, "[hf_hal_host] %s\n", msg);
    _exit(3);
}

static void hex_encode(const uint8_t *in, size_t n, char *out) {
    static const char *h = "0123456789abcdef";
    for (size_t i = 0; i < n; i++) {
        out[2 * i]     = h[in[i] >> 4];
        out[2 * i + 1] = h[in[i] & 15];
    }
    out[2 * n] = 0;
}

static int hexval(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void send_all(const char *buf, size_t n) {
    while (n) {
        ssize_t w = send(g_fd, buf, n, 0);
        if (w <= 0) die("bus write failed");
        buf += w;
        n -= (size_t)w;
    }
}

/* Read one '\n'-terminated line into g_resp. */
static void recv_line(void) {
    size_t n = 0;
    for (;;) {
        char c;
        ssize_t r = recv(g_fd, &c, 1, 0);
        if (r <= 0) die("bus closed");
        if (c == '\n') break;
        if (n + 1 < sizeof g_resp) g_resp[n++] = c;
    }
    g_resp[n] = 0;
}

static const char *field(const char *key) {
    static char pat[64];
    snprintf(pat, sizeof pat, "\"%s\":", key);
    const char *p = strstr(g_resp, pat);
    return p ? p + strlen(pat) : NULL;
}

/* Send a request; handles the board's "exit" signal (scenario finished). */
static void rpc(const char *fmt, ...) {
    char req[4096];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(req, sizeof req - 2, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= sizeof req - 2) die("request too long");
    req[n++] = '\n';
    send_all(req, (size_t)n);
    recv_line();
    const char *ex = field("exit");
    if (ex && strncmp(ex, "true", 4) == 0) {
        fflush(stdout);
        close(g_fd);
        exit(0);
    }
}

static long field_long(const char *key, long dflt) {
    const char *p = field(key);
    return p ? strtol(p, NULL, 10) : dflt;
}

static int field_ok(void) {
    const char *p = field("ok");
    return p && strncmp(p, "true", 4) == 0;
}

void hf_init(void) {
    if (g_fd >= 0) return;
    const char *port = getenv("HF_BUS_PORT");
    if (!port) die("HF_BUS_PORT not set (run under `hardforge emulate`)");
    g_fd = socket(AF_INET, SOCK_STREAM, 0);
    if (g_fd < 0) die("socket()");
    int one = 1;
    setsockopt(g_fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_port = htons((uint16_t)atoi(port));
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(g_fd, (struct sockaddr *)&a, sizeof a) != 0) die("connect() to virtual board failed");
    rpc("{\"op\":\"hello\",\"hal\":\"host\",\"version\":1}");
}

void hf_gpio_init(const hf_pin_t *p) {
    rpc("{\"op\":\"gpio_init\",\"pin\":\"%s\",\"dir\":%d}", p->name, p->dir);
}

void hf_gpio_write(const hf_pin_t *p, int level) {
    rpc("{\"op\":\"gpio_write\",\"pin\":\"%s\",\"v\":%d}", p->name, level ? 1 : 0);
}

int hf_gpio_read(const hf_pin_t *p) {
    rpc("{\"op\":\"gpio_read\",\"pin\":\"%s\"}", p->name);
    return (int)field_long("v", 0);
}

hf_status_t hf_i2c_write_read(int bus, uint8_t addr, const uint8_t *tx, size_t txn, uint8_t *rx, size_t rxn) {
    char txhex[1025];
    if (txn > 512) return HF_ERR_IO;
    hex_encode(tx ? tx : (const uint8_t *)"", txn, txhex);
    rpc("{\"op\":\"i2c\",\"bus\":%d,\"addr\":%u,\"tx\":\"%s\",\"rx_len\":%u}",
        bus, addr, txhex, (unsigned)rxn);
    if (!field_ok()) {
        const char *e = field("err");
        return (e && strstr(e, "nack")) ? HF_ERR_NACK : HF_ERR_IO;
    }
    const char *p = field("rx");
    if (rxn && p && *p == '"') {
        p++;
        for (size_t i = 0; i < rxn; i++) {
            int hi = hexval(p[2 * i]), lo = hexval(p[2 * i + 1]);
            if (hi < 0 || lo < 0) return HF_ERR_IO;
            rx[i] = (uint8_t)(hi << 4 | lo);
        }
    }
    return HF_OK;
}

void hf_uart_write(int port, const char *data, size_t len) {
    char hex[2 * 512 + 1];
    while (len) {
        size_t chunk = len > 512 ? 512 : len;
        hex_encode((const uint8_t *)data, chunk, hex);
        rpc("{\"op\":\"uart\",\"port\":%d,\"data\":\"%s\"}", port, hex);
        data += chunk;
        len -= chunk;
    }
}

void hf_uart_printf(int port, const char *fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n > 0) hf_uart_write(port, buf, (size_t)(n < (int)sizeof buf ? n : (int)sizeof buf - 1));
}

int hf_adc_read_mv(const hf_pin_t *p) {
    rpc("{\"op\":\"adc\",\"pin\":\"%s\"}", p->name);
    return (int)field_long("mv", 0);
}

uint32_t hf_millis(void) {
    rpc("{\"op\":\"millis\"}");
    return (uint32_t)field_long("v", 0);
}

void hf_delay_ms(uint32_t ms) {
    rpc("{\"op\":\"delay\",\"ms\":%u}", ms);
}

void hf_watchdog_kick(void) {
    rpc("{\"op\":\"wdt_kick\"}");
}
