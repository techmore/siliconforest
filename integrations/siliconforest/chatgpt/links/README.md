# SafariServices universal link lookup

The tested Codex Framework imports only SFUniversalLink from SafariServices.
Apple documents a [failable initializer](https://developer.apple.com/documentation/safariservices/sfuniversallink/init%28webpageurl%3A%29).
This private compatibility library always returns nil because this guest
has no verified associated-domain registry. It cannot open an application,
authorize a callback, browse a page or claim a domain. It contains no Safari code.

Build with `nix-build --no-out-link`. In the ARM64 guest set DYLD_FRAMEWORK_PATH
to the resulting Frameworks directory and run bin/probe. The probe checks that
the selectors exist and that neither a web nor a file URL returns an association.
