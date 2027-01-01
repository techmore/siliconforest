.PHONY: check cross mutations plan
PYTHON ?= python3
check:
	$(PYTHON) tools/check.py --sanitize --cross
cross:
	$(PYTHON) tools/cross_abi.py
mutations:
	$(PYTHON) tools/check_mutations.py
plan:
	$(PYTHON) tools/lab.py validate
	$(PYTHON) tools/j314s_plan.py

.PHONY: target target-audit j314s-kernel
target:
	$(PYTHON) tools/m1_host_inventory.py target
target-audit:
	@$(PYTHON) tools/target_audit.py
# Offline link test. Never flash the output.
j314s-kernel: target
	nix-build --no-out-link integrations/siliconforest/t6000-entitlements/runtime-queries/kernel.nix

.PHONY: j314s-startup
j314s-startup:
	nix-build --no-out-link integrations/siliconforest/j314s-startup
