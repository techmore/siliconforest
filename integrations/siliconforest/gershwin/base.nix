import ../../../release/base-tree.nix {
  system = builtins.currentSystem;
  sourceName = "upstream-cocoa";
  corecryptoName = "corecrypto-pin";
}
