// SPDX-License-Identifier: MIT
// Compiled in the same module as Aura's exported C ABI.
#[cfg(not(test))]
const _: unsafe extern "C" fn(
    *const c_char, *mut *mut c_void, *mut c_size_t, *mut bool, *mut c_char, c_size_t,
) -> c_int = rust_load_image;

// Never consume an aura-try marker on this path. Supplying an empty trial
// buffer would let take_trial spend the marker before C could refuse it.
fn sf_file_refuses_trial(path: &str, trial_disabled: bool, trial_marker: bool) -> bool {
    path == "sf/kernel.bin" && trial_disabled && trial_marker
}

#[cfg(test)]
#[test]
fn file_marker_policy() {
    assert!(sf_file_refuses_trial("sf/kernel.bin", true, true));
    assert!(!sf_file_refuses_trial("sf/kernel.bin", true, false));
    assert!(!sf_file_refuses_trial("aurora/stage2.bin", true, true));
    assert!(!sf_file_refuses_trial("sf/kernel.bin", false, true));
}
