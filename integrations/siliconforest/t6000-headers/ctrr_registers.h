/* SPDX-License-Identifier: MIT
 * Compiler-only probe. The eight register encodings come from the pinned
 * m1n1 apple_regs.json. See test_registers.py for the name mapping.
 * These names alone are insufficient to implement the CTRR control policy.
 */
#ifndef SF_T6000_CTRR_REGISTERS_H
#define SF_T6000_CTRR_REGISTERS_H

#if !defined(ARM64_BOARD_CONFIG_T6000) || !defined(KERNEL_INTEGRITY_CTRR) || !HAS_CTRR
#error "The T6000 AMCC probe requires CTRR support and the active protection backend"
#endif

#define ARM64_REG_CTRR_LOCK_EL1   "3:4:15:2:2"
#define ARM64_REG_CTRR_A_LWR_EL1  "3:4:15:2:3"
#define ARM64_REG_CTRR_A_UPR_EL1  "3:4:15:2:4"
#define ARM64_REG_CTRR_CTL_EL1    "3:4:15:2:5"
#define ACC_CTRR_A_LWR_EL2        "3:4:15:11:0"
#define ACC_CTRR_A_UPR_EL2        "3:4:15:11:1"
#define ACC_CTRR_CTL_EL2          "3:4:15:11:4"
#define ACC_CTRR_LOCK_EL2         "3:4:15:11:5"

#endif
