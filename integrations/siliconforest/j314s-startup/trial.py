# SPDX-License-Identifier: MIT
"""Apply only to the isolated startup link after the signed reader overlay."""
from pathlib import Path


def replace(path, old, new):
    p = Path(path)
    s = p.read_text()
    if s.count(old) != 1:
        raise ValueError(f'unexpected {path}: {old}')
    p.write_text(s.replace(old, new))


rust = 'rust/src/chainload.rs'
replace(rust, '    if let Some(marker) = proxy_request {', '''
    extern "C" { fn aura_trial_enabled() -> bool; }
    let sf_trial = path == "sf/kernel.bin" && unsafe { aura_trial_enabled() };
    let mut sf_spent = false;
    if let Some(marker) = proxy_request {''')
replace(rust, '''                println!("SiliconForest: refusing unsupported trial marker");
                return Err(Error::BadArgs);''', '''                if !sf_trial || sf_spent || !entry.is_file() || entry.len() > 64 {
                    return Err(Error::BadArgs);
                }
                let mut data = [0u8; 64];
                let contents = &mut data[..entry.len() as usize];
                let mut file = entry.to_file();
                let mut remaining = &mut contents[..];
                while !remaining.is_empty() {
                    match file.read(remaining) {
                        Ok(0) | Err(_) => return Err(Error::BadArgs),
                        Ok(n) => remaining = &mut remaining[n..],
                    }
                }
                if !sf_spent_marker(contents) {
                    return Err(Error::BadArgs);
                }
                sf_spent = true;''')
replace(rust, '    if let Some(buf) = trial {', '''    if sf_trial != sf_spent {
        return Err(Error::BadArgs);
    }
    if let Some(buf) = trial {''')
replace('src/main.c', r'''        if (!trial_armed)
            printf("WDT: could not arm the trial watchdog\n");''', r'''        if (!trial_armed)
            panic("WDT: refusing handoff without trial watchdog\n");''')
