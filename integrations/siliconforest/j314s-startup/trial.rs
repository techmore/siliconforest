// SPDX-License-Identifier: MIT
// The first stage has already consumed the marker. Never write it from this reader.
fn sf_spent_marker(contents: &[u8]) -> bool {
    contents == b"spent\nm1n1/sf-j314s.bin\n"
}

#[cfg(test)]
#[test]
fn exact_spent_path() {
    assert!(sf_spent_marker(b"spent\nm1n1/sf-j314s.bin\n"));
    for bad in [b"".as_slice(), b"armed\nm1n1/sf-j314s.bin\n", b"spent\nm1n1/boot.bin.next\n",
                b"spent\nm1n1/sf-j314s.bin\nextra", b"spent\nm1n1/sf-j314s.bin"] {
        assert!(!sf_spent_marker(bad));
    }
}
