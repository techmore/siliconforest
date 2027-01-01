# SPDX-License-Identifier: MIT
# Compile synthetic pins in the real XNU unit. The key exists only inside the
# sandbox that signs, and the object is checked to be unlinkable.
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  signed = pkgs.runCommand "siliconforest-t6000-module-pins-synthetic" {
    nativeBuildInputs = [ pkgs.python3 pkgs.openssl ];
  } ''
    mkdir "$out"
    cd "$TMPDIR"
    python3 -B - "$out" <<'PY'
    import hashlib, json, pathlib, subprocess, sys
    out = pathlib.Path(sys.argv[1])
    run = lambda *a: subprocess.run(['openssl', *a], check=True, capture_output=True).stdout
    run('genpkey', '-algorithm', 'ed25519', '-out', 'key')
    raw = run('pkey', '-in', 'key', '-pubout', '-outform', 'DER')[-32:]
    (out / 'policy.json').write_text(json.dumps({'ed25519_public_key': raw.hex(), 'minimum_sequence': 3}))
    digest = lambda s: hashlib.sha256(s).hexdigest()
    (out / 'manifest').write_text(
        'siliconforest t6000 trust-cache module sha256 pins v1 TEST ONLY\nsequence 3\n'
        f'engineering 46 {digest(b"synthetic engineering")}\nstatic 68 {digest(b"synthetic static")}\n')
    run('pkeyutl', '-sign', '-rawin', '-inkey', 'key', '-in', str(out / 'manifest'), '-out', str(out / 'signature'))
    PY
  '';
  object = import ./objects.nix {
    manifest = "${signed}/manifest";
    signature = "${signed}/signature";
    testPolicy = "${signed}/policy.json";
  };
in object.overrideAttrs (old: {
  # The compiled bytes must hold both signed pins in the runtime's layout.
  installPhase = old.installPhase + ''
    ${pkgs.python3}/bin/python3 - "$out/kern_trustcache.o" <<'PY'
    import hashlib, pathlib, struct, sys
    table = b"".join(struct.pack('<II', kind, size) + hashlib.sha256(text).digest()
                     for kind, size, text in ((2, 46, b'synthetic engineering'), (1, 68, b'synthetic static')))
    assert pathlib.Path(sys.argv[1]).read_bytes().count(table) == 1, 'pin table missing'
    PY
  '';
})
