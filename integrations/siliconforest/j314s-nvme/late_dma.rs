// SPDX-License-Identifier: MIT
//! Drive m1n1's nvme.rs and nvme.c against controller.c and report what a late
//! DMA write would hit. Freed buffers stay mapped, so a bad write is observed
//! instead of corrupting this process.
extern crate alloc;
use fatfs::{Read, Seek, SeekFrom};
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering::SeqCst};

macro_rules! log { ($($t:tt)*) => { eprintln!($($t)*) } }
pub(crate) use log as println;
#[allow(dead_code)]
mod nvme;
use nvme::NVMEStorage;

const SLOTS: usize = 64;
static FREED: [(AtomicUsize, AtomicUsize); SLOTS] =
    [const { (AtomicUsize::new(0), AtomicUsize::new(0)) }; SLOTS];
static COUNT: AtomicUsize = AtomicUsize::new(0);

struct Quarantine;
unsafe impl GlobalAlloc for Quarantine {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        unsafe { System.alloc(l) }
    }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) {
        if l.align() < 4096 {
            return unsafe { System.dealloc(p, l) };
        }
        let slot = &FREED[COUNT.fetch_add(1, SeqCst)];
        slot.1.store(l.size(), SeqCst);
        slot.0.store(p as usize, SeqCst);
        unsafe { p.write_bytes(0xee, l.size()) };
    }
}
#[global_allocator]
static GLOBAL: Quarantine = Quarantine;

fn freed(page: u64) -> bool {
    FREED.iter().any(|(p, n)| {
        let p = p.load(SeqCst);
        p != 0 && (p..p + n.load(SeqCst)).contains(&(page as usize))
    })
}

extern "C" {
    fn nvme_init() -> bool;
    fn nvme_shutdown() -> bool;
    fn fake_fail(at: u32, mode: u32);
    fn fake_commands() -> u32;
    fn fake_held(pages: *mut u64) -> u32;
    fn fake_late_dma();
}

fn read(s: &mut NVMEStorage, block: u64, len: usize) -> bool {
    let mut out = vec![0u8; len];
    s.seek(SeekFrom::Start(block * 4096)).is_ok()
        && s.read(&mut out) == Ok(len)
        && out.iter().enumerate().all(|(i, &b)| b == (100 + block as usize + i / 4096) as u8)
}

fn main() {
    let arg: Vec<String> = std::env::args().skip(1).collect();
    let (at, mode) = (arg[1].parse().unwrap(), arg[2].parse().unwrap());
    assert!(unsafe { nvme_init() });
    let mut s = NVMEStorage::new(1, 100).with_extent(1000).unwrap();
    unsafe { fake_fail(at, mode) };
    let ok = match arg[0].as_str() {
        "single" => read(&mut s, 0, 1),
        "window" => read(&mut s, 0, 1) && read(&mut s, 1, 1),
        "pair" => read(&mut s, 0, 2 * 4096),
        "bulk" => read(&mut s, 0, 256 * 4096),
        _ => panic!(),
    };
    let issued = unsafe { fake_commands() };
    let again = read(&mut s, 500, 1);
    let retried = unsafe { fake_commands() } - issued;
    drop(s);

    let mut pages = [0u64; 256];
    let held = unsafe { fake_held(pages.as_mut_ptr()) } as usize;
    let hits = pages[..held].iter().filter(|&&p| freed(p)).count();
    unsafe { fake_late_dma() };
    let written = pages[..held].iter().all(|&p| unsafe { *(p as *const u8) } == 0xd1);
    let frees = COUNT.load(SeqCst);

    // As pdsf_boot_file does next: stop the controller. Then a fresh session must work.
    let stopped = unsafe { nvme_shutdown() };
    unsafe { fake_fail(0, 0) };
    let restarted = unsafe { nvme_init() };
    let fresh = read(&mut NVMEStorage::new(1, 100), 0, 3 * 4096);
    std::println!(
        "{{\"ok\":{ok},\"issued\":{issued},\"again\":{again},\"retried\":{retried},\"held\":{held},\
         \"freed_hits\":{hits},\"written\":{written},\"frees\":{frees},\"stopped\":{stopped},\
         \"restarted\":{restarted},\"fresh\":{fresh}}}"
    );
}
