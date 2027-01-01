# Synthetic examples

All event files in this directory are generated fixtures. They are not captured m1n1, XNU or target output. No kernel currently emits this proposed event protocol for the project. They exercise only the offline parser.

`apple-platform/` is different: public facts about two machines, transcribed from the Linux v6.16
device tree sources (files and hashes are in each fixture). They are not captures of a machine and
are deliberately incomplete; `tools/m1_host_inventory.py` and its tests read them.
