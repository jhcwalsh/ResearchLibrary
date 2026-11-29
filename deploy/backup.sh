#!/bin/bash
# Mirror the app's cache (index, embeddings, digests, the keep/dismiss ledger) into
# Dropbox -- Mac Mini only. The ledger exists nowhere else, so this is its only copy.
# Same log, lock and ntfy behaviour as job.sh, under the task name "backup".
set -u
TASK="backup"
. "$(dirname "$0")/lib.sh"
DEST="${DEST:-$HOME/Dropbox/backups/papers/current}"
RSYNC="${RSYNC:-/usr/bin/rsync}"     # overridable for tests, like DOCKER and CURL

mirror() {
    # --delete makes DEST match the cache exactly, so an emptied or half-restored cache
    # would wipe the last good copy. No ledger means this is not a cache worth mirroring.
    if [ ! -s "$APP_DIR/cache/discovery/seen.json" ]; then
        echo "no ledger at $APP_DIR/cache/discovery/seen.json; refusing to mirror over $DEST"
        return 1
    fi
    mkdir -p "$DEST" && "$RSYNC" -a --delete "$APP_DIR/cache/" "$DEST/"
}

run_job mirror
