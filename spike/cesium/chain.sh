#!/bin/bash
# Run the named batches one after another, each under its own hold of the shared GPU lock.
cd "$(dirname "$0")"
for b in "$@"; do ./locked.sh bash batches/$b.sh > logs/$b.log 2>&1; done
