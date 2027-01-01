# Private Finch Intents for Codex

Build from this directory on ARM64 Linux. Supply the path to the installed
Codex Framework executable for the optional host audit. Set LLVM_NM and
LLVM_OBJDUMP if the LLVM tools are outside PATH.

```sh
out=$(nix-build --no-out-link)
python3 -B audit.py "$codex" "$out"
```

The recipe reuses [Finch Intents](../../finch/Intents/build.nix) and
augments its declarations in a private derivation. Finch generates the
short person-handle initializer and the message class with eight fields.
The generated initializer signatures are `@@:@q` and `@@:@q@@@@@@`.
The checked client was Codex Framework 159.0.8154.113. The host audit
checks the five strong class imports, seven selector strings, ARM64 library
type, install name and compatibility required by client and probe.
Selector strings alone cannot verify runtime dispatch.

Copy the output to an isolated guest prefix for this optional runtime test.

```sh
prefix=/private/tmp/chatgpt-intents
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" "$prefix/bin/probe"
```

The probe creates in-memory values and checks the donation selector without
calling it. Actual Finch donation stores interactions under
`~/Library/Finch/Intents`. Use a disposable guest with synthetic inputs.
The [upstream port's conformance caveats](../../finch/Intents/README.md)
still apply. A host build and symbol audit cannot establish guest launch
or successful notification delivery.
