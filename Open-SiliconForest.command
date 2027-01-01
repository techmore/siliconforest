#!/bin/bash
# Double-click from a trusted local checkout on macOS.
set -eu
trap 'rc=$?; if [ "$rc" -ne 0 ]; then echo "Stopped. Check the message above."; fi; read -r -p "Press Return to close." _ || true' EXIT
cd "$(dirname "$0")"
if [ "$(uname -s)" != Darwin ]; then echo "Open this on macOS."; exit 1; fi
expected=5f16e25d3870d7061b80fa4d209c9da985f4cfc04a79bcf9ac64698f7abe6b76
find_package() {
    for path in "$PWD" /Volumes/*/sf/mac-handoff; do
        if [ -f "$path/SHA256SUMS" ] && [ "$(shasum -a 256 < "$path/SHA256SUMS" | awk '{print $1}')" = "$expected" ]; then
            source_dir=$path
            return 0
        fi
    done
    return 1
}
if ! find_package; then
    for disk in $(diskutil list internal physical | awk '$2 == "EFI" && $NF ~ /^disk[0-9]+s[0-9]+$/ {print $NF}'); do
        uuid=$(diskutil info -plist "$disk" | plutil -extract DiskUUID raw -o - - | tr '[:upper:]' '[:lower:]')
        [ "$(printf %s "$uuid" | shasum -a 256 | awk '{print $1}')" = "dd8c95debb18811ec330b3979428a92a0c47ce8ae01a83202ed40636b3187ab6" ] || continue
        if diskutil info "$disk" | grep -Eq 'Mounted: +No'; then
            echo "Mounting $disk read-only. macOS may ask for your administrator password."
            sudo diskutil mount readOnly "$disk" || continue
            if find_package; then break; fi
            sudo diskutil unmount "$disk" || true
        fi
    done
fi
find_package || { echo "Could not locate the expected J314s handoff."; exit 1; }
dest=$(mktemp -d "$HOME/Downloads/SiliconForest.XXXXXX")
cd "$dest"
cp "$source_dir"/{SHA256SUMS,README.txt,Aurora-changes.bundle,Aurora-Installer-System-Scan-source.zip,SiliconForest-J314s-trial.zip} .
echo "$expected  SHA256SUMS" | shasum -a 256 -c -
shasum -a 256 -c SHA256SUMS
ditto -x -k Aurora-Installer-System-Scan-source.zip .
ditto -x -k SiliconForest-J314s-trial.zip .
open "$dest"
security find-identity -v -p codesigning
cd Aurora-Installer-SiliconForest/macOS
open -a Xcode Package.swift
AURORA_J314S_TEST_PACKAGE="$dest/SiliconForest-J314s" xcrun swift test --filter SiliconForest
