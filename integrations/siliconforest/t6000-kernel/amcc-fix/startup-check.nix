# Object-only T6000 startup probe. This retains the diagnostic board
# selection in startup.nix. It cannot build or link a kernel.
(import ../startup.nix {
  selection = ../../t6000-config/kernel-patches/0001-xnu-t6000-diagnostic-configuration.patch;
  console = ../../t6000-console/kernel-patches/0001-xnu-t6000-early-console-selection.patch;
  consoleFlag = "DARWIN_LAB_T6000_EARLY_CONSOLE";
}).overrideAttrs (old: {
  name = "siliconforest-t6000-startup-sleep-token-check";
  patches = old.patches ++ [ ./sleep-token.patch ];
  installPhase = old.installPhase + ''
    if grep -q '_SleepToken$' "$out/symbols"; then
      echo "Unexpected SleepToken in non-classic startup object" >&2
      exit 1
    fi
  '';
})
