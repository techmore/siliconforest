#!/bin/bash
# End a running tools/gpu_desktop.sh session early. Interrupts the hypervisor worker on the M5;
# the bench controller then resets the M1 and verifies it is back in Linux (about a minute).
set -euo pipefail
# This path is embedded in privileged remote commands.
[[ ${SF_J293_WORK:-} =~ ^/Users/[a-zA-Z0-9_-]+/darwin-lab-firstboot-007$ ]] || { echo "Set the reviewed SF_J293_WORK path" >&2; exit 2; }
M5=${SF_J293_CONTROLLER:?set J293 controller}; W=${SF_J293_WORK}
ssh -o BatchMode=yes "$M5" "sudo -n sh -c 'cd $W/pcie-m2-cycles && d=\$(ls -td cycle-*/001 | head -1) && p=\$(python3 -c \"import json;print(json.load(open(\\\"\$d/guest-pid.json\\\"))[\\\"pid\\\"])\") && ps -p \$p >/dev/null && kill -INT \$p && echo interrupted worker \$p in \$d || echo no running session found'"
