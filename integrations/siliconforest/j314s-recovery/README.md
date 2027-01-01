# J314s recovery assessment

From this directory run `python3 -B recovery_check.py assess` with a C compiler on PATH.
Exit 77 means blocked. The command runs offline controls against the existing J293
policy and identifies missing tree and recovery evidence. No result enables execution.

Run `python3 -B -m unittest discover`. Set SF_ADT_COLLECTION to the Aurora device
tree collection checkout to include its board test.
