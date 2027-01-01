# Link one stage's objects into bin/<name>, a Linux process. Used by default.nix and the mutants.
# usage: link.sh <name> <stage> <fixture.c> <harness.c> <trap list> [replacement dispatch object]
set -euo pipefail
name=$1 stage=$2 traps=$5 work=$(mktemp -d)
objects=()
for o in "$stage"/objects/*.o; do
  if test -n "${6:-}" && test "${o##*/}" = j314s-diagnostic-entry.o; then o=$6; fi
  objects+=("$o")
done
link=(cc -O2 -no-pie "-I$stage/src" "$3" "$4" "${objects[@]}" "$stage/objects/librust.a"
      -Wl,--gc-sections,--wrap=get_device_info)
# List what is missing. This one never runs, and stays low so that address 0 is in reach.
"${link[@]}" -Wl,--warn-unresolved-symbols,--defsym=_base=0x40000000,--defsym=_payload_start=0x41000000 \
  -o "$work/first" 2> "$work/log" || { cat "$work/log" >&2; exit 1; }
sed -n "s/.*undefined reference to .\([A-Za-z_0-9]*\).*/\1/p" "$work/log" | sort -u > "$traps"
{
  echo 'void unexpected(const char *);'
  sed 's/.*/void &(void) { unexpected("&"); }/' "$traps"
} > "$work/traps.c"
# The process sits 128 MiB above the simulated DRAM base, in reach of its addresses.
"${link[@]}" -Wl,-Ttext-segment=0x10008000000,--defsym=_base=0x10000000000 \
  -Wl,--defsym=_payload_start=0x10001000000 -fno-builtin "$work/traps.c" -o "bin/$name"
: > "bin/$name.env"
if nm "bin/$name" | grep ' j314_stage$' > "$work/found"; then
  # Where the diagnostic stops and what it wrote, from the linked process.
  log=$(nm "bin/$name" | sed -n 's/ [dD] j314_log$//p')
  loop=$(objdump -d --no-show-raw-insn --disassemble=j314_stage "bin/$name" |
         sed -n 's/^ *\([0-9a-f]*\):[[:space:]]*wfe.*/\1/p')
  test "$(echo "$log $loop" | wc -w)" = 2
  echo "SF_LOG=0x$log SF_LOOP=0x$loop" > "bin/$name.env"
fi
rm -r "$work"
