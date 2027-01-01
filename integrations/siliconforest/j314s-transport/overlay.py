# SPDX-License-Identifier: MIT
"""Put a disk behind a private copy of the J314s NVMe check's fake controller."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
for old, new in (
    ('enum { COMPLETE, TIMEOUT, STATUS_ERROR, WRONG_TAG };',
     '''/* SHORT and EMPTY report success after writing half of the data or none. */
enum { COMPLETE, TIMEOUT, STATUS_ERROR, WRONG_TAG, SHORT, EMPTY };
void fake_disk_read(u64 lba, void *page, size_t n);
void fake_late_dma(void);
static u32 resets;'''),
    ('''        if (mode == COMPLETE)
            for (u32 i = 0; i < count; i++)
                memset((void *)dma[i], (u8)(cmd[10] + i), PAGE);
''', '''        u64 lba = cmd[10] | (u64)cmd[11] << 32;
        /* A command that fails may have written part of its data too. */
        size_t left = mode == COMPLETE ? count * PAGE : mode == EMPTY ? 0 : count * PAGE / 2;
        for (u32 i = 0; i < count; i++) {
            size_t n = min(left, (size_t)PAGE);
            if (n)
                fake_disk_read(lba + i, (void *)dma[i], n);
            left -= n;
        }
'''),
    ('    held = 0; /*', '''    /* By now the reader has returned. Write to what the lost command still owns. */
    fake_late_dma();
    resets++;
    held = 0; /*'''),
):
    if source.count(old) != 1:
        raise SystemExit(f'fake controller changed: {old[:40]!r}')
    source = source.replace(old, new)
source += '''
bool fake_stopped(void) { return resets && !(REG(0x14) & 1); }
u64 get_ticks(void) { return now; }
/* Only reached on post-M4 controllers. The J314s has the M1 type. */
#define UNUSED_HERE(name, ...) __VA_ARGS__ { require(false, #name); __builtin_unreachable(); }
UNUSED_HERE(asc_cpu_stop, void asc_cpu_stop(asc_dev_t *a))
UNUSED_HERE(asc_cpu_status, u32 asc_cpu_status(asc_dev_t *a))
UNUSED_HERE(asc_recv, bool asc_recv(asc_dev_t *a, struct asc_message *m))
UNUSED_HERE(asc_i2a_enable, void asc_i2a_enable(asc_dev_t *a, bool b))
UNUSED_HERE(pmgr_reset_held, int pmgr_reset_held(int d, const char *n))
UNUSED_HERE(pcie_ans_power_on, int pcie_ans_power_on(void))
UNUSED_HERE(pcie_ans_power_off, int pcie_ans_power_off(void))
UNUSED_HERE(sart_get_entries, int sart_get_entries(sart_dev_t *s, struct sart_entry *e, int n))
UNUSED_HERE(sart_set_entries, bool sart_set_entries(sart_dev_t *s, const struct sart_entry *e, int n))
UNUSED_HERE(sart_release, void sart_release(sart_dev_t *s))
UNUSED_HERE(sart_get_allowed, bool sart_get_allowed(sart_dev_t *s, int i, u64 *p, size_t *n))
UNUSED_HERE(sart_set_allowed, bool sart_set_allowed(sart_dev_t *s, int i, u64 p, size_t n))
UNUSED_HERE(sart_clear_entry, bool sart_clear_entry(sart_dev_t *s, int i))
UNUSED_HERE(rtkit_stop, void rtkit_stop(rtkit_dev_t *r))
UNUSED_HERE(rtkit_idle, bool rtkit_idle(rtkit_dev_t *r))
UNUSED_HERE(rtkit_idle_late, bool rtkit_idle_late(rtkit_dev_t *r))
UNUSED_HERE(rtkit_idle_wait, bool rtkit_idle_wait(rtkit_dev_t *r, u32 u))
UNUSED_HERE(rtkit_probe_hello, int rtkit_probe_hello(asc_dev_t *a))
UNUSED_HERE(rtkit_quiesce, bool rtkit_quiesce(rtkit_dev_t *r))
UNUSED_HERE(rtkit_can_recv, bool rtkit_can_recv(rtkit_dev_t *r))
UNUSED_HERE(rtkit_no_hello, bool rtkit_no_hello(const rtkit_dev_t *r))
UNUSED_HERE(rtkit_boot_warm, bool rtkit_boot_warm(rtkit_dev_t *r, u32 m))
UNUSED_HERE(rtkit_boot_timed, bool rtkit_boot_timed(rtkit_dev_t *r, u32 u))
UNUSED_HERE(rtkit_boot_bounded, bool rtkit_boot_bounded(rtkit_dev_t *r, u32 u))
UNUSED_HERE(rtkit_has_owned_buffers, bool rtkit_has_owned_buffers(const rtkit_dev_t *r))
UNUSED_HERE(rtkit_crashed_in_warm_start, bool rtkit_crashed_in_warm_start(const rtkit_dev_t *r))
UNUSED_HERE(rtkit_silent_after_power_wait, bool rtkit_silent_after_power_wait(rtkit_dev_t *r))
'''
path.write_text(source)
