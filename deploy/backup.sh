#!/bin/bash
# Mirror the app's cache (index, embeddings, digests, the keep/dismiss ledger) into
# Dropbox -- Mac Mini only. The ledger exists nowhere else, so this is its only copy.
# Same log, lock and ntfy behaviour as job.sh, under the task name "backup".
set -u
TASK="backup"
. "$(dirname "$0")/lib.sh"
DEST="${DEST:-$HOME/Dropbox/backups/papers/current}"
mkdir -p "$DEST"
run_job /usr/bin/rsync -a --delete "$APP_DIR/cache/" "$DEST/"
