// SPDX-License-Identifier: MIT
// Host stand-ins for the few XNU names the kernel sources use. Test only.
// Layouts are not XNU's. The object build checks the real types.
#pragma once
#include <arpa/inet.h>
#include <errno.h>
#include <openssl/sha.h>
#include <pthread.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

#define CONFIG_MACF 1
#define CS_VALID 0x1
#define CS_ADHOC 0x2
#define CS_LINKER_SIGNED 0x20000
#define CS_HASHTYPE_SHA256 2
#define CPU_TYPE_ARM64 0x0100000c
#define MNT_RDONLY 0x1
#define MNT_UNION 0x20
#define MNT_ROOTFS 0x4000
#define IO_NOAUTH 0x8000
#define KERN_SUCCESS 0
#define KERN_FAILURE 5
#define MIN(a, b) ((a) < (b) ? (a) : (b))

typedef int kern_return_t, cpu_type_t;
typedef char *caddr_t;
typedef struct CEContext CEContext_t;
struct label;
struct mount { uint32_t mnt_flag; };
struct vnode {
    struct mount *v_mount;
    uint32_t vid;
    int regular, writers;
    uint8_t *data;
    off_t size;
};
typedef struct {
    uint32_t magic, length, version, flags, hashOffset, identOffset,
        nSpecialSlots, nCodeSlots, codeLimit;
    uint8_t hashSize, hashType, platform, pageSize;
} CS_CodeDirectory;
struct cs_blob {
    struct vnode *csb_vnode;
    void *csb_ro_addr;
    cpu_type_t csb_cpu_type;
    unsigned csb_flags, csb_signer_type;
    off_t csb_base_offset, csb_start_offset, csb_end_offset;
    size_t csb_mem_size;
    void *csb_mem_kaddr;
    unsigned char csb_cdhash[20];
    const void *csb_hashtype;
    int csb_hash_pageshift, csb_hash_firstlevel_pageshift;
    const CS_CodeDirectory *csb_cd;
    const char *csb_teamid;
    const void *csb_entitlements_blob, *csb_der_entitlements_blob;
    void *csb_entitlements;
    unsigned csb_reconstituted, csb_platform_binary, csb_platform_path;
};
typedef kern_return_t (*OSEntitlements_adjustContext)(void *, struct cs_blob *, const CEContext_t *);
typedef int mpo_vnode_check_signature_t(struct vnode *, struct label *, cpu_type_t,
    struct cs_blob *, unsigned int *, unsigned int *, int, unsigned int, char **, size_t *);

#define LCK_GRP_DECLARE(v, n) int v __attribute__((unused))
#define LCK_MTX_DECLARE(v, g) pthread_mutex_t v = PTHREAD_MUTEX_INITIALIZER
#define lck_mtx_lock pthread_mutex_lock
#define lck_mtx_unlock pthread_mutex_unlock
#define current_thread() ((void *)pthread_self())
#define current_proc() NULL
#define vfs_context_kernel() NULL
#define vfs_context_ucred(c) NULL
#define Z_WAITOK 0
void *kalloc_data(size_t, int);
void kfree_data(void *, size_t);
int cs_system_enforcement(void);
int cs_process_global_enforcement(void);
static inline uint32_t vnode_vid(struct vnode *vp) { return vp->vid; }
static inline int vnode_isreg(struct vnode *vp) { return vp->regular; }
static inline int vnode_writecount(struct vnode *vp) { return vp->writers; }
int vnode_size(struct vnode *, off_t *, void *);
enum { UIO_READ, UIO_SYSSPACE };
int vn_rdwr(int, struct vnode *, caddr_t, int, off_t, int, int, void *, int *, void *);
