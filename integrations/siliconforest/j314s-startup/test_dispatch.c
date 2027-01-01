/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdbool.h>
#include <string.h>

#define SPTM_VIRT_ESP
#define KEY "chosen.aurora,efi-system-partition="
#define UUID "12345678-1234-1234-abCD-0123456789ab"
static char *chosen[2] = {KEY UUID, "chosen.other=ok"};
static size_t chosen_cnt = 2;
static bool config_lost, chainload_spec, boot_spec, kernel, fdt, macos_spec;
static struct { void (*entry)(void); } next_stage;
static int calls, result;
static bool set_entry;
static void unused_entry(void) { assert(false); }

int pdsf_boot_file(const char *partition)
{
    assert(!strcmp(partition, UUID));
    assert(!next_stage.entry);
    calls++;
    if (set_entry)
        next_stage.entry = unused_entry;
    return result;
}

static bool trial, armed = true, resume;
static bool aura_trial_enabled(void) { return trial; }
static int wdt_arm_trial(void) { return armed ? 0 : -1; }
static bool wdt_boot_watchdog_armed(void) { return armed; }
static bool kboot_hibernate_resume_boot(void) { return resume; }
#include "dispatch.h"

static void refused(void)
{
    next_stage.entry = unused_entry;
    assert(sf_dispatch() == -1 && !next_stage.entry && !calls);
}

int main(void)
{
    char *bad[] = {NULL, KEY, KEY "123", KEY UUID "1", KEY "00000000-0000-0000-0000-000000000000",
                   KEY "12345678x1234-1234-abCD-0123456789ab", KEY "x2345678-1234-1234-abCD-0123456789ab",
                   "chosen.asahi,efi-system-partition=" UUID};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) {
        chosen[0] = bad[i];
        refused();
    }
    chosen[0] = chosen[1] = KEY UUID;
    refused();
    chosen_cnt = 1;
    bool *conflicts[] = {&config_lost, &chainload_spec, &boot_spec, &kernel, &fdt, &macos_spec};
    for (size_t i = 0; i < sizeof conflicts / sizeof *conflicts; i++) {
        *conflicts[i] = true;
        refused();
        *conflicts[i] = false;
    }
    armed = false;
    refused();
    trial = true;
    refused();
    chosen_cnt = 2;
    chosen[1] = "chosen.aurora,trial=m1n1/sf-j314s.bin";
    refused();
    armed = true;
    resume = true;
    refused();
    resume = false;
    trial = false;
    refused();
    trial = true;
    chosen[1] = "chosen.aurora,trial=m1n1/boot.bin.next";
    refused();
    chosen[1] = "chosen.aurora,trial=m1n1/sf-j314s.bin";
    assert(sf_dispatch() == -1 && !next_stage.entry && calls == 1);
    set_entry = true;
    result = -1;
    assert(sf_dispatch() == -1 && !next_stage.entry && calls == 2);
    result = 0;
    assert(sf_dispatch() == 0 && next_stage.entry == unused_entry && calls == 3);
}
