/* The 64-bit divisions LVGL's code calls (the payload links no compiler runtime).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */

typedef unsigned long long u64;

u64 __udivdi3(u64 a, u64 b);
long long __divdi3(long long a, long long b);

u64 __udivdi3(u64 a, u64 b) {
    u64 q = 0, r = 0;
    int i;
    if (!(a >> 32) && !(b >> 32)) return (unsigned)a / (unsigned)b;
    for (i = 63; i >= 0; --i) {
        r = r << 1 | (a >> i & 1);
        if (r >= b) r -= b, q |= 1ull << i;
    }
    return q;
}

long long __divdi3(long long a, long long b) {
    u64 q = __udivdi3(a < 0 ? -(u64)a : (u64)a, b < 0 ? -(u64)b : (u64)b);
    return (long long)((a < 0) != (b < 0) ? -q : q);
}
