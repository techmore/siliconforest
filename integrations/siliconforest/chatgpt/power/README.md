# Load-only power dependencies

The tested Codex Framework declares both power dylibs. It binds no symbols
from either among its 4,889 chained imports. Build with `nix-build --no-out-link`
and check the exact input with `python3 check.py "$framework" "$prefix"`
using LLVM tools. The two private images export nothing. They satisfy
the install names only and provide no power or sampling API. Dynamic lookups
will still fail. Never install these into the system.
