/* Native host accelerator for test/pod/harness.py: C-level UC_HOOK_BLOCK instruction counting,
 * C-level libm hooks (pow/cos/sin/sqrt), and low-overhead register/memory helpers.
 * Compiled once per content hash into work/cache/fast_uc/ with no external header dependencies:
 * Unicorn function pointers and register IDs are passed at load time by harness.py.
 */
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef int (*fn_emu_stop)(void *);
typedef int (*fn_reg_rw)(void *, int, void *);
typedef int (*fn_mem_rw)(void *, uint64_t, void *, size_t);

static fn_emu_stop g_emu_stop;
static fn_reg_rw g_reg_read, g_reg_write;
static fn_mem_rw g_mem_read, g_mem_write;
static int g_a0, g_a1, g_a2, g_a3, g_sp, g_v0, g_ra, g_pc, g_f0, g_f12, g_f14;
static const uint8_t g_zeros[65536] = {0};
static uint8_t g_copybuf[65536];

typedef struct {
    uint32_t mask;        /* bit 0: memcpy, bit 1: memmove, bit 2: memset */
    uint32_t hi_scratch;
    uint32_t hi_heap;
    uint32_t scratch_lo;
    uint32_t scratch_hi;
    uint32_t heap_lo;
    uint32_t heap_hi;
    int32_t err;          /* last uc_err from g_mem_read/g_mem_write (0 = ok) */
} fast_mem_state_t;

typedef struct {
    fast_mem_state_t *st;
    uint32_t bit;
} fast_mem_ctx_t;

static inline void track_dst(fast_mem_state_t *st, uint32_t dst, uint32_t n) {
    uint64_t end = (uint64_t)dst + n;
    if (dst >= st->scratch_lo && dst < st->scratch_hi) {
        if (end > st->scratch_hi) end = st->scratch_hi;
        if (end > st->hi_scratch) st->hi_scratch = (uint32_t)end;
    } else if (dst >= st->heap_lo && dst < st->heap_hi) {
        if (end > st->heap_hi) end = st->heap_hi;
        if (end > st->hi_heap) st->hi_heap = (uint32_t)end;
    }
}

void fast_mem_cb(void *uc, uint64_t address, uint32_t size, void *ud) {
    (void)address; (void)size;
    fast_mem_ctx_t *ctx = (fast_mem_ctx_t *)ud;
    fast_mem_state_t *st = ctx->st;
    if (!(st->mask & ctx->bit)) return;
    uint64_t a0 = 0, a1 = 0, a2 = 0, ra = 0;
    g_reg_read(uc, g_a0, &a0);
    g_reg_read(uc, g_a1, &a1);
    g_reg_read(uc, g_a2, &a2);
    g_reg_read(uc, g_ra, &ra);
    uint32_t dst = (uint32_t)a0, n = (uint32_t)a2;
    int err = 0;
    if (n > 0) {
        track_dst(st, dst, n);
        if (ctx->bit == 4u) {
            /* memset */
            uint8_t val = (uint8_t)(a1 & 0xffu);
            if (val == 0) {
                uint64_t p = dst;
                size_t rem = n;
                while (rem > 0) {
                    size_t chunk = rem > sizeof(g_zeros) ? sizeof(g_zeros) : rem;
                    err = g_mem_write(uc, p, (void *)g_zeros, chunk);
                    if (err) break;
                    p += chunk;
                    rem -= chunk;
                }
            } else {
                size_t first = n > sizeof(g_copybuf) ? sizeof(g_copybuf) : n;
                memset(g_copybuf, val, first);
                uint64_t p = dst;
                size_t rem = n;
                while (rem > 0) {
                    size_t chunk = rem > sizeof(g_copybuf) ? sizeof(g_copybuf) : rem;
                    err = g_mem_write(uc, p, g_copybuf, chunk);
                    if (err) break;
                    p += chunk;
                    rem -= chunk;
                }
            }
        } else {
            /* memcpy / memmove: read whole source before writing so overlap is always safe */
            uint32_t src = (uint32_t)a1;
            uint8_t *buf = n <= sizeof(g_copybuf) ? g_copybuf : (uint8_t *)malloc(n);
            if (buf) {
                err = g_mem_read(uc, src, buf, n);
                if (!err) err = g_mem_write(uc, dst, buf, n);
                if (buf != g_copybuf) free(buf);
            } else if (dst > src && (uint64_t)dst < (uint64_t)src + n) {
                size_t rem = n;
                while (rem > 0) {
                    size_t chunk = rem > sizeof(g_copybuf) ? sizeof(g_copybuf) : rem;
                    rem -= chunk;
                    err = g_mem_read(uc, (uint64_t)src + rem, g_copybuf, chunk);
                    if (err) break;
                    err = g_mem_write(uc, (uint64_t)dst + rem, g_copybuf, chunk);
                    if (err) break;
                }
            } else {
                size_t off = 0;
                while (off < n) {
                    size_t chunk = (n - off) > sizeof(g_copybuf) ? sizeof(g_copybuf) : (n - off);
                    err = g_mem_read(uc, (uint64_t)src + off, g_copybuf, chunk);
                    if (err) break;
                    err = g_mem_write(uc, (uint64_t)dst + off, g_copybuf, chunk);
                    if (err) break;
                    off += chunk;
                }
            }
        }
    }
    if (err) {
        st->err = err;
        g_emu_stop(uc);
        return;
    }
    g_reg_write(uc, g_v0, &a0);
    g_reg_write(uc, g_pc, &ra);
}

void fast_uc_init(void *emu_stop, void *reg_read, void *reg_write, void *mem_read, void *mem_write,
                  int a0, int a1, int a2, int a3, int sp, int v0, int ra, int pc, int f0, int f12, int f14) {
    g_emu_stop = (fn_emu_stop)emu_stop;
    g_reg_read = (fn_reg_rw)reg_read;
    g_reg_write = (fn_reg_rw)reg_write;
    g_mem_read = (fn_mem_rw)mem_read;
    g_mem_write = (fn_mem_rw)mem_write;
    g_a0 = a0; g_a1 = a1; g_a2 = a2; g_a3 = a3; g_sp = sp;
    g_v0 = v0; g_ra = ra; g_pc = pc;
    g_f0 = f0; g_f12 = f12; g_f14 = f14;
}

typedef struct {
    int64_t icount;
    int64_t limit;
    uint32_t stub_base;
} block_state_t;

int fast_uc_abi(size_t block_sz, size_t mem_sz, size_t ctx_sz, size_t err_off) {
    return block_sz == sizeof(block_state_t)
        && mem_sz == sizeof(fast_mem_state_t)
        && ctx_sz == sizeof(fast_mem_ctx_t)
        && err_off == offsetof(fast_mem_state_t, err);
}

void fast_block_cb(void *uc, uint64_t address, uint32_t size, void *ud) {
    block_state_t *s = (block_state_t *)ud;
    if (((uint32_t)address & 0xffff0000u) == s->stub_base) return;
    s->icount += (int64_t)(size >> 2);
    if (s->icount > s->limit) g_emu_stop(uc);
}

void fast_math_cb(void *uc, uint64_t address, uint32_t size, void *ud) {
    (void)address; (void)size;
    int kind = (int)(intptr_t)ud;
    uint64_t raw1 = 0, raw2 = 0, ra = 0, zero = 0, out = 0;
    double x, y, r;
    g_reg_read(uc, g_f12, &raw1);
    g_reg_read(uc, g_ra, &ra);
    memcpy(&x, &raw1, 8);
    if (kind == 1) {
        g_reg_read(uc, g_f14, &raw2);
        memcpy(&y, &raw2, 8);
        r = pow(x, y);
    } else if (kind == 2) {
        r = cos(x);
    } else if (kind == 3) {
        r = sin(x);
    } else {
        r = sqrt(x);
    }
    memcpy(&out, &r, 8);
    g_reg_write(uc, g_f0, &out);
    g_reg_write(uc, g_v0, &zero);
    g_reg_write(uc, g_pc, &ra);
}

int fast_read_word(void *uc, uint64_t addr, uint32_t *out) {
    return g_mem_read(uc, addr, out, 4);
}

int fast_write_word(void *uc, uint64_t addr, uint32_t val) {
    return g_mem_write(uc, addr, &val, 4);
}

int fast_read_cstr(void *uc, uint64_t addr, uint8_t *buf, size_t cap, size_t *out_len) {
    size_t pos = 0;
    while (addr && pos < cap) {
        size_t chunk = 256 - (size_t)(addr & 255u);
        if (chunk > cap - pos) chunk = cap - pos;
        int e = g_mem_read(uc, addr, buf + pos, chunk);
        if (e) return e;
        uint8_t *nul = (uint8_t *)memchr(buf + pos, 0, chunk);
        if (nul) {
            *out_len = (size_t)(nul - buf);
            return 0;
        }
        pos += chunk;
        addr += chunk;
    }
    *out_len = pos;
    return 0;
}

int fast_read_args5(void *uc, uint32_t *out5) {
    uint64_t v = 0;
    int regs[5] = {g_a0, g_a1, g_a2, g_a3, g_sp};
    for (int i = 0; i < 5; i++) {
        v = 0;
        int e = g_reg_read(uc, regs[i], &v);
        if (e) return e;
        out5[i] = (uint32_t)v;
    }
    return 0;
}

int fast_ret(void *uc, uint32_t v0) {
    uint64_t ra = 0, rv = (uint64_t)v0;
    int e = g_reg_read(uc, g_ra, &ra);
    if (e) return e;
    e = g_reg_write(uc, g_v0, &rv);
    if (e) return e;
    return g_reg_write(uc, g_pc, &ra);
}

int fast_mem_zero(void *uc, uint64_t addr, size_t size) {
    while (size > 0) {
        size_t n = size > sizeof(g_zeros) ? sizeof(g_zeros) : size;
        int e = g_mem_write(uc, addr, (void *)g_zeros, n);
        if (e) return e;
        addr += n;
        size -= n;
    }
    return 0;
}
