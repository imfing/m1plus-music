/* NetEase stream cache demo-side control (patch/nestream.c): publishes the hciplayer stream tap's control record for a
 * While Playing session, bounds it by the offline cache and card free space, and removes the control and stream files
 * on stop/boot/cancel. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "netfile.h"
#include "neapi.h"
#include "neaudio.h"
#include "radio.h"
#include "streamtap.h"
#include "nestream.h"

#define NS_DNAME 11 /* struct dirent (MIPS o32): d_name at 11 */
#define NS_HOST "music.126.net"

static struct {
    unsigned gen, next_gen, max_total, active;
} ns __attribute__((section(".scratch")));

static void ns_clear_dir(void) {
    void *d = opendir(STREAMTAP_DIR);
    if (!d) return;
    char *e;
    while ((e = readdir(d)) != (char *)0) {
        const char *nm = e + NS_DNAME;
        if (!nm[0] || !strcmp(nm, ".") || !strcmp(nm, "..")) continue;
        char path[sizeof(STREAMTAP_DIR) + 264];
        snprintf(path, sizeof path, STREAMTAP_DIR "/%s", nm);
        unlink(path);
    }
    closedir(d);
}

static void ns_fill_ctl(streamtap_ctl_t *ctl, unsigned gen, unsigned max_total) {
    memset(ctl, 0, sizeof *ctl);
    memcpy(ctl->magic, STREAMTAP_MAGIC, sizeof ctl->magic);
    ctl->gen = gen;
    ctl->max_total = max_total;
    ctl->max_file = max_total < STREAMTAP_FILE_MAX ? max_total : STREAMTAP_FILE_MAX;
    memcpy(ctl->host, NS_HOST, sizeof NS_HOST);
}

void ne_stream_disable(void) {
    unlink(STREAMTAP_CTL);
    unlink(STREAMTAP_CTL ".tmp");
    if (m1_card_mounted()) ns_clear_dir();
    ns.gen = 0;
    ns.max_total = 0;
    ns.active = 0;
}

int ne_stream_enable(void) {
    unsigned kb = 0;
    if (ne_cache_mode() != NE_CACHE_BACKGROUND || home_off() || !m1_card_mounted() || rd_running() ||
        get_wifisignal() <= 0 || ne_api_guard() != NE_OK || ne_cache_index_unreadable()) {
        ne_stream_disable();
        return 0;
    }
    mkdir(CARD_DIR, 0755);
    mkdir(NE_AUDIO_DIR, 0755);
    if (!m1_free_kb(NE_AUDIO_DIR, &kb)) {
        ne_stream_disable();
        return 0;
    }
    unsigned long long cache_total = ne_cache_total() + ne_cache_reserved();
    unsigned long long room = cache_total < NE_AUDIO_MAX ? (unsigned long long)NE_AUDIO_MAX - cache_total : 0;
    unsigned long long budget = room < STREAMTAP_TOTAL_MAX ? room : STREAMTAP_TOTAL_MAX;
    unsigned long long free_bytes = (unsigned long long)kb * 1024ull;
    unsigned long long reserve = (unsigned long long)NET_RESERVE_KB * 1024ull;
    unsigned long long free_budget = free_bytes > reserve ? free_bytes - reserve : 0;
    unsigned long long max_total = budget < free_budget ? budget : free_budget;
    if (max_total == 0) {
        ne_stream_disable();
        return 0;
    }
    mkdir(STREAMTAP_DIR, 0755);
    if (access(STREAMTAP_DIR, F_OK) != 0) {
        ne_stream_disable();
        return 0;
    }
    ns_clear_dir();
    ns.next_gen++;
    if (!ns.next_gen) ns.next_gen = 1;
    unsigned gen = ns.next_gen;
    streamtap_ctl_t ctl;
    ns_fill_ctl(&ctl, gen, (unsigned)max_total);
    if (!m1_save_as(STREAMTAP_CTL, STREAMTAP_CTL ".tmp", 0644, &ctl, sizeof ctl)) {
        unlink(STREAMTAP_CTL);
        unlink(STREAMTAP_CTL ".tmp");
        ns.active = 0;
        ns.max_total = 0;
        ns.gen = 0;
        return 0;
    }
    ns.active = 1;
    ns.gen = gen;
    ns.max_total = (unsigned)max_total;
    return 1;
}

unsigned ne_stream_gen(void) { return ns.active ? ns.gen : 0; }

void ne_stream_budget_add(unsigned bytes) {
    if (!ns.active || !bytes) return;
    unsigned long long sum = (unsigned long long)ns.max_total + bytes;
    unsigned new_total = sum > STREAMTAP_TOTAL_MAX ? STREAMTAP_TOTAL_MAX : (unsigned)sum;
    if (new_total == ns.max_total) return;
    streamtap_ctl_t ctl;
    ns_fill_ctl(&ctl, ns.gen, new_total);
    if (m1_save_as(STREAMTAP_CTL, STREAMTAP_CTL ".tmp", 0644, &ctl, sizeof ctl)) ns.max_total = new_total;
}

unsigned ne_stream_budget_shrink(unsigned long long bytes) {
    if (!ns.active || !bytes || ns.max_total <= 1) return 0;
    unsigned old_total = ns.max_total;
    unsigned new_total = bytes >= ns.max_total ? 1u : ns.max_total - (unsigned)bytes;
    if (new_total >= old_total) return 0;
    streamtap_ctl_t ctl;
    ns_fill_ctl(&ctl, ns.gen, new_total);
    if (!m1_save_as(STREAMTAP_CTL, STREAMTAP_CTL ".tmp", 0644, &ctl, sizeof ctl)) return 0;
    ns.max_total = new_total;
    return old_total - new_total;
}

unsigned long long ne_stream_disk_bytes(void) {
    if (!m1_card_mounted()) return 0;
    void *d = opendir(STREAMTAP_DIR);
    if (!d) return 0;
    unsigned long long total = 0;
    char *e;
    while ((e = readdir(d)) != (char *)0) {
        const char *nm = e + NS_DNAME;
        unsigned l = 0;
        while (nm[l]) ++l;
        if (l <= 5 || nm[l - 5] != '.' || nm[l - 4] != 'p' || nm[l - 3] != 'a' || nm[l - 2] != 'r' || nm[l - 1] != 't')
            continue;
        char path[sizeof(STREAMTAP_DIR) + 264];
        snprintf(path, sizeof path, STREAMTAP_DIR "/%s", nm);
        int fd = open(path, O_RDONLY, 0);
        long sz = fd >= 0 ? lseek(fd, 0, 2) : -1;
        if (fd >= 0) close(fd);
        if (sz > 0) total += (unsigned long long)sz;
    }
    closedir(d);
    return total;
}

void ne_stream_boot(void) { ne_stream_disable(); }
