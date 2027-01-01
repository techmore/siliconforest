// SPDX-License-Identifier: MIT
//! Aura's file path modules for Linux, unmodified. The stage's own lib.rs adds a
//! panic handler, an allocator and hardware modules.
#[macro_use]
extern crate alloc;
pub mod chainload;
pub mod gpt;
pub mod nvme;
pub mod print;
pub mod secboot;
pub mod trial;
#[allow(non_camel_case_types)]
type c_size_t = usize;
